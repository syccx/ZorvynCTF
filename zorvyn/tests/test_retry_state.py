from __future__ import annotations

import pytest
from fastapi import HTTPException

from zorvyn.dispatcher.protocol.client import ApiResult
from zorvyn.dispatcher.scheduler.loop import DispatcherLoop
from zorvyn.server import db
from zorvyn.server.routers.retry_state import (
    RetryStateSnapshot,
    get_retry_state,
    replace_retry_state,
)


def test_retry_state_route_replaces_sqlite_snapshot_atomically(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "retry-state.db")

    assert get_retry_state().model_dump() == {"entries": []}

    snapshot = {
        "entries": [
            {
                "kind": "intent_failure_budget",
                "key": ["proj_001", "explore", "i001"],
                "graph_signature": "graph-a",
                "count": 3,
                "retry_after": 1234.5,
            },
            {
                "kind": "worker_unhealthy",
                "key": ["worker-a"],
                "graph_signature": None,
                "count": 0,
                "retry_after": 2345.0,
            },
        ]
    }
    written = replace_retry_state(RetryStateSnapshot.model_validate(snapshot))
    assert written.model_dump() == snapshot
    assert get_retry_state().model_dump() == snapshot

    duplicate = RetryStateSnapshot.model_validate(
        {"entries": [snapshot["entries"][0], snapshot["entries"][0]]}
    )
    with pytest.raises(HTTPException) as error:
        replace_retry_state(duplicate)
    assert error.value.status_code == 422
    assert get_retry_state().model_dump() == snapshot

    cleared = replace_retry_state(RetryStateSnapshot(entries=[]))
    assert cleared.model_dump() == {"entries": []}
    assert get_retry_state().model_dump() == {"entries": []}


def test_dispatcher_restores_and_persists_retry_state_snapshot():
    class MemoryClient:
        def __init__(self):
            self.entries: list[dict] = []

        def get_retry_state(self):
            return ApiResult(200, {"entries": self.entries})

        def set_retry_state(self, entries):
            self.entries = [dict(entry) for entry in entries]
            return ApiResult(200, {"entries": self.entries})

    client = MemoryClient()
    first = DispatcherLoop.__new__(DispatcherLoop)
    first.client = client
    first._retry_state_loaded = True
    first._retry_state_dirty = True
    first._log_state = {}
    first._intent_failure_budgets = {("proj_001", "explore", "i001"): ("graph-a", 3, 1234.5)}
    first._task_attempts = {("proj_001", "explore", "i001"): ("graph-a", 4)}
    first._failure_streaks = {"worker-a": 5}
    first.worker_unhealthy_until = {"worker-a": 2345.0}
    first.worker_quota_error_until = {"worker-b": 3456.0}
    first.worker_rejected_until = {("proj_002", "reason", "worker-c"): 4567.0}
    first._persist_retry_state()

    second = DispatcherLoop.__new__(DispatcherLoop)
    second.client = client
    second._retry_state_loaded = False
    second._retry_state_dirty = False
    second._log_state = {}
    second._ensure_retry_state_loaded()

    assert second._intent_failure_budgets == {
        ("proj_001", "explore", "i001"): ("graph-a", 3, 1234.5)
    }
    assert second._task_attempts == {("proj_001", "explore", "i001"): ("graph-a", 4)}
    assert second._failure_streaks == {"worker-a": 5}
    assert second.worker_unhealthy_until == {"worker-a": 2345.0}
    assert second.worker_quota_error_until == {"worker-b": 3456.0}
    assert second.worker_rejected_until == {("proj_002", "reason", "worker-c"): 4567.0}

    assert second._next_task_attempt("proj_001", "explore", "i001", "graph-a") == 5
    third = DispatcherLoop.__new__(DispatcherLoop)
    third.client = client
    third._retry_state_loaded = False
    third._retry_state_dirty = False
    third._log_state = {}
    third._ensure_retry_state_loaded()
    assert third._task_attempts[("proj_001", "explore", "i001")] == ("graph-a", 5)


def test_dispatch_waits_until_retry_state_is_loaded():
    loop = DispatcherLoop.__new__(DispatcherLoop)
    loop._retry_state_loaded = False
    loop._log_state = {}
    loop.futures = {}
    dispatched = []
    loop._try_dispatch_project = lambda summary: dispatched.append(summary) or True

    loop._dispatch_available(["project"])

    assert dispatched == []


def test_graceful_close_reaps_tasks_before_closing_client():
    calls = []

    class Executor:
        def __init__(self, name):
            self.name = name

        def shutdown(self, *, wait):
            assert wait is True
            calls.append(self.name)

    class Client:
        def close(self):
            calls.append("client")

    loop = DispatcherLoop.__new__(DispatcherLoop)
    loop.futures = {}
    loop.executor = Executor("executor")
    loop.cleanup_executor = Executor("cleanup")
    loop.container_manager = None
    loop.client = Client()
    loop._reap_futures = lambda: calls.append("reap")
    loop._persist_retry_state = lambda: calls.append("persist")

    loop.close()

    assert calls == ["executor", "reap", "persist", "cleanup", "client"]
