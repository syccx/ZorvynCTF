from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from fastapi import HTTPException

from zorvyn.server.models import Intent, ProjectMeta, ProjectReason

def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def next_project_id(conn: sqlite3.Connection) -> str:
    conn.execute("UPDATE counters SET value = value + 1 WHERE name = 'project'")
    row = conn.execute("SELECT value FROM counters WHERE name = 'project'").fetchone()
    return f"proj_{row['value']:03d}"


_SCOPED_TABLES = {"fact": "facts", "intent": "intents", "hint": "hints"}


def _next_scoped_id(
    conn: sqlite3.Connection, kind: str, prefix: str, project_id: str
) -> str:
    table = _SCOPED_TABLES[kind]
    conn.execute(
        "INSERT OR IGNORE INTO scoped_counters (project_id, kind, value) VALUES (?, ?, 0)",
        (project_id, kind),
    )
    # 自愈对齐：计数器行可能缺失或落后于表内实际数据（旧库迁移、外部导入、
    # 手工清理都会造成），不对齐就会发出撞 UNIQUE 的编号 → 500 死循环
    # （真实事故：proj_001 无 intent 计数行，i001 反复重发，reason 全挂，
    # magpie 被连续失败退避隔离，新题无人派活）。只增不减。
    row = conn.execute(
        f"SELECT MAX(CAST(SUBSTR(id, ?) AS INTEGER)) FROM {table} "
        "WHERE project_id = ? AND id LIKE ?",
        (len(prefix) + 1, project_id, prefix + "%"),
    ).fetchone()
    max_existing = row[0] if row is not None else None
    if max_existing:
        conn.execute(
            "UPDATE scoped_counters SET value = MAX(value, ?) "
            "WHERE project_id = ? AND kind = ?",
            (max_existing, project_id, kind),
        )
    conn.execute(
        "UPDATE scoped_counters SET value = value + 1 WHERE project_id = ? AND kind = ?",
        (project_id, kind),
    )
    row = conn.execute(
        "SELECT value FROM scoped_counters WHERE project_id = ? AND kind = ?",
        (project_id, kind),
    ).fetchone()
    assert row is not None
    return f"{prefix}{row['value']:03d}"


def next_fact_id(conn: sqlite3.Connection, project_id: str) -> str:
    return _next_scoped_id(conn, "fact", "f", project_id)


def next_intent_id(conn: sqlite3.Connection, project_id: str) -> str:
    return _next_scoped_id(conn, "intent", "i", project_id)


def next_hint_id(conn: sqlite3.Connection, project_id: str) -> str:
    return _next_scoped_id(conn, "hint", "h", project_id)


_GLOBAL_TABLES = {
    "worker": ("worker_configs", "w"),
    "competition": ("competitions", "comp"),
    "challenge": ("challenges", "ch"),
    "technique": ("technique_cards", "tc"),
    "attachment": ("challenge_attachments", "att"),
}


def _next_global_id(conn: sqlite3.Connection, name: str, prefix: str) -> str:
    conn.execute(
        "INSERT OR IGNORE INTO counters (name, value) VALUES (?, 0)", (name,)
    )
    # 自愈对齐：计数器可能落后于表内实际数据（手工插入、外部导入的行不走发号器，
    # 如 w007 magpie 手工加入后 counter 停在 6，之后每次新增 worker 都发 w007
    # 撞 UNIQUE → 添加模型 HTTP 500）。与 _next_scoped_id 同族修法，只增不减。
    table, table_prefix = _GLOBAL_TABLES[name]
    row = conn.execute(
        f"SELECT MAX(CAST(SUBSTR(id, ?) AS INTEGER)) FROM {table} WHERE id LIKE ?",
        (len(table_prefix) + 1, table_prefix + "%"),
    ).fetchone()
    max_existing = row[0] if row is not None else None
    if max_existing:
        conn.execute(
            "UPDATE counters SET value = MAX(value, ?) WHERE name = ?",
            (max_existing, name),
        )
    conn.execute("UPDATE counters SET value = value + 1 WHERE name = ?", (name,))
    row = conn.execute("SELECT value FROM counters WHERE name = ?", (name,)).fetchone()
    assert row is not None
    return f"{prefix}{row['value']:03d}"


def next_worker_id(conn: sqlite3.Connection) -> str:
    return _next_global_id(conn, "worker", "w")


def next_competition_id(conn: sqlite3.Connection) -> str:
    return _next_global_id(conn, "competition", "comp")


def next_challenge_id(conn: sqlite3.Connection) -> str:
    return _next_global_id(conn, "challenge", "ch")


def next_technique_id(conn: sqlite3.Connection) -> str:
    return _next_global_id(conn, "technique", "tc")


def next_attachment_id(conn: sqlite3.Connection) -> str:
    return _next_global_id(conn, "attachment", "att")


