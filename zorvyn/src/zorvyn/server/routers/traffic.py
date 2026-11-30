"""HTTP traffic recording and search for Web CTF challenges."""

from __future__ import annotations

from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from zorvyn.server.db import get_conn
from zorvyn.server.services import utcnow

router = APIRouter(tags=["traffic"])

MAX_BODY_CHARS = 64 * 1024


class RecordTrafficRequest(BaseModel):
    project_id: str | None = None
    challenge_id: str | None = None
    method: str = Field(default="GET", max_length=16)
    url: str = Field(min_length=1, max_length=4096)
    status_code: int = Field(default=0, ge=0, le=999)
    req_headers: str = ""
    req_body: str = ""
    resp_headers: str = ""
    resp_body: str = ""
    duration_ms: int = Field(default=0, ge=0)


@router.post("/traffic/record", status_code=201)
def record_traffic(body: RecordTrafficRequest):
    parsed = urlparse(body.url)
    host = parsed.netloc or ""
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    req_body = body.req_body[:MAX_BODY_CHARS]
    resp_body = body.resp_body[:MAX_BODY_CHARS]
    resp_length = len(body.resp_body.encode("utf-8", errors="replace"))
    now = utcnow()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO http_traffic (
                project_id, challenge_id, method, url, host, path,
                status_code, req_headers, req_body, resp_headers, resp_body,
                resp_length, duration_ms, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                body.project_id,
                body.challenge_id,
                body.method.upper(),
                body.url,
                host,
                path,
                body.status_code,
                body.req_headers[:16384],
                req_body,
                body.resp_headers[:16384],
                resp_body,
                resp_length,
                body.duration_ms,
                now,
            ),
        )
        return {"id": cur.lastrowid, "created_at": now}


@router.get("/traffic")
def list_traffic(
    project_id: str | None = Query(default=None),
    challenge_id: str | None = Query(default=None),
    q: str | None = Query(default=None),
    method: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    clauses: list[str] = []
    params: list = []
    if project_id:
        clauses.append("project_id = ?")
        params.append(project_id)
    if challenge_id:
        clauses.append("challenge_id = ?")
        params.append(challenge_id)
    if method:
        clauses.append("method = ?")
        params.append(method.upper())
    if status:
        s = status.strip().lower()
        if len(s) == 3 and s.endswith("xx") and s[0].isdigit():
            base = int(s[0]) * 100
            clauses.append("status_code >= ? AND status_code < ?")
            params.extend([base, base + 100])
        elif s.isdigit():
            clauses.append("status_code = ?")
            params.append(int(s))
    if q and q.strip():
        needle = f"%{q.strip().lower()}%"
        clauses.append(
            "(lower(url) LIKE ? OR lower(path) LIKE ? OR lower(req_body) LIKE ? OR lower(resp_body) LIKE ?)"
        )
        params.extend([needle, needle, needle, needle])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT id, project_id, challenge_id, method, url, host, path,
                   status_code, resp_length, duration_ms, created_at
            FROM http_traffic
            {where}
            ORDER BY id DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.get("/traffic/{record_id}")
def get_traffic_detail(record_id: int):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM http_traffic WHERE id = ?", (record_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Traffic record not found")
    return dict(row)


@router.delete("/traffic")
def clear_traffic(project_id: str | None = Query(default=None)):
    with get_conn() as conn:
        if project_id:
            deleted = conn.execute(
                "DELETE FROM http_traffic WHERE project_id = ?", (project_id,)
            ).rowcount
        else:
            deleted = conn.execute("DELETE FROM http_traffic").rowcount
    return {"deleted": deleted}
