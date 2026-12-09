"""How the Docker build is laid out. Static checks on the files only; the images are built by CI and docker compose.

  worker  API dependencies + torch + YOLOv5 (`flask judge-worker`).
  api     no torch, no YOLOv5, no OpenCV (INFERENCE_BACKEND=none). It is the LAST stage, so a plain `docker build` makes it.
"""
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
DOCKERFILE = (BACKEND / "Dockerfile").read_text(encoding="utf-8")
COMPOSE = (BACKEND.parent / "docker-compose.yml").read_text(encoding="utf-8")


def stages():
    """{stage name: its text}, in file order."""
    parts = re.split(r"^(?=FROM )", DOCKERFILE, flags=re.MULTILINE)
    named = {}
    for part in parts:
        match = re.match(r"FROM \S+ AS (\S+)", part)
        if match:
            named[match.group(1)] = part
    return named


def test_the_targets_exist_and_the_api_stays_the_default():
    found = stages()

    assert {"worker", "api"} <= set(found)
    assert "prototype" not in found and "inference" not in found
    assert list(found)[-1] == "api"  # the last stage is what a plain `docker build` produces


def test_api_image_has_no_ai_dependencies():
    api = stages()["api"]

    for forbidden in ("torch", "yolov5", "libgl", "opencv"):
        assert forbidden not in api.lower(), forbidden
    assert "requirements.txt" in api


def test_api_image_keeps_the_migrations_and_the_start_command():
    api = stages()["api"]

    assert "flask db upgrade" in api and "MIGRATE_ON_START" in api
    assert "gunicorn -c gunicorn.conf.py wsgi:app" in api
    assert re.search(r"INFERENCE_BACKEND=none", api)  # this image never runs the models


def test_worker_image_runs_the_models_and_the_judgement_worker():
    worker = stages()["worker"]

    assert "torch" in DOCKERFILE and "yolov5" in DOCKERFILE.lower()
    assert "pip install -r requirements.txt" in worker
    assert re.search(r"INFERENCE_BACKEND=yolo", worker)
    assert 'CMD ["flask", "judge-worker"]' in worker
    assert "gunicorn" not in worker  # it serves no HTTP


def test_the_compose_file_builds_the_two_targets_and_gives_the_api_no_model():
    assert re.search(r"target:\s*api\b", COMPOSE) and re.search(r"target:\s*worker\b", COMPOSE)
    assert "INFERENCE_BACKEND: none" in COMPOSE and "INFERENCE_BACKEND: yolo" in COMPOSE
    assert "flask judge-worker" in COMPOSE and "flask outbox-relay" in COMPOSE
    assert "prototype" not in COMPOSE and "INFERENCE_URL" not in COMPOSE
