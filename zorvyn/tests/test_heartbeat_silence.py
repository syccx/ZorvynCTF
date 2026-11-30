"""HeartbeatLease 静默看门狗：无输出超阈值 → 提前杀进程，省掉等满总超时的时间。

真实案例 2026-11-18：FHL bootstrap 空转 900s 超时才走 conclude fallback。
看门狗 600s 就该动手；任何 stdout chunk（note_output）都续命。
"""
from __future__ import annotations

from types import SimpleNamespace

from zorvyn.dispatcher.runtime.heartbeat import HeartbeatLease
from zorvyn.dispatcher.runtime.process import ProcessResult


class KillableProcess:
    def __init__(self) -> None:
        self.killed = False

    def start(self) -> None:
        return None

    def communicate(self, timeout):  # noqa: ANN001
        return ProcessResult(returncode=0, stdout="", stderr="")

    def kill(self) -> None:
        self.killed = True

    def cancel(self, reason: str) -> None:
        return None


def _lease(interval: float = 0.05, silence_seconds: float = 0.15) -> HeartbeatLease:
    lease = HeartbeatLease(
        heartbeat=lambda: SimpleNamespace(ok=True, status_code=200, text=""),
        scope="test",
        worker_name="w",
        interval=interval,
        silence_kill_seconds=silence_seconds,
    )
    return lease


def test_silence_watchdog_kills_silent_process() -> None:
    lease = _lease()
    lease.start()
    proc = KillableProcess()
    lease.attach_process(proc)
    try:
        import time as _time

        deadline = _time.monotonic() + 5
        while not proc.killed and _time.monotonic() < deadline:
            _time.sleep(0.02)
        assert proc.killed, "silence watchdog should kill a silent process"
        assert lease.silence_killed
    finally:
        lease.stop()
        lease.attach_process(None)


def test_silence_kill_keeps_heartbeat_running_for_fallback() -> None:
    import threading
    import time as _time

    calls = 0
    calls_lock = threading.Lock()

    def heartbeat():
        nonlocal calls
        with calls_lock:
            calls += 1
        return SimpleNamespace(ok=True, status_code=200, text="")

    lease = HeartbeatLease(
        heartbeat=heartbeat,
        scope="test",
        worker_name="w",
        interval=0.02,
        silence_kill_seconds=0.06,
    )
    lease.start()
    proc = KillableProcess()
    lease.attach_process(proc)
    try:
        deadline = _time.monotonic() + 2
        while not proc.killed and _time.monotonic() < deadline:
            _time.sleep(0.01)
        assert proc.killed
        _time.sleep(0.08)
        with calls_lock:
            assert calls >= 3, "lease must keep renewing while fallback runs after silence kill"
    finally:
        lease.stop()
        lease.attach_process(None)


def test_note_output_defers_the_kill() -> None:
    lease = _lease(interval=0.05, silence_seconds=0.2)
    lease.start()
    proc = KillableProcess()
    lease.attach_process(proc)
    try:
        import time as _time

        deadline = _time.monotonic() + 2
        # 持续喂输出，超过单次静默阈值的若干倍也不该被杀
        while _time.monotonic() < deadline:
            lease.note_output()
            _time.sleep(0.05)
        assert not proc.killed, "note_output should keep deferring the silence kill"
        assert not lease.silence_killed
    finally:
        lease.stop()
        lease.attach_process(None)


def test_silence_watchdog_disabled_when_none() -> None:
    lease = HeartbeatLease(
        heartbeat=lambda: SimpleNamespace(ok=True, status_code=200, text=""),
        scope="test",
        worker_name="w",
        interval=0.05,
        silence_kill_seconds=None,
    )
    lease.start()
    proc = KillableProcess()
    lease.attach_process(proc)
    try:
        import time as _time

        _time.sleep(0.3)
        assert not proc.killed
        assert not lease.silence_killed
    finally:
        lease.stop()
        lease.attach_process(None)
