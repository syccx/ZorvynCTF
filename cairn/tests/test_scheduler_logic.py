from __future__ import annotations

import requests
from concurrent.futures import Future
from types import SimpleNamespace

from cairn.dispatcher.models import ReasonCheckpoint, RunningTask
from cairn.dispatcher.runtime.cancellation import TaskCancellation
from cairn.dispatcher.scheduler.loop import DispatcherLoop
from cairn.dispatcher.scheduler.worker_select import choose_worker
from cairn.server.models import Fact, ProjectSummary

from conftest import make_config, make_intent, make_project


def _loop() -> DispatcherLoop:
    loop = DispatcherLoop.__new__(DispatcherLoop)
    loop.reason_checkpoints = {}
    loop.runtime_project_ids = set()
    loop.cleanup_futures = {}
    loop._cleanup_pending = set()
    loop._inactive_cleanup_done = {}
    loop.worker_unhealthy_until = {}
    loop.worker_rejected_until = {}
    loop._log_state = {}
    loop.project_cursor = 0
    return loop


def _summary(project_id: str, status: str) -> ProjectSummary:
    return ProjectSummary(
        id=project_id,
        title=project_id,
        status=status,
        bootstrap_enabled=True,
        created_at="2026-01-01T00:00:00Z",
        fact_count=2,
        intent_count=0,
        working_intent_count=0,
        unclaimed_intent_count=0,
        hint_count=0,
    )


def test_reason_trigger_detects_new_facts_and_open_intent_completion() -> None:
    loop = _loop()
    project = make_project(intents=[make_intent()])
    loop.reason_checkpoints["proj_001"] = ReasonCheckpoint(
        fact_count=3,
        hint_count=1,
        open_intent_count=1,
    )
    project.facts.append(Fact(id="f002", description="new"))
    project.intents = []

    assert loop._reason_trigger(project) == "facts:3->4,open_intents:1->0"


def test_reason_trigger_returns_none_when_graph_is_unchanged() -> None:
    loop = _loop()
    project = make_project(intents=[make_intent()])
    loop.reason_checkpoints["proj_001"] = ReasonCheckpoint(
        fact_count=3,
        hint_count=1,
        open_intent_count=1,
    )

    assert loop._reason_trigger(project) is None


def test_refresh_runtime_projects_discards_active_and_changed_cleanup_markers() -> None:
    loop = _loop()
    loop.runtime_project_ids = {"active", "stopped", "deleted"}
    loop._inactive_cleanup_done = {
        "active": "stopped",
        "stopped": "stopped",
        "changed": "completed",
        "deleted": "completed",
    }

    loop._refresh_runtime_projects(
        [
            _summary("active", "active"),
            _summary("stopped", "stopped"),
            _summary("changed", "stopped"),
        ]
    )

    assert loop.runtime_project_ids == {"active"}
    assert loop._inactive_cleanup_done == {"stopped": "stopped"}


def test_reap_cleanup_future_records_only_successful_inactive_cleanup() -> None:
    loop = _loop()
    succeeded: Future[bool] = Future()
    failed: Future[bool] = Future()
    succeeded.set_result(True)
    failed.set_result(False)
    loop.cleanup_futures = {
        succeeded: ("container-success", "proj-success", "completed"),
        failed: ("container-failed", "proj-failed", "stopped"),
    }
    loop._cleanup_pending = {"container-success", "container-failed"}
    loop._inactive_cleanup_done = {"proj-failed": "stopped"}

    loop._reap_cleanup_futures()

    assert loop.cleanup_futures == {}
    assert loop._cleanup_pending == set()
    assert loop._inactive_cleanup_done == {"proj-success": "completed"}


