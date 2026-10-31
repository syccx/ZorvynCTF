from __future__ import annotations

import os
import sqlite3
import tempfile
from datetime import datetime, timezone

from fastapi import APIRouter
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from cairn.server import db

router = APIRouter(tags=["system"])


@router.get("/system/backup")
def backup_database():
    """Download a consistent snapshot of the SQLite store (online backup API).

    Safe to run while the server is writing: the backup takes the source
    connection's view without blocking writers for the whole copy.
    """
    handle, temp_path = tempfile.mkstemp(prefix="cairn-backup-", suffix=".db")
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
        filename=f"cairn-backup-{stamp}.db",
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
