"""M7 事件通知：把关键事件推到 ntfy / Bark / 企业微信 / 自定义 webhook。

配置存在 settings 表的 config_json.stagnation.notifications（与停滞配置同处，
单行表零迁移成本）。触发点在 app.py 的看门狗线程里轮询新事件后统一发送，
不在写操作路径里做 HTTP——事件写入永远不能被网络抖动拖住。

支持的目标类型（type）：
- ntfy:   POST <url>，body 为纯文本
- bark:   GET <url>/<title>/<body>（iOS Bark 推送）
- wecom:  POST <url> {"msgtype":"text","text":{"content":...}}（企业微信机器人）
- webhook: POST <url> {"kind":..., "project_id":..., "title":..., "payload":...}
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass

import requests

LOG = logging.getLogger("zorvyn.server.notify")

REQUEST_TIMEOUT = (5, 15)

# 通知标题：key 即要推送的事件 kind（NOTIFIED_KINDS 由它推导，单一事实源）。
_TITLE_MAP = {
    "challenge.flag_recorded": "🚩 Flag 记录",
    "platform.submitted": "📤 平台提交",
    "project.stagnant": "🐌 项目停滞",
    "project.budget_exceeded": "🛑 预算熔断已暂停",
    "project.completed": "✅ 题目结题",
    "worker.failing": "🔥 Worker 连续失败",
    "worker.quota_error": "💸 Worker 欠费/鉴权失效",
    "infra.failing": "🧨 基础设施故障",
}

# 哪些事件要推送。题目解出/平台提交失败/停滞是用户明确关心的三件事。
NOTIFIED_KINDS = frozenset(_TITLE_MAP)


@dataclass(slots=True)
class NotificationTarget:
    type: str
    url: str
    enabled: bool = True

    @classmethod
    def from_dict(cls, data: dict) -> "NotificationTarget":
        return cls(
            type=str(data.get("type", "webhook")),
            url=str(data.get("url", "")).strip(),
            enabled=bool(data.get("enabled", True)),
        )


def load_targets(conn: sqlite3.Connection) -> list[NotificationTarget]:
    row = conn.execute("SELECT config_json FROM settings WHERE rowid = 1").fetchone()
    if row is None or not row["config_json"]:
        return []
    try:
        data = json.loads(row["config_json"])
    except (ValueError, TypeError):
        return []
    raw = data.get("notifications", {}).get("targets", [])
    if not isinstance(raw, list):
        return []
    targets = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        target = NotificationTarget.from_dict(entry)
        if target.url and target.enabled:
            targets.append(target)
    return targets


def build_message(kind: str, project_id: str | None, payload: dict) -> tuple[str, str] | None:
    """(title, body) for an event; None = not worth notifying."""
    if kind not in _TITLE_MAP:
        return None
    title = _TITLE_MAP[kind]
    name = payload.get("title") or project_id or "?"
    if kind == "challenge.flag_recorded":
        body = f"{name}\nflag: {payload.get('flag', '?')}\n结果: {payload.get('result', '?')}"
    elif kind == "platform.submitted":
        ok = bool(payload.get("ok"))
        body = f"{name}\n平台提交{'成功' if ok else '失败'}: {payload.get('detail', '')}"
    elif kind == "project.stagnant":
        body = f"{name}\n已 {payload.get('minutes_idle', '?')} 分钟无进展，剩余未认领意图 {payload.get('open_intents', '?')} 个"
    elif kind == "project.budget_exceeded":
        body = (
            f"{name}\n触发预算熔断（{payload.get('reason', '?')}）并已自动暂停\n"
            f"累计费用: ${payload.get('cost_usd', 0)} / 意图数: {payload.get('intent_count', 0)}"
        )
    elif kind == "worker.failing":
        outcomes = " → ".join(str(o) for o in payload.get("outcomes", []))
        body = (
            f"worker: {payload.get('worker', '?')}\n"
            f"连续 {payload.get('streak', '?')} 次任务失败: {outcomes}\n"
            f"项目: {name}\n多半是配置/网关/key 的系统性故障，需要人工介入。"
        )
    elif kind == "worker.quota_error":
        body = (
            f"worker: {payload.get('worker', '?')}\n"
            f"HTTP {payload.get('status', '?')}（欠费或 key 失效）\n"
            f"已隔离 {payload.get('isolation_seconds', '?')} 秒，充值/换 key 前不会再派活给它。"
        )
    elif kind == "infra.failing":
        body = str(payload.get("detail", "调度环境异常，需要人工检查。"))[:400]
    else:  # project.completed
        body = f"{name}\n{payload.get('description', '')}"[:500]
    return title, body


def send(target: NotificationTarget, title: str, body: str) -> bool:
    """Fire one notification; returns success. Never raises."""
    try:
        if target.type == "ntfy":
            response = requests.post(
                target.url, data=body.encode("utf-8"),
                headers={"Title": title.encode("utf-8"), "Tags": "triangular_flag_on_post"},
                timeout=REQUEST_TIMEOUT,
            )
        elif target.type == "bark":
            from urllib.parse import quote

            # safe=""：flag/标题常含 "/"，默认 safe="/" 会把它变成路径段导致 Bark 解析错位。
            response = requests.get(
                f"{target.url.rstrip('/')}/{quote(title, safe='')}/{quote(body[:180], safe='')}",
                timeout=REQUEST_TIMEOUT,
            )
        elif target.type in ("wecom", "dingtalk"):
            response = requests.post(
                target.url,
                json={"msgtype": "text", "text": {"content": f"{title}\n{body}"}},
                timeout=REQUEST_TIMEOUT,
            )
        elif target.type == "feishu":
            response = requests.post(
                target.url,
                json={"msg_type": "text", "content": {"text": f"{title}\n{body}"}},
                timeout=REQUEST_TIMEOUT,
            )
        elif target.type == "discord":
            response = requests.post(
                target.url,
                json={"content": f"**{title}**\n{body}"},
                timeout=REQUEST_TIMEOUT,
            )
        else:  # webhook
            response = requests.post(
                target.url,
                json={"title": title, "body": body},
                timeout=REQUEST_TIMEOUT,
            )
        ok = 200 <= response.status_code < 300
        if not ok:
            LOG.warning("notify %s %s failed: %s %s", target.type, target.url, response.status_code, response.text[:200])
        return ok
    except Exception as exc:
        LOG.warning("notify %s %s error: %s", target.type, target.url, exc)
        return False


def test_target(target: NotificationTarget) -> dict:
    """Send a test message; used by the /settings UI button."""
    ok = send(target, "Zorvyn CTF 测试", "这是一条测试通知，收到即配置成功。")
    return {"ok": ok}


_NOTIFY_CURSOR_COUNTER = "notify_last_event_id"


def _latest_notified_event_id(conn: sqlite3.Connection) -> int:
    """Cursor for the notify loop: scan only events newer than the last sweep.

    存 counters 表（notify_last_event_id）——不与 watchdog 配置共用 config_json：
    游标每 10 分钟写一次、配置偶尔由 UI 写，两处「读-改-写」同一 JSON 串会
    互相覆盖（游标回退→重复推送 / 用户配置被静默回滚）。counters 是单行
    UPDATE，天然原子。
    """
    row = conn.execute(
        "SELECT value FROM counters WHERE name = ?", (_NOTIFY_CURSOR_COUNTER,)
    ).fetchone()
    if row is None:
        return 0
    return int(row["value"]) if row["value"] >= 0 else 0


def _save_notified_event_id(conn: sqlite3.Connection, event_id: int) -> None:
    conn.execute(
        "INSERT INTO counters (name, value) VALUES (?, ?) "
        "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
        (_NOTIFY_CURSOR_COUNTER, event_id),
    )


def sweep_and_notify_detached() -> int:
    """无长事务版本：短连接读待发事件 → 释放 SQLite 后发 HTTP → 短连接推进游标。"""
    from zorvyn.server import db

    with db.get_conn() as conn:
        targets = load_targets(conn)
        if not targets:
            return 0
        cursor = _latest_notified_event_id(conn)
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, kind, project_id, payload FROM events WHERE id > ? AND kind IN "
                "('%s') ORDER BY id" % "','".join(sorted(NOTIFIED_KINDS)),
                (cursor,),
            ).fetchall()
        ]
    sent, latest_id = _deliver_rows(targets, rows, cursor)
    if latest_id > cursor:
        with db.get_conn() as conn:
            _save_notified_event_id(conn, latest_id)
    return sent


def _deliver_rows(targets: list[NotifyTarget], rows: list, cursor: int) -> tuple[int, int]:
    sent = 0
    latest_id = cursor
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except (ValueError, TypeError):
            payload = {}
        message = build_message(row["kind"], row["project_id"], payload)
        if message is None:
            # 不可通知（如 payload 缺字段）也前移：同一行下轮结果相同，重试无意义。
            latest_id = row["id"]
            continue
        title, body = message
        delivered = True
        for target in targets:
            if send(target, title, body):
                sent += 1
            else:
                delivered = False
                break
        if not delivered:
            LOG.warning(
                "notify sweep stopped at event %s (%s); will retry next sweep",
                row["id"], row["kind"],
            )
            break
        latest_id = row["id"]
    return sent, latest_id


def sweep_and_notify(conn: sqlite3.Connection) -> int:
    """Send notifications for new notifiable events; returns sent count.

    保留单连接签名供单测调用；生产看门狗调用 sweep_and_notify_detached() 避免持锁发 HTTP。
    """
    targets = load_targets(conn)
    if not targets:
        return 0
    cursor = _latest_notified_event_id(conn)
    rows = conn.execute(
        "SELECT id, kind, project_id, payload FROM events WHERE id > ? AND kind IN "
        "('%s') ORDER BY id" % "','".join(sorted(NOTIFIED_KINDS)),
        (cursor,),
    ).fetchall()
    sent, latest_id = _deliver_rows(targets, rows, cursor)
    if latest_id > cursor:
        _save_notified_event_id(conn, latest_id)
        conn.commit()
    return sent