def test_choose_worker_prefers_priority_then_lower_running_count() -> None:
    workers = make_config().workers
    first = workers[0].model_copy(update={"name": "first", "priority": 0})
    busy = workers[0].model_copy(update={"name": "busy", "priority": 0})
    lower_priority = workers[0].model_copy(update={"name": "lower", "priority": 1})

    ordered = choose_worker(
        [lower_priority, busy, first],
        {"busy": 2, "first": 0, "lower": 0},
    )

    assert [worker.name for worker in ordered] == ["first", "busy", "lower"]


def test_new_fact_dispatches_reason_before_unclaimed_explore_intent() -> None:
    loop = _loop()
    loop.config = make_config()
    loop.futures = {}
    project = make_project(intents=[make_intent()])
    project.intents[0].worker = None
    project.facts.append(Fact(id="f002", description="new"))
    loop.reason_checkpoints["proj_001"] = ReasonCheckpoint(
        fact_count=3,
        hint_count=1,
        open_intent_count=1,
    )
    loop.container_manager = type("Containers", (), {"container_name": lambda _self, project_id: project_id})()
    loop.client = type(
        "Client",
        (),
        {
            "get_project": lambda _self, _project_id: project,
            "export_project": lambda _self, _project_id: "graph",
        },
    )()
    dispatched: list[tuple[str, str]] = []
    loop._dispatch_reason = lambda _project, _graph, trigger: dispatched.append(("reason", trigger)) or True
    loop._dispatch_explore = lambda *_args: dispatched.append(("explore", "")) or True

    assert loop._try_dispatch_project(_summary("proj_001", "active"))
    assert dispatched == [("reason", "facts:3->4")]


def test_initial_enabled_project_without_bootstrap_worker_dispatches_reason() -> None:
    loop = _loop()
    config = make_config()
    loop.config = config.model_copy(
        update={
            "workers": [
                config.workers[0].model_copy(update={"task_types": ["reason", "explore"]})
            ]
        }
    )
    loop.futures = {}
    project = make_project()
    project.facts = project.facts[:2]
    loop.container_manager = type("Containers", (), {"container_name": lambda _self, project_id: project_id})()
    loop.client = type(
        "Client",
        (),
        {
            "get_project": lambda _self, _project_id: project,
            "export_project": lambda _self, _project_id: "graph",
        },
    )()
    dispatched: list[tuple[str, str]] = []
    loop._dispatch_initial_project = lambda _project: dispatched.append(("bootstrap", "")) or True
    loop._dispatch_reason = lambda _project, _graph, trigger: dispatched.append(("reason", trigger)) or True

    assert loop._try_dispatch_project(_summary("proj_001", "active"))
    assert dispatched == [("reason", "initial")]


def test_initial_disabled_project_skips_configured_bootstrap_worker() -> None:
    loop = _loop()
    loop.config = make_config()
    loop.futures = {}
    project = make_project()
    project.project.bootstrap_enabled = False
    project.facts = project.facts[:2]
    loop.container_manager = type("Containers", (), {"container_name": lambda _self, project_id: project_id})()
    loop.client = type(
        "Client",
        (),
        {
            "get_project": lambda _self, _project_id: project,
            "export_project": lambda _self, _project_id: "graph",
        },
    )()
    dispatched: list[tuple[str, str]] = []
    loop._dispatch_initial_project = lambda _project: dispatched.append(("bootstrap", "")) or True
    loop._dispatch_reason = lambda _project, _graph, trigger: dispatched.append(("reason", trigger)) or True

    assert loop._try_dispatch_project(_summary("proj_001", "active"))
    assert dispatched == [("reason", "initial")]


def test_initial_enabled_project_without_bootstrap_worker_skips_bootstrap() -> None:
    loop = _loop()
    config = make_config()
    loop.config = config.model_copy(
        update={
            "workers": [
                config.workers[0].model_copy(update={"task_types": ["reason", "explore"]})
            ]
        }
    )
    project = make_project()
    project.project.bootstrap_enabled = True
    project.facts = project.facts[:2]

    assert not loop._project_requires_bootstrap(project)


