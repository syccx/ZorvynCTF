from concurrent.futures import Future
from types import SimpleNamespace

from zorvyn.dispatcher.models import RunningTask
from zorvyn.dispatcher.runtime.cancellation import TaskCancellation
from zorvyn.dispatcher.scheduler import loop as loop_mod
from zorvyn.server.models import Fact
from conftest import make_config


def _loop():
    loop = loop_mod.DispatcherLoop.__new__(loop_mod.DispatcherLoop)
    loop.server_url = "http://test.invalid"
    loop.futures = {}
    loop._failure_streaks = {}
    loop.worker_unhealthy_until = {}
    loop.worker_rejected_until = {}
    loop.reason_checkpoints = {}
    loop._log_state = {}
    loop._cleanup_pending = set()
    loop.events = []
    loop.client = SimpleNamespace(
        post_event=lambda kind, payload, project_id=None: (
            loop.events.append((kind, payload)) or SimpleNamespace(ok=True)
        ),
    )
    loop._best_effort_release = lambda *args: None
    return loop


def _finish(loop, outcome=None, *, crash=False, task_type="explore", intent_id="i001", graph_signature="graph-A"):
    future = Future()
    if crash:
        future.set_exception(RuntimeError("execution backend unavailable"))
    else:
        future.set_result(outcome)
    task = RunningTask("proj_001", task_type, "worker", TaskCancellation(), intent_id=intent_id,
                       fact_count=3, hint_count=1, open_intent_count=1, graph_signature=graph_signature)
    loop.futures[future] = task
    loop._reap_futures()


def test_real_future_exceptions_quarantine_worker_and_emit_one_finish(monkeypatch):
    monkeypatch.setattr(loop_mod.time, "time", lambda: 1000.0)
    loop = _loop()
    for _ in range(loop_mod.FAIL_STREAK_BACKOFF_AFTER):
        _finish(loop, crash=True, task_type="reason")

    assert loop.worker_unhealthy_until["worker"] == 1000 + loop_mod.FAIL_STREAK_BACKOFF_SECONDS
    finishes = [payload for kind, payload in loop.events if kind == "task.finished"]
    assert len(finishes) == loop_mod.FAIL_STREAK_BACKOFF_AFTER
    assert all(payload["outcome"] == "crashed" for payload in finishes)
    assert not loop.futures


def test_failure_after_cooldown_enters_quarantine_again(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(loop_mod.time, "time", lambda: now[0])
    loop = _loop()
    for _ in range(loop_mod.FAIL_STREAK_BACKOFF_AFTER):
        _finish(loop, "failed")
    now[0] += loop_mod.FAIL_STREAK_BACKOFF_SECONDS + 1
    _finish(loop, "failed")

    assert loop.worker_unhealthy_until["worker"] == now[0] + loop_mod.FAIL_STREAK_BACKOFF_SECONDS


def test_cancelled_parallel_task_does_not_clear_failure_quarantine(monkeypatch):
    monkeypatch.setattr(loop_mod.time, "time", lambda: 1000.0)
    loop = _loop()
    for _ in range(loop_mod.FAIL_STREAK_BACKOFF_AFTER):
        _finish(loop, "failed")
    _finish(loop, "cancelled")

    assert loop.worker_unhealthy_until["worker"] == 1000 + loop_mod.FAIL_STREAK_BACKOFF_SECONDS
    assert loop._failure_streaks["worker"] == loop_mod.FAIL_STREAK_BACKOFF_AFTER


def test_release_error_cannot_bypass_crash_quarantine(monkeypatch):
    monkeypatch.setattr(loop_mod.time, "time", lambda: 1000.0)
    loop = _loop()

    def fail_release(*args):
        raise RuntimeError("server unavailable")

    loop._best_effort_release = fail_release
    for _ in range(loop_mod.FAIL_STREAK_BACKOFF_AFTER):
        _finish(loop, crash=True)

    assert loop.worker_unhealthy_until["worker"] == 1000 + loop_mod.FAIL_STREAK_BACKOFF_SECONDS
    assert len(loop.events) == loop_mod.FAIL_STREAK_BACKOFF_AFTER


def test_future_exception_event_has_redacted_bounded_diagnostic():
    loop = _loop()
    future = Future()
    future.set_exception(ValueError(
        "bad response for sk-secret123456789 Authorization: Bearer verysecretvalue "
        "https://provider.invalid/run?access_token=querysecret"
    ))
    task = RunningTask("proj_001", "explore", "worker", TaskCancellation(), intent_id="i001")
    loop.futures[future] = task

    loop._reap_futures()

    event = next(payload for kind, payload in loop.events if kind == "task.finished")
    assert event["error_type"] == "ValueError"
    assert len(event["error_summary"]) <= 180
    assert "secret123456789" not in event["error_summary"]
    assert "verysecretvalue" not in event["error_summary"]
    assert "querysecret" not in event["error_summary"]


def test_event_write_failure_does_not_prevent_retry_budget(monkeypatch):
    monkeypatch.setattr(loop_mod.time, "time", lambda: 1000.0)
    loop = _loop()
    loop.client.post_event = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("server down"))
    project_signature = "same-graph"
    for _ in range(loop_mod.INTENT_FAILURE_LIMIT):
        _finish(loop, "failed", graph_signature=project_signature)

    key = ("proj_001", "explore", "i001")
    assert loop._intent_failure_budgets[key] == (
        project_signature, loop_mod.INTENT_FAILURE_LIMIT, 1000 + loop_mod.INTENT_RETRY_COOLDOWN_SECONDS,
    )


