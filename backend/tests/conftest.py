"""Test fixtures: an isolated app with mock inference and the demo data set.

The database is in-memory SQLite by default (fast, needs nothing installed).
Set TEST_DATABASE_URL to run the same tests against PostgreSQL, which is what production uses:

    docker compose up -d db
    set TEST_DATABASE_URL=postgresql+psycopg://parking:phase2_local_only@127.0.0.1:15432/parking_guardian_test
    set TEST_MIGRATION_DATABASE_URL=postgresql+psycopg://parking:phase2_local_only@127.0.0.1:15432/parking_guardian_migtest
    python -m pytest tests -q

Every test drops and recreates all tables, so point it only at a database made for tests.
"""
import io
import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from app.adapters.inference import MockInference  # noqa: E402
from app.adapters.queue import FakeJobQueue  # noqa: E402
from app.cli import DEMO_PASSWORD, dev_api_key  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import Admin, Company, ParkingLot  # noqa: E402
from app.services import detections  # noqa: E402
from app.services.worker import JudgementWorker  # noqa: E402

API = "/api/v1"
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"fake-jpeg-content"


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:")


def pytest_report_header(config):
    return f"database: {TEST_DATABASE_URL.split('@')[-1]}"  # host/db only, never the password


def _drop_all():
    """Drop every table. On SQLite, DROP TABLE first deletes the rows, which RESTRICT foreign keys between the
    Phase 2 tables (detection_results <- detection_jobs.result_id, device_sessions <- machines.current_session_id)
    refuse while rows still point at them. Enforcement is switched off only for this; PostgreSQL drops the
    cyclic constraints itself."""
    db.session.remove()
    if db.engine.dialect.name != "sqlite":
        db.drop_all()
        return
    with db.engine.connect() as conn:   # no transaction open, so the PRAGMA takes effect
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    try:
        db.drop_all()
    finally:
        with db.engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")


@pytest.fixture(autouse=True)
def _app_loggers_enabled():
    """Migration tests run Alembic's env.py in this process, and its logging.config.fileConfig() disables every
    logger that already exists (disable_existing_loggers defaults to True), including app.*. Later tests that
    check logs with caplog would then see nothing. Deployed processes run `flask db upgrade` separately."""
    import logging

    for name, logger in list(logging.root.manager.loggerDict.items()):
        if (name == "app" or name.startswith("app.")) and isinstance(logger, logging.Logger):
            logger.disabled = False


@pytest.fixture
def app_overrides():
    """Extra app config for one test module (override this fixture there). Empty = the defaults of Config."""
    return {}


@pytest.fixture
def app(tmp_path, app_overrides):
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": TEST_DATABASE_URL,
        "INFERENCE_BACKEND": "mock",
        "IMAGE_STORAGE_DIR": str(tmp_path / "storage"),
        "JWT_SECRET": "test-secret-with-enough-length-for-hs256",
        "BCRYPT_ROUNDS": 4,
        # Most tests care about what happens after a violation exists, so one sighting confirms it.
        # tests/test_episodes.py sets the real default (2) to test the confirmation rule itself.
        "VIOLATION_CONFIRM_COUNT": 1,
        **app_overrides,
    })
    with app.app_context():
        _drop_all()  # leftovers from an interrupted run (matters for a real database server)
        db.create_all()
    result = app.test_cli_runner().invoke(args=["seed"])
    assert result.exit_code == 0, result.output
    yield app
    with app.app_context():
        _drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def ids(app):
    """Ids of the seeded rows, looked up by name."""
    with app.app_context():
        companies = {c.name: c.id for c in db.session.scalars(select(Company))}
        admins = {a.email: a.id for a in db.session.scalars(select(Admin))}
        lots = {lot.name: lot.id for lot in db.session.scalars(select(ParkingLot))}
    return {"companies": companies, "admins": admins, "lots": lots}


