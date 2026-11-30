from __future__ import annotations

from fastapi import APIRouter

from zorvyn.server.db import get_conn

router = APIRouter(tags=["stats"])


def _sum_expr(column: str) -> str:
    return f"COALESCE(SUM(json_extract(e.payload, '$.{column}')), 0)"


@router.get("/stats/usage")
def usage_stats(project_id: str | None = None, competition_id: str | None = None):
    """Aggregate LLM token usage sampled from dispatcher task.usage events.

    Scope: a single challenge (project_id), a whole competition, or global.
    The per-challenge breakdown joins events back to challenges via project_id.
    """
    clauses = ["e.kind = 'task.usage'"]
    params: list = []
    if project_id is not None:
        clauses.append("e.project_id = ?")
        params.append(project_id)
    if competition_id is not None:
        clauses.append("ch.competition_id = ?")
        params.append(competition_id)
    where = " AND ".join(clauses)

    join = "FROM events e LEFT JOIN challenges ch ON ch.project_id = e.project_id"
    with get_conn() as conn:
        totals = conn.execute(
            f"""
            SELECT COUNT(*) AS calls,
                   {_sum_expr('input_tokens')} AS input_tokens,
                   {_sum_expr('output_tokens')} AS output_tokens,
                   {_sum_expr('cache_read_tokens')} AS cache_read_tokens,
                   {_sum_expr('cache_creation_tokens')} AS cache_creation_tokens,
                   {_sum_expr('cost_usd')} AS cost_usd
            {join} WHERE {where}
            """,
            params,
        ).fetchone()
        by_challenge_rows = conn.execute(
            f"""
            SELECT ch.id AS challenge_id,
                   COALESCE(ch.title, e.project_id) AS title,
                   COUNT(*) AS calls,
                   {_sum_expr('input_tokens')} AS input_tokens,
                   {_sum_expr('output_tokens')} AS output_tokens,
                   {_sum_expr('cache_read_tokens')} AS cache_read_tokens,
                   {_sum_expr('cost_usd')} AS cost_usd
            {join} WHERE {where}
            GROUP BY e.project_id
            ORDER BY output_tokens + input_tokens DESC
            LIMIT 50
            """,
            params,
        ).fetchall()

    return {
        "calls": totals["calls"],
        "input_tokens": totals["input_tokens"],
        "output_tokens": totals["output_tokens"],
        "cache_read_tokens": totals["cache_read_tokens"],
        "cache_creation_tokens": totals["cache_creation_tokens"],
        "cost_usd": round(totals["cost_usd"], 4) if totals["cost_usd"] else 0,
        "by_challenge": [dict(row) for row in by_challenge_rows],
    }


@router.get("/stats/overview")
def overview_stats():
    """Per-category solve rate and per-worker task completion metrics for Dashboard."""
    with get_conn() as conn:
        cat_rows = conn.execute(
            """
            SELECT category,
                   COUNT(*) AS total,
                   SUM(CASE WHEN solved_at IS NOT NULL THEN 1 ELSE 0 END) AS solved
            FROM challenges
            GROUP BY category
            ORDER BY total DESC
            """
        ).fetchall()
        worker_rows = conn.execute(
            """
            SELECT json_extract(payload, '$.worker') AS worker,
                   COUNT(*) AS tasks,
                   SUM(CASE WHEN json_extract(payload, '$.outcome') IN ('ok', 'fact', 'complete', 'intent') THEN 1 ELSE 0 END) AS succeeded,
                   COALESCE(AVG(CAST(json_extract(payload, '$.duration_s') AS REAL)), 0) AS avg_duration_s
            FROM events
            WHERE kind = 'task.finished' AND json_extract(payload, '$.worker') IS NOT NULL
            GROUP BY worker
            ORDER BY tasks DESC
            LIMIT 12
            """
        ).fetchall()

    return {
        "by_category": [
            {
                "category": r["category"],
                "total": r["total"],
                "solved": r["solved"] or 0,
            }
            for r in cat_rows
        ],
        "by_worker": [
            {
                "worker": r["worker"],
                "tasks": r["tasks"],
                "succeeded": r["succeeded"] or 0,
                "avg_duration_s": round(float(r["avg_duration_s"] or 0), 1),
            }
            for r in worker_rows
        ],
    }
