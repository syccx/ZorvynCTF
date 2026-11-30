from fastapi import APIRouter
from pydantic import BaseModel

from zorvyn.server import notify
from zorvyn.server.db import get_conn
from zorvyn.server.models import Settings
from zorvyn.server.stagnation import StagnationSettings

import json
import logging

router = APIRouter(tags=["settings"])

LOG = logging.getLogger("zorvyn.server.settings")


def _read_config_json(conn) -> dict:
    row = conn.execute("SELECT config_json FROM settings WHERE rowid = 1").fetchone()
    if row is None or not row["config_json"]:
        return {}
    try:
        data = json.loads(row["config_json"])
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


@router.get("/settings", response_model=Settings)
def get_settings():
    with get_conn() as conn:
        row = conn.execute("SELECT intent_timeout, reason_timeout FROM settings WHERE rowid = 1").fetchone()
        return Settings(intent_timeout=row["intent_timeout"], reason_timeout=row["reason_timeout"])


@router.put("/settings", response_model=Settings)
def update_settings(body: Settings):
    with get_conn() as conn:
        conn.execute(
            "UPDATE settings SET intent_timeout = ?, reason_timeout = ? WHERE rowid = 1",
            (body.intent_timeout, body.reason_timeout),
        )
        return body


# --------------------------------------------------------------------- M7 watchdog config

@router.get("/settings/watchdog")
def get_watchdog_settings():
    """停滞检测 + 通知渠道配置（含每个渠道的脱敏 URL 展示）。"""
    with get_conn() as conn:
        data = _read_config_json(conn)
    stagnation = StagnationSettings.from_config_dict(data)
    raw_targets = data.get("notifications", {}).get("targets", [])
    return {
        "stagnation": {
            "enabled": stagnation.enabled,
            "no_progress_minutes": stagnation.no_progress_minutes,
            "inject_hint": stagnation.inject_hint,
            "max_cost_usd_per_challenge": stagnation.max_cost_usd_per_challenge,
            "max_intents_per_challenge": stagnation.max_intents_per_challenge,
        },
        "notifications": {"targets": raw_targets if isinstance(raw_targets, list) else []},
    }


class WatchdogUpdateRequest(BaseModel):
    stagnation: dict | None = None
    notifications: dict | None = None


@router.put("/settings/watchdog")
def update_watchdog_settings(body: WatchdogUpdateRequest):
    """整体覆盖 stagnation / notifications 两个配置节（UI 发全量，避免半更新语义）。

    notify 游标存 counters 表，不再随 config_json 走——这里覆盖 notifications
    节不会影响游标，天然无「配置覆盖丢游标」问题。
    """
    with get_conn() as conn:
        data = _read_config_json(conn)
        if body.stagnation is not None:
            data["stagnation"] = body.stagnation
        if body.notifications is not None:
            data["notifications"] = dict(body.notifications)
        conn.execute(
            "UPDATE settings SET config_json = ? WHERE rowid = 1",
            (json.dumps(data, ensure_ascii=False),),
        )
    return get_watchdog_settings()


class NotifyTestRequest(BaseModel):
    type: str
    url: str


@router.post("/settings/watchdog/test")
def test_notification(body: NotifyTestRequest):
    """向单个渠道发送测试消息。"""
    target = notify.NotificationTarget(type=body.type, url=body.url, enabled=True)
    return notify.test_target(target)
