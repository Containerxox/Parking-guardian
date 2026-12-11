"""gunicorn 접근 로그를 JSON 으로 쓴다 (R4-1). gunicorn.conf.py 의 logger_class 로 지정한다.

- 정상 응답(4xx 미만)의 /healthz·/readyz 는 기록하지 않는다(프로브가 접근 로그 바이트의 93% 였다, 2026-12-11 측정). 실패 응답은 남긴다.
- 쿼리 문자열은 기록하지 않는다(토큰이 들어갈 수 있다). 경로만 route 로 남긴다.
- 레벨 규칙(R4_PLAN §17-2): 5xx → error, 429 → warn, 그 외(4xx 포함) → info.
"""
import logging
import re

from gunicorn import glogging

from .jsonlog import JsonFormatter, detect_service, jl

PROBE_PATH = re.compile(r"^(/api/v\d+)?/(healthz|readyz)$")


def access_level(status: int) -> int:
    if status >= 500:
        return logging.ERROR
    if status == 429:
        return logging.WARNING
    return logging.INFO


def is_quiet_probe(path: str, status: int) -> bool:
    return status < 400 and bool(PROBE_PATH.match(path))


class GunicornLogger(glogging.Logger):
    def setup(self, cfg):
        super().setup(cfg)
        formatter = JsonFormatter(detect_service())
        for target in (self.error_log, self.access_log):
            for handler in target.handlers:
                handler.setFormatter(formatter)

    def access(self, resp, req, environ, request_time):
        if not self.cfg.accesslog:
            return
        status = int(getattr(resp, "status_code", 0) or str(resp.status).split()[0])
        if is_quiet_probe(req.path, status):
            return
        forwarded = (environ.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
        request_id = environ.get("HTTP_X_REQUEST_ID") or environ.get("HTTP_X_AMZN_TRACE_ID")
        self.access_log.log(access_level(status), "%s %s %s", req.method, req.path, status, extra=jl(
            event="http_access", method=req.method, route=req.path, status=status,
            duration_ms=round(request_time.total_seconds() * 1000, 1), bytes=getattr(resp, "sent", None),
            client_ip=forwarded or environ.get("REMOTE_ADDR"), http_request_id=request_id))
