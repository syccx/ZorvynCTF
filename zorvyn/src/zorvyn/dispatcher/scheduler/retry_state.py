"""Pure encode/decode helpers for DispatcherLoop persistent retry state."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class RetryStateSnapshot:
    intent_failure_budgets: dict[tuple[str, str, str], tuple[str, int, float]]
    task_attempts: dict[tuple[str, str, str], tuple[str, int]]
    failure_streaks: dict[str, int]
    worker_unhealthy_until: dict[str, float]
    worker_quota_error_until: dict[str, float]
    worker_rejected_until: dict[tuple[str, str, str], float]


def parse_retry_state_entries(entries: list[object]) -> RetryStateSnapshot:
    """Validate and decode persisted retry-state entries from the server."""
    budgets: dict[tuple[str, str, str], tuple[str, int, float]] = {}
    attempts: dict[tuple[str, str, str], tuple[str, int]] = {}
    streaks: dict[str, int] = {}
    unhealthy: dict[str, float] = {}
    quota_error: dict[str, float] = {}
    rejected: dict[tuple[str, str, str], float] = {}

    seen: set[tuple[str, tuple[str, ...]]] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("entry must be an object")
        kind = entry.get("kind")
        key = entry.get("key")
        count = entry.get("count")
        retry_after = entry.get("retry_after", 0.0)
        signature = entry.get("graph_signature")
        if not isinstance(kind, str) or not isinstance(key, list) or not all(isinstance(part, str) for part in key):
            raise ValueError("entry kind/key has an invalid shape")
        if type(count) is not int or count < 0 or isinstance(retry_after, bool):
            raise ValueError("entry count/retry_after has an invalid type")
        retry_after = float(retry_after)
        if retry_after < 0 or retry_after != retry_after or retry_after == float("inf"):
            raise ValueError("entry retry_after must be finite and non-negative")
        unique_key = (kind, tuple(key))
        if unique_key in seen:
            raise ValueError("duplicate entry")
        seen.add(unique_key)

        if kind in ("intent_failure_budget", "task_attempt"):
            if len(key) != 3 or not isinstance(signature, str) or not signature:
                raise ValueError(f"{kind} requires a three-part key and graph signature")
            state_key = (key[0], key[1], key[2])
            if kind == "intent_failure_budget":
                budgets[state_key] = (signature, count, retry_after)
            else:
                if count < 1:
                    raise ValueError("task_attempt count must be positive")
                attempts[state_key] = (signature, count)
        elif kind == "failure_streak":
            if len(key) != 1 or count < 1 or signature is not None:
                raise ValueError("failure_streak entry is invalid")
            streaks[key[0]] = count
        elif kind in ("worker_unhealthy", "worker_quota_error"):
            if len(key) != 1 or count != 0 or signature is not None:
                raise ValueError(f"{kind} entry is invalid")
            (unhealthy if kind == "worker_unhealthy" else quota_error)[key[0]] = retry_after
        elif kind == "worker_rejected":
            if len(key) != 3 or count != 0 or signature is not None:
                raise ValueError("worker_rejected entry is invalid")
            rejected[(key[0], key[1], key[2])] = retry_after
        else:
            raise ValueError(f"unknown retry-state kind: {kind}")

    return RetryStateSnapshot(
        intent_failure_budgets=budgets,
        task_attempts=attempts,
        failure_streaks=streaks,
        worker_unhealthy_until=unhealthy,
        worker_quota_error_until=quota_error,
        worker_rejected_until=rejected,
    )


def serialize_retry_state_entries(
    *,
    intent_failure_budgets: dict[tuple[str, str, str], tuple[str, int, float]],
    task_attempts: dict[tuple[str, str, str], tuple[str, int]],
    failure_streaks: dict[str, int],
    worker_unhealthy_until: dict[str, float],
    worker_quota_error_until: dict[str, float],
    worker_rejected_until: dict[tuple[str, str, str], float],
) -> list[dict]:
    """Encode in-memory retry-state maps into deterministic sorted payloads."""
    entries: list[dict] = []
    for key, (signature, count, retry_after) in intent_failure_budgets.items():
        entries.append(
            {
                "kind": "intent_failure_budget",
                "key": list(key),
                "graph_signature": signature,
                "count": count,
                "retry_after": retry_after,
            }
        )
    for key, (signature, count) in task_attempts.items():
        entries.append(
            {
                "kind": "task_attempt",
                "key": list(key),
                "graph_signature": signature,
                "count": count,
                "retry_after": 0.0,
            }
        )
    for worker, count in failure_streaks.items():
        entries.append(
            {
                "kind": "failure_streak",
                "key": [worker],
                "graph_signature": None,
                "count": count,
                "retry_after": 0.0,
            }
        )
    for worker, retry_after in worker_unhealthy_until.items():
        entries.append(
            {
                "kind": "worker_unhealthy",
                "key": [worker],
                "graph_signature": None,
                "count": 0,
                "retry_after": retry_after,
            }
        )
    for worker, retry_after in worker_quota_error_until.items():
        entries.append(
            {
                "kind": "worker_quota_error",
                "key": [worker],
                "graph_signature": None,
                "count": 0,
                "retry_after": retry_after,
            }
        )
    for key, retry_after in worker_rejected_until.items():
        entries.append(
            {
                "kind": "worker_rejected",
                "key": list(key),
                "graph_signature": None,
                "count": 0,
                "retry_after": retry_after,
            }
        )
    entries.sort(key=lambda entry: (entry["kind"], tuple(entry["key"])))
    return entries
