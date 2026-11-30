"""M7 停滞检测：项目长时间无图进展时告警并注入「换思路」Hint。

判定数据源统一用 events 表（带时间戳、全链路写入、14 天保留期）：
- 图进展信号 = intent.concluded（新 Fact 落地的唯一路径，facts 表无时间戳）
- 人的介入信号 = hint.created（人刚给过提示，再注入重复提示是噪音）

两个条件（任一满足、且项目 active 且有挂起的探索）：
1. 图无进展：最近 ``no_progress_minutes`` 分钟（默认 120）没有 intent.concluded
2. 无用户介入：最近 ``no_progress_minutes`` 分钟没有 hint.created

去重：同一轮停滞期只发一次 project.stagnant 事件——上一条 stagnant 之后
出现过任一进展信号（intent.concluded / hint.created / project.reopened）即视为
解除，允许再次告警。实现上直接看「最后一条 stagnant 之后有无进展事件」。

自动干预：检测到停滞时以 ``stagnation-watchdog`` 身份注入一条系统 Hint，
复用现成 hint 通道，agent 下一轮 reason/explore 自然读到。
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass

from zorvyn.server.services import next_hint_id, record_event, utcnow

LOG = logging.getLogger("zorvyn.server.stagnation")

WATCHDOG_CREATOR = "stagnation-watchdog"

# 「解除停滞」的信号 kinds：出现任意一个，允许下轮再次告警。
_PROGRESS_KINDS = ("intent.concluded", "hint.created", "project.reopened")

# 扫描周期（秒）。app.py 的看门狗线程按这个节奏跑。
SCAN_INTERVAL_SECONDS = 600

# 单个项目停滞告警的最小间隔（秒）——防抖：解除信号丢失时不至于每 10 分钟刷屏。
REPEAT_COOLDOWN_SECONDS = 6 * 3600


@dataclass(slots=True)
class StagnationSettings:
    enabled: bool = True
    no_progress_minutes: int = 120
    inject_hint: bool = True
    max_cost_usd_per_challenge: float = 0.0
    max_intents_per_challenge: int = 0

    @classmethod
    def from_config_row(cls, row: sqlite3.Row | None) -> "StagnationSettings":
        if row is None or not row["config_json"]:
            return cls()
        import json

        try:
            data = json.loads(row["config_json"])
        except (ValueError, TypeError):
            return cls()
        return cls.from_config_dict(data)

    @classmethod
    def from_config_dict(cls, data: dict) -> "StagnationSettings":
        stagnation = data.get("stagnation") if isinstance(data, dict) else None
        if not isinstance(stagnation, dict):
            return cls()
        try:
            max_cost = max(0.0, float(stagnation.get("max_cost_usd_per_challenge", 0.0) or 0.0))
        except (TypeError, ValueError):
            max_cost = 0.0
        try:
            max_intents = max(0, int(stagnation.get("max_intents_per_challenge", 0) or 0))
        except (TypeError, ValueError):
            max_intents = 0
        return cls(
            enabled=bool(stagnation.get("enabled", True)),
            no_progress_minutes=max(10, int(stagnation.get("no_progress_minutes", 120))),
            inject_hint=bool(stagnation.get("inject_hint", True)),
            max_cost_usd_per_challenge=max_cost,
            max_intents_per_challenge=max_intents,
        )


def find_stagnant_projects(conn: sqlite3.Connection, settings: StagnationSettings) -> list[dict]:
    """Return stagnant active projects with open (unconcluded, unclaimed) intents.

    每个项目一条 dict：project_id, title, minutes_idle（自最后一条进展事件起）。
    只挑有 open intent 的项目——全部探索都已收尾、等着 reason 定方向的项目
    卡住的是调度（通常因为没有空闲 worker），不是「思路停滞」。
    """
    cutoff_minutes = settings.no_progress_minutes
    rows = conn.execute(
        """
        WITH progress AS (
            SELECT project_id, MAX(created_at) AS last_progress_at
            FROM events
            WHERE kind IN ('intent.concluded', 'project.reopened', 'project.created')
               OR (kind = 'hint.created' AND payload NOT LIKE '%"creator": "watchdog"%' AND payload NOT LIKE '%"creator":"watchdog"%')
            GROUP BY project_id
        ),
        alerted AS (
            SELECT project_id, MAX(created_at) AS last_alert_at
            FROM events
            WHERE kind = 'project.stagnant'
            GROUP BY project_id
        )
        SELECT p.id AS project_id,
               p.title AS title,
               COALESCE(progress.last_progress_at, p.created_at) AS last_progress_at,
               alerted.last_alert_at AS last_alert_at,
               (SELECT COUNT(*) FROM intents
                WHERE intents.project_id = p.id AND intents.to_fact_id IS NULL) AS open_intents,
               (SELECT COUNT(*) FROM intents
                WHERE intents.project_id = p.id AND intents.to_fact_id IS NULL AND intents.worker IS NULL) AS unclaimed_intents
        FROM projects p
        LEFT JOIN progress ON progress.project_id = p.id
        LEFT JOIN alerted ON alerted.project_id = p.id
        WHERE p.status = 'active'
        """,
    ).fetchall()

    now_text = utcnow()
    stagnant: list[dict] = []
    for row in rows:
        if row["open_intents"] <= 0 or row["unclaimed_intents"] <= 0:
            continue
        minutes_idle = _minutes_between(row["last_progress_at"], now_text)
        if minutes_idle is None or minutes_idle < cutoff_minutes:
            continue
        # 去重：本停滞期内已告警过 → 跳过（cooldown 只是防抖补充，正常由
        # 进展信号解除；两者取「最近者仍在静默期」即跳过）。
        last_alert = row["last_alert_at"]
        if last_alert is not None:
            alert_after_progress = _minutes_between(row["last_progress_at"], last_alert)
            if alert_after_progress is None or alert_after_progress >= 0:
                # 上一条告警发生在最后一次进展之后：本停滞期已告警。
                # 除非告警本身太久远（cooldown 失效兜底），否则跳过。
                minutes_since_alert = _minutes_between(last_alert, now_text)
                if minutes_since_alert is not None and minutes_since_alert < REPEAT_COOLDOWN_SECONDS / 60:
                    continue
        stagnant.append(
            {
                "project_id": row["project_id"],
                "title": row["title"],
                "minutes_idle": minutes_idle,
                "open_intents": row["open_intents"],
            }
        )
    return stagnant


def handle_stagnant_projects(conn: sqlite3.Connection, settings: StagnationSettings) -> list[dict]:
    """Scan + alert + optionally inject a course-correct hint. Returns alerted rows."""
    if not settings.enabled:
        return []
    alerted: list[dict] = []
    for entry in find_stagnant_projects(conn, settings):
        project_id = entry["project_id"]
        record_event(
            conn,
            "project.stagnant",
            project_id=project_id,
            payload={
                "title": entry["title"],
                "minutes_idle": entry["minutes_idle"],
                "open_intents": entry["open_intents"],
            },
        )
        if settings.inject_hint:
            content = (
                "[watchdog] 该项目已 "
                f"{entry['minutes_idle']} 分钟没有任何新 Fact 落地。"
                "请重新读全部 Fact 与 Hint，审视当前方向是否已走进死胡同："
                "换一个尚未尝试的攻击面，或推翻某个早期假设重新定向。"
            )
            hid = next_hint_id(conn, project_id)
            conn.execute(
                "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, ?, ?)",
                (hid, project_id, content, WATCHDOG_CREATOR, utcnow()),
            )
            record_event(
                conn,
                "hint.created",
                project_id=project_id,
                payload={"hint_id": hid, "creator": WATCHDOG_CREATOR},
            )
        LOG.warning(
            "project stagnant project=%s minutes_idle=%s open_intents=%s hint_injected=%s",
            project_id,
            entry["minutes_idle"],
            entry["open_intents"],
            settings.inject_hint,
        )
        alerted.append(entry)
    return alerted


def enforce_project_budget(
    conn: sqlite3.Connection, project_id: str, settings: StagnationSettings | None = None
) -> dict | None:
    """Check one active project against configured cost/intent caps; pause if exceeded."""
    if settings is None:
        settings = StagnationSettings.from_config_row(
            conn.execute("SELECT config_json FROM settings WHERE rowid = 1").fetchone()
        )
    if settings.max_cost_usd_per_challenge <= 0 and settings.max_intents_per_challenge <= 0:
        return None
    proj = conn.execute(
        "SELECT id, title, status FROM projects WHERE id = ?", (project_id,)
    ).fetchone()
    if proj is None or proj["status"] != "active":
        return None
    ch = conn.execute(
        "SELECT id, solved_at FROM challenges WHERE project_id = ?", (project_id,)
    ).fetchone()
    if ch is not None and ch["solved_at"] is not None:
        return None

    cost_row = conn.execute(
        """
        SELECT COALESCE(SUM(json_extract(payload, '$.cost_usd')), 0) AS total_cost
        FROM events
        WHERE project_id = ? AND kind = 'task.usage'
        """,
        (project_id,),
    ).fetchone()
    total_cost = round(float(cost_row["total_cost"] or 0.0), 4)
    intent_count = int(
        conn.execute(
            "SELECT COUNT(*) FROM intents WHERE project_id = ?", (project_id,)
        ).fetchone()[0]
    )

    reason: str | None = None
    if settings.max_cost_usd_per_challenge > 0 and total_cost >= settings.max_cost_usd_per_challenge:
        reason = "cost_usd"
    elif settings.max_intents_per_challenge > 0 and intent_count >= settings.max_intents_per_challenge:
        reason = "max_intents"
    if reason is None:
        return None

    conn.execute("UPDATE projects SET status = 'stopped' WHERE id = ? AND status = 'active'", (project_id,))
    challenge_id = ch["id"] if ch is not None else None
    payload = {
        "title": proj["title"],
        "reason": reason,
        "cost_usd": total_cost,
        "max_cost_usd": settings.max_cost_usd_per_challenge,
        "intent_count": intent_count,
        "max_intents": settings.max_intents_per_challenge,
    }
    record_event(
        conn,
        "project.budget_exceeded",
        project_id=project_id,
        challenge_id=challenge_id,
        payload=payload,
    )
    hint_msg = (
        f"[budget-guard] 该题已触发熔断并自动暂停（"
        f"累计费用 ${total_cost:.4f}"
        + (f" / 上限 ${settings.max_cost_usd_per_challenge:.2f}" if settings.max_cost_usd_per_challenge > 0 else "")
        + f"，累计意图 {intent_count}"
        + (f" / 上限 {settings.max_intents_per_challenge}" if settings.max_intents_per_challenge > 0 else "")
        + "）。如需继续，请提高预算上限后手动恢复。"
    )
    conn.execute(
        "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, 'system', ?)",
        (next_hint_id(conn, project_id), project_id, hint_msg, utcnow()),
    )
    LOG.warning("project paused by budget guard project=%s reason=%s cost=%s intents=%s", project_id, reason, total_cost, intent_count)
    return {"project_id": project_id, **payload}


def handle_budget_limits(conn: sqlite3.Connection, settings: StagnationSettings) -> list[dict]:
    """Periodic sweep enforcing per-challenge cost/intent caps across all active projects."""
    if settings.max_cost_usd_per_challenge <= 0 and settings.max_intents_per_challenge <= 0:
        return []
    rows = conn.execute("SELECT id FROM projects WHERE status = 'active'").fetchall()
    paused: list[dict] = []
    for row in rows:
        hit = enforce_project_budget(conn, row["id"], settings)
        if hit is not None:
            paused.append(hit)
    return paused


def _minutes_between(start: str | None, end: str) -> float | None:
    """Minutes from start to end; both in the server's UTC %Y-%m-%dT%H:%M:%SZ format."""
    if not start:
        return None
    from datetime import datetime, timezone

    try:
        start_dt = datetime.strptime(start, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        end_dt = datetime.strptime(end, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return max(0.0, (end_dt - start_dt).total_seconds() / 60)


# ---------------------------------------------------------------------
# Worker 连续失败告警（2026-11-07 鲲鹏杯 0.118 事故教训：codex CLI 升级删
# 了 wire_api=chat → FHL 348 次 task failed 无限循环，UI 只表现「任务疯狂
# 刷新但无新 fact」，靠人盯才发现。同一 worker 连续 N 次失败 = 需要人介入
# 的系统性故障（配置坏/网关挂/key 失效），不是单次抖动。
# ---------------------------------------------------------------------

FAIL_STREAK_THRESHOLD = 3

# 视为失败的任务终态。success/cancelled 断流：cancelled 是人手动停的信号，
# 算介入，不该在之后还重复告警。
_FAIL_OUTCOMES = frozenset({"failed", "unhealthy", "crashed", "rejected"})

_SCAN_WINDOW = 200  # 倒序扫描的 task.finished 事件条数上限


def find_failing_workers(conn: sqlite3.Connection) -> list[dict]:
    """同一 worker 最近 N 次 task.finished 全为失败态 → 返回告警条目。

    无状态查询（只看 events 表倒序窗口），重启不丢状态。去重：该 worker
    最近一次非失败（success/cancelled）事件之后已发过 worker.failing 则
    不重发——同一故障期只推一次，进展（人工修复后任务成功）自动解除。
    """
    import json

    rows = conn.execute(
        "SELECT id, project_id, payload FROM events WHERE kind = 'task.finished'"
        " ORDER BY id DESC LIMIT ?",
        (_SCAN_WINDOW,),
    ).fetchall()
    per_worker: dict[str, list[dict]] = {}
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except (ValueError, TypeError):
            continue
        worker = payload.get("worker")
        if not worker:
            continue
        per_worker.setdefault(str(worker), []).append(
            {
                "event_id": row["id"],
                "project_id": row["project_id"],
                "outcome": payload.get("outcome"),
                "task_type": payload.get("task_type"),
            }
        )
    failing: list[dict] = []
    for worker, items in per_worker.items():
        if len(items) < FAIL_STREAK_THRESHOLD:
            continue
        recent = items[:FAIL_STREAK_THRESHOLD]
        if any(item["outcome"] not in _FAIL_OUTCOMES for item in recent):
            continue  # 最近 N 次里有成功/取消 → 未达连续失败
        # 去重：最后一次非失败事件之后是否已告警过
        last_ok_id = next(
            (item["event_id"] for item in items if item["outcome"] not in _FAIL_OUTCOMES),
            0,
        )
        alerted = conn.execute(
            "SELECT 1 FROM events WHERE kind = 'worker.failing'"
            " AND payload LIKE ? AND id > ? LIMIT 1",
            (f'%"{worker}"%', last_ok_id),
        ).fetchone()
        if alerted:
            continue
        failing.append(
            {
                "worker": worker,
                "streak": FAIL_STREAK_THRESHOLD,
                "outcomes": [item["outcome"] for item in reversed(recent)],
                "project_id": recent[0]["project_id"],
            }
        )
    return failing
