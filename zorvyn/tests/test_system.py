from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from zorvyn.server import db
from zorvyn.server.app import app


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def _snapshot_names(payload: bytes) -> set[str]:
    import contextlib
    import os
    import tempfile

    handle, name = tempfile.mkstemp(suffix=".db")
    os.close(handle)
    path = Path(name)
    path.write_bytes(payload)
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return {row[0] for row in conn.execute("SELECT name FROM competitions")}
    finally:
        conn.close()
        # Windows can lag on releasing the handle; leftovers land in %TEMP% anyway.
        with contextlib.suppress(PermissionError):
            path.unlink(missing_ok=True)


def test_backup_returns_consistent_sqlite_snapshot(client: TestClient) -> None:
    client.post("/competitions", json={"name": "backup-test"})

    response = client.get("/system/backup")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/octet-stream")
    assert 'filename="zorvyn-backup-' in response.headers["content-disposition"]
    # SQLite file magic header.
    assert response.content.startswith(b"SQLite format 3\x00")
    assert "backup-test" in _snapshot_names(response.content)


def test_backup_works_while_writes_continue(client: TestClient) -> None:
    client.post("/competitions", json={"name": "before"})
    first = client.get("/system/backup").content
    assert "before" in _snapshot_names(first)

    client.post("/competitions", json={"name": "after"})
    second = client.get("/system/backup").content
    names = _snapshot_names(second)
    assert "before" in names and "after" in names


def test_maintenance_stats_and_prune(client: TestClient) -> None:
    from datetime import datetime, timedelta, timezone

    from zorvyn.server.db import get_conn

    project_id = _create_project(client) if "_create_project" in dir() else None
    # 造一旧一新两条事件
    with get_conn() as conn:
        stale = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        fresh = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute(
            "INSERT INTO events (project_id, kind, payload, created_at) VALUES ('proj_x', 'task.output', '{}', ?)",
            (stale,),
        )
        conn.execute(
            "INSERT INTO events (project_id, kind, payload, created_at) VALUES ('proj_x', 'task.output', '{}', ?)",
            (fresh,),
        )

    stats = client.get("/system/maintenance").json()
    assert stats["events_total"] >= 2
    assert stats["db_size_bytes"] > 0

    result = client.post("/system/maintenance/prune-events", params={"keep_days": 7}).json()
    assert result["deleted"] >= 1
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT created_at FROM events WHERE project_id = 'proj_x'"
        ).fetchall()
    assert len(rows) == 1  # 旧的被清，新的保留

    assert client.post("/system/maintenance/prune-events", params={"keep_days": 0}).status_code == 422