@pytest.fixture
def auth(app):
    """auth("kim@a.com") -> Authorization header for that admin."""
    cache = {}

    def headers_for(email: str) -> dict:
        if email not in cache:
            response = app.test_client().post(f"{API}/auth/login", json={"email": email, "password": DEMO_PASSWORD})
            assert response.status_code == 200, response.get_json()
            cache[email] = {"Authorization": f"Bearer {response.get_json()['access_token']}"}
        return cache[email]

    return headers_for


class _Reply:
    """The part of a Flask test response the tests read (status_code, get_json)."""

    def __init__(self, status_code: int, body: dict):
        self.status_code = status_code
        self._body = body

    def get_json(self):
        return self._body


class FilenameInference(MockInference):
    """MockInference that decides from the file name the test gave, even though the Worker passes only the event id
    as the name: the `upload` fixture registers event_id -> file name here."""

    def __init__(self):
        super().__init__()
        self.names = {}

    def analyze(self, image_bytes: bytes, filename: str = ""):
        return super().analyze(image_bytes, self.names.get(filename, filename))


@pytest.fixture
def upload(app, client, monkeypatch):
    """upload("RPI-A-GANGNAM-01", "violation.jpg", detected_at=...) -> the answer of one photo, Phase 2 path.

    The photo goes through the real ingest endpoint (POST /device/detection-jobs) into the in-memory queue and a
    judgement Worker processes it before this returns, so the tests see the same verdict rules as production.
    The reply is shaped like the old synchronous answer: 201 when a violation was created, otherwise 200, with
    `result`, `violation_id` and `episode_ended` taken from what record_verdict returned.

    The device side is simulated per serial: the first photo is `arrived` (new session), later ones are
    `refresh`, seq counts up. Pass event="left" (or "confirm"/"arrived") to send that event instead, key=... for a machine created in the test.
    """
    if app.extensions["pg_queue"] is None:
        app.extensions["pg_queue"] = FakeJobQueue()
    if type(app.extensions["pg_inference"]) is MockInference:
        app.extensions["pg_inference"] = FilenameInference()
    names = getattr(app.extensions["pg_inference"], "names", None)

    outcomes = []
    real_record_verdict = detections.record_verdict

    def spy(*args, **kwargs):
        outcome = real_record_verdict(*args, **kwargs)
        # read now: the session (and with it the Violation object) is gone once the Worker returns
        outcomes.append({"result": outcome.result, "created": outcome.created,
                         "violation_id": outcome.violation.id if outcome.violation is not None else None,
                         "episode_ended": outcome.episode_ended})
        return outcome

    monkeypatch.setattr(detections, "record_verdict", spy)
    sessions = {}   # serial -> {"id": uuid, "seq": int}

    def send(serial: str, filename: str = "violation.jpg", **form):
        event = form.pop("event", None)
        key = form.pop("key", None) or dev_api_key(serial)   # a machine created in the test has its own key
        state = sessions.get(serial)
        event = event or ("arrived" if state is None else "refresh")
        if event == "arrived" or state is None:
            state = sessions[serial] = {"id": uuid.uuid4(), "seq": 0}
        state["seq"] += 1
        event_id = str(uuid.uuid4())
        if names is not None:
            names[event_id] = filename
        data = {"file": (io.BytesIO(JPEG_BYTES), filename), "event": event, "event_id": event_id,
                "session_id": str(state["id"]), "seq": str(state["seq"]), **{k: str(v) for k, v in form.items()}}
        if event == "left":
            sessions.pop(serial, None)
        response = client.post(f"{API}/device/detection-jobs", data=data, content_type="multipart/form-data",
                               headers={"X-Device-Key": key})
        if response.status_code != 202:
            return response
        del outcomes[:]
        with app.app_context():
            worker = JudgementWorker(worker_id="test-worker")
            while worker.run_once() is not None:
                pass
        assert outcomes, "the Worker did not apply the photo"
        outcome = outcomes[-1]
        body = {"result": outcome["result"], "job_id": response.get_json()["job_id"]}
        if outcome["violation_id"] is not None:
            body["violation_id"] = outcome["violation_id"]
        if outcome["episode_ended"]:
            body["episode_ended"] = True
        return _Reply(201 if outcome["created"] else 200, body)

    return send
