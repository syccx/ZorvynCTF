from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
import logging
import threading
import time
from typing import Any, Protocol, runtime_checkable

from docker.errors import APIError, DockerException
from docker.models.containers import Container

LOG = logging.getLogger(__name__)
EXEC_KILL_JOIN_TIMEOUT_SECONDS = 5.0
# 防止失控工具（如无限打日志/扫描）把单个任务的 stdout/stderr 撑爆宿主机内存。
MAX_CAPTURE_CHARS = 10 * 1024 * 1024


@dataclass(slots=True)
class ProcessResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    cancelled: bool = False
    cancel_reason: str | None = None


@runtime_checkable
class ExecProcess(Protocol):
    """A worker process, regardless of whether it runs inside a container or on the host.

    Container mode uses ManagedProcess; local mode uses LocalProcess. Both expose this
    surface so the task runners, heartbeat lease and cancellation stay backend-agnostic.
    """

    def start(self) -> None: ...

    def communicate(self, timeout: float | None) -> ProcessResult: ...

    def kill(self) -> None: ...

    def cancel(self, reason: str) -> None: ...


class ManagedProcess:
    def __init__(
        self,
        container: Container,
        command: list[str],
        env: dict[str, str],
        on_chunk: Callable[[str], None] | None = None,
    ):
        self.command = command
        self.env = env
        # 实时输出回调（stdout 每个解码后的 chunk 触发一次），供 task.output 事件上报。
        self._on_chunk = on_chunk
        self._container = container
        self._api = container.client.api
        self._exec_id: str | None = None
        self._reader: threading.Thread | None = None
        self._io_lock = threading.Lock()
        self._stdout: list[str] = []
        self._stderr: list[str] = []
        self._stdout_chars = 0
        self._stderr_chars = 0
        self._returncode: int | None = None
        self._timed_out = False
        self._cancel_reason: str | None = None
        self._read_error: str | None = None
        self._done = threading.Event()

    def start(self) -> None:
        exec_info = self._api.exec_create(
            self._container.id,
            self.command,
            stdout=True,
            stderr=True,
            stdin=False,
            tty=False,
            environment=self.env,
        )
        self._exec_id = exec_info["Id"]
        self._reader = threading.Thread(target=self._read_stream, daemon=True)
        self._reader.start()

    def communicate(self, timeout: float | None) -> ProcessResult:
        assert self._reader is not None
        self._reader.join(timeout=timeout)
        if self._reader.is_alive():
            self._timed_out = True
            self.kill()
            self._reader.join(timeout=EXEC_KILL_JOIN_TIMEOUT_SECONDS)
        if self._reader.is_alive():
            if self._returncode is None:
                self._returncode = 137
            self._done.set()
        self._done.wait(timeout=0)
        with self._io_lock:
            if self._read_error and not self._stderr:
                self._stderr.append(self._read_error)
            stdout_text = "".join(self._stdout)
            stderr_text = "".join(self._stderr)
        return ProcessResult(
            returncode=self._returncode if self._returncode is not None else 1,
            stdout=stdout_text,
            stderr=stderr_text,
            timed_out=self._timed_out,
            cancelled=self._cancel_reason is not None,
            cancel_reason=self._cancel_reason,
        )

    def kill(self) -> None:
        if self._exec_id is None:
            return
        try:
            details = self._api.exec_inspect(self._exec_id)
        except Exception as exc:  # noqa: BLE001 — Windows npipe 断连会抛 pywintypes.error 等非 DockerException
            LOG.warning("failed to inspect exec before kill exec_id=%s error=%s", self._exec_id, exc)
            return
        if not details.get("Running"):
            return
        pid = details.get("Pid")
        if not pid:
            LOG.warning("container exec missing pid for kill exec_id=%s", self._exec_id)
            return
        self._kill_pid(int(pid))

    def cancel(self, reason: str) -> None:
        if self._cancel_reason is None:
            self._cancel_reason = reason
        self.kill()

    def _append_output(self, target: list[str], current_len: int, chunk: str) -> int:
        if current_len >= MAX_CAPTURE_CHARS:
            return current_len
        remaining = MAX_CAPTURE_CHARS - current_len
        if len(chunk) > remaining:
            target.append(chunk[:remaining])
            return MAX_CAPTURE_CHARS
        target.append(chunk)
        return current_len + len(chunk)

    def _read_stream(self) -> None:
        assert self._exec_id is not None
        stream: Any | None = None
        try:
            stream = self._api.exec_start(
                self._exec_id,
                detach=False,
                tty=False,
                stream=True,
                demux=True,
            )
            for chunk in stream:
                stdout, stderr = self._split_chunk(chunk)
                if stdout:
                    with self._io_lock:
                        self._stdout_chars = self._append_output(self._stdout, self._stdout_chars, stdout)
                    if self._on_chunk is not None:
                        with suppress(Exception):
                            self._on_chunk(stdout)
                if stderr:
                    with self._io_lock:
                        self._stderr_chars = self._append_output(self._stderr, self._stderr_chars, stderr)
        except Exception as exc:  # noqa: BLE001 — Windows Docker Desktop 断连可能抛 pywintypes.error/OSError
            self._read_error = str(exc)
        finally:
            self._close_stream(stream)
            try:
                self._returncode = self._resolve_exit_code()
            except Exception as exc:  # noqa: BLE001
                if self._read_error is None:
                    self._read_error = str(exc)
                self._returncode = 137 if self._timed_out else 1
            finally:
                self._done.set()

    @staticmethod
    def _close_stream(stream: Any | None) -> None:
        if stream is None:
            return
        close = getattr(stream, "close", None)
        if callable(close):
            with suppress(Exception):
                close()
        response = getattr(stream, "_response", None)
        response_close = getattr(response, "close", None)
        if callable(response_close):
            with suppress(Exception):
                response_close()

    def _resolve_exit_code(self) -> int:
        assert self._exec_id is not None
        deadline = time.monotonic() + EXEC_KILL_JOIN_TIMEOUT_SECONDS
        while True:
            try:
                details = self._api.exec_inspect(self._exec_id)
            except Exception as exc:  # noqa: BLE001
                if self._read_error is None:
                    self._read_error = str(exc)
                return 137 if self._timed_out else 1
            exit_code = details.get("ExitCode")
            if exit_code is not None:
                return int(exit_code)
            if time.monotonic() >= deadline:
                return 137 if self._timed_out else 1
            time.sleep(0.1)

    def _kill_pid(self, pid: int) -> None:
        """递归杀死整棵进程树（先杀子进程再杀 timeout 包装进程），杜绝容器孤儿进程。"""
        kill_tree_script = (
            f"kill_tree() {{ "
            f"  local p=$1; "
            f"  for c in $(cat /proc/$p/task/*/children 2>/dev/null); do kill_tree $c; done; "
            f"  kill -KILL $p 2>/dev/null || true; "
            f"}}; "
            f"kill -TERM -{pid} 2>/dev/null || true; "
            f"kill_tree {pid}; "
            f"kill -KILL -{pid} 2>/dev/null || true"
        )
        last_error: str | None = None
        for command in (
            ["/bin/sh", "-lc", kill_tree_script],
            ["sh", "-lc", kill_tree_script],
            ["kill", "-KILL", str(pid)],
        ):
            try:
                result = self._container.exec_run(command, stdout=False, stderr=False)
            except (APIError, DockerException, OSError) as exc:
                last_error = str(exc)
                continue
            exit_code = result.exit_code if hasattr(result, "exit_code") else None
            if exit_code in (None, 0, 1):
                return
        if last_error is not None:
            LOG.warning("failed to kill container exec pid=%s container=%s error=%s", pid, self._container.name, last_error)

    @staticmethod
    def _split_chunk(chunk: Any) -> tuple[str, str]:
        if isinstance(chunk, tuple):
            stdout, stderr = chunk
        else:
            stdout, stderr = chunk, None
        return ManagedProcess._decode(stdout), ManagedProcess._decode(stderr)

    @staticmethod
    def _decode(chunk: bytes | str | None) -> str:
        if chunk is None:
            return ""
        if isinstance(chunk, bytes):
            return chunk.decode("utf-8", errors="replace")
        return chunk