def test_dispatch_attempt_counter_increments_by_graph_snapshot():
    loop = _loop()
    assert loop._next_task_attempt("p1", "explore", "i1", "g1") == 1
    assert loop._next_task_attempt("p1", "explore", "i1", "g1") == 2
    assert loop._next_task_attempt("p1", "explore", "i1", "g2") == 1


def test_repeated_intent_failures_pause_only_that_graph_until_cooldown(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(loop_mod.time, "time", lambda: now[0])
    loop = _loop()
    intent = loop_mod.Intent(
        id="i001", from_=["f001"], description="investigate", creator="reasoner",
        worker=None, created_at="2026-01-01T00:00:02Z",
    )
    from conftest import make_project

    project = make_project(intents=[intent])
    _finish(loop, "failed", graph_signature=loop._project_graph_signature(project))
    _finish(loop, "failed", graph_signature=loop._project_graph_signature(project))
    _finish(loop, "failed", graph_signature=loop._project_graph_signature(project))
    loop.config = make_config()
    loop.futures = {}
    loop.container_manager = type("Containers", (), {"container_name": lambda _self, project_id: project_id})()
    loop.client = SimpleNamespace(
        get_project=lambda _project_id: project,
        export_project=lambda _project_id: "graph",
        post_event=lambda kind, payload, project_id=None: loop.events.append((kind, payload)) or SimpleNamespace(ok=True),
    )
    project.project.reason = SimpleNamespace(
        worker="test-worker", trigger="facts", started_at="2026-01-01T00:00:01Z",
        last_heartbeat_at="2026-01-01T00:00:01Z",
    )
    dispatched: list[str] = []
    loop._dispatch_explore = lambda _project, _graph, selected: dispatched.append(selected.id) or True

    summary = loop_mod.ProjectSummary(id="proj_001", title="test", status="active", bootstrap_enabled=True,
                                      created_at="2026-01-01T00:00:00Z", fact_count=3, intent_count=1,
                                      working_intent_count=0, unclaimed_intent_count=1, hint_count=0)
    assert not loop._try_dispatch_project(summary)
    assert dispatched == []
    now[0] += loop_mod.INTENT_RETRY_COOLDOWN_SECONDS + 1
    assert loop._try_dispatch_project(summary)
    assert dispatched == ["i001"]


def test_worker_quarantine_starts_at_exact_failure_threshold(monkeypatch):
    monkeypatch.setattr(loop_mod.time, "time", lambda: 1000.0)
    loop = _loop()
    threshold = loop_mod.FAIL_STREAK_BACKOFF_AFTER

    for _ in range(threshold - 1):
        _finish(loop, "failed")

    assert loop._failure_streaks["worker"] == threshold - 1
    assert "worker" not in loop.worker_unhealthy_until

    _finish(loop, "failed")

    assert loop.worker_unhealthy_until["worker"] == 1000 + loop_mod.FAIL_STREAK_BACKOFF_SECONDS


def test_success_resets_consecutive_worker_failure_streak(monkeypatch):
    monkeypatch.setattr(loop_mod.time, "time", lambda: 1000.0)
    loop = _loop()
    threshold = loop_mod.FAIL_STREAK_BACKOFF_AFTER

    for _ in range(threshold - 1):
        _finish(loop, "failed")
    _finish(loop, "success")

    assert "worker" not in loop._failure_streaks

    for _ in range(threshold - 1):
        _finish(loop, "failed")
    assert "worker" not in loop.worker_unhealthy_until

    _finish(loop, "failed")
    assert loop.worker_unhealthy_until["worker"] == 1000 + loop_mod.FAIL_STREAK_BACKOFF_SECONDS


def test_failure_backoff_does_not_shorten_existing_worker_quarantine(monkeypatch):
    monkeypatch.setattr(loop_mod.time, "time", lambda: 1000.0)
    loop = _loop()
    loop.worker_unhealthy_until["worker"] = 5000.0

    for _ in range(loop_mod.FAIL_STREAK_BACKOFF_AFTER):
        _finish(loop, "failed")

    assert loop.worker_unhealthy_until["worker"] == 5000.0


def test_intent_budget_honors_threshold_and_exact_cooldown_expiry(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(loop_mod.time, "time", lambda: now[0])
    loop = _loop()
    project_id, task_type, intent_id, signature = "p1", "explore", "i1", "graph-A"
    key = (project_id, task_type, intent_id)

    for count in range(1, loop_mod.INTENT_FAILURE_LIMIT):
        loop._record_failure_budget(project_id, task_type, intent_id, signature)
        assert loop._intent_failure_budgets[key] == (signature, count, 0.0)
        assert not loop._failure_budget_blocked(project_id, task_type, intent_id, signature)

    loop._record_failure_budget(project_id, task_type, intent_id, signature)
    retry_after = 1000.0 + loop_mod.INTENT_RETRY_COOLDOWN_SECONDS
    assert loop._intent_failure_budgets[key] == (signature, loop_mod.INTENT_FAILURE_LIMIT, retry_after)
    assert loop._failure_budget_blocked(project_id, task_type, intent_id, signature)

    now[0] = retry_after - 0.001
    assert loop._failure_budget_blocked(project_id, task_type, intent_id, signature)
    now[0] = retry_after
    assert not loop._failure_budget_blocked(project_id, task_type, intent_id, signature)
    assert loop._intent_failure_budgets[key] == (signature, 0, 0.0)

    loop._record_failure_budget(project_id, task_type, intent_id, signature)
    assert loop._intent_failure_budgets[key] == (signature, 1, 0.0)


def test_changed_fact_signature_resets_intent_retry_budget(monkeypatch):
    monkeypatch.setattr(loop_mod.time, "time", lambda: 1000.0)
    loop = _loop()
    from conftest import make_intent, make_project

    intent = make_intent().model_copy(update={"worker": None})
    project = make_project(intents=[intent])
    project.project.reason = SimpleNamespace(
        worker="test-worker", trigger="facts", started_at="2026-01-01T00:00:01Z",
        last_heartbeat_at="2026-01-01T00:00:01Z",
    )
    loop.config = make_config()
    loop.futures = {}
    loop.container_manager = SimpleNamespace(container_name=lambda project_id: project_id)
    loop.client = SimpleNamespace(
        get_project=lambda project_id: project,
        export_project=lambda project_id: "graph",
        post_event=lambda kind, payload, project_id=None: loop.events.append((kind, payload)) or SimpleNamespace(ok=True),
    )
    dispatched: list[str] = []
    loop._dispatch_explore = lambda _project, _graph, selected: dispatched.append(selected.id) or True
    for _ in range(3):
        _finish(loop, "failed", graph_signature=loop._project_graph_signature(project))

    project.facts.append(Fact(id="f002", description="new evidence"))
    summary = loop_mod.ProjectSummary(id="proj_001", title="test", status="active", bootstrap_enabled=True,
                                      created_at="2026-01-01T00:00:00Z", fact_count=3, intent_count=1,
                                      working_intent_count=0, unclaimed_intent_count=1, hint_count=0)
    assert loop._try_dispatch_project(summary)
    assert dispatched == ["i001"]
