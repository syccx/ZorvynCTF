from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from zorvyn.dispatcher.config import DispatchConfig
from zorvyn.dispatcher.protocol.client import ApiResult
from zorvyn.dispatcher.scheduler.loop import DispatcherLoop

SERVER = "http://127.0.0.1:8000"


def _payload(workers: list[dict] | None = None, interval: int = 3, execution: str = "container") -> dict:
    return {
        "runtime": {
            "max_workers": 2,
            "max_running_projects": 3,
            "max_project_workers": 2,
            "interval": interval,
            "healthcheck_timeout": 15,
            "worker_healthcheck": "disabled",
            "execution": execution,
            "prompt_group": "default",
        },
        "tasks": {
            "bootstrap": {"timeout": 300, "conclude_timeout": 90},
            "reason": {"timeout": 300, "max_intents": 3},
            "explore": {"timeout": 600, "conclude_timeout": 120},
        },
        "container": {"image": "test-image", "network_mode": "host", "completed_action": "stop"},
        "common_env": {},
        "workers": workers if workers is not None else [],
    }


def _worker(name: str) -> dict:
    return {
        "name": name,
        "type": "mock",
        "task_types": ["explore"],
        "max_running": 1,
        "priority": 0,
        "env": {},
    }


class StubClient:
    """Serves queued /config/dispatch payloads and records posted events."""

    def __init__(self, payloads: list[dict | None]):
        self.payloads = list(payloads)
        self.posted: list[tuple[str, str | None, dict]] = []

    def get_dispatch_config(self) -> ApiResult:
        if not self.payloads:
            return ApiResult(0, text="queue empty")
        payload = self.payloads.pop(0)
        if payload is None:
            return ApiResult(0, text="fetch failed")
        return ApiResult(200, data=payload)

    def post_event(self, kind: str, payload: dict, project_id=None, challenge_id=None) -> ApiResult:
        self.posted.append((kind, project_id, payload))
        return ApiResult(201, {})


def _loop(payloads: list[dict | None]) -> tuple[DispatcherLoop, StubClient]:
    loop = DispatcherLoop.__new__(DispatcherLoop)
    loop.server_url = SERVER
    client = StubClient(payloads)
    loop.client = client
    loop.config = DispatchConfig.from_payload({**_payload(), "server": SERVER})
    loop._dispatch_payload = None
    loop._log_state = {}
    loop.futures = {}
    loop.executor = ThreadPoolExecutor(max_workers=2)
    loop.cleanup_executor = ThreadPoolExecutor(max_workers=1)
    loop._executor_max_workers = 2
    loop._startup_healthchecks_checked = True
    return loop, client


def test_refresh_config_applies_new_workers() -> None:
    loop, _ = _loop([_payload(workers=[_worker("alpha")])])
    loop._refresh_config()
    assert [worker.name for worker in loop.config.workers] == ["alpha"]
    assert loop._dispatch_payload is not None


def test_refresh_config_dedupes_identical_payload(caplog) -> None:
    payload = _payload(workers=[_worker("alpha")])
    loop, _ = _loop([payload, payload])
    with caplog.at_level("INFO", logger="zorvyn.dispatcher.scheduler.loop"):
        loop._refresh_config()
        loop._refresh_config()
    reloads = [record for record in caplog.records if "dispatch config reloaded" in record.message]
    assert len(reloads) == 1


def test_refresh_config_keeps_last_known_config_on_failure() -> None:
    loop, _ = _loop([None])
    before = loop.config
    loop._refresh_config()
    assert loop.config is before


def test_refresh_config_keeps_last_known_config_on_invalid_payload() -> None:
    broken = _payload(workers=[_worker("alpha")])
    broken.pop("tasks")
    loop, _ = _loop([broken])
    before = loop.config
    loop._refresh_config()
    assert loop.config is before


def test_refresh_config_replaces_interval_and_workers() -> None:
    loop, _ = _loop([_payload(workers=[_worker("alpha")], interval=7)])
    loop._refresh_config()
    assert loop.config.runtime.interval == 7
    assert [worker.name for worker in loop.config.workers] == ["alpha"]
    assert loop._dispatch_payload is not None


def test_execution_mode_change_warns_restart_required(caplog) -> None:
    loop, _ = _loop([_payload(execution="local")])
    with caplog.at_level("WARNING", logger="zorvyn.dispatcher.scheduler.loop"):
        loop._refresh_config()
    assert any("not hot-reloadable" in record.message for record in caplog.records)


def test_first_worker_rearms_startup_healthchecks() -> None:
    loop, _ = _loop([_payload(workers=[_worker("alpha")])])
    assert loop._startup_healthchecks_checked is True
    loop._refresh_config()
    assert loop._startup_healthchecks_checked is False


