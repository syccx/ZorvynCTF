from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from zorvyn.dispatcher.config import (
    ContainerConfig,
    DispatchConfig,
    LocalConfig,
    RuntimeConfig,
    TasksConfig,
    TaskType,
    WorkerConfig,
    WorkerType,
)
from zorvyn.dispatcher.workers.registry import get_driver
from zorvyn.server.db import get_conn
from zorvyn.server.models import (
    AppConfigOut,
    DispatcherStatus,
    WorkerConfigOut,
    WorkerTestResult,
)
from zorvyn.server.services import next_worker_id, record_event, utcnow

router = APIRouter(tags=["config"])

# Env keys that look like secrets get masked in API responses. The UI sends the
# masked string (or an empty string) back when the value should stay unchanged.
_SECRET_KEY_PATTERN = re.compile(r"(token|key|secret|password)", re.IGNORECASE)
_MASK_SUFFIX = "***"

# Placeholder used only to validate the dispatch payload server-side; the real
# dispatcher injects its own server URL when it pulls the config.
_VALIDATION_SERVER = "http://dispatcher.invalid"


def _mask_value(value: str) -> str:
    if len(value) <= 4:
        return _MASK_SUFFIX
    return value[:4] + _MASK_SUFFIX


def _mask_env(env: dict[str, str]) -> dict[str, str]:
    return {
        key: _mask_value(value) if _SECRET_KEY_PATTERN.search(key) and value else value
        for key, value in env.items()
    }


def _resolve_env_update(incoming: dict[str, str], existing: dict[str, str]) -> dict[str, str]:
    """Keep secret values the user did not re-enter (empty or masked round-trip)."""
    resolved: dict[str, str] = {}
    for key, value in incoming.items():
        if _SECRET_KEY_PATTERN.search(key) and (not value or _MASK_SUFFIX in value):
            old = existing.get(key)
            if old is not None:
                resolved[key] = old
                continue
        resolved[key] = value
    return resolved


# Container-side base URLs that a host-side caller (server writeup/QA/distill,
# dispatcher healthcheck) cannot loop back through — Docker Desktop resolves
# host.docker.internal from the host to a NAT gateway that 502s, and localhost
# inside a host-network container is the container itself.
_CONTAINER_ONLY_HOSTS = ("host.docker.internal", "localhost", "0.0.0.0")

# Which LOCAL alias each base-url env key derives: *_LOCAL_BASE_URL mirrors the
# adapter/writeup convention (container keeps BASE_URL, host side uses LOCAL).
_LOCAL_ALIAS_KEYS = {
    "CODEX_BASE_URL": "CODEX_LOCAL_BASE_URL",
    "ANTHROPIC_BASE_URL": "ANTHROPIC_LOCAL_BASE_URL",
    "PI_BASE_URL": "PI_LOCAL_BASE_URL",
}


def _ensure_local_base_url(env: dict[str, str]) -> dict[str, str]:
    """Derive *_LOCAL_BASE_URL for container-only base URLs when absent.

    A worker whose BASE_URL points at the host via host.docker.internal (or
    localhost) is unreachable the same way from host-side processes. Health
    checks and writeup/QA calls already prefer the LOCAL alias; keeping it in
    sync here means the UI never has to remember the dual-address rule.
    Explicit user-provided LOCAL values always win (never overwritten).
    """
    env = dict(env)
    for base_key, local_key in _LOCAL_ALIAS_KEYS.items():
        base_url = env.get(base_key, "").strip()
        if not base_url or env.get(local_key, "").strip():
            continue
        for host in _CONTAINER_ONLY_HOSTS:
            if f"://{host}" in base_url:
                env[local_key] = base_url.replace(f"://{host}", "://127.0.0.1", 1)
                break
    return env


def _get_config_row(conn: sqlite3.Connection) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM app_config WHERE id = 1").fetchone()
    assert row is not None, "app_config row is seeded at configure() time"
    return row


def _get_worker_rows(conn: sqlite3.Connection, enabled_only: bool = False) -> list[sqlite3.Row]:
    query = "SELECT * FROM worker_configs"
    if enabled_only:
        query += " WHERE enabled = 1"
    return conn.execute(query + " ORDER BY priority, name").fetchall()


