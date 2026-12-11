"""JSON 구조화 로그 (R4-1).

stdout 에 한 줄에 JSON 하나를 쓴다. Alloy 가 이 줄을 읽어 `level` 만 라벨로, 나머지 식별자는 본문 필드로 Loki 에 보낸다.
식별자(job_id, event_id, ...)는 라벨이 아니라 필드다(카디널리티 폭증 방지, R4_PLAN §7).

필드
  항상     ts(UTC ISO, 밀리초), level(debug|info|warn|error), logger, service(backend|relay|inference-worker), msg
  있을 때  request_id, event(수명주기 이름), job_id, event_id, session_id, seq, command_id, machine_id, worker_id,
           route, method, status, duration_ms, error_type, exc(스크러빙된 트레이스백)
사용
  log.info("job accepted", extra=jl(event="job_accepted", job_id=job.id))
  jl() 은 `extra` 로 넘길 dict 를 만든다. None 값은 버린다.

민감정보: 모든 문자열 값은 scrub() 을 지난다(이메일 마스킹, AWS 키, Bearer 토큰, 서명 쿼리, 접속 문자열 비밀번호, password/token/api_key 류).
정규식이라 모르는 형태는 놓칠 수 있다 → 로그에 비밀을 넘기지 않는 것이 1차, 이것은 2차 방어다(Alloy 에서 한 번 더 마스킹).
"""
import contextvars
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone

SERVICE_BACKEND = "backend"
SERVICE_RELAY = "relay"
SERVICE_WORKER = "inference-worker"

# Loki 라벨 level 의 값은 이 5종만(R4_PLAN §15-2). 앱 로거는 Python 레벨을 아래로 바꾼다.
LEVELS = {"DEBUG": "debug", "INFO": "info", "WARNING": "warn", "ERROR": "error", "CRITICAL": "error"}

_RESERVED = {"ts", "level", "logger", "service", "msg", "request_id", "exc"}
_MAX_EXC = 4000
_MAX_VALUE = 1000

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)

_EMAIL = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9-])[A-Za-z0-9.-]*(\.[A-Za-z]{2,})")
_AWS_KEY = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_SIGNED = re.compile(r"(?i)\b(x-amz-(?:signature|credential|security-token)|signature)=[^&\s\"']+")
_DSN = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^/\s:@]+):[^@\s/]+@")
_KEYVAL = re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|authorization|x-device-key|device[_-]?key|access[_-]?key)"
                     r"(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&\"']+)")


def scrub(text: str) -> str:
    """민감해 보이는 부분을 가린다. 이메일은 앞 글자만 남긴다(a***@d***.com)."""
    text = _BEARER.sub(lambda m: f"{m.group(1)} [redacted]", text)   # KEYVAL 보다 먼저: "Authorization: Bearer <토큰>"
    text = _KEYVAL.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", text)
    text = _DSN.sub(r"\1:[redacted]@", text)
    text = _SIGNED.sub(lambda m: f"{m.group(1)}=[redacted]", text)
    text = _AWS_KEY.sub("[aws-key]", text)
    return _EMAIL.sub(r"\1***@\2***\3", text)


def mask_email(address: str) -> str:
    return scrub(address)


def jl(**fields) -> dict:
    """logging 의 extra= 로 넘길 dict. None 은 버린다."""
    return {"fields": {k: v for k, v in fields.items() if v is not None}}


def _plain(value):
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return value
    return scrub(str(value))[:_MAX_VALUE]


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": LEVELS.get(record.levelname, "info"),
            "logger": record.name,
            "service": self.service,
            "msg": scrub(record.getMessage()),
        }
        request_id = request_id_var.get()
        if request_id:
            out["request_id"] = request_id
        for key, value in (getattr(record, "fields", None) or {}).items():
            out[f"f_{key}" if key in _RESERVED else key] = _plain(value)
        if record.exc_info and record.exc_info[0] is not None:
            out["error_type"] = record.exc_info[0].__name__
            out["exc"] = scrub(self.formatException(record.exc_info))[-_MAX_EXC:]
        return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def detect_service(argv: list[str] | None = None) -> str:
    """같은 이미지가 세 컴포넌트를 모두 실행한다: 환경변수 LOG_SERVICE, 없으면 명령줄로 판별한다."""
    forced = os.environ.get("LOG_SERVICE")
    if forced:
        return forced
    args = argv if argv is not None else sys.argv
    if any(a == "judge-worker" for a in args):
        return SERVICE_WORKER
    if any(a == "outbox-relay" for a in args):
        return SERVICE_RELAY
    return SERVICE_BACKEND


def configure_logging(service: str | None = None, level: str | None = None, stream=None) -> logging.Handler:
    """루트 로거에 JSON 핸들러 하나를 건다. 여러 번 불러도(테스트에서 create_app 반복) 핸들러가 늘지 않는다."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_pg_json", False):
            root.removeHandler(handler)
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter(service or detect_service()))
    handler._pg_json = True
    root.addHandler(handler)
    root.setLevel((level or os.environ.get("LOG_LEVEL", "INFO")).upper())
    return handler


_SAFE_ID = re.compile(r"^[A-Za-z0-9\-_=.;:/ ]{1,128}$")
REQUEST_ID_HEADER = "X-Request-ID"


def pick_request_id(headers) -> str:
    """X-Request-ID 가 있으면 쓰고, 없으면 ALB 가 넣는 X-Amzn-Trace-Id, 그것도 없으면 새로 만든다."""
    import uuid
    for name in (REQUEST_ID_HEADER, "X-Amzn-Trace-Id"):
        value = (headers.get(name) or "").strip()
        if value and _SAFE_ID.match(value):
            return value
    return uuid.uuid4().hex


def init_request_logging(app) -> None:
    """요청마다 request_id 를 정하고 응답 헤더에도 돌려준다. 로그 줄에는 포매터가 request_id 를 붙인다."""
    from flask import g, request

    @app.before_request
    def _start():
        rid = pick_request_id(request.headers)
        g._request_id = rid
        g._request_id_token = request_id_var.set(rid)

    @app.after_request
    def _stamp(response):
        rid = getattr(g, "_request_id", None)
        if rid:
            response.headers[REQUEST_ID_HEADER] = rid
        return response

    @app.teardown_request
    def _end(_exc):
        token = getattr(g, "_request_id_token", None)
        if token is not None:
            request_id_var.reset(token)
