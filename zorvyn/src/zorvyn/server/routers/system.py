from __future__ import annotations

import os
import sqlite3
import tempfile
from datetime import datetime, timezone

from fastapi import APIRouter
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from zorvyn.server import db

router = APIRouter(tags=["system"])


@router.get("/system/backup")
def backup_database():
    """Download a consistent snapshot of the SQLite store (online backup API).

    Safe to run while the server is writing: the backup takes the source
    connection's view without blocking writers for the whole copy.
    """
    handle, temp_path = tempfile.mkstemp(prefix="zorvyn-backup-", suffix=".db")
    os.close(handle)
    destination = sqlite3.connect(temp_path)
    try:
        with db.get_conn() as conn:
            conn.backup(destination)
    finally:
        destination.close()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return FileResponse(
        temp_path,
        media_type="application/octet-stream",
        filename=f"zorvyn-backup-{stamp}.db",
        background=BackgroundTask(os.unlink, temp_path),
    )


@router.get("/system/maintenance")
def maintenance_stats():
    """Housekeeping view: how big is the event log, how big is the database file."""
    with db.get_conn() as conn:
        events_total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        oldest = conn.execute("SELECT MIN(created_at) FROM events").fetchone()[0]
    db_file = db.current_db_path()
    try:
        db_size = db_file.stat().st_size
    except OSError:
        db_size = 0
    return {
        "events_total": events_total,
        "oldest_event_at": oldest,
        "db_size_bytes": db_size,
    }


@router.post("/system/maintenance/prune-events")
def prune_events(keep_days: int = 7):
    """Delete events older than ``keep_days`` (activity churn grows unbounded).

    Facts/intents/projects/flags/writeups are untouched — only the activity log.
    """
    if keep_days < 1:
        from fastapi import HTTPException

        raise HTTPException(422, "keep_days must be >= 1")
    cutoff = datetime.now(timezone.utc).timestamp() - keep_days * 86400
    stamp = datetime.fromtimestamp(cutoff, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db.get_conn() as conn:
        deleted = conn.execute(
            "DELETE FROM events WHERE created_at < ?", (stamp,)
        ).rowcount
    # Checkpoint after commit so the WAL file actually shrinks back.
    with db.get_conn() as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return {"deleted": deleted, "cutoff": stamp, "keep_days": keep_days}


_ALLOWED_LOG_FILES: dict[str, str] = {
    "server": "server.log",
    "server-error": "server-error.log",
    "dispatcher": "dispatcher.log",
    "dispatcher-error": "dispatcher-error.log",
    "web": "web.log",
    "web-error": "web-error.log",
}


def _runtime_logs_dir():
    from pathlib import Path

    env_dir = os.environ.get("ZORVYN_RUNTIME_LOGS_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    # zorvyn/src/zorvyn/server/routers/system.py -> zorvyn/.runtime-logs
    return Path(__file__).resolve().parents[4] / ".runtime-logs"


@router.get("/system/logs")
def read_system_logs(file: str = "dispatcher-error", lines: int = 200):
    """Read tail lines of an allowlisted runtime log file."""
    from fastapi import HTTPException

    filename = _ALLOWED_LOG_FILES.get(file)
    if not filename:
        raise HTTPException(
            400, f"Invalid log file; allowed: {', '.join(sorted(_ALLOWED_LOG_FILES))}"
        )
    clamped = max(10, min(lines, 1000))
    log_path = _runtime_logs_dir() / filename
    if not log_path.is_file():
        return {
            "file": file,
            "filename": filename,
            "exists": False,
            "size_bytes": 0,
            "lines": [],
            "content": "",
        }
    size = log_path.stat().st_size
    # Read at most the trailing 256 KB to keep response fast
    read_bytes = min(size, 256 * 1024)
    with log_path.open("rb") as fh:
        if size > read_bytes:
            fh.seek(size - read_bytes)
        raw = fh.read(read_bytes)
    text = raw.decode("utf-8", errors="replace")
    tail = text.splitlines()[-clamped:]
    return {
        "file": file,
        "filename": filename,
        "exists": True,
        "size_bytes": size,
        "lines": tail,
        "content": "\n".join(tail),
    }


@router.get("/system/llm-records")
def list_llm_records(limit: int = 60, project_id: str | None = None):
    """Recent LLM / worker execution records derived from task.usage, task.failed, and intent.concluded events."""
    import json

    clamped = max(1, min(limit, 200))
    clauses = ["kind IN ('task.usage', 'task.failed', 'intent.concluded', 'task.dispatched')"]
    params: list = []
    if project_id:
        clauses.append("project_id = ?")
        params.append(project_id)
    with db.get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT id, project_id, challenge_id, kind, payload, created_at
            FROM events
            WHERE {' AND '.join(clauses)}
            ORDER BY id DESC
            LIMIT ?
            """,
            (*params, clamped),
        ).fetchall()
    records = []
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except Exception:  # noqa: BLE001
            payload = {}
        records.append(
            {
                "id": row["id"],
                "kind": row["kind"],
                "project_id": row["project_id"],
                "challenge_id": row["challenge_id"],
                "worker": payload.get("worker"),
                "task_type": payload.get("task_type") or payload.get("phase"),
                "intent_id": payload.get("intent_id"),
                "cost_usd": payload.get("cost_usd"),
                "input_tokens": payload.get("input_tokens"),
                "output_tokens": payload.get("output_tokens"),
                "total_tokens": payload.get("total_tokens"),
                "terminal_reason": payload.get("terminal_reason"),
                "error": payload.get("error") or payload.get("detail"),
                "created_at": row["created_at"],
            }
        )
    return {"records": records}