def _worker_out(row: sqlite3.Row) -> WorkerConfigOut:
    return WorkerConfigOut(
        id=row["id"],
        name=row["name"],
        type=row["type"],
        task_types=json.loads(row["task_types"]),
        categories=json.loads(row["categories"]) if "categories" in row.keys() and row["categories"] else [],
        max_running=row["max_running"],
        priority=row["priority"],
        enabled=bool(row["enabled"]),
        env=_mask_env(json.loads(row["env"])),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _worker_spec(row: sqlite3.Row, env: dict[str, str] | None = None) -> WorkerConfig:
    return WorkerConfig(
        name=row["name"],
        type=row["type"],
        task_types=json.loads(row["task_types"]),
        categories=json.loads(row["categories"]) if "categories" in row.keys() and row["categories"] else [],
        max_running=row["max_running"],
        priority=row["priority"],
        env=env if env is not None else json.loads(row["env"]),
    )


def _bump_version(conn: sqlite3.Connection) -> int:
    conn.execute(
        "UPDATE app_config SET config_version = config_version + 1, updated_at = ? WHERE id = 1",
        (utcnow(),),
    )
    row = conn.execute("SELECT config_version FROM app_config WHERE id = 1").fetchone()
    return int(row["config_version"])


def _build_dispatch_payload(conn: sqlite3.Connection, server: str = _VALIDATION_SERVER) -> dict:
    """Assemble the exact DispatchConfig-shaped payload the dispatcher consumes.

    The shape must stay free of extra fields (DispatchConfig uses extra="forbid")
    and carries the merged worker envs, because common_env merging happens inside
    DispatchConfig validation rather than in the database.
    """
    config_row = _get_config_row(conn)
    runtime = json.loads(config_row["runtime_json"])
    payload: dict = {
        "server": server,
        "runtime": runtime,
        "tasks": json.loads(config_row["tasks_json"]),
        "common_env": json.loads(config_row["common_env_json"]),
        "workers": [
            {
                "name": row["name"],
                "type": row["type"],
                "task_types": json.loads(row["task_types"]),
                "categories": json.loads(row["categories"]) if "categories" in row.keys() and row["categories"] else [],
                "max_running": row["max_running"],
                "priority": row["priority"],
                "env": json.loads(row["env"]),
            }
            for row in _get_worker_rows(conn, enabled_only=True)
        ],
    }
    if runtime.get("execution") == "local":
        payload["local"] = json.loads(config_row["local_json"]) if config_row["local_json"] else {}
    elif config_row["container_json"]:
        payload["container"] = json.loads(config_row["container_json"])
    return payload


def _validated_dispatch_payload(conn: sqlite3.Connection, server: str = _VALIDATION_SERVER) -> dict:
    """Build the dispatch payload and reject anything DispatchConfig would refuse.

    Fail fast here instead of inside the dispatcher loop.
    """
    payload = _build_dispatch_payload(conn, server)
    try:
        DispatchConfig.from_payload(payload)
    except Exception as exc:  # pydantic ValidationError with structured details
        raise HTTPException(422, f"Invalid dispatch configuration: {exc}") from exc
    return payload


class WorkerUpsertRequest(BaseModel):
    name: str
    type: WorkerType
    task_types: list[TaskType]
    categories: list[str] = Field(default_factory=list)
    max_running: int = Field(gt=0)
    priority: int = Field(ge=0, default=0)
    env: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


class AppConfigUpdateRequest(BaseModel):
    runtime: RuntimeConfig
    tasks: TasksConfig
    container: ContainerConfig | None = None
    local: LocalConfig | None = None
    common_env: dict[str, str] = Field(default_factory=dict)


def _config_out(conn: sqlite3.Connection) -> AppConfigOut:
    row = _get_config_row(conn)
    return AppConfigOut(
        config_version=row["config_version"],
        runtime=json.loads(row["runtime_json"]),
        tasks=json.loads(row["tasks_json"]),
        container=json.loads(row["container_json"]) if row["container_json"] else None,
        local=json.loads(row["local_json"]) if row["local_json"] else None,
        common_env=json.loads(row["common_env_json"]),
        workers=[_worker_out(worker) for worker in _get_worker_rows(conn)],
        updated_at=row["updated_at"],
    )


@router.get("/config", response_model=AppConfigOut)
def get_config():
    with get_conn() as conn:
        return _config_out(conn)


@router.get("/config/version")
def get_config_version():
    with get_conn() as conn:
        row = _get_config_row(conn)
        return {"config_version": row["config_version"]}


@router.put("/config", response_model=AppConfigOut)
def update_config(body: AppConfigUpdateRequest):
    with get_conn() as conn:
        runtime_json = body.runtime.model_dump()
        if runtime_json.get("execution") == "local" and body.local is None:
            body.local = LocalConfig()
        if runtime_json.get("execution") == "container" and body.container is None:
            raise HTTPException(422, "container config is required in container execution mode")
        conn.execute(
            """
            UPDATE app_config
            SET runtime_json = ?, tasks_json = ?, container_json = ?, local_json = ?,
                common_env_json = ?, updated_at = ?
            WHERE id = 1
            """,
            (
                json.dumps(runtime_json, ensure_ascii=False),
                json.dumps(body.tasks.model_dump(), ensure_ascii=False),
                json.dumps(body.container.model_dump(), ensure_ascii=False) if body.container else None,
                json.dumps(body.local.model_dump(), ensure_ascii=False) if body.local else None,
                json.dumps(body.common_env, ensure_ascii=False),
                utcnow(),
            ),
        )
        _validated_dispatch_payload(conn)
        _bump_version(conn)
        record_event(conn, "config.updated", payload={"section": "runtime/tasks"})
        # Read back through the same connection: the transaction is not committed
        # yet, so a fresh connection would still see the previous values.
        return _config_out(conn)


@router.post("/config/workers", response_model=WorkerConfigOut, status_code=201)
def create_worker(body: WorkerUpsertRequest):
    with get_conn() as conn:
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "worker name must not be empty")
        clash = conn.execute("SELECT 1 FROM worker_configs WHERE name = ?", (name,)).fetchone()
        if clash is not None:
            raise HTTPException(409, f"Worker name already exists: {name}")
        worker_id = next_worker_id(conn)
        now = utcnow()
        stored_env = _ensure_local_base_url(body.env)
        conn.execute(
            """
            INSERT INTO worker_configs (id, name, type, task_types, categories, max_running, priority, env, enabled, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                worker_id,
                name,
                body.type,
                json.dumps(body.task_types, ensure_ascii=False),
                json.dumps(body.categories, ensure_ascii=False),
                body.max_running,
                body.priority,
                json.dumps(stored_env, ensure_ascii=False),
                int(body.enabled),
                now,
                now,
            ),
        )
        _validated_dispatch_payload(conn)
        _bump_version(conn)
        record_event(conn, "worker.created", payload={"worker": name, "type": body.type})
        row = conn.execute("SELECT * FROM worker_configs WHERE id = ?", (worker_id,)).fetchone()
        return _worker_out(row)


@router.get("/config/workers/runtime")
def list_workers_runtime():
    """Return live slot usage, active tasks, cooldown state, and failure streaks per worker."""
    now_epoch = time.time()
    with get_conn() as conn:
        worker_rows = _get_worker_rows(conn, enabled_only=False)
        intent_rows = conn.execute(
            """
            SELECT i.worker, i.project_id, i.id AS intent_id, p.title
            FROM intents i
            JOIN projects p ON p.id = i.project_id
            WHERE i.concluded_at IS NULL
              AND i.to_fact_id IS NULL
              AND i.worker IS NOT NULL
              AND p.status = 'active'
            """
        ).fetchall()
        reason_rows = conn.execute(
            """
            SELECT id AS project_id, title, reason_worker AS worker
            FROM projects
            WHERE reason_worker IS NOT NULL
              AND status = 'active'
            """
        ).fetchall()
        retry_rows = conn.execute(
            """
            SELECT state_type, state_key, failure_count, retry_after
            FROM dispatcher_retry_state
            WHERE state_type IN ('worker_unhealthy', 'worker_quota_error', 'failure_streak')
            """
        ).fetchall()

    active_by_worker: dict[str, list[dict]] = {}
    for row in intent_rows:
        active_by_worker.setdefault(row["worker"], []).append(
            {
                "project_id": row["project_id"],
                "title": row["title"],
                "task_type": "explore",
                "intent_id": row["intent_id"],
            }
        )
    for row in reason_rows:
        active_by_worker.setdefault(row["worker"], []).append(
            {
                "project_id": row["project_id"],
                "title": row["title"],
                "task_type": "reason",
            }
        )

    health_by_worker: dict[str, tuple[str, int]] = {}
    streak_by_worker: dict[str, int] = {}
    for row in retry_rows:
        try:
            key = json.loads(row["state_key"])
        except (ValueError, TypeError):
            continue
        if not isinstance(key, list) or len(key) != 1 or not isinstance(key[0], str):
            continue
        worker_name = key[0]
        state_type = row["state_type"]
        if state_type == "failure_streak":
            streak_by_worker[worker_name] = int(row["failure_count"] or 0)
            continue
        remaining = max(0, int(float(row["retry_after"] or 0.0) - now_epoch))
        if remaining <= 0:
            continue
        prev_health, prev_rem = health_by_worker.get(worker_name, ("healthy", 0))
        if state_type == "worker_quota_error":
            health_by_worker[worker_name] = ("quota_error", max(remaining, prev_rem))
        elif state_type == "worker_unhealthy" and prev_health != "quota_error":
            health_by_worker[worker_name] = ("unhealthy", max(remaining, prev_rem))

    items = []
    for row in worker_rows:
        name = row["name"]
        active_tasks = active_by_worker.get(name, [])
        health, cooldown = health_by_worker.get(name, ("healthy", 0))
        items.append(
            {
                "id": row["id"],
                "name": name,
                "enabled": bool(row["enabled"]),
                "max_running": row["max_running"],
                "categories": json.loads(row["categories"]) if "categories" in row.keys() and row["categories"] else [],
                "task_types": json.loads(row["task_types"]),
                "running_slots": len(active_tasks),
                "active_tasks": active_tasks,
                "health": health,
                "cooldown_seconds": cooldown,
                "failure_streak": streak_by_worker.get(name, 0),
            }
        )
    return items


@router.put("/config/workers/{worker_id}", response_model=WorkerConfigOut)
def update_worker(worker_id: str, body: WorkerUpsertRequest):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM worker_configs WHERE id = ?", (worker_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Worker not found")
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "worker name must not be empty")
        clash = conn.execute(
            "SELECT 1 FROM worker_configs WHERE name = ? AND id != ?", (name, worker_id)
        ).fetchone()
        if clash is not None:
            raise HTTPException(409, f"Worker name already exists: {name}")
        merged_env = _ensure_local_base_url(_resolve_env_update(body.env, json.loads(row["env"])))
        conn.execute(
            """
            UPDATE worker_configs
            SET name = ?, type = ?, task_types = ?, categories = ?, max_running = ?, priority = ?,
                env = ?, enabled = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                name,
                body.type,
                json.dumps(body.task_types, ensure_ascii=False),
                json.dumps(body.categories, ensure_ascii=False),
                body.max_running,
                body.priority,
                json.dumps(merged_env, ensure_ascii=False),
                int(body.enabled),
                utcnow(),
                worker_id,
            ),
        )
        _validated_dispatch_payload(conn)
        _bump_version(conn)
        record_event(conn, "worker.updated", payload={"worker": name})
        updated = conn.execute("SELECT * FROM worker_configs WHERE id = ?", (worker_id,)).fetchone()
        return _worker_out(updated)


