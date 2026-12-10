"""Kubernetes 프로브용 파일 신호 (R1, DECISIONS R-017).

워커·릴레이가 HEALTH_FILE_DIR 아래에 두 파일을 쓰고, exec 프로브가 파일 존재와 수정 시각만 확인한다.
    ready : 모델 적재·워밍업이 끝나 소비 루프가 시작되었음 (startup/readiness)
    alive : 루프가 마지막으로 돈 시각 = 파일의 mtime (readiness/liveness의 신선도 검사)
HEALTH_FILE_DIR가 없으면 모든 메서드가 아무 일도 하지 않는다(compose·테스트 기본 동작 불변).
파일 쓰기 실패는 경고만 남기고 앱을 멈추지 않는다: 프로브가 실패해 바로 드러나기 때문이다.
"""
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

READY_FILE = "ready"
ALIVE_FILE = "alive"


class HealthFiles:
    def __init__(self, directory: str | os.PathLike | None = None):
        self.directory = Path(directory) if directory else None

    @classmethod
    def from_env(cls) -> "HealthFiles":
        return cls(os.environ.get("HEALTH_FILE_DIR") or None)

    @property
    def enabled(self) -> bool:
        return self.directory is not None

    def _touch(self, name: str) -> None:
        if not self.enabled:
            return
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self.directory / name
            path.touch()
            os.utime(path, None)      # 이미 있어도 mtime을 현재로 갱신
        except OSError as exc:
            log.warning("health file %s not written: %s", name, exc)

    def mark_ready(self) -> None:
        """준비 완료: alive를 먼저 쓴 뒤 ready를 만든다(ready가 보이는 순간 readiness가 바로 통과하도록)."""
        self._touch(ALIVE_FILE)
        self._touch(READY_FILE)

    def beat(self) -> None:
        self._touch(ALIVE_FILE)

    def clear(self) -> None:
        """종료: ready만 지운다(alive는 남겨도 ready가 없으면 Ready가 아니다)."""
        if not self.enabled:
            return
        try:
            (self.directory / READY_FILE).unlink(missing_ok=True)
        except OSError as exc:
            log.warning("health file %s not removed: %s", READY_FILE, exc)