def record_event(
    conn: sqlite3.Connection,
    kind: str,
    project_id: str | None = None,
    challenge_id: str | None = None,
    payload: dict | None = None,
) -> None:
    """Append one row to the activity feed consumed by the web console.

    Best-effort by design: callers invoke it inside their own write transaction,
    so the event lands exactly when the write it describes lands.
    """
    conn.execute(
        "INSERT INTO events (project_id, challenge_id, kind, payload, created_at) VALUES (?, ?, ?, ?, ?)",
        (
            project_id,
            challenge_id,
            kind,
            json.dumps(payload or {}, ensure_ascii=False),
            utcnow(),
        ),
    )


def get_project_or_404(conn: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Project not found")
    return row


def check_project_active(conn: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    row = get_project_or_404(conn, project_id)
    if row["status"] != "active":
        raise HTTPException(403, f"Project is {row['status']}")
    return row


def check_project_hint_writable(conn: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    row = get_project_or_404(conn, project_id)
    if row["status"] not in ("active", "stopped", "completed"):
        raise HTTPException(403, f"Project is {row['status']}")
    return row


def check_project_completed(conn: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    row = get_project_or_404(conn, project_id)
    if row["status"] != "completed":
        raise HTTPException(403, f"Project is {row['status']}")
    return row


def validate_facts_exist(
    conn: sqlite3.Connection, project_id: str, fact_ids: list[str]
) -> None:
    for fid in fact_ids:
        row = conn.execute(
            "SELECT 1 FROM facts WHERE id = ? AND project_id = ?", (fid, project_id)
        ).fetchone()
        if row is None:
            raise HTTPException(404, f"Fact {fid} not found")


def validate_goal_not_in_sources(fact_ids: list[str]) -> None:
    if "goal" in fact_ids:
        raise HTTPException(400, "goal cannot be used in from")


def validate_intent_creator_worker(creator: str, worker: str | None) -> None:
    if worker is not None and worker != creator:
        raise HTTPException(400, "worker must be null or equal to creator")


def get_intent_or_404(
    conn: sqlite3.Connection, project_id: str, intent_id: str
) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM intents WHERE id = ? AND project_id = ?",
        (intent_id, project_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Intent not found")
    return row


def get_claimable_open_intent_or_404(
    conn: sqlite3.Connection, project_id: str, intent_id: str, worker: str
) -> sqlite3.Row:
    expire_workers(conn, project_id)
    row = get_intent_or_404(conn, project_id, intent_id)
    if row["to_fact_id"] is not None:
        raise HTTPException(409, "Intent already concluded")
    if row["worker"] is not None and row["worker"] != worker:
        raise HTTPException(409, f"Intent is currently claimed by {row['worker']}")
    return row


def get_releasable_open_intent_or_404(
    conn: sqlite3.Connection, project_id: str, intent_id: str, worker: str
) -> sqlite3.Row:
    expire_workers(conn, project_id)
    row = get_intent_or_404(conn, project_id, intent_id)
    if row["to_fact_id"] is not None:
        raise HTTPException(409, "Intent already concluded")
    if row["worker"] is None:
        return row
    if row["worker"] != worker:
        raise HTTPException(409, f"Intent is currently claimed by {row['worker']}")
    return row


def get_completion_intent_or_409(conn: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    rows = conn.execute(
        "SELECT * FROM intents WHERE project_id = ? AND to_fact_id = 'goal'",
        (project_id,),
    ).fetchall()
    if not rows:
        raise HTTPException(409, "Completed project is missing its completion intent")
    if len(rows) != 1:
        raise HTTPException(409, "Completed project has multiple completion intents")
    return rows[0]


def intent_to_model(conn: sqlite3.Connection, row: sqlite3.Row, project_id: str) -> Intent:
    sources = conn.execute(
        "SELECT fact_id FROM intent_sources WHERE intent_id = ? AND project_id = ? ORDER BY rowid",
        (row["id"], project_id),
    ).fetchall()
    # 最近一次 task.dispatched（payload 里 intent_id 匹配）——过程轨的时间窗起点。
    # 没有 dispatch（如 reason 规划出的待认领 intent）为 None。
    dispatched = conn.execute(
        "SELECT created_at FROM events WHERE project_id = ? AND kind = 'task.dispatched'"
        " AND payload LIKE ? ORDER BY id DESC LIMIT 1",
        (project_id, f'%"{row["id"]}"%'),
    ).fetchone()
    return Intent(
        id=row["id"],
        **{"from": [s["fact_id"] for s in sources]},
        to=row["to_fact_id"],
        description=row["description"],
        creator=row["creator"],
        worker=row["worker"],
        last_heartbeat_at=row["last_heartbeat_at"],
        created_at=row["created_at"],
        concluded_at=row["concluded_at"],
        dispatched_at=dispatched["created_at"] if dispatched is not None else None,
        terminal_reason=row["terminal_reason"] if "terminal_reason" in row.keys() else None,
    )


def build_intents(conn: sqlite3.Connection, project_id: str) -> list[Intent]:
    rows = conn.execute(
        "SELECT * FROM intents WHERE project_id = ? ORDER BY created_at",
        (project_id,),
    ).fetchall()
    if not rows:
        return []

    sources_by_intent: dict[str, list[str]] = {}
    for src in conn.execute(
        "SELECT intent_id, fact_id FROM intent_sources WHERE project_id = ? ORDER BY rowid",
        (project_id,),
    ).fetchall():
        sources_by_intent.setdefault(src["intent_id"], []).append(src["fact_id"])

    # 单次批量拉取项目 task.dispatched 事件并反查每条 intent 最近一次派发时间，
    # 替代此前 N+1 的 events.payload LIKE 扫描。
    dispatched_by_intent: dict[str, str] = {}
    for ev in conn.execute(
        "SELECT payload, created_at FROM events "
        "WHERE project_id = ? AND kind = 'task.dispatched' ORDER BY id DESC",
        (project_id,),
    ).fetchall():
        try:
            payload = json.loads(ev["payload"]) if ev["payload"] else {}
        except (ValueError, TypeError):
            continue
        iid = payload.get("intent_id")
        if isinstance(iid, str) and iid not in dispatched_by_intent:
            dispatched_by_intent[iid] = ev["created_at"]

    return [
        Intent(
            id=row["id"],
            **{"from": sources_by_intent.get(row["id"], [])},
            to=row["to_fact_id"],
            description=row["description"],
            creator=row["creator"],
            worker=row["worker"],
            last_heartbeat_at=row["last_heartbeat_at"],
            created_at=row["created_at"],
            concluded_at=row["concluded_at"],
            dispatched_at=dispatched_by_intent.get(row["id"]),
        )
        for row in rows
    ]


def get_intent_timeout(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT intent_timeout FROM settings WHERE rowid = 1").fetchone()
    return row["intent_timeout"]


def get_reason_timeout(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT reason_timeout FROM settings WHERE rowid = 1").fetchone()
    return row["reason_timeout"]


def project_reason_from_row(row: sqlite3.Row) -> ProjectReason | None:
    if row["reason_worker"] is None:
        return None
    return ProjectReason(
        worker=row["reason_worker"],
        trigger=row["reason_trigger"],
        started_at=row["reason_started_at"],
        last_heartbeat_at=row["reason_last_heartbeat_at"],
    )


def project_meta_from_row(row: sqlite3.Row) -> ProjectMeta:
    return ProjectMeta(
        id=row["id"],
        title=row["title"],
        status=row["status"],
        bootstrap_enabled=bool(row["bootstrap_enabled"]),
        created_at=row["created_at"],
        reason=project_reason_from_row(row),
        category=row["category"] if "category" in row.keys() else None,
        priority=row["priority"] if "priority" in row.keys() else 0,
    )


def clear_project_reason(conn: sqlite3.Connection, project_id: str) -> None:
    conn.execute(
        """
        UPDATE projects
        SET reason_worker = NULL,
            reason_trigger = NULL,
            reason_started_at = NULL,
            reason_last_heartbeat_at = NULL
        WHERE id = ?
        """,
        (project_id,),
    )


def expire_workers(conn: sqlite3.Connection, project_id: str | None = None) -> None:
    timeout = get_intent_timeout(conn)
    now = utcnow()
    where = """
        WHERE to_fact_id IS NULL
          AND worker IS NOT NULL
          AND last_heartbeat_at IS NOT NULL
          AND (julianday(?) - julianday(last_heartbeat_at)) * 86400 > ?
    """
    params: tuple = (now, timeout)
    if project_id is not None:
        where = where.replace("WHERE ", "WHERE project_id = ? AND ", 1)
        params = (project_id, now, timeout)
    # 读接口（GET /projects）每次都会调用本函数：先只读探查，无过期行则不升级写锁。
    if conn.execute(f"SELECT 1 FROM intents {where} LIMIT 1", params).fetchone() is None:
        return
    conn.execute(f"UPDATE intents SET worker = NULL {where}", params)


def expire_reason_leases(conn: sqlite3.Connection, project_id: str | None = None) -> None:
    timeout = get_reason_timeout(conn)
    now = utcnow()
    where = """
        WHERE reason_worker IS NOT NULL
          AND reason_last_heartbeat_at IS NOT NULL
          AND (julianday(?) - julianday(reason_last_heartbeat_at)) * 86400 > ?
    """
    params: tuple = (now, timeout)
    if project_id is not None:
        where = where.replace("WHERE ", "WHERE id = ? AND ", 1)
        params = (project_id, now, timeout)
    if conn.execute(f"SELECT 1 FROM projects {where} LIMIT 1", params).fetchone() is None:
        return
    conn.execute(
        f"""
        UPDATE projects
        SET reason_worker = NULL,
            reason_trigger = NULL,
            reason_started_at = NULL,
            reason_last_heartbeat_at = NULL
        {where}
        """,
        params,
    )
