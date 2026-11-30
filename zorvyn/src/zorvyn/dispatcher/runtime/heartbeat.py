from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from zorvyn.dispatcher.protocol.client import ApiResult, ZorvynClient
from zorvyn.dispatcher.runtime.process import ExecProcess


LOG = logging.getLogger(__name__)
HEARTBEAT_FAILURE_GRACE_MULTIPLIER = 2
# 无输出早杀默认阈值（秒）：agent CLI 长时间不吐任何 stdout（卡死/死循环/
# 网络挂起等），与其等满总超时再走 conclude fallback，不如提前杀掉省时间
# （真实案例 2026-11-18：FHL bootstrap 空转 900s 超时，conclude 10s 收尾）。
# None = 关闭早杀。任务运行路径按 config 覆盖。
DEFAULT_SILENCE_KILL_SECONDS: int | None = 600


@dataclass(slots=True)
class HeartbeatFailure:
    status_code: int | None
    text: str


class HeartbeatLease:
    def __init__(
        self,
        heartbeat: Callable[[], ApiResult],
        scope: str,
        worker_name: str,
        interval: int,
        silence_kill_seconds: int | None = DEFAULT_SILENCE_KILL_SECONDS,
    ):
        self._heartbeat = heartbeat
        self._scope = scope
        self._worker_name = worker_name
        self._interval = interval
        self._silence_kill_seconds = silence_kill_seconds
        self._process: ExecProcess | None = None
        self._failure: HeartbeatFailure | None = None
        self._last_success_at = time.monotonic()
        self._last_output_at = time.monotonic()
        self._silence_killed = False
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True)

    @classmethod
    def for_intent(
        cls,
        client: ZorvynClient,
        project_id: str,
        intent_id: str,
        worker_name: str,
        interval: int,
        silence_kill_seconds: int | None = DEFAULT_SILENCE_KILL_SECONDS,
    ) -> "HeartbeatLease":
        return cls(
            heartbeat=lambda: client.heartbeat(project_id, intent_id, worker_name, renew_only=True),
            scope=f"project={project_id} intent={intent_id}",
            worker_name=worker_name,
            interval=interval,
            silence_kill_seconds=silence_kill_seconds,
        )

    @classmethod
    def for_reason(
        cls,
        client: ZorvynClient,
        project_id: str,
        worker_name: str,
        interval: int,
        silence_kill_seconds: int | None = DEFAULT_SILENCE_KILL_SECONDS,
    ) -> "HeartbeatLease":
        return cls(
            heartbeat=lambda: client.reason_heartbeat(project_id, worker_name),
            scope=f"project={project_id} reason",
            worker_name=worker_name,
            interval=interval,
            silence_kill_seconds=silence_kill_seconds,
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=11.0)

    def attach_process(self, process: ExecProcess | None) -> None:
        with self._lock:
            self._process = process

    def note_output(self) -> None:
        """任务层每收到一个 stdout chunk 就调一次；静默看门狗据此判定「活着」。"""
        self._last_output_at = time.monotonic()

    @property
    def silence_killed(self) -> bool:
        return self._silence_killed

    @property
    def failure(self) -> HeartbeatFailure | None:
        return self._failure

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            # ---- 无输出早杀：比心跳判定先行（心跳失败多半也源于卡死）----
            if self._silence_kill_seconds is not None and not self._silence_killed:
                with self._lock:
                    process = self._process
                if process is not None:
                    silent_for = time.monotonic() - self._last_output_at
                    if silent_for >= self._silence_kill_seconds:
                        self._silence_killed = True
                        LOG.warning(
                            "silence watchdog killed process scope=%s worker=%s silent_for=%.0fs threshold=%.0fs",
                            self._scope,
                            self._worker_name,
                            silent_for,
                            self._silence_kill_seconds,
                        )
                        process.kill()
                        # The command process is gone, but the task may still be
                        # running its conclude fallback. Keep the lease renewed
                        # until the task owner calls stop().

            result = self._heartbeat()
            if result.ok:
                self._last_success_at = time.monotonic()
                continue
            if result.status_code in (403, 409):
                self._fail(result.status_code, result.text)
                return
            elapsed = time.monotonic() - self._last_success_at
            grace_seconds = max(float(self._interval), float(self._interval * HEARTBEAT_FAILURE_GRACE_MULTIPLIER))
            LOG.warning(
                "heartbeat transient failure scope=%s worker=%s status=%s elapsed=%.1fs grace=%.1fs",
                self._scope,
                self._worker_name,
                result.status_code,
                elapsed,
                grace_seconds,
            )
            if elapsed < grace_seconds:
                continue
            self._fail(result.status_code or None, result.text)
            return

    def _fail(self, status_code: int | None, text: str) -> None:
        self._failure = HeartbeatFailure(status_code, text)
        LOG.warning(
            "heartbeat failed scope=%s worker=%s status=%s",
            self._scope,
            self._worker_name,
            status_code,
        )
        with self._lock:
            process = self._process
        if process is not None:
            process.kill()
