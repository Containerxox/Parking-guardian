"""Notification publishing port and delivery adapters.

Current phase: SyncNotificationPublisher handles the event inside the request.
Later phase: an SQS publisher puts {"violation_id": ...} on a queue and a worker calls the same
service function, so the API no longer depends on notification delivery at all.
"""
import logging

from ..jsonlog import jl, mask_email

log = logging.getLogger(__name__)


class SyncNotificationPublisher:
    name = "sync"

    def publish_violation_detected(self, violation_id: int) -> None:
        from ..services import notifications

        notifications.notify_violation(violation_id)


class ConsoleEmailSender:
    """Local stand-in for Amazon SES: writes the email to the log instead of sending it."""

    name = "console"

    def send(self, to: str, subject: str, body: str) -> None:
        # 수신자는 마스킹, 본문은 길이만(R4: 관리자 이메일·내용이 로그에 남지 않게). 실제 발송 경로는 없다(console 전용).
        log.info("[EMAIL to=%s] %s | body %d chars", mask_email(to), subject, len(body), extra=jl(event="email_console", subject_len=len(subject)))


def build_publisher(config) -> object:
    return SyncNotificationPublisher()


def build_email_sender(config) -> object:
    return ConsoleEmailSender()
