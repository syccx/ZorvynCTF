from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from cairn.server.db import get_conn
from cairn.server.models import CreateEventRequest, Event
from cairn.server.services import utcnow

router = APIRouter(tags=["events"])

DEFAULT_LIMIT = 100
MAX_LIMIT = 500

# SSE 推流的轮询间隔与心跳间隔（秒）。本地单机场景下 1s 轮询足够"实时"，
# 心跳用于让代理/浏览器保持连接不被闲置超时掐断。
STREAM_POLL_SECONDS = 1.0
STREAM_HEARTBEAT_SECONDS = 15.0


def _event_from_row(row) -> Event:
    return Event(
        id=row["id"],
        project_id=row["project_id"],
        challenge_id=row["challenge_id"],
        kind=row["kind"],
        payload=json.loads(row["payload"]),
        created_at=row["created_at"],
    )


@router.get("/events", response_model=list[Event])
def list_events(
    since_id: int = Query(default=0, ge=0),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    project_id: str | None = None,
    challenge_id: str | None = None,
    latest: bool = Query(default=False),
    exclude_kind: str | None = Query(default=None),
    include_kind: str | None = Query(default=None),
):
    """Activity feed in chronological order.

    Default is cursor pagination (oldest first after ``since_id``) for incremental
    polling; ``latest=true`` returns the newest ``limit`` events instead, so a
    fresh UI can show the recent tail without knowing the max id. ``exclude_kind``
    drops one kind (e.g. the high-volume ``task.output`` stream) from status feeds;
    ``include_kind`` keeps only one kind (the live process drawer).
    """
    with get_conn() as conn:
        clauses = ["id > ?"]
        params: list = [since_id]
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if challenge_id is not None:
            clauses.append("challenge_id = ?")
            params.append(challenge_id)
        if exclude_kind:
            clauses.append("kind != ?")
            params.append(exclude_kind)
        if include_kind:
            clauses.append("kind = ?")
            params.append(include_kind)
        direction = "DESC" if latest else "ASC"
        rows = conn.execute(
            f"SELECT * FROM events WHERE {' AND '.join(clauses)} ORDER BY id {direction} LIMIT ?",
            (*params, min(limit, MAX_LIMIT)),
        ).fetchall()
        if latest:
            rows = list(reversed(rows))
        return [_event_from_row(row) for row in rows]


@router.get("/events/stream")
def stream_events(
    since_id: int = Query(default=0, ge=0),
    project_id: str | None = None,
    challenge_id: str | None = None,
    exclude_kind: str | None = Query(default=None),
    include_kind: str | None = Query(default=None),
) -> StreamingResponse:
    """SSE push stream: every new event is sent as a JSON ``data:`` line.

    客户端从 ``since_id`` 之后开始接收；连接建立后服务端每秒查一次增量，
    空闲时定期发 ``: keepalive`` 注释行。浏览器侧用 EventSource 自动重连，
    重连时带上最后收到的 id 即不丢事件。
    """
    start_id = max(since_id, 0)

    async def _gen():
        cursor = start_id
        last_emit = asyncio.get_running_loop().time()
        while True:
            rows = _fetch_since(cursor, project_id, challenge_id, exclude_kind, include_kind)
            for row in rows:
                event = _event_from_row(row)
                cursor = max(cursor, event.id)
                last_emit = asyncio.get_running_loop().time()
                yield f"data: {event.model_dump_json()}\n\n"
            now = asyncio.get_running_loop().time()
            if now - last_emit >= STREAM_HEARTBEAT_SECONDS:
                last_emit = now
                yield ": keepalive\n\n"
            await asyncio.sleep(STREAM_POLL_SECONDS)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _fetch_since(
    cursor: int,
    project_id: str | None,
    challenge_id: str | None,
    exclude_kind: str | None,
    include_kind: str | None = None,
):
    with get_conn() as conn:
        clauses = ["id > ?"]
        params: list = [cursor]
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if challenge_id is not None:
            clauses.append("challenge_id = ?")
            params.append(challenge_id)
        if exclude_kind:
            clauses.append("kind != ?")
            params.append(exclude_kind)
        if include_kind:
            clauses.append("kind = ?")
            params.append(include_kind)
        return conn.execute(
            f"SELECT * FROM events WHERE {' AND '.join(clauses)} ORDER BY id ASC LIMIT ?",
            (*params, MAX_LIMIT),
        ).fetchall()


@router.post("/events", response_model=Event, status_code=201)
def create_event(body: CreateEventRequest):
    """Internal endpoint for the dispatcher to report task lifecycle events."""
    with get_conn() as conn:
        cursor = conn.execute(
            "INSERT INTO events (project_id, challenge_id, kind, payload, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                body.project_id,
                body.challenge_id,
                body.kind,
                json.dumps(body.payload, ensure_ascii=False),
                utcnow(),
            ),
        )
        row = conn.execute("SELECT * FROM events WHERE id = ?", (cursor.lastrowid,)).fetchone()
        if row is None:
            raise HTTPException(500, "Failed to persist event")
        return _event_from_row(row)