def test_initial_enabled_project_keeps_existing_bootstrap_intent_when_workers_change() -> None:
    loop = _loop()
    config = make_config()
    loop.config = config.model_copy(
        update={
            "workers": [
                config.workers[0].model_copy(update={"task_types": ["reason", "explore"]})
            ]
        }
    )
    project = make_project(intents=[make_intent()])
    project.project.bootstrap_enabled = True
    project.facts = project.facts[:2]
    project.intents[0].description = "bootstrap"
    project.intents[0].creator = "dispatcher.bootstrap"
    project.intents[0].from_ = ["origin"]

    assert loop._project_requires_bootstrap(project)


def test_cancel_inactive_tasks_marks_stopped_and_deleted_projects() -> None:
    loop = _loop()
    stopped = TaskCancellation()
    deleted = TaskCancellation()
    loop.futures = {
        Future(): RunningTask("stopped", "explore", "worker", stopped),
        Future(): RunningTask("deleted", "reason", "worker", deleted),
    }

    loop._cancel_inactive_tasks([_summary("stopped", "stopped")])

    assert stopped.reason == "stopped"
    assert deleted.reason == "deleted"


def test_initialize_reason_checkpoint_only_for_active_projects_with_open_intents() -> None:
    loop = _loop()
    active = _summary("active", "active")
    active.unclaimed_intent_count = 1

    loop._initialize_reason_checkpoints(
        [
            active,
            _summary("idle", "active"),
            _summary("stopped", "stopped"),
        ]
    )

    assert loop.reason_checkpoints == {
        "active": ReasonCheckpoint(fact_count=2, hint_count=0, open_intent_count=1)
    }


def test_select_worker_reports_busy_unhealthy_rejected_and_unsupported_workers(monkeypatch) -> None:
    loop = _loop()
    base = make_config()
    busy = base.workers[0].model_copy(update={"name": "busy", "task_types": ["reason"]})
    unhealthy = base.workers[0].model_copy(update={"name": "unhealthy", "task_types": ["reason"]})
    rejected = base.workers[0].model_copy(update={"name": "rejected", "task_types": ["reason"]})
    unsupported = base.workers[0].model_copy(update={"name": "unsupported", "task_types": ["explore"]})
    loop.config = base.model_copy(update={"workers": [busy, unhealthy, rejected, unsupported]})
    loop.futures = {Future(): RunningTask("proj", "reason", "busy", TaskCancellation())}
    loop.worker_unhealthy_until = {"unhealthy": 110.0}
    loop.worker_rejected_until = {("proj", "reason", "rejected"): 120.0}
    monkeypatch.setattr("cairn.dispatcher.scheduler.loop.time.time", lambda: 100.0)

    selection = loop._select_worker("proj", "reason")

    assert selection.worker is None
    assert selection.blocked_busy == ["busy(1/1)"]
    assert selection.blocked_unhealthy == ["unhealthy(10.0s)"]
    assert selection.blocked_rejected == ["rejected(20.0s)"]
    assert selection.blocked_task_type == ["unsupported"]


def test_disabled_worker_healthcheck_skips_automatic_startup_but_force_runs_diagnostic() -> None:
    loop = _loop()
    config = make_config()
    loop.config = config.model_copy(
        update={"runtime": config.runtime.model_copy(update={"worker_healthcheck": "disabled"})}
    )
    calls: list[bool] = []
    loop._run_startup_healthchecks = lambda *, show_commands: calls.append(show_commands)
    loop._startup_healthchecks_checked = False
    loop._startup_retry_after = 0.0

    loop.run_startup_healthchecks()

    assert calls == []
    assert loop._startup_healthchecks_checked

    loop._startup_healthchecks_checked = False
    loop._startup_retry_after = 0.0
    loop.run_startup_healthchecks(show_commands=True, force=True)

    assert calls == [True]