@router.delete("/config/workers/{worker_id}", status_code=204)
def delete_worker(worker_id: str):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM worker_configs WHERE id = ?", (worker_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Worker not found")
        conn.execute("DELETE FROM worker_configs WHERE id = ?", (worker_id,))
        _bump_version(conn)
        record_event(conn, "worker.deleted", payload={"worker": row["name"]})


@router.post("/config/workers/{worker_id}/reset-cooldown")
def reset_worker_cooldown(worker_id: str):
    """Clear a worker's quarantine/cooldown and failure streak so it resumes immediately."""
    with get_conn() as conn:
        row = conn.execute("SELECT id, name FROM worker_configs WHERE id = ?", (worker_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Worker not found")
        name = row["name"]
        exact_key = json.dumps([name], ensure_ascii=False, separators=(",", ":"))
        deleted = conn.execute(
            """
            DELETE FROM dispatcher_retry_state
            WHERE state_type IN ('worker_unhealthy', 'worker_quota_error', 'failure_streak')
              AND state_key = ?
            """,
            (exact_key,),
        ).rowcount
        # Also clear per-task worker_rejected entries targeting this worker
        rejected_rows = conn.execute(
            "SELECT state_key FROM dispatcher_retry_state WHERE state_type = 'worker_rejected'"
        ).fetchall()
        for rej in rejected_rows:
            try:
                key = json.loads(rej["state_key"])
            except (ValueError, TypeError):
                continue
            if isinstance(key, list) and len(key) == 3 and key[2] == name:
                deleted += conn.execute(
                    "DELETE FROM dispatcher_retry_state WHERE state_type = 'worker_rejected' AND state_key = ?",
                    (rej["state_key"],),
                ).rowcount
        record_event(
            conn,
            "worker.cooldown_reset",
            payload={"worker": name, "cleared_entries": deleted},
        )
    return {"ok": True, "worker": name, "cleared": deleted}


@router.post("/config/workers/{worker_id}/test", response_model=WorkerTestResult)
def test_worker(worker_id: str, timeout: int = 15):
    """Run the worker driver's in-process healthcheck against its configured endpoint."""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM worker_configs WHERE id = ?", (worker_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Worker not found")
        spec = _worker_spec(row)
    bounded_timeout = min(max(timeout, 5), 60)
    try:
        driver = get_driver(row["type"], "container")
        started = time.perf_counter()
        result = driver.check_health(spec, timeout=bounded_timeout)
        latency_ms = int((time.perf_counter() - started) * 1000)
        return WorkerTestResult(
            ok=result.ok, status=result.status, detail=result.detail, latency_ms=latency_ms
        )
    except Exception as exc:
        return WorkerTestResult(ok=False, detail=f"healthcheck could not run: {exc}", latency_ms=0)


_POLL_PERSIST_INTERVAL_SECONDS = 10.0
_poll_last_persisted_at: dict[str, float] = {}


@router.get("/config/dispatch")
def get_dispatch_config():
    """The dispatcher-facing config view: exact DispatchConfig shape, no extras.

    Every pull doubles as a dispatcher heartbeat (the loop fetches this each tick),
    recorded so /config/dispatcher-status can report liveness to the UI.
    DB writes are throttled to once per 10s (well below the 30s online threshold)
    so 3s polling does not contend on SQLite write locks.
    """
    from zorvyn.server import db

    db_key = str(db.current_db_path())
    now_mono = time.monotonic()
    last_written = _poll_last_persisted_at.get(db_key)
    should_persist = last_written is None or (now_mono - last_written) >= _POLL_PERSIST_INTERVAL_SECONDS
    with get_conn() as conn:
        payload = _validated_dispatch_payload(conn)
        if should_persist:
            conn.execute(
                "UPDATE app_config SET dispatch_last_poll_at = ? WHERE id = 1",
                (utcnow(),),
            )
            _poll_last_persisted_at[db_key] = now_mono
    payload.pop("server", None)
    return payload


@router.get("/config/dispatcher-status", response_model=DispatcherStatus)
def get_dispatcher_status():
    """Online = the dispatcher polled for config recently (interval x 4, min 30s)."""
    with get_conn() as conn:
        row = _get_config_row(conn)
        interval = json.loads(row["runtime_json"]).get("interval", 3)
        enabled_workers = len(_get_worker_rows(conn, enabled_only=True))
        last_poll = row["dispatch_last_poll_at"]
    seconds_since: int | None = None
    online = False
    if last_poll:
        polled_at = datetime.strptime(last_poll, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
        seconds_since = max(0, int((datetime.now(timezone.utc) - polled_at).total_seconds()))
        online = seconds_since <= max(30, interval * 4)
    return DispatcherStatus(
        online=online,
        last_poll_at=last_poll,
        seconds_since_poll=seconds_since,
        interval=interval,
        enabled_workers=enabled_workers,
    )
