from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from zorvyn.server.db import get_conn
from zorvyn.server.services import utcnow

router = APIRouter(tags=["dispatcher"])

RetryStateKind = Literal[
    "intent_failure_budget",
    "task_attempt",
    "failure_streak",
    "worker_unhealthy",
    "worker_quota_error",
    "worker_rejected",
]
_KEY_LENGTHS = {
    "intent_failure_budget": 3,
    "task_attempt": 3,
    "failure_streak": 1,
    "worker_unhealthy": 1,
    "worker_quota_error": 1,
    "worker_rejected": 3,
}
_GRAPH_SCOPED_KINDS = {"intent_failure_budget", "task_attempt"}


class RetryStateEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RetryStateKind
    key: list[str] = Field(min_length=1, max_length=3)
    graph_signature: str | None = None
    count: int = Field(ge=0)
    retry_after: float = Field(ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_state_key(self) -> RetryStateEntry:
        expected = _KEY_LENGTHS[self.kind]
        if len(self.key) != expected:
            raise ValueError(f"{self.kind} requires a {expected}-part key")
        if self.kind in _GRAPH_SCOPED_KINDS:
            if not self.graph_signature:
                raise ValueError(f"{self.kind} requires graph_signature")
        elif self.graph_signature is not None:
            raise ValueError(f"{self.kind} does not accept graph_signature")
        if self.kind == "task_attempt" and self.count < 1:
            raise ValueError("task_attempt count must be positive")
        if self.kind == "failure_streak" and self.count < 1:
            raise ValueError("failure_streak count must be positive")
        return self


class RetryStateSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[RetryStateEntry] = Field(default_factory=list)


def _read_snapshot(conn) -> RetryStateSnapshot:
    rows = conn.execute(
        """
        SELECT state_type, state_key, graph_signature, failure_count, retry_after
        FROM dispatcher_retry_state
        ORDER BY state_type, state_key
        """
    ).fetchall()
    entries = [
        RetryStateEntry(
            kind=row["state_type"],
            key=json.loads(row["state_key"]),
            graph_signature=row["graph_signature"],
            count=row["failure_count"],
            retry_after=row["retry_after"],
        )
        for row in rows
    ]
    return RetryStateSnapshot(entries=entries)


@router.get("/dispatcher/retry-state", response_model=RetryStateSnapshot)
def get_retry_state() -> RetryStateSnapshot:
    with get_conn() as conn:
        return _read_snapshot(conn)


@router.put("/dispatcher/retry-state", response_model=RetryStateSnapshot)
def replace_retry_state(body: RetryStateSnapshot) -> RetryStateSnapshot:
    """Replace the dispatcher snapshot atomically; this is not an event-log view."""
    seen: set[tuple[str, str]] = set()
    rows: list[tuple[str, str, str | None, int, float, str]] = []
    now = utcnow()
    for entry in body.entries:
        state_key = json.dumps(entry.key, ensure_ascii=False, separators=(",", ":"))
        unique_key = (entry.kind, state_key)
        if unique_key in seen:
            raise HTTPException(422, f"Duplicate retry-state entry: {entry.kind} {entry.key}")
        seen.add(unique_key)
        rows.append(
            (
                entry.kind,
                state_key,
                entry.graph_signature,
                entry.count,
                entry.retry_after,
                now,
            )
        )

    with get_conn() as conn:
        conn.execute("DELETE FROM dispatcher_retry_state")
        if rows:
            conn.executemany(
                """
                INSERT INTO dispatcher_retry_state (
                    state_type, state_key, graph_signature, failure_count, retry_after, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return _read_snapshot(conn)
