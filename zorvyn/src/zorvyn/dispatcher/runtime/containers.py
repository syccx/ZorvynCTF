from __future__ import annotations

import io
import logging
import os
from pathlib import Path, PurePosixPath
import tarfile
import threading

import docker
from docker.errors import APIError, DockerException, NotFound
from docker.models.containers import Container

from zorvyn.dispatcher.config import ContainerConfig
from zorvyn.dispatcher.runtime.process import ManagedProcess

LOG = logging.getLogger(__name__)


class ContainerManager:
    _PREFIX = "zorvyn-dispatch-"

    def __init__(self, config: ContainerConfig):
        self._config = config
        self._client = docker.from_env()
        self._ensure_running_locks: dict[str, threading.Lock] = {}
        self._ensure_running_locks_guard = threading.Lock()

    def close(self) -> None:
        self._client.close()

    def ping(self) -> bool:
        """Docker daemon 可达性探测。

        Windows 上 Docker Desktop 中途退出时，docker-py 的 npipe 传输抛裸
        pywintypes.error（非 DockerException 子类），任务路径接不住 → 每
        个任务派发后崩一次（dispatcher-error.log 里 1546 条）。这里把一切
        异常都视为不可达，由 loop 侧走与启动时相同的「等待重试」路径。
        """
        try:
            self._client.ping()
            return True
        except Exception:  # noqa: BLE001 — pywintypes.error 等传输层异常不是 DockerException
            return False

    DEFAULT_ATTACHMENTS_SUBPATH = Path(".local/share/zorvyn/attachments")
    CONTAINER_ATTACHMENTS_MOUNT = "/home/kali/attachments"

    def _attachment_volumes(self, project_id: str) -> dict[str, dict[str, str]]:
        """Bind-mount this project's attachment dir read-only.

        The mount is a directory, so files uploaded after container creation still
        appear inside the running container. Missing/unusable dir -> no mount.

        In Docker Compose, zorvyn-dispatcher runs inside a container while spawning
        sibling worker containers via host docker.sock:
        - local_root (inside dispatcher container) is where mkdir happens;
        - ZORVYN_HOST_ATTACHMENTS_DIR (when set) supplies the matching host-side
          bind source path for the Docker daemon.
        """
        local_root = self._config.attachments_dir or str(Path.home() / self.DEFAULT_ATTACHMENTS_SUBPATH)
        local_dir = Path(local_root) / project_id
        try:
            local_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            LOG.warning("attachment dir unavailable project=%s error=%s", project_id, exc)
            return {}
        host_root = os.environ.get("ZORVYN_HOST_ATTACHMENTS_DIR", "").strip()
        if host_root:
            sep = "\\" if ("\\" in host_root and "/" not in host_root) else "/"
            bind_source = f"{host_root.rstrip('/\\\\')}{sep}{project_id}"
        else:
            bind_source = str(local_dir)
        return {bind_source: {"bind": self.CONTAINER_ATTACHMENTS_MOUNT, "mode": "ro"}}

    def container_name(self, project_id: str) -> str:
        sanitized = project_id.replace("/", "-")
        return f"{self._PREFIX}{sanitized}"

    def ensure_running(self, project_id: str) -> str:
        name = self.container_name(project_id)
        with self._ensure_running_lock(name):
            return self._ensure_running_locked(project_id, name)

    def _ensure_running_locked(self, project_id: str, name: str) -> str:
        state = self.inspect_state(name)
        if state == "running":
            LOG.debug("container already running project=%s container=%s", project_id, name)
            return name
        if state is not None:
            LOG.info("starting existing container project=%s container=%s state=%s", project_id, name, state)
            self._start_existing(name)
            return name
        LOG.info("creating container project=%s container=%s image=%s", project_id, name, self._config.image)
        try:
            self._client.containers.run(
                self._config.image,
                ["sleep", "infinity"],
                detach=True,
                name=name,
                network_mode=self._config.network_mode,
                cap_add=self._config.cap_add or None,
                volumes=self._attachment_volumes(project_id) or None,
                nano_cpus=(
                    int(self._config.cpu_limit * 1_000_000_000)
                    if self._config.cpu_limit
                    else None
                ),
                mem_limit=self._config.mem_limit,
                pids_limit=self._config.pids_limit,
            )
            LOG.info("created container project=%s container=%s", project_id, name)
            return name
        except APIError as exc:
            if not self._is_name_conflict(exc):
                raise RuntimeError(f"failed to create container {name}: {exc}") from exc
        LOG.info("container name conflict, reusing existing container project=%s container=%s", project_id, name)
        state = self.inspect_state(name)
        if state == "running":
            return name
        if state is not None:
            LOG.info("starting conflicted existing container project=%s container=%s state=%s", project_id, name, state)
            self._start_existing(name)
            return name
        raise RuntimeError(f"failed to create container {name}")

    def _ensure_running_lock(self, name: str) -> threading.Lock:
        guard = getattr(self, "_ensure_running_locks_guard", None)
        if guard is None:
            guard = threading.Lock()
            self._ensure_running_locks_guard = guard
            self._ensure_running_locks = {}
        with guard:
            lock = self._ensure_running_locks.get(name)
            if lock is None:
                lock = threading.Lock()
                self._ensure_running_locks[name] = lock
            return lock

    def _drop_container_lock(self, name: str) -> None:
        guard = getattr(self, "_ensure_running_locks_guard", None)
        if guard is None:
            return
        with guard:
            self._ensure_running_locks.pop(name, None)

    def inspect_state(self, name: str) -> str | None:
        container = self._get_container(name)
        if container is None:
            return None
        try:
            container.reload()
        except DockerException as exc:
            raise RuntimeError(f"failed to inspect container {name}: {exc}") from exc
        state = container.attrs.get("State", {}).get("Status")
        return str(state) if state else None

    def cleanup_completed(self, project_id: str) -> bool:
        name = self.container_name(project_id)
        removed = False
        with self._ensure_running_lock(name):
            state = self.inspect_state(name)
            if state is None:
                removed = True
                ok = True
            else:
                container = self._require_container(name)
                if self._config.completed_action == "remove":
                    LOG.info("removing completed project container project=%s container=%s", project_id, name)
                    try:
                        container.remove(force=True)
                    except NotFound:
                        removed = True
                        ok = True
                    except DockerException as exc:
                        LOG.warning("failed to remove container=%s error=%s", name, exc)
                        return False
                    else:
                        ok = self.inspect_state(name) is None
                        removed = ok
                elif state == "running":
                    LOG.info("stopping completed project container project=%s container=%s", project_id, name)
                    try:
                        container.stop(timeout=1)
                    except NotFound:
                        removed = True
                        ok = True
                    except DockerException as exc:
                        LOG.warning("failed to stop container=%s error=%s", name, exc)
                        return False
                    else:
                        ok = self.inspect_state(name) != "running"
                else:
                    ok = True
        if removed:
            self._drop_container_lock(name)
        return ok

    def cleanup_stopped(self, project_id: str) -> bool:
        name = self.container_name(project_id)
        with self._ensure_running_lock(name):
            state = self.inspect_state(name)
            if state != "running":
                return True
            LOG.info("stopping stopped project container project=%s container=%s", project_id, name)
            container = self._require_container(name)
            try:
                container.stop(timeout=1)
            except NotFound:
                return True
            except DockerException as exc:
                LOG.warning("failed to stop stopped project container=%s error=%s", name, exc)
                return False
            return self.inspect_state(name) != "running"

    def cleanup_orphan(self, name: str) -> bool:
        removed = False
        with self._ensure_running_lock(name):
            state = self.inspect_state(name)
            if state is None:
                removed = True
                ok = True
            else:
                LOG.info("removing orphan project container container=%s state=%s", name, state)
                container = self._require_container(name)
                try:
                    container.remove(force=True)
                except NotFound:
                    removed = True
                    ok = True
                except DockerException as exc:
                    LOG.warning("failed to remove orphan container=%s error=%s", name, exc)
                    return False
                else:
                    ok = self.inspect_state(name) is None
                    removed = ok
        if removed:
            self._drop_container_lock(name)
        return ok

    def managed_container_names(self) -> list[str]:
        try:
            containers = self._client.containers.list(all=True)
        except DockerException as exc:
            LOG.warning("failed to list managed containers error=%s", exc)
            return []
        return sorted(container.name for container in containers if container.name.startswith(self._PREFIX))

    def needs_completed_cleanup(self, project_id: str) -> bool:
        name = self.container_name(project_id)
        state = self.inspect_state(name)
        if state is None:
            return False
        if self._config.completed_action == "remove":
            return True
        return state == "running"

    def needs_orphan_cleanup(self, name: str) -> bool:
        return self.inspect_state(name) is not None

    def needs_stopped_cleanup(self, project_id: str) -> bool:
        return self.inspect_state(self.container_name(project_id)) == "running"

    def build_exec_process(
        self,
        container_name: str,
        env: dict[str, str],
        command: list[str],
        timeout_seconds: int | None = None,
        kill_after_seconds: int = 5,
        on_chunk=None,
    ) -> ManagedProcess:
        container = self._require_container(container_name)
        argv: list[str] = []
        if timeout_seconds is not None:
            argv.extend(
                [
                    "timeout",
                    "-k",
                    f"{kill_after_seconds}s",
                    f"{timeout_seconds}s",
                ]
            )
        argv.extend(command)
        return ManagedProcess(container, argv, env, on_chunk=on_chunk)

    def write_text_file(self, container_name: str, path: str, content: str) -> None:
        archive_path, archive = self._text_file_archive(path, content)
        container = self._require_container(container_name)
        try:
            ok = container.put_archive(archive_path, archive)
        except DockerException as exc:
            raise RuntimeError(f"failed to write container file {path}: {exc}") from exc
        if not ok:
            raise RuntimeError(f"failed to write container file {path}")

    def _start_existing(self, name: str) -> None:
        LOG.debug("starting container=%s", name)
        container = self._require_container(name)
        try:
            container.start()
            return
        except DockerException as exc:
            if self.inspect_state(name) == "running":
                return
            raise RuntimeError(f"failed to start container {name}: {exc}") from exc

    def _get_container(self, name: str) -> Container | None:
        try:
            return self._client.containers.get(name)
        except NotFound:
            return None
        except DockerException as exc:
            raise RuntimeError(f"failed to get container {name}: {exc}") from exc

    def _require_container(self, name: str) -> Container:
        container = self._get_container(name)
        if container is None:
            raise RuntimeError(f"container not found: {name}")
        return container

    @staticmethod
    def _is_name_conflict(exc: APIError) -> bool:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        explanation = str(getattr(exc, "explanation", "") or exc)
        return status_code == 409 or "is already in use" in explanation

    @staticmethod
    def _text_file_archive(path: str, content: str) -> tuple[str, bytes]:
        target = PurePosixPath(path)
        if not target.is_absolute() or target.name in ("", ".", ".."):
            raise ValueError(f"container file path must be absolute: {path}")
        parts = target.parts[1:]
        if not parts or any(part in ("", ".", "..") for part in parts):
            raise ValueError(f"invalid container file path: {path}")
        if len(parts) == 1:
            archive_path = "/"
            archive_parts = parts
        else:
            archive_path = f"/{parts[0]}"
            archive_parts = parts[1:]

        payload = content.encode("utf-8")
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w") as archive:
            parent = ""
            for part in archive_parts[:-1]:
                parent = f"{parent}/{part}" if parent else part
                info = tarfile.TarInfo(parent)
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                archive.addfile(info)

            file_name = "/".join(archive_parts)
            info = tarfile.TarInfo(file_name)
            info.size = len(payload)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(payload))
        return archive_path, stream.getvalue()
