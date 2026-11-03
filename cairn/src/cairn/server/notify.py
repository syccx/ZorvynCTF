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

LOG = logging.getLogger("cairn.server.notify")

REQUEST_TIMEOUT = (5, 15)

# 哪些事件要推送。题目解出/平台提交失败/停滞是用户明确关心的三件事。
NOTIFIED_KINDS = frozenset(
    {
        "challenge.flag_recorded",  # flag 被记录（payload.result 区分 correct/wrong/pending）
        "platform.submitted",       # 平台回传结果
        "project.stagnant",         # 停滞告警
        "project.completed",        # 题目结题
    }
)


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
    title_map = {
        "challenge.flag_recorded": "🚩 Flag 记录",
        "platform.submitted": "📤 平台提交",
        "project.stagnant": "🐌 项目停滞",
        "project.completed": "✅ 题目结题",
    }
    if kind not in title_map:
        return None
    title = title_map[kind]
    name = payload.get("title") or project_id or "?"
    if kind == "challenge.flag_recorded":
        body = f"{name}\nflag: {payload.get('flag', '?')}\n结果: {payload.get('result', '?')}"
    elif kind == "platform.submitted":
        ok = bool(payload.get("ok"))
        body = f"{name}\n平台提交{'成功' if ok else '失败'}: {payload.get('detail', '')}"
    elif kind == "project.stagnant":
        body = f"{name}\n已 {payload.get('minutes_idle', '?')} 分钟无进展，剩余未认领意图 {payload.get('open_intents', '?')} 个"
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
        elif target.type == "wecom":
            response = requests.post(
                target.url,
                json={"msgtype": "text", "text": {"content": f"{title}\n{body}"}},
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
    ok = send(target, "CairnCTF 测试", "这是一条测试通知，收到即配置成功。")
    return {"ok": ok}


def _latest_notified_event_id(conn: sqlite3.Connection) -> int:
    """Cursor for the notify loop: scan only events newer than the last sweep.

    存在 settings.config_json.notifications.last_event_id，与目标配置同处落库。
    """
    row = conn.execute("SELECT config_json FROM settings WHERE rowid = 1").fetchone()
    if row is None or not row["config_json"]:
        return 0
    try:
        data = json.loads(row["config_json"])
    except (ValueError, TypeError):
        return 0
    value = data.get("notifications", {}).get("last_event_id", 0)
    return int(value) if isinstance(value, int) and value >= 0 else 0


def _save_notified_event_id(conn: sqlite3.Connection, event_id: int) -> None:
    row = conn.execute("SELECT config_json FROM settings WHERE rowid = 1").fetchone()
    data: dict = {}
    if row is not None and row["config_json"]:
        try:
            data = json.loads(row["config_json"])
        except (ValueError, TypeError):
            data = {}
    data.setdefault("notifications", {})["last_event_id"] = event_id
    conn.execute(
        "UPDATE settings SET config_json = ? WHERE rowid = 1",
        (json.dumps(data, ensure_ascii=False),),
    )


def sweep_and_notify(conn: sqlite3.Connection) -> int:
    """Send notifications for new notifiable events; returns sent count.

    在看门狗线程里调用（拿的是普通连接，自行 commit）。游标与配置同表存储，
    保证重启后不重发、不漏发。

    游标语义：只前移到「所有目标都发送成功」的事件为止——某个目标失败即停止，
    剩余事件（含失败那条）留给下一轮 sweep。绝不跳过失败事件继续推进，
    否则渠道短暂宕机窗口内的通知会被永久标记已发。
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
    if latest_id > cursor:
        _save_notified_event_id(conn, latest_id)
        conn.commit()
    return sent
