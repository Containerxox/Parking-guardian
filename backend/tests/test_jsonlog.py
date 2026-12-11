"""R4-1: JSON 구조화 로그와 민감정보 마스킹."""
import io
import json
import logging

import pytest

from app.jsonlog import (JsonFormatter, configure_logging, detect_service, jl, pick_request_id, request_id_var, scrub)


def _line(level=logging.INFO, msg="hello %s", args=("x",), exc_info=None, fields=None, service="backend"):
    record = logging.LogRecord("app.test", level, __file__, 1, msg, args, exc_info)
    if fields is not None:
        record.fields = fields
    return json.loads(JsonFormatter(service).format(record))


def test_기본_필드와_레벨_매핑():
    out = _line()
    assert {"ts", "level", "logger", "service", "msg"} <= out.keys()
    assert out["level"] == "info" and out["service"] == "backend" and out["msg"] == "hello x"
    assert out["ts"].endswith("Z")
    assert _line(logging.WARNING)["level"] == "warn"
    assert _line(logging.CRITICAL)["level"] == "error"


def test_식별자는_필드로_들어가고_None은_버린다():
    out = _line(fields=jl(event="job_accepted", job_id="j1", seq=3, command_id=None)["fields"])
    assert out["job_id"] == "j1" and out["seq"] == 3 and "command_id" not in out


def test_예약_필드와_충돌하면_접두사():
    assert _line(fields={"level": "x"})["f_level"] == "x"


def test_request_id가_있으면_붙는다():
    token = request_id_var.set("rid-1")
    try:
        assert _line()["request_id"] == "rid-1"
    finally:
        request_id_var.reset(token)


def test_예외는_error_type과_스크러빙된_트레이스백():
    try:
        raise ValueError("password=hunter2 failed")
    except ValueError:
        import sys
        out = _line(logging.ERROR, exc_info=sys.exc_info())
    assert out["error_type"] == "ValueError"
    assert "hunter2" not in out["exc"] and "[redacted]" in out["exc"]


FAKE_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"   # 가짜 키를 파일에 그대로 두지 않는다(비밀 스캐너 오탐 방지)


@pytest.mark.parametrize("raw,secret", [
    ("admin@example.com", "admin@example.com"),
    ("key " + FAKE_KEY, FAKE_KEY),
    ("Authorization: Bearer abcdef1234567890", "abcdef1234567890"),
    ("X-Device-Key: devkey-123456", "devkey-123456"),
    ("postgresql://pg:s3cretpw@db.example:5432/x", "s3cretpw"),
    ("https://b.s3.amazonaws.com/o?X-Amz-Signature=deadbeef&a=1", "deadbeef"),
    ("api_key=\"quoted secret\"", "quoted secret"),
])
def test_민감정보_마스킹(raw, secret):
    assert secret not in scrub(raw)


def test_이메일은_앞글자만_남는다():
    assert scrub("to admin@example.com") == "to a***@e***.com"


def test_일반_문장은_그대로():
    assert scrub("job 123 accepted seq=4") == "job 123 accepted seq=4"


def test_필드_값도_마스킹된다():
    out = _line(fields={"note": "mail a@b.co and token=abc123"})
    assert "a@b.co" not in out["note"] and "abc123" not in out["note"]


def test_configure_logging은_중복_핸들러를_만들지_않는다():
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        for _ in range(3):
            stream = io.StringIO()
            configure_logging("relay", "INFO", stream)
        assert sum(1 for h in root.handlers if getattr(h, "_pg_json", False)) == 1
        logging.getLogger("t").info("one")
        assert json.loads(stream.getvalue().splitlines()[-1])["service"] == "relay"
    finally:
        root.handlers[:] = before


def test_service_판별(monkeypatch):
    monkeypatch.delenv("LOG_SERVICE", raising=False)
    assert detect_service(["flask", "judge-worker"]) == "inference-worker"
    assert detect_service(["flask", "outbox-relay"]) == "relay"
    assert detect_service(["gunicorn"]) == "backend"
    monkeypatch.setenv("LOG_SERVICE", "relay")
    assert detect_service(["gunicorn"]) == "relay"


def test_request_id_선택():
    assert pick_request_id({"X-Request-ID": "abc-123"}) == "abc-123"
    assert pick_request_id({"X-Amzn-Trace-Id": "Root=1-5e-abc"}) == "Root=1-5e-abc"
    assert pick_request_id({"X-Request-ID": "bad\nvalue"}) not in ("bad\nvalue",)
    assert len(pick_request_id({})) == 32


def test_요청_응답_헤더에_request_id(client):
    r = client.get("/api/v1/healthz", headers={"X-Request-ID": "rid-42"})
    assert r.headers["X-Request-ID"] == "rid-42"
    assert client.get("/api/v1/healthz").headers["X-Request-ID"]


def test_gunicorn_접근로그_규칙():
    pytest.importorskip("gunicorn")
    from app.gunicorn_logging import access_level, is_quiet_probe
    assert access_level(500) == logging.ERROR and access_level(429) == logging.WARNING
    assert access_level(404) == logging.INFO and access_level(200) == logging.INFO
    assert is_quiet_probe("/api/v1/healthz", 200) and is_quiet_probe("/readyz", 200)
    assert not is_quiet_probe("/api/v1/healthz", 503) and not is_quiet_probe("/api/v1/violations", 200)