def test_executor_grows_only_when_idle() -> None:
    # First reload keeps max_workers=2: no growth requested.
    loop, _ = _loop([_payload(workers=[_worker("alpha")])])
    loop._refresh_config()
    assert loop._executor_max_workers == 2

    # A larger max_workers while idle recreates the pools.
    grown = _payload(workers=[_worker("alpha")])
    grown["runtime"]["max_workers"] = 6
    loop.client.payloads.append(grown)
    loop._refresh_config()
    assert loop._executor_max_workers == 6
    assert loop.config.runtime.max_workers == 6


def test_report_event_posts_only_in_server_mode() -> None:
    loop, stub = _loop([])
    loop._report_event("task.dispatched", "proj_001", {"task_type": "explore"})
    assert stub.posted == [("task.dispatched", "proj_001", {"task_type": "explore"})]

    file_loop, _ = _loop([])
    file_loop.server_url = None
    file_loop._report_event("task.dispatched", "proj_001", {"task_type": "explore"})


def test_run_startup_healthchecks_tolerates_zero_workers(caplog) -> None:
    loop, _ = _loop([])
    loop.config = DispatchConfig.from_payload(
        {**_payload(), "server": SERVER, "runtime": {**_payload()["runtime"], "worker_healthcheck": "startup_only"}}
    )
    loop._startup_healthchecks_checked = False
    loop._startup_retry_after = 0.0
    with caplog.at_level("WARNING", logger="zorvyn.dispatcher.scheduler.loop"):
        loop.run_startup_healthchecks()  # must not raise
    assert any("no workers configured" in record.message for record in caplog.records)


def test_init_requires_config_or_server() -> None:
    with pytest.raises(ValueError):
        DispatcherLoop()


def test_init_with_unreachable_server_and_no_fallback_raises() -> None:
    with pytest.raises(RuntimeError):
        DispatcherLoop(server_url="http://127.0.0.1:1")


def test_init_with_unreachable_server_falls_back_to_file(tmp_path: Path) -> None:
    config_file = tmp_path / "dispatch.yaml"
    config_file.write_text(
        "\n".join(
            [
                "server: http://127.0.0.1:8000",
                "runtime:",
                "  max_workers: 1",
                "  max_running_projects: 1",
                "  max_project_workers: 1",
                "  interval: 5",
                "  execution: local",
                "  healthcheck_timeout: 15",
                "  prompt_group: default",
                "tasks:",
                "  bootstrap: {timeout: 60, conclude_timeout: 30}",
                "  reason: {timeout: 60, max_intents: 3}",
                "  explore: {timeout: 60, conclude_timeout: 30}",
                "workers:",
                "  - name: fallback",
                "    type: mock",
                "    task_types: [explore]",
                "    max_running: 1",
                "    priority: 0",
            ]
        ),
        encoding="utf-8",
    )
    loop = DispatcherLoop(config_path=config_file, server_url="http://127.0.0.1:1")
    try:
        assert loop.config.workers[0].name == "fallback"
    finally:
        loop.close()


# --------------------------------------------------------------------- Docker 中途挂掉

class _FakeManager:
    """容器管理器替身：ping 可控，close 记录调用。"""

    def __init__(self, alive: bool):
        self.alive = alive
        self.closed = False

    def ping(self) -> bool:
        return self.alive

    def close(self) -> None:
        self.closed = True


def test_ensure_container_manager_drops_dead_manager(caplog) -> None:
    """Docker 运行中挂掉：manager 被 drop 置 None → 下 tick 走初始化重试路径。"""
    loop, _ = _loop([])
    loop.config = DispatchConfig.from_payload(
        {**_payload(), "server": SERVER, "runtime": {**_payload()["runtime"], "execution": "container"}}
    )
    dead = _FakeManager(alive=False)
    loop.container_manager = dead
    with caplog.at_level("WARNING", logger="zorvyn.dispatcher.scheduler.loop"):
        assert loop._ensure_container_manager() is False
    assert loop.container_manager is None
    assert dead.closed  # 旧 manager 被显式关闭
    assert any("docker daemon lost" in record.message for record in caplog.records)


def test_ensure_container_manager_keeps_live_manager() -> None:
    loop, _ = _loop([])
    loop.config = DispatchConfig.from_payload(
        {**_payload(), "server": SERVER, "runtime": {**_payload()["runtime"], "execution": "container"}}
    )
    alive = _FakeManager(alive=True)
    loop.container_manager = alive
    assert loop._ensure_container_manager() is True
    assert loop.container_manager is alive
    assert not alive.closed


def test_ensure_container_manager_local_mode_short_circuits() -> None:
    loop, _ = _loop([])
    loop.config = DispatchConfig.from_payload(
        {**_payload(), "server": SERVER, "runtime": {**_payload()["runtime"], "execution": "local"}}
    )
    # local 模式不做 ping（容器管理器都不该被碰）
    loop.container_manager = _FakeManager(alive=False)
    assert loop._ensure_container_manager() is True
