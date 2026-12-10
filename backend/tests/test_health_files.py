"""R1: 프로브용 파일 신호. 준비 완료는 모델 적재 뒤에만, 종료 시 ready 삭제, 환경변수 없으면 no-op (DECISIONS R-017)."""
import os
import threading
import time

import pytest

from app import adapters
from app.health_files import ALIVE_FILE, READY_FILE, HealthFiles
from app.services.relay import OutboxRelay

from .test_worker import _results, app_overrides, clock, drain, env, send, worker  # noqa: F401


def test_disabled_without_directory_is_a_no_op(tmp_path, monkeypatch):
    monkeypatch.delenv("HEALTH_FILE_DIR", raising=False)
    h = HealthFiles.from_env()
    assert not h.enabled
    h.mark_ready(); h.beat(); h.clear()
    assert list(tmp_path.iterdir()) == []


def test_mark_ready_writes_both_files_and_clear_removes_only_ready(tmp_path):
    h = HealthFiles(tmp_path / "health")
    h.mark_ready()
    assert (tmp_path / "health" / READY_FILE).exists() and (tmp_path / "health" / ALIVE_FILE).exists()
    h.clear()
    assert not (tmp_path / "health" / READY_FILE).exists() and (tmp_path / "health" / ALIVE_FILE).exists()
    h.clear()   # 두 번 지워도 오류 없음


def test_beat_refreshes_the_mtime(tmp_path):
    h = HealthFiles(tmp_path)
    h.mark_ready()
    alive = tmp_path / ALIVE_FILE
    os.utime(alive, (1000, 1000))
    h.beat()
    assert alive.stat().st_mtime > time.time() - 60


def test_an_unwritable_directory_only_warns(tmp_path, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    h = HealthFiles(blocker / "sub")          # 파일 아래에는 디렉터리를 만들 수 없다
    h.mark_ready(); h.beat()
    assert "not written" in caplog.text


def test_from_env_reads_the_variable(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTH_FILE_DIR", str(tmp_path))
    assert HealthFiles.from_env().directory == tmp_path


# --- worker -------------------------------------------------------------------------------------------------------------------

def test_worker_is_ready_only_after_the_models_loaded_and_clears_on_exit(app, send, worker, env, tmp_path):
    send()
    seen = {}
    with app.app_context():
        w = worker()
        w.health = HealthFiles(tmp_path)
        env.preload = lambda: seen.update(ready_during_load=(tmp_path / READY_FILE).exists()) or {}
        real = w.run_once

        def run_once():
            seen.setdefault("ready_in_loop", (tmp_path / READY_FILE).exists())
            return real()

        w.run_once = run_once
        w.serve(until_empty=True)
    assert seen["ready_during_load"] is False       # 적재 중에는 Ready가 아니다
    assert seen["ready_in_loop"] is True            # 소비 루프에 들어갈 때는 Ready
    assert not (tmp_path / READY_FILE).exists()     # 종료 후 삭제


def test_a_failed_preload_never_becomes_ready(app, send, worker, env, tmp_path):
    from app.adapters.inference import InferenceError
    send()

    def boom():
        raise InferenceError("model load failed")

    env.preload = boom
    with app.app_context():
        w = worker()
        w.health = HealthFiles(tmp_path)
        with pytest.raises(InferenceError):
            w.serve()
    assert not (tmp_path / READY_FILE).exists()


def test_the_loop_beats_on_every_long_poll_return_even_when_idle(app, worker, env, tmp_path):
    with app.app_context():
        w = worker()
        w.health = HealthFiles(tmp_path)
        beats = []
        w.health.beat = lambda: beats.append(1)
        polls = []
        real = w.run_once

        def run_once():
            polls.append(1)
            if len(polls) == 3:
                w.request_stop()
            return real()

        w.run_once = run_once
        w.serve()
    assert len(beats) >= 3                          # 빈 큐에서도 장기 폴링마다 heartbeat


def test_a_stop_after_the_message_returns_still_clears_ready_even_if_give_back_fails(app, send, worker, env, tmp_path):
    send()
    with app.app_context():
        w = worker()
        w.health = HealthFiles(tmp_path)
        queue = adapters.queue()
        real = queue.receive
        queue.receive = lambda: (lambda m: (w.request_stop(), m)[1])(real())
        queue.fail_next("extend_visibility")
        assert w.serve() == 0
    assert not (tmp_path / READY_FILE).exists()


# --- relay --------------------------------------------------------------------------------------------------------------------

def test_relay_is_ready_after_the_first_pass_and_clears_when_stopped(app, env, tmp_path):
    with app.app_context():
        stop = threading.Event()
        relay = OutboxRelay(stop=stop, health=HealthFiles(tmp_path))
        states = []
        real = relay.run_once

        def run_once(clean=False):
            states.append((tmp_path / READY_FILE).exists())
            if len(states) == 2:
                stop.set()
            return real(clean=clean)

        relay.run_once = run_once
        relay.run_loop(interval=0)
    assert states[0] is False and states[1] is True   # 첫 패스 전 False, 첫 패스 후 True
    assert not (tmp_path / READY_FILE).exists()
