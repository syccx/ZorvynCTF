from __future__ import annotations

import requests

from zorvyn.dispatcher.protocol.client import ZorvynClient
from zorvyn.dispatcher.runtime.startup_healthcheck import (
    StartupHealthcheckResult,
    format_failure_summary,
)


def test_client_request_failure_returns_status_zero() -> None:
    class Session:
        def request(self, *_args, **_kwargs):
            raise requests.ConnectionError("offline")

    client = ZorvynClient("http://server/")
    client._shared_session = Session()

    result = client.create_intent("proj_001", ["f001"], "investigate", "reasoner")

    assert result.status_code == 0
    assert result.text == "offline"


def test_startup_healthcheck_failure_summary_includes_worker_details() -> None:
    results = [
        StartupHealthcheckResult(
            worker_name="worker-a",
            ok=False,
            status=401,
            duration_ms=12,
            detail="unauthorized",
            endpoint="POST http://api/v1/messages",
        ),
        StartupHealthcheckResult(
            worker_name="worker-b",
            ok=True,
            status=200,
            duration_ms=8,
            detail="",
            endpoint="POST http://api/v1/messages",
        ),
    ]

    summary = format_failure_summary(results)

    assert summary == (
        "startup healthchecks failed for all workers: worker-a(http=401, detail=unauthorized)"
    )


def test_startup_healthcheck_failure_retries_instead_of_dying(monkeypatch) -> None:
    """Run-loop mode: all workers unhealthy must warn + schedule a retry, not exit."""
    from types import SimpleNamespace

    from zorvyn.dispatcher.scheduler import loop as scheduler_loop
    from zorvyn.dispatcher.scheduler.loop import DispatcherLoop

    monkeypatch.setattr(
        scheduler_loop,
        "run_startup_healthchecks",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("startup healthchecks failed for all workers: x")),
    )

    loop = object.__new__(DispatcherLoop)
    loop._startup_healthchecks_checked = False
    loop._startup_retry_after = 0.0
    loop._log_state = {}
    loop.config = SimpleNamespace(
        runtime=SimpleNamespace(execution="container", worker_healthcheck="startup_only"),
        workers=[object()],
    )

    # First tick: failure is swallowed, retry scheduled, loop stays "unchecked".
    loop.run_startup_healthchecks()
    assert loop._startup_healthchecks_checked is False
    assert loop._startup_retry_after > 0.0

    # Retry window: subsequent ticks skip re-testing entirely.
    loop.run_startup_healthchecks()
    assert loop._startup_healthchecks_checked is False

    # Explicit check mode (--startup-healthcheck-only) still fails loudly.
    try:
        loop.run_startup_healthchecks(force=True)
    except RuntimeError as exc:
        assert "startup healthchecks failed" in str(exc)
    else:
        raise AssertionError("force=True must propagate the failure")


def test_worker_appearance_resets_startup_retry() -> None:
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from zorvyn.dispatcher.scheduler.loop import DispatcherLoop

    loop = object.__new__(DispatcherLoop)
    loop._startup_healthchecks_checked = True
    loop._startup_retry_after = 1e18
    loop._executor_max_workers = 4
    loop.executor = ThreadPoolExecutor(max_workers=4)
    loop.cleanup_executor = ThreadPoolExecutor(max_workers=2)
    loop.futures = {}
    runtime = SimpleNamespace(execution="container", max_workers=4)
    loop.config = SimpleNamespace(runtime=runtime, container=None, workers=[object()])
    previous = SimpleNamespace(runtime=runtime, container=None, workers=[])

    loop._apply_config_update(previous, loop.config)

    assert loop._startup_healthchecks_checked is False
    assert loop._startup_retry_after == 0.0
    loop.executor.shutdown(wait=False)
    loop.cleanup_executor.shutdown(wait=False)