def test_startup_only_worker_healthcheck_runs_automatic_startup_check() -> None:
    loop = _loop()
    config = make_config()
    loop.config = config.model_copy(
        update={"runtime": config.runtime.model_copy(update={"worker_healthcheck": "startup_only"})}
    )
    calls: list[bool] = []
    loop._run_startup_healthchecks = lambda *, show_commands: calls.append(show_commands)
    loop._startup_healthchecks_checked = False
    loop._startup_retry_after = 0.0

    loop.run_startup_healthchecks()

    assert calls == [False]


class _CleanupContainers:
    """Records cleanup_orphan submissions instead of talking to Docker."""

    def __init__(self) -> None:
        self.removed: list[str] = []

    def container_name(self, project_id: str) -> str:
        return f"cairn-dispatch-{project_id}"

    def cleanup_orphan(self, name: str) -> bool:
        self.removed.append(name)
        return True


class _EventsClient:
    def __init__(self, events: list[dict], latest: list[dict] | None = None,
                 missing_projects: set[str] | None = None) -> None:
        self._events = events
        self._latest = latest or []
        self._missing_projects = missing_projects or set()

    def get_events(self, **kwargs):
        if kwargs.get("latest"):
            return list(self._latest)
        return [event for event in self._events if event["id"] > kwargs.get("since_id", 0)]

    def get_project(self, project_id: str):
        if project_id in self._missing_projects:
            response = requests.Response()
            response.status_code = 404
            raise requests.HTTPError(response=response)
        return object()


class _InlineExecutor:
    def submit(self, fn, *args):
        future = Future()
        future.set_result(fn(*args))
        return future


def _cleanup_loop(client: _EventsClient, containers: _CleanupContainers) -> DispatcherLoop:
    loop = _loop()
    loop.client = client
    loop.container_manager = containers
    loop.cleanup_executor = _InlineExecutor()
    loop._cleanup_request_cursor = 0
    return loop


def test_cleanup_request_removes_container_and_advances_cursor() -> None:
    containers = _CleanupContainers()
    loop = _cleanup_loop(
        _EventsClient([{"id": 7, "project_id": "proj_x", "payload": {"reason": "manual"}}]),
        containers,
    )

    loop._process_cleanup_requests([])

    assert containers.removed == ["cairn-dispatch-proj_x"]
    assert loop._cleanup_request_cursor == 7
    assert loop._cleanup_pending == {"cairn-dispatch-proj_x"}


def test_cleanup_request_skips_active_project() -> None:
    containers = _CleanupContainers()
    loop = _cleanup_loop(
        _EventsClient([{"id": 9, "project_id": "proj_busy", "payload": {"reason": "manual"}}]),
        containers,
    )

    loop._process_cleanup_requests([_summary("proj_busy", "active")])

    assert containers.removed == []
    # Cursor still advances — the request was consumed, the removal is skipped.
    assert loop._cleanup_request_cursor == 9


def test_cleanup_request_deletes_when_project_gone() -> None:
    """删题级联清理：summaries 缓存里还是 active，但项目已被删（API 404）→ 照删容器。

    真实事故（2026-11-10）：删题只删库行，跑着的容器无人过问，两个僵尸占掉
    magpie 4 槽中 2 槽。
    """
    containers = _CleanupContainers()
    loop = _cleanup_loop(
        _EventsClient(
            [{"id": 11, "project_id": "proj_dead", "payload": {"reason": "challenge_deleted"}}],
            missing_projects={"proj_dead"},
        ),
        containers,
    )

    loop._process_cleanup_requests([_summary("proj_dead", "active")])

    assert containers.removed == ["cairn-dispatch-proj_dead"]
    assert loop._cleanup_request_cursor == 11


def test_cleanup_request_first_tick_fast_forwards_cursor() -> None:
    containers = _CleanupContainers()
    loop = _cleanup_loop(_EventsClient([], latest=[{"id": 42, "payload": {}}]), containers)
    loop._cleanup_request_cursor = None

    loop._process_cleanup_requests([])

    assert loop._cleanup_request_cursor == 42
    assert containers.removed == []


