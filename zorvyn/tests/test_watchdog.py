"""M7 停滞检测 + 通知：判定逻辑、Hint 注入、去重解除、通知 sweep、配置 API。"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient
import pytest

from zorvyn.server import db, notify, stagnation
from zorvyn.server.app import app
from zorvyn.server.services import record_event, utcnow


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def _seed_project(conn, project_id: str = "proj_001", status: str = "active") -> None:
    conn.execute(
        "INSERT INTO projects (id, title, status, bootstrap_enabled, created_at) VALUES (?, ?, ?, 1, ?)",
        (project_id, "Stuck Challenge", status, "2026-01-01T00:00:00Z"),
    )


def _open_intent(conn, project_id: str, intent_id: str = "i001", worker: str | None = None) -> None:
    conn.execute(
        "INSERT INTO intents (id, project_id, description, creator, worker, created_at) "
        "VALUES (?, ?, 'probe', 'reasoner', ?, '2026-01-01T00:00:00Z')",
        (intent_id, project_id, worker),
    )


def _old_progress(conn, project_id: str, hours_ago: int = 5) -> None:
    """把一条 intent.concluded 事件的时间戳拨到 hours_ago 小时前（模拟长期无进展）。"""
    from datetime import datetime, timedelta, timezone

    old = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO events (project_id, kind, payload, created_at) VALUES (?, 'intent.concluded', '{}', ?)",
        (project_id, old),
    )


def _set_stagnation_config(minutes: int = 120, **overrides) -> dict:
    return {
        "enabled": overrides.get("enabled", True),
        "no_progress_minutes": minutes,
        "inject_hint": overrides.get("inject_hint", True),
    }


def _apply_config(conn, stagnation_cfg: dict) -> None:
    conn.execute(
        "UPDATE settings SET config_json = ? WHERE rowid = 1",
        (json.dumps({"stagnation": stagnation_cfg}),),
    )


# --------------------------------------------------------------------- 判定

def test_finds_stagnant_project_with_open_intents(tmp_path) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        _open_intent(conn, "proj_001")
        _old_progress(conn, "proj_001", hours_ago=5)
        found = stagnation.find_stagnant_projects(
            conn, stagnation.StagnationSettings(no_progress_minutes=120)
        )
    assert len(found) == 1
    assert found[0]["project_id"] == "proj_001"
    assert found[0]["minutes_idle"] >= 290  # 5h = 300min，留余量


def test_recent_progress_not_stagnant(tmp_path) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        _open_intent(conn, "proj_001")
        _old_progress(conn, "proj_001", hours_ago=1)  # 1h 前有进展 < 2h 阈值
        found = stagnation.find_stagnant_projects(
            conn, stagnation.StagnationSettings(no_progress_minutes=120)
        )
    assert found == []


def test_project_without_open_intents_not_stagnant(tmp_path) -> None:
    """全部意图已收尾、无未认领探索 = 卡调度，不算思路停滞。"""
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        _open_intent(conn, "proj_001", worker="some-worker")  # 已认领
        _old_progress(conn, "proj_001", hours_ago=5)
        found = stagnation.find_stagnant_projects(
            conn, stagnation.StagnationSettings(no_progress_minutes=120)
        )
    assert found == []


def test_hint_created_counts_as_progress(tmp_path) -> None:
    """人刚注入过 hint → 视为有人介入，不告警。"""
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        _open_intent(conn, "proj_001")
        _old_progress(conn, "proj_001", hours_ago=5)
        from datetime import datetime, timedelta, timezone

        recent = (datetime.now(timezone.utc) - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute(
            "INSERT INTO events (project_id, kind, payload, created_at) VALUES (?, 'hint.created', '{}', ?)",
            ("proj_001", recent),
        )
        found = stagnation.find_stagnant_projects(
            conn, stagnation.StagnationSettings(no_progress_minutes=120)
        )
    assert found == []


# --------------------------------------------------------------------- 处置

def test_handle_injects_watchdog_hint_and_event(tmp_path) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        _open_intent(conn, "proj_001")
        _old_progress(conn, "proj_001", hours_ago=5)
        _apply_config(conn, _set_stagnation_config(minutes=120))
        alerted = stagnation.handle_stagnant_projects(
            conn, stagnation.StagnationSettings(no_progress_minutes=120)
        )
        conn.commit()

    assert len(alerted) == 1
    with db.get_conn() as conn:
        hints = conn.execute(
            "SELECT content, creator FROM hints WHERE project_id = 'proj_001' AND creator = ?",
            (stagnation.WATCHDOG_CREATOR,),
        ).fetchall()
        assert len(hints) == 1
        assert "换一个尚未尝试的攻击面" in hints[0]["content"]
        events = conn.execute(
            "SELECT kind FROM events WHERE project_id = 'proj_001' AND kind = 'project.stagnant'"
        ).fetchall()
        assert len(events) == 1


def test_no_duplicate_alert_within_same_stagnation_period(tmp_path) -> None:
    """同停滞期内二次扫描不再告警（hint.created 是进展信号，已解除）。"""
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        _open_intent(conn, "proj_001")
        _old_progress(conn, "proj_001", hours_ago=5)
        settings = stagnation.StagnationSettings(no_progress_minutes=120)
        first = stagnation.handle_stagnant_projects(conn, settings)
        # 注入的 hint 事件本身就是进展信号 → 第二轮直接不再视为停滞
        second = stagnation.handle_stagnant_projects(conn, settings)
        conn.commit()
    assert len(first) == 1
    assert second == []


def test_disabled_settings_skip_everything(tmp_path) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        _open_intent(conn, "proj_001")
        _old_progress(conn, "proj_001", hours_ago=5)
        alerted = stagnation.handle_stagnant_projects(
            conn, stagnation.StagnationSettings(enabled=False)
        )
        conn.commit()
    assert alerted == []
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM hints").fetchone()["n"] == 0


# --------------------------------------------------------------------- 通知

def test_build_message_covers_notified_kinds() -> None:
    assert notify.build_message("project.stagnant", "proj_001", {"title": "T", "minutes_idle": 130}) is not None
    assert notify.build_message("hint.created", None, {}) is None  # kind 不在推送清单
    title, body = notify.build_message(
        "challenge.flag_recorded", "proj_001", {"flag": "flag{x}", "result": "correct", "title": "Puzzle"}
    )
    assert "Flag" in title and "flag{x}" in body and "correct" in body


def test_sweep_sends_and_advances_cursor(tmp_path, monkeypatch) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(notify, "send", lambda target, title, body: sent.append((target.type, title, body)) or True)

    with db.get_conn() as conn:
        conn.execute(
            "UPDATE settings SET config_json = ? WHERE rowid = 1",
            (json.dumps({"notifications": {"targets": [{"type": "webhook", "url": "http://hook.invalid"}]}}),),
        )
        conn.execute(
            "INSERT INTO projects (id, title, status, bootstrap_enabled, created_at) VALUES ('proj_001', 'T', 'active', 1, '2026-01-01T00:00:00Z')"
        )
        record_event(conn, "project.stagnant", project_id="proj_001", payload={"title": "T", "minutes_idle": 130, "open_intents": 1})
        record_event(conn, "hint.created", project_id="proj_001", payload={"hint_id": "h1"})  # 非通知 kind
        record_event(conn, "project.completed", project_id="proj_001", payload={"title": "T", "description": "done"})
        conn.commit()

    with db.get_conn() as conn:
        sent_count = notify.sweep_and_notify(conn)

    assert sent_count == 2  # stagnant + completed，各一个目标
    assert [title for _, title, _ in sent] == ["🐌 项目停滞", "✅ 题目结题"]

    # 游标推进：再 sweep 不重发
    with db.get_conn() as conn:
        assert notify.sweep_and_notify(conn) == 0


def test_sweep_skips_when_no_targets(tmp_path) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        assert notify.sweep_and_notify(conn) == 0


# --------------------------------------------------------------------- API

def test_watchdog_settings_api_roundtrip(client: TestClient) -> None:
    body = {
        "stagnation": {"enabled": True, "no_progress_minutes": 90, "inject_hint": False},
        "notifications": {"targets": [{"type": "ntfy", "url": "https://ntfy.sh/my-ctf", "enabled": True}]},
    }
    response = client.put("/settings/watchdog", json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["stagnation"]["no_progress_minutes"] == 90
    assert data["stagnation"]["inject_hint"] is False
    assert data["notifications"]["targets"][0]["type"] == "ntfy"

    # StagnationSettings 能从同一配置读出
    with db.get_conn() as conn:
        row = conn.execute("SELECT config_json FROM settings WHERE rowid = 1").fetchone()
        settings = stagnation.StagnationSettings.from_config_row(row)
    assert settings.no_progress_minutes == 90
    assert settings.inject_hint is False


def test_watchdog_config_update_preserves_cursor(client: TestClient) -> None:
    client.put(
        "/settings/watchdog",
        json={"notifications": {"targets": [{"type": "ntfy", "url": "https://ntfy.sh/x", "enabled": True}]}},
    )
    # 游标存 counters 表（不与配置共用 config_json）：预置一个游标值
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO counters (name, value) VALUES ('notify_last_event_id', 42) "
            "ON CONFLICT(name) DO UPDATE SET value = 42"
        )
        conn.commit()
    # 更新通知配置 → 游标不受影响（counters 独立存储，配置覆盖碰不到它）
    response = client.put(
        "/settings/watchdog",
        json={"notifications": {"targets": []}},
    )
    assert response.status_code == 200
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT value FROM counters WHERE name = 'notify_last_event_id'"
        ).fetchone()
    assert row is not None and row["value"] == 42
    # 配置里的 notifications 节不应再出现游标字段
    with db.get_conn() as conn:
        data = json.loads(conn.execute("SELECT config_json FROM settings WHERE rowid = 1").fetchone()["config_json"])
    assert "last_event_id" not in data.get("notifications", {})


# ----------------------------------------------------------- worker 连续失败告警

def _seed_task_event(conn, worker: str, outcome: str, project_id: str = "proj_001",
                     task_type: str = "bootstrap") -> None:
    record_event(
        conn,
        "task.finished",
        project_id=project_id,
        payload={"task_type": task_type, "worker": worker, "outcome": outcome},
    )


def test_find_failing_workers_triggers_on_streak(tmp_path) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        for _ in range(3):
            _seed_task_event(conn, "FHL", "failed")
        found = stagnation.find_failing_workers(conn)
    assert len(found) == 1
    assert found[0]["worker"] == "FHL"
    assert found[0]["outcomes"] == ["failed", "failed", "failed"]


def test_find_failing_workers_broken_streak_is_silent(tmp_path) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        _seed_task_event(conn, "FHL", "failed")
        _seed_task_event(conn, "FHL", "failed")
        _seed_task_event(conn, "FHL", "success")  # 断流
        _seed_task_event(conn, "FHL", "failed")
        assert stagnation.find_failing_workers(conn) == []
        # cancelled 也算断流（人工介入信号）
        _seed_task_event(conn, "FHL", "cancelled")
        assert stagnation.find_failing_workers(conn) == []


def test_find_failing_workers_dedup_until_success(tmp_path) -> None:
    """同一故障期只告警一次：告警后再扫不重发；任务成功后恢复。"""
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        for _ in range(3):
            _seed_task_event(conn, "FHL", "failed")
        first = stagnation.find_failing_workers(conn)
        assert len(first) == 1
        record_event(conn, "worker.failing", project_id="proj_001", payload=first[0])
        conn.commit()
        # 继续失败 → 不重发
        _seed_task_event(conn, "FHL", "failed")
        assert stagnation.find_failing_workers(conn) == []
        # 任务成功（人工修复）→ 解除，之后若再连续失败可再次告警
        _seed_task_event(conn, "FHL", "success")
        assert stagnation.find_failing_workers(conn) == []
        for _ in range(3):
            _seed_task_event(conn, "FHL", "failed")
        assert len(stagnation.find_failing_workers(conn)) == 1


def test_find_failing_workers_ignores_other_workers(tmp_path) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        _seed_project(conn)
        _seed_task_event(conn, "FHL", "failed")
        _seed_task_event(conn, "FHL", "failed")
        _seed_task_event(conn, "deepseek", "failed")  # 另一 worker 的失败不构成 FHL streak
        assert stagnation.find_failing_workers(conn) == []


def test_worker_failing_is_registered_for_notification(tmp_path) -> None:
    db._db_path = None
    db.configure(tmp_path / "zorvyn.db")
    assert "worker.failing" in notify.NOTIFIED_KINDS
    with db.get_conn() as conn:
        message = notify.build_message(
            "worker.failing",
            "proj_001",
            {"worker": "FHL", "streak": 3, "outcomes": ["failed", "failed", "failed"]},
        )
    assert message is not None
    title, body = message
    assert "Worker" in title
    assert "FHL" in body and "failed" in body


# ----------------------------------------------------------- 新增通知 kind

def test_build_message_covers_infra_and_quota_kinds() -> None:
    """infra.failing / worker.quota_error 可通知（daemon 掉线 24h 无人知晓的教训）。"""
    assert notify.build_message(
        "infra.failing", None, {"detail": "docker daemon 不可达"}
    ) == ("🧨 基础设施故障", "docker daemon 不可达")
    title, body = notify.build_message(
        "worker.quota_error", "proj_001",
        {"worker": "deepseek", "status": "402", "isolation_seconds": 1800},
    )
    assert title == "💸 Worker 欠费/鉴权失效"
    assert "deepseek" in body and "402" in body
