from fastapi import APIRouter
from pydantic import BaseModel

from cairn.server import notify
from cairn.server.db import get_conn
from cairn.server.models import Settings
from cairn.server.stagnation import StagnationSettings

import json
import logging

router = APIRouter(tags=["settings"])

LOG = logging.getLogger("cairn.server.settings")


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
        },
        "notifications": {"targets": raw_targets if isinstance(raw_targets, list) else []},
    }


class WatchdogUpdateRequest(BaseModel):
    stagnation: dict | None = None
    notifications: dict | None = None


@router.put("/settings/watchdog")
def update_watchdog_settings(body: WatchdogUpdateRequest):
    """整体覆盖 stagnation / notifications 两个配置节（UI 发全量，避免半更新语义）。"""
    with get_conn() as conn:
        data = _read_config_json(conn)
        if body.stagnation is not None:
            data["stagnation"] = body.stagnation
        if body.notifications is not None:
            # last_event_id 游标不随配置覆盖丢失
            cursor = data.get("notifications", {}).get("last_event_id", 0)
            merged = dict(body.notifications)
            if "last_event_id" not in merged:
                merged["last_event_id"] = cursor
            data["notifications"] = merged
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