def test_reap_futures_backs_off_on_failure_streak() -> None:
    """同一 worker 连续 FAIL_STREAK_BACKOFF_AFTER 次 failed/crashed → unhealthy 隔离。

    0.118 事故（2026-11-07）教训：failed 没有天然退避，348 次无限连烧。
    success/cancelled 重置计数；crashed 同样计入。
    """
    from cairn.dispatcher.scheduler import loop as loop_mod

    loop = _loop()
    loop._failure_streaks = {}
    loop.futures = {}
    reported: list[tuple[str, str | None, dict]] = []
    loop.server_url = "http://x"
    loop.client = SimpleNamespace(post_event=lambda kind, payload, project_id=None: reported.append((kind, project_id, payload)) or SimpleNamespace(ok=True))

    def _run_one(outcome: str) -> None:
        fut = Future()
        fut.set_result(outcome)
        task = RunningTask("proj_001", "bootstrap", "FHL", TaskCancellation())
        loop.futures = {fut: task}
        loop._reap_futures()

    for i in range(loop_mod.FAIL_STREAK_BACKOFF_AFTER):
        _run_one("failed")
    assert loop._failure_streaks["FHL"] == loop_mod.FAIL_STREAK_BACKOFF_AFTER
    until = loop.worker_unhealthy_until.get("FHL", 0)
    import time as _time

    assert until > _time.time() + loop_mod.FAIL_STREAK_BACKOFF_SECONDS - 60

    # 成功 → 计数清零且解除隔离
    _run_one("success")
    assert "FHL" not in loop._failure_streaks
    assert "FHL" not in loop.worker_unhealthy_until

    # crashed 也计入：3 次 crashed + 2 次 failed = 5 次触发
    _run_one("crashed")
    _run_one("crashed")
    _run_one("crashed")
    _run_one("failed")
    assert "FHL" not in loop.worker_unhealthy_until  # 才 4 次
    _run_one("failed")
    assert loop.worker_unhealthy_until.get("FHL", 0) > _time.time()


def test_unhealthy_isolation_shorter_for_sole_worker() -> None:
    """唯一启用 worker 被 unhealthy → 隔离 60s；多 worker 场景维持 300s。

    真实事故（2026-11-10）：中转站 30 RPM 限流把健康检查 SSL 掐断 → 误判
    unhealthy → 唯一 worker 隔离 300s → 三题全场停摆。限流窗口只有 1 分钟。
    """
    import time as _time

    from cairn.dispatcher.scheduler import loop as loop_mod

    task = RunningTask("proj_001", "explore", "志心", TaskCancellation())

    # 唯一 worker：60s
    loop = _loop()
    loop._failure_streaks = {}
    loop.futures = {}
    loop.config = SimpleNamespace(workers=[SimpleNamespace(name="志心")])
    fut = Future()
    fut.set_result("unhealthy")
    loop.futures = {fut: task}
    loop._reap_futures()
    until = loop.worker_unhealthy_until["志心"]
    assert until - _time.time() <= loop_mod.UNHEALTHY_RETRY_AFTER_SINGLE_WORKER_SECONDS
    assert until - _time.time() > loop_mod.UNHEALTHY_RETRY_AFTER_SINGLE_WORKER_SECONDS - 30

    # 多 worker：维持 300s
    loop2 = _loop()
    loop2._failure_streaks = {}
    loop2.futures = {}
    loop2.config = SimpleNamespace(
        workers=[SimpleNamespace(name="志心"), SimpleNamespace(name="magpie")]
    )
    fut2 = Future()
    fut2.set_result("unhealthy")
    loop2.futures = {fut2: task}
    loop2._reap_futures()
    until2 = loop2.worker_unhealthy_until["志心"]
    assert until2 - _time.time() > loop_mod.UNHEALTHY_RETRY_AFTER_SECONDS - 30
