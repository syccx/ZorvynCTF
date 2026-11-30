from __future__ import annotations

import asyncio
import json
import logging
import sqlite3

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from zorvyn.server.db import get_conn
from zorvyn.server.models import CreateEventRequest, Event
from zorvyn.server.services import utcnow

LOG = logging.getLogger("zorvyn.server.events")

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
    before_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    project_id: str | None = None,
    challenge_id: str | None = None,
    latest: bool = Query(default=False),
    exclude_kind: str | None = Query(default=None),
    include_kind: str | None = Query(default=None),
):
    """Activity feed in chronological order.

    Default is cursor pagination (oldest first after ``since_id``) for incremental
    polling; ``latest=true`` returns the newest ``limit`` events instead, and
    ``before_id`` walks backward (``id < before_id``) returning rows in ascending
    id order so callers can paginate history cleanly. ``exclude_kind`` drops one
    kind (e.g. ``task.output``); ``include_kind`` keeps only one kind.
    """
    with get_conn() as conn:
        clauses = ["id > ?"]
        params: list = [since_id]
        if before_id is not None:
            clauses.append("id < ?")
            params.append(before_id)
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
        reverse_order = latest or (before_id is not None)
        direction = "DESC" if reverse_order else "ASC"
        rows = conn.execute(
            f"SELECT * FROM events WHERE {' AND '.join(clauses)} ORDER BY id {direction} LIMIT ?",
            (*params, min(limit, MAX_LIMIT)),
        ).fetchall()
        if reverse_order:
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

    客户端从 ``since_id`` 之后开始接收；连接建立后服务端每秒在工作线程查一次增量
    （不阻塞 uvicorn 主事件循环），空闲时定期发 ``: keepalive`` 注释行。
    """
    start_id = max(since_id, 0)

    async def _gen():
        cursor = start_id
        last_emit = asyncio.get_running_loop().time()
        while True:
            try:
                rows = await asyncio.to_thread(
                    _fetch_since,
                    cursor,
                    project_id,
                    challenge_id,
                    exclude_kind,
                    include_kind,
                )
            except sqlite3.Error as exc:
                LOG.warning("sse events poll failed: %s", exc)
                rows = []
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
        if body.project_id and body.kind in ("task.usage", "intent.created"):
            from zorvyn.server.stagnation import enforce_project_budget

            enforce_project_budget(conn, body.project_id)
        return _event_from_row(row)


@router.get("/projects/{project_id}/traces/search")
def search_project_traces(
    project_id: str,
    q: str = Query(..., min_length=1, max_length=200),
    exclude_intent: str | None = Query(default=None),
    limit: int = Query(default=15, ge=1, le=50),
):
    """Cross-worker trace search across task.output and intent events for the same project."""
    needle = q.strip().lower()
    if not needle:
        return {"project_id": project_id, "query": q, "hits": []}
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, kind, payload, created_at
            FROM events
            WHERE project_id = ?
              AND kind IN ('task.output', 'intent.concluded', 'task.failed')
              AND lower(payload) LIKE ?
            ORDER BY id DESC
            LIMIT 200
            """,
            (project_id, f"%{needle}%"),
        ).fetchall()

    hits: list[dict] = []
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except Exception:  # noqa: BLE001
            payload = {}
        intent_id = payload.get("intent_id")
        if exclude_intent and intent_id == exclude_intent:
            continue
        text = str(payload.get("text") or payload.get("detail") or payload.get("error") or row["payload"] or "")
        idx = text.lower().find(needle)
        if idx >= 0:
            start = max(0, idx - 120)
            end = min(len(text), idx + len(needle) + 180)
            snippet = text[start:end].strip()
        else:
            snippet = text[:260].strip()
        hits.append(
            {
                "event_id": row["id"],
                "kind": row["kind"],
                "intent_id": intent_id,
                "worker": payload.get("worker"),
                "created_at": row["created_at"],
                "snippet": snippet,
            }
        )
        if len(hits) >= limit:
            break
    return {"project_id": project_id, "query": q, "hits": hits}
