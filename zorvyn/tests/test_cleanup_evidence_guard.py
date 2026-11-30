"""A task still owns its workspace while its finally block uploads evidence."""

from concurrent.futures import Future
from types import SimpleNamespace

import pytest
import requests

from zorvyn.dispatcher.models import RunningTask
from zorvyn.dispatcher.runtime.cancellation import TaskCancellation
from zorvyn.dispatcher.scheduler.loop import DispatcherLoop


class _Containers:
    def __init__(self):
        self.checked = []
        self.cleaned = []

    def container_name(self, project_id):
        return f"worker-{project_id}"

    def needs_completed_cleanup(self, project_id):
        self.checked.append(("completed", project_id))
        return True

    def needs_stopped_cleanup(self, project_id):
        self.checked.append(("stopped", project_id))
        return True

    def cleanup_completed(self, project_id):
        self.cleaned.append(("completed", project_id))
        return True

    def cleanup_stopped(self, project_id):
        self.cleaned.append(("stopped", project_id))
        return True

    def cleanup_orphan(self, name):
        self.cleaned.append(("request", name))
        return True


class _InlineExecutor:
    def submit(self, fn, *args):
        future = Future()
        future.set_result(fn(*args))
        return future


class _EventsClient:
    def __init__(self, missing=False):
        self.events = [{"id": 7, "project_id": "project", "payload": {"reason": "manual"}}]
        self.queries = []
        self.missing = missing

    def get_events(self, **kwargs):
        self.queries.append(kwargs)
        return [event for event in self.events if event["id"] > kwargs.get("since_id", 0)]

    def get_project(self, project_id):
        if self.missing:
            response = requests.Response()
            response.status_code = 404
            raise requests.HTTPError(response=response)
        return SimpleNamespace()


def _loop(task_type=None, *, missing=False):
    loop = DispatcherLoop.__new__(DispatcherLoop)
    loop.futures = {}
    if task_type:
        loop.futures[Future()] = RunningTask("project", task_type, "worker", TaskCancellation())
    loop.container_manager = _Containers()
    loop.client = _EventsClient(missing)
    loop.cleanup_executor = _InlineExecutor()
    loop.cleanup_futures = {}
    loop._cleanup_pending = set()
    loop._inactive_cleanup_done = {}
    loop._cleanup_request_cursor = 0
    return loop


@pytest.mark.parametrize("status", ["completed", "stopped"])
@pytest.mark.parametrize("task_type", ["bootstrap", "explore", "reason"])
def test_inactive_cleanup_waits_for_all_task_finalizers(status, task_type):
    loop = _loop(task_type)
    summaries = [SimpleNamespace(id="project", status=status)]

    loop._queue_container_cleanups(summaries)

    assert loop.container_manager.checked == []
    assert loop.container_manager.cleaned == []
    assert loop._inactive_cleanup_done == {}
    loop.futures.clear()
    loop._queue_container_cleanups(summaries)
    assert loop.container_manager.cleaned == [(status, "project")]


def test_cleanup_request_waits_for_task_even_when_project_was_deleted():
    loop = _loop("explore", missing=True)
    summaries = [SimpleNamespace(id="project", status="active")]

    loop._process_cleanup_requests(summaries)

    assert loop.container_manager.cleaned == []
    assert loop._cleanup_request_cursor == 7
    loop.futures.clear()
    loop._process_cleanup_requests(summaries)
    assert loop.client.queries[-1]["since_id"] == 7
    assert loop.container_manager.cleaned == [("request", "worker-project")]
    loop._reap_cleanup_futures()
    loop._process_cleanup_requests(summaries)
    assert loop.container_manager.cleaned == [("request", "worker-project")]


def test_cleanup_request_replays_after_active_summary_changes_despite_cursor_advance():
    loop = _loop()

    loop._process_cleanup_requests([SimpleNamespace(id="project", status="active")])

    assert loop.container_manager.cleaned == []
    assert loop._cleanup_request_cursor == 7
    loop._process_cleanup_requests([SimpleNamespace(id="project", status="completed")])
    assert loop.client.queries[-1]["since_id"] == 7
    assert loop.container_manager.cleaned == [("request", "worker-project")]


def test_completed_future_keeps_workspace_until_reaped():
    loop = _loop("reason")
    next(iter(loop.futures)).set_result("success")

    loop._queue_container_cleanups([SimpleNamespace(id="project", status="completed")])

    assert loop.container_manager.cleaned == []


def test_other_project_cleanup_is_not_blocked_by_unrelated_task():
    loop = _loop("explore")
    loop._queue_container_cleanups([SimpleNamespace(id="other", status="completed")])
    assert loop.container_manager.cleaned == [("completed", "other")]
