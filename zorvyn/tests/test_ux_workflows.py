"""Regression tests for UX & workflow enhancements."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from zorvyn.dispatcher.scheduler.loop import DispatcherLoop
from zorvyn.server import db, kb_bridge
from zorvyn.server.app import app
from zorvyn.server.models import ProjectSummary


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def _setup_bound_challenge(client: TestClient, title: str = "Web-1") -> tuple[str, str, str]:
    comp = client.post("/competitions", json={"name": "UX Cup"}).json()
    cid = comp["id"]
    client.put(
        f"/competitions/{cid}/platform",
        json={
            "platform": "ctfd",
            "base_url": "https://ctf.example.com",
            "token": "tok-123",
            "auto_submit": False,
        },
    )
    ch = client.post(
        "/challenges",
        json={"competition_id": cid, "title": title, "category": "web"},
    ).json()
    with db.get_conn() as conn:
        conn.execute(
            "UPDATE challenges SET platform_remote_id = ? WHERE id = ?",
            ("42", ch["id"]),
        )
    return cid, ch["id"], ch["project_id"]


def test_platform_submit_syncs_correct_and_completes_project(
    client: TestClient, monkeypatch
) -> None:
    from zorvyn.server.routers import ctf as ctf_router

    _, ch_id, proj_id = _setup_bound_challenge(client)
    monkeypatch.setattr(
        ctf_router,
        "submit_flag",
        lambda *args: {"ok": True, "status": "correct", "detail": "Correct!"},
    )

    resp = client.post(
        f"/challenges/{ch_id}/platform/submit",
        json={"flag": "flag{platform_ok}"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["synced_result"] == "correct"

    ch = client.get(f"/challenges/{ch_id}").json()
    assert ch["status"] == "solved"
    assert ch["flag"] == "flag{platform_ok}"

    proj = client.get(f"/projects/{proj_id}").json()
    assert proj["project"]["status"] == "completed"

    flags = client.get(f"/challenges/{ch_id}/flags").json()
    assert len(flags) == 1
    assert flags[0]["source"] == "platform"
    assert flags[0]["result"] == "correct"


def test_platform_submit_syncs_incorrect_injects_hint_and_reopens_project(
    client: TestClient, monkeypatch
) -> None:
    from zorvyn.server.routers import ctf as ctf_router

    _, ch_id, proj_id = _setup_bound_challenge(client, title="Decoy-1")
    # Simulate agent completing the project prematurely with a decoy flag
    comp_resp = client.post(
        f"/projects/{proj_id}/complete",
        json={"from": ["origin"], "description": "Found decoy flag", "worker": "w1"},
    )
    assert comp_resp.status_code == 200, comp_resp.text
    assert client.get(f"/projects/{proj_id}").json()["project"]["status"] == "completed"

    monkeypatch.setattr(
        ctf_router,
        "submit_flag",
        lambda *args: {"ok": False, "status": "incorrect", "detail": "Wrong flag"},
    )

    resp = client.post(
        f"/challenges/{ch_id}/platform/submit",
        json={"flag": "flag{decoy}"},
    )
    assert resp.status_code == 200
    assert resp.json()["synced_result"] == "wrong"

    # Project should be reopened and a system decoy hint injected
    proj = client.get(f"/projects/{proj_id}").json()
    assert proj["project"]["status"] == "active"
    assert any("flag{decoy}" in h["content"] for h in proj["hints"])

    flags = client.get(f"/challenges/{ch_id}/flags").json()
    assert len(flags) == 1
    assert flags[0]["result"] == "wrong"
    assert flags[0]["source"] == "platform"


def test_platform_submit_error_or_ratelimited_does_not_record_wrong_flag(
    client: TestClient, monkeypatch
) -> None:
    from zorvyn.server.routers import ctf as ctf_router

    _, ch_id, proj_id = _setup_bound_challenge(client, title="Rate-1")
    for status in ("ratelimited", "error", "unknown"):
        monkeypatch.setattr(
            ctf_router,
            "submit_flag",
            lambda *args, _s=status: {"ok": False, "status": _s, "detail": "try later"},
        )
        resp = client.post(
            f"/challenges/{ch_id}/platform/submit",
            json={"flag": f"flag{{{status}}}"},
        )
        assert resp.status_code == 200
        assert resp.json()["synced_result"] is None

    assert client.get(f"/challenges/{ch_id}/flags").json() == []
    assert client.get(f"/projects/{proj_id}").json()["hints"] == []


def test_create_challenge_paused_priority_ordering_and_bulk_status(
    client: TestClient,
) -> None:
    comp = client.post("/competitions", json={"name": "Priority Cup"}).json()
    cid = comp["id"]

    ch_a = client.post(
        "/challenges",
        json={
            "competition_id": cid,
            "title": "Normal-A",
            "category": "web",
            "initial_status": "stopped",
        },
    ).json()
    assert ch_a["status"] == "paused"
    assert ch_a["priority"] == 0

    ch_b = client.post(
        "/challenges",
        json={
            "competition_id": cid,
            "title": "Pinned-B",
            "category": "pwn",
            "priority": 1,
        },
    ).json()
    assert ch_b["status"] == "running"
    assert ch_b["priority"] == 1

    # Pinned challenge appears first in /challenges
    listed = client.get("/challenges", params={"competition_id": cid}).json()
    assert [c["id"] for c in listed] == [ch_b["id"], ch_a["id"]]

    # Pin ch_a higher than ch_b and verify projects.priority syncs
    updated_a = client.put(f"/challenges/{ch_a['id']}", json={"priority": 5}).json()
    assert updated_a["priority"] == 5
    listed2 = client.get("/challenges", params={"competition_id": cid}).json()
    assert [c["id"] for c in listed2] == [ch_a["id"], ch_b["id"]]

    projects = {p["id"]: p for p in client.get("/projects").json()}
    assert projects[ch_a["project_id"]]["priority"] == 5
    assert projects[ch_b["project_id"]]["priority"] == 1

    # Bulk resume activates only paused unsolved challenges (ch_a)
    res_resume = client.put(
        f"/competitions/{cid}/challenges/status",
        json={"status": "active"},
    )
    assert res_resume.status_code == 200
    assert res_resume.json() == {"updated": 1, "status": "active"}

    # Solve ch_b, then bulk pause should only stop ch_a and keep ch_b solved
    client.post(
        f"/challenges/{ch_b['id']}/flags",
        json={"flag": "flag{b_solved}", "result": "correct"},
    )
    res_pause = client.put(
        f"/competitions/{cid}/challenges/status",
        json={"status": "stopped"},
    )
    assert res_pause.status_code == 200
    assert res_pause.json() == {"updated": 1, "status": "stopped"}
    assert client.get(f"/challenges/{ch_a['id']}").json()["status"] == "paused"
    assert client.get(f"/challenges/{ch_b['id']}").json()["status"] == "solved"


def test_import_from_platform_start_paused_creates_stopped_challenges(
    client: TestClient, monkeypatch
) -> None:
    from zorvyn.server.routers import importer as importer_router

    comp = client.post("/competitions", json={"name": "Import Paused"}).json()
    cid = comp["id"]

    monkeypatch.setattr(
        importer_router,
        "_list_entries",
        lambda base_url, headers, platform: [{"id": 101, "name": "Imported-1"}],
    )
    monkeypatch.setattr(
        importer_router,
        "_draft_from_ctfd",
        lambda base_url, headers, entry: {
            "title": "Imported-1",
            "category": "misc",
            "points": 100,
            "description": "desc",
            "files": [],
        },
    )

    resp = client.post(
        f"/competitions/{cid}/import",
        json={
            "platform": "ctfd",
            "base_url": "https://ctf.example.com",
            "token": "tok-abc",
            "limit": 10,
            "start_paused": True,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported_count"] == 1

    challenges = client.get("/challenges", params={"competition_id": cid}).json()
    assert len(challenges) == 1
    assert challenges[0]["status"] == "paused"


def test_dispatcher_ordered_projects_prioritizes_pinned_projects() -> None:
    def _summary(pid: str, priority: int) -> ProjectSummary:
        return ProjectSummary(
            id=pid,
            title=pid,
            status="active",
            bootstrap_enabled=True,
            created_at="2026-01-01T00:00:00Z",
            priority=priority,
            fact_count=2,
            intent_count=0,
            working_intent_count=0,
            unclaimed_intent_count=0,
            hint_count=0,
        )

    loop = object.__new__(DispatcherLoop)
    loop.project_cursor = 0

    items = [_summary("proj_001", 0), _summary("proj_002", 1), _summary("proj_003", 0), _summary("proj_004", 1)]
    first = [p.id for p in loop._ordered_projects(items)]
    second = [p.id for p in loop._ordered_projects(items)]

    # Pinned tier always comes ahead of unpinned tier, and both tiers rotate fairly
    assert first == ["proj_002", "proj_004", "proj_001", "proj_003"]
    assert second == ["proj_004", "proj_002", "proj_003", "proj_001"]


def test_workers_runtime_reports_active_slots_cooldown_and_failure_streak(
    client: TestClient,
) -> None:
    worker = client.post(
        "/config/workers",
        json={
            "name": "rt-worker",
            "type": "mock",
            "task_types": ["bootstrap", "reason", "explore"],
            "categories": ["web"],
            "max_running": 2,
            "priority": 1,
            "enabled": True,
            "env": {},
        },
    ).json()

    comp = client.post("/competitions", json={"name": "RT Cup"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Active-Ch", "category": "web"},
    ).json()
    proj_id = ch["project_id"]

    # Claim one explore intent and one reason lease for rt-worker
    intent_resp = client.post(
        f"/projects/{proj_id}/intents",
        json={
            "from": ["origin"],
            "description": "scan endpoints",
            "creator": "rt-worker",
            "worker": "rt-worker",
        },
    )
    assert intent_resp.status_code == 201, intent_resp.text

    reason_resp = client.post(
        f"/projects/{proj_id}/reason/claim",
        json={"worker": "rt-worker", "trigger": "bootstrap"},
    )
    assert reason_resp.status_code == 200, reason_resp.text

    # Record quota cooldown and failure streak in dispatcher_retry_state
    future = time.time() + 180.0
    retry_resp = client.put(
        "/dispatcher/retry-state",
        json={
            "entries": [
                {
                    "kind": "worker_quota_error",
                    "key": ["rt-worker"],
                    "count": 1,
                    "retry_after": future,
                },
                {
                    "kind": "failure_streak",
                    "key": ["rt-worker"],
                    "count": 3,
                    "retry_after": 0,
                },
            ]
        },
    )
    assert retry_resp.status_code == 200, retry_resp.text

    runtime = client.get("/config/workers/runtime").json()
    entry = next(item for item in runtime if item["id"] == worker["id"])
    assert entry["running_slots"] == 2
    assert {t["task_type"] for t in entry["active_tasks"]} == {"explore", "reason"}
    assert entry["health"] == "quota_error"
    assert 100 <= entry["cooldown_seconds"] <= 185
    assert entry["failure_streak"] == 3


def test_kb_stats_reflects_real_directory_contents(
    client: TestClient, tmp_path, monkeypatch
) -> None:
    missing = tmp_path / "no-kb"
    monkeypatch.setattr(kb_bridge, "KB_ROOT", missing)
    kb_bridge.reset_cache()

    resp = client.get("/kb/stats")
    assert resp.status_code == 200
    assert resp.json() == {
        "available": False,
        "section_files": 0,
        "wp_count": 0,
        "trap_count": 0,
    }

    kb_dir = tmp_path / "kb"
    (kb_dir / "CTF大赛WP集合" / "articles").mkdir(parents=True)
    (kb_dir / "traps").mkdir(parents=True)
    (kb_dir / "SQL.md").write_text("# SQL\n", encoding="utf-8")
    (kb_dir / "CTF大赛WP集合" / "articles" / "a.md").write_text("---\ntitle: A\n---\n", encoding="utf-8")
    (kb_dir / "CTF大赛WP集合" / "articles" / "b.md").write_text("---\ntitle: B\n---\n", encoding="utf-8")
    (kb_dir / "traps" / "traps.json").write_text(json.dumps([{"id": 1}, {"id": 2}, {"id": 3}]), encoding="utf-8")

    monkeypatch.setattr(kb_bridge, "KB_ROOT", kb_dir)
    kb_bridge.reset_cache()

    resp2 = client.get("/kb/stats")
    assert resp2.status_code == 200
    assert resp2.json() == {
        "available": True,
        "section_files": 1,
        "wp_count": 2,
        "trap_count": 3,
    }


def test_import_from_platform_dedups_and_incrementally_updates(
    client: TestClient, monkeypatch
) -> None:
    from zorvyn.server.routers import importer as importer_router

    comp = client.post("/competitions", json={"name": "Sync Cup"}).json()
    cid = comp["id"]

    state = {"desc": "v1 description", "points": 100}
    monkeypatch.setattr(
        importer_router,
        "_list_entries",
        lambda base_url, headers, platform: [{"id": 501, "name": "Sync-Ch"}],
    )
    monkeypatch.setattr(
        importer_router,
        "_draft_from_ctfd",
        lambda base_url, headers, entry: {
            "title": "Sync-Ch",
            "category": "web",
            "points": state["points"],
            "description": state["desc"],
            "files": [],
        },
    )

    payload = {
        "platform": "ctfd",
        "base_url": "https://ctf.example.com",
        "token": "tok-sync",
        "limit": 10,
        "start_paused": True,
    }
    first = client.post(f"/competitions/{cid}/import", json=payload).json()
    assert first["imported_count"] == 1
    assert first["skipped_count"] == 0

    # Second import with default skip_existing=True skips duplicate
    second = client.post(f"/competitions/{cid}/import", json=payload).json()
    assert second["imported_count"] == 0
    assert second["skipped_count"] == 1
    assert len(client.get("/challenges", params={"competition_id": cid}).json()) == 1

    # Mutate remote challenge and re-import with update_existing=True
    state["desc"] = "v2 updated description"
    state["points"] = 250
    third = client.post(
        f"/competitions/{cid}/import",
        json={**payload, "update_existing": True},
    ).json()
    assert third["imported_count"] == 0
    assert third["updated_count"] == 1
    challenges = client.get("/challenges", params={"competition_id": cid}).json()
    assert len(challenges) == 1
    assert challenges[0]["points"] == 250
    assert challenges[0]["description"] == "v2 updated description"


def test_worker_reset_cooldown_endpoint_and_dispatcher_sync(
    client: TestClient,
) -> None:
    worker = client.post(
        "/config/workers",
        json={
            "name": "cool-worker",
            "type": "mock",
            "task_types": ["bootstrap", "reason", "explore"],
            "categories": [],
            "max_running": 1,
            "priority": 1,
            "enabled": True,
            "env": {},
        },
    ).json()

    future = time.time() + 600.0
    client.put(
        "/dispatcher/retry-state",
        json={
            "entries": [
                {
                    "kind": "worker_quota_error",
                    "key": ["cool-worker"],
                    "count": 1,
                    "retry_after": future,
                },
                {
                    "kind": "failure_streak",
                    "key": ["cool-worker"],
                    "count": 4,
                    "retry_after": 0,
                },
            ]
        },
    )

    reset_resp = client.post(f"/config/workers/{worker['id']}/reset-cooldown")
    assert reset_resp.status_code == 200, reset_resp.text
    assert reset_resp.json()["cleared"] == 2

    runtime = client.get("/config/workers/runtime").json()
    entry = next(item for item in runtime if item["id"] == worker["id"])
    assert entry["health"] == "healthy"
    assert entry["cooldown_seconds"] == 0
    assert entry["failure_streak"] == 0

    # Verify DispatcherLoop picks up the reset from server without restarting
    class _FakeResp:
        ok = True
        data = {"entries": []}

    class _FakeClient:
        def get_retry_state(self):
            return _FakeResp()

    loop = object.__new__(DispatcherLoop)
    loop.client = _FakeClient()
    loop._retry_state_loaded = True
    loop._retry_state_dirty = False
    loop.worker_unhealthy_until = {"cool-worker": future}
    loop.worker_quota_error_until = {"cool-worker": future}
    loop._failure_streaks = {"cool-worker": 4}
    loop.worker_rejected_until = {}
    loop._startup_retry_after = future

    loop._sync_external_cooldown_resets()
    assert loop.worker_unhealthy_until == {}
    assert loop.worker_quota_error_until == {}
    assert loop._failure_streaks == {}
    assert loop._startup_retry_after == 0.0


def test_budget_circuit_breaker_pauses_on_cost_and_intent_limits(
    client: TestClient,
) -> None:
    # Configure cost cap = $1.50 and intent cap = 2
    wd = client.put(
        "/settings/watchdog",
        json={
            "stagnation": {
                "enabled": True,
                "no_progress_minutes": 120,
                "inject_hint": True,
                "max_cost_usd_per_challenge": 1.5,
                "max_intents_per_challenge": 2,
            }
        },
    )
    assert wd.status_code == 200
    assert wd.json()["stagnation"]["max_cost_usd_per_challenge"] == 1.5
    assert wd.json()["stagnation"]["max_intents_per_challenge"] == 2

    comp = client.post("/competitions", json={"name": "Budget Cup"}).json()
    ch_cost = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Expensive-1", "category": "web"},
    ).json()
    # Report usage exceeding $1.50
    ev = client.post(
        "/events",
        json={
            "kind": "task.usage",
            "project_id": ch_cost["project_id"],
            "payload": {"cost_usd": 1.75, "input_tokens": 1000, "output_tokens": 500},
        },
    )
    assert ev.status_code == 201
    assert client.get(f"/challenges/{ch_cost['id']}").json()["status"] == "paused"

    # Second challenge hits max_intents = 2
    ch_int = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Looping-1", "category": "misc"},
    ).json()
    for i in range(2):
        res = client.post(
            f"/projects/{ch_int['project_id']}/intents",
            json={"from": ["origin"], "description": f"try {i}", "creator": "w1"},
        )
        assert res.status_code == 201
    assert client.get(f"/challenges/{ch_int['id']}").json()["status"] == "paused"

    events = client.get("/events", params={"include_kind": "project.budget_exceeded"}).json()
    reasons = {e["project_id"]: e["payload"]["reason"] for e in events}
    assert reasons[ch_cost["project_id"]] == "cost_usd"
    assert reasons[ch_int["project_id"]] == "max_intents"


def test_manual_writeup_edit_persists_and_exports(client: TestClient) -> None:
    comp = client.post("/competitions", json={"name": "WP Cup"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Manual-WP", "category": "crypto"},
    ).json()

    put_resp = client.put(
        f"/challenges/{ch['id']}/writeup",
        json={"mode": "submit", "markdown": "# Solution\n\nRecovered `flag{edited}`."},
    )
    assert put_resp.status_code == 200, put_resp.text
    assert put_resp.json()["generated_by"] == "manual"
    assert "flag{edited}" in put_resp.json()["markdown"]

    get_resp = client.get(f"/challenges/{ch['id']}/writeup", params={"mode": "submit"})
    assert get_resp.status_code == 200
    assert "flag{edited}" in get_resp.json()["markdown"]

    docx_resp = client.get(f"/challenges/{ch['id']}/writeup.docx", params={"mode": "submit"})
    assert docx_resp.status_code == 200
    assert len(docx_resp.content) > 100


def test_bulk_status_with_challenge_ids_filters_precisely(client: TestClient) -> None:
    comp = client.post("/competitions", json={"name": "Filter Bulk"}).json()
    cid = comp["id"]
    ch1 = client.post("/challenges", json={"competition_id": cid, "title": "T1", "category": "web"}).json()
    ch2 = client.post("/challenges", json={"competition_id": cid, "title": "T2", "category": "pwn"}).json()

    resp = client.put(
        f"/competitions/{cid}/challenges/status",
        json={"status": "stopped", "challenge_ids": [ch1["id"]]},
    )
    assert resp.status_code == 200
    assert resp.json() == {"updated": 1, "status": "stopped"}
    assert client.get(f"/challenges/{ch1['id']}").json()["status"] == "paused"
    assert client.get(f"/challenges/{ch2['id']}").json()["status"] == "running"


def test_competition_flag_prefix_filters_candidates_and_annotates_goal(
    client: TestClient,
) -> None:
    comp = client.post(
        "/competitions",
        json={"name": "DAS Cup", "flag_prefix": "DASCTF{"},
    ).json()
    assert comp["flag_prefix"] == "DASCTF{"

    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Prefix-1", "category": "web"},
    ).json()
    proj = client.get(f"/projects/{ch['project_id']}").json()
    goal_fact = next(f for f in proj["facts"] if f["id"] == "goal")
    assert "DASCTF{" in goal_fact["description"]

    # Emit output containing both a generic flag-shaped string and the real DASCTF flag
    client.post(
        "/events",
        json={
            "kind": "task.output",
            "project_id": ch["project_id"],
            "payload": {"text": "debug dict{ignore_me} and real DASCTF{exact_match_123}"},
        },
    )
    cands = client.get(f"/challenges/{ch['id']}/flag-candidates").json()
    assert [c["flag"] for c in cands] == ["DASCTF{exact_match_123}"]

    # Batch endpoint respects competition flag_prefix too
    batch = client.get(
        "/challenges/flag-candidates", params={"competition_id": comp["id"]}
    ).json()
    assert [c["flag"] for c in batch[ch["id"]]] == ["DASCTF{exact_match_123}"]


def test_workspace_local_list_download_and_traversal_block(
    client: TestClient, tmp_path
) -> None:
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    # Configure local execution mode pointing to tmp workspace_root
    cfg = client.get("/config").json()
    update_resp = client.put(
        "/config",
        json={
            "runtime": {**cfg["runtime"], "execution": "local"},
            "tasks": cfg["tasks"],
            "container": None,
            "local": {"workspace_root": str(ws_root)},
            "common_env": cfg["common_env"],
        },
    )
    assert update_resp.status_code == 200, update_resp.text

    comp = client.post("/competitions", json={"name": "WS Cup"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Pwn-WS", "category": "pwn"},
    ).json()
    proj_dir = ws_root / ch["project_id"]
    (proj_dir / "scripts").mkdir(parents=True)
    (proj_dir / "scripts" / "exp.py").write_bytes(b"print('pwned')\n")
    (ws_root / "outside.txt").write_bytes(b"secret")

    listed = client.get(f"/challenges/{ch['id']}/workspace/files")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["available"] is True
    assert body["backend"] == "local"
    assert [f["path"] for f in body["files"]] == ["scripts/exp.py"]

    dl = client.get(
        f"/challenges/{ch['id']}/workspace/download",
        params={"path": "scripts/exp.py"},
    )
    assert dl.status_code == 200
    assert dl.content == b"print('pwned')\n"

    # Path traversal must be rejected
    bad = client.get(
        f"/challenges/{ch['id']}/workspace/download",
        params={"path": "../outside.txt"},
    )
    assert bad.status_code == 400


def test_optional_access_token_guard_and_cookie_login(
    client: TestClient, monkeypatch
) -> None:
    # Unset -> open access
    monkeypatch.delenv("ZORVYN_ACCESS_TOKEN", raising=False)
    assert client.get("/auth/status").json() == {
        "auth_required": False,
        "authenticated": True,
    }
    assert client.get("/competitions").status_code == 200

    # Set token -> protected
    monkeypatch.setenv("ZORVYN_ACCESS_TOKEN", "s3cr3t-team-key")
    assert client.get("/auth/status").json() == {
        "auth_required": True,
        "authenticated": False,
    }
    assert client.get("/competitions").status_code == 401

    # Bearer token works
    assert (
        client.get(
            "/competitions", headers={"Authorization": "Bearer s3cr3t-team-key"}
        ).status_code
        == 200
    )

    # Bad login fails
    assert client.post("/auth/login", json={"token": "wrong"}).status_code == 401

    # Valid login sets HttpOnly cookie and unlocks subsequent requests
    login_resp = client.post("/auth/login", json={"token": "s3cr3t-team-key"})
    assert login_resp.status_code == 200
    assert client.get("/auth/status").json() == {
        "auth_required": True,
        "authenticated": True,
    }
    assert client.get("/competitions").status_code == 200

    # Logout revokes cookie
    assert client.post("/auth/logout").status_code == 200
    assert client.get("/competitions").status_code == 401


def test_default_prompts_keep_required_placeholders() -> None:
    from zorvyn.dispatcher.prompting import load_prompt

    boot = load_prompt("default", "bootstrap.md")
    for slot in ("{origin}", "{goal}", "{hints}", "{techniques_section}", "{kb_section}"):
        assert slot in boot

    reason = load_prompt("default", "reason.md")
    for slot in ("{graph_yaml}", "{fact_ids}", "{open_intents}", "{max_intents}", "{techniques_section}"):
        assert slot in reason

    explore = load_prompt("default", "explore.md")
    for slot in ("{graph_yaml}", "{intent_id}", "{intent_description}", "{techniques_section}", "{kb_section}"):
        assert slot in explore


def test_benchmark_summary_and_markdown_report() -> None:
    import importlib.util
    from pathlib import Path

    script_path = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_ctf.py"
    spec = importlib.util.spec_from_file_location("benchmark_ctf", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    entries = [
        {"title": "Web-1", "category": "web", "solved": True, "solve_seconds": 42.5, "intent_count": 3, "cost_usd": 0.25, "total_tokens": 5000},
        {"title": "Cry-1", "category": "crypto", "solved": False, "solve_seconds": None, "budget_exceeded": True, "intent_count": 12, "cost_usd": 1.5, "total_tokens": 20000},
        {"title": "Pwn-1", "category": "pwn", "solved": False, "solve_seconds": None, "stagnant": True, "intent_count": 5, "cost_usd": 0.4, "total_tokens": 8000},
    ]
    summary = mod.summarize_benchmark_results(entries)
    assert summary["solved"] == 1
    assert summary["total"] == 3
    assert summary["solve_rate"] == 33.3
    assert summary["avg_solve_seconds"] == 42.5
    assert summary["total_cost_usd"] == 2.15
    assert summary["failure_reasons"] == {"budget_exceeded": 1, "stagnant": 1}

    md = mod.format_markdown_report(summary, entries)
    assert "# ZorvynCTF Benchmark Report" in md
    assert "budget_exceeded" in md
    assert "Web-1" in md


def test_ctf_recon_and_decompile_scripts_smoke(tmp_path) -> None:
    import subprocess
    import sys
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    recon_script = repo_root / "container" / "bin" / "ctf-recon"
    decompile_script = repo_root / "container" / "bin" / "ctf-decompile"

    sample = tmp_path / "note.txt"
    sample.write_text("hello flag{recon_smoke_123}\n", encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(recon_script), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert "note.txt" in proc.stdout

    # Syntax / usage smoke check on ctf-decompile
    proc2 = subprocess.run(
        [sys.executable, str(decompile_script)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc2.returncode == 2
    assert "Usage:" in proc2.stderr


def test_oob_section_renders_from_common_env() -> None:
    from zorvyn.dispatcher.prompting import oob_section

    assert oob_section(None) == ""
    assert oob_section({}) == ""
    block = oob_section(
        {
            "ZORVYN_OOB_HOST": "1.2.3.4:4444",
            "ZORVYN_OOB_HTTP_URL": "https://abc.oast.fun",
            "ZORVYN_OOB_DNS_DOMAIN": "abc.dnslog.cn",
        }
    )
    assert "1.2.3.4:4444" in block
    assert "https://abc.oast.fun" in block
    assert "abc.dnslog.cn" in block
    assert "OOB / Callback Infrastructure" in block


def test_cross_model_rotation_avoids_previous_worker_when_stalled() -> None:
    from zorvyn.dispatcher.config import WorkerConfig
    from zorvyn.dispatcher.scheduler.worker_select import choose_worker

    w1 = WorkerConfig(
        name="claude-primary",
        type="mock",
        task_types=["reason", "explore"],
        max_running=2,
        priority=1,
    )
    w2 = WorkerConfig(
        name="deepseek-alt",
        type="mock",
        task_types=["reason", "explore"],
        max_running=2,
        priority=2,
    )
    # Normal: priority 1 wins
    normal = choose_worker([w1, w2], {}, "web")
    assert normal[0].name == "claude-primary"

    # Stalled/rotated: avoid claude-primary so deepseek-alt gets fresh eyes
    rotated = choose_worker([w1, w2], {}, "web", avoid_workers={"claude-primary"})
    assert rotated[0].name == "deepseek-alt"

    # Single-worker fallback: never excludes the only available worker
    single = choose_worker([w1], {}, "web", avoid_workers={"claude-primary"})
    assert single[0].name == "claude-primary"


def test_distill_challenge_card_endpoint(client: TestClient, monkeypatch) -> None:
    from zorvyn.server import knowledge as knowledge_service

    comp = client.post("/competitions", json={"name": "Distill Cup"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "WP-Distill", "category": "web"},
    ).json()

    # No writeup yet -> 409
    assert client.post(f"/challenges/{ch['id']}/distill-card").status_code == 409

    # Save a manual writeup, then trigger distillation
    assert (
        client.put(
            f"/challenges/{ch['id']}/writeup",
            json={"mode": "submit", "markdown": "# SQLi\n\nUnion select payload."},
        ).status_code
        == 200
    )
    monkeypatch.setattr(knowledge_service, "distill_from_writeup", lambda cid: 2)
    resp = client.post(f"/challenges/{ch['id']}/distill-card")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"ok": True, "challenge_id": ch["id"], "created": 2}


def test_ghidra_export_and_decompile_extract_function() -> None:
    import importlib.machinery
    import importlib.util
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    decompile_path = repo_root / "container" / "bin" / "ctf-decompile"
    ghidra_script = repo_root / "container" / "bin" / "ghidra_export.py"

    # Verify ghidra_export.py is syntactically valid Python
    compile(ghidra_script.read_text(encoding="utf-8"), str(ghidra_script), "exec")

    # Verify ctf-decompile function extraction helper works on cached C output
    loader = importlib.machinery.SourceFileLoader("ctf_decompile_mod", str(decompile_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    sample_c = (
        "/* === main @ 00101149 === */\nint main() { return check_flag(); }\n\n"
        "/* === check_flag @ 00101180 === */\nint check_flag() { return 1; }\n\n"
    )
    extracted = mod.extract_c_function(sample_c, "check_flag")
    assert "check_flag()" in extracted
    assert "main()" not in extracted


def test_workspace_preview_text_binary_and_truncation(
    client: TestClient, tmp_path
) -> None:
    ws_root = tmp_path / "ws_prev"
    ws_root.mkdir()
    cfg = client.get("/config").json()
    client.put(
        "/config",
        json={
            "runtime": {**cfg["runtime"], "execution": "local"},
            "tasks": cfg["tasks"],
            "container": None,
            "local": {"workspace_root": str(ws_root)},
            "common_env": cfg["common_env"],
        },
    )
    comp = client.post("/competitions", json={"name": "Prev Cup"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Prev-1", "category": "reverse"},
    ).json()
    pdir = ws_root / ch["project_id"]
    pdir.mkdir(parents=True)
    (pdir / "solve.py").write_text("print('hello ctf')\n", encoding="utf-8")
    (pdir / "bin.dat").write_bytes(b"\x7fELF\x00\x01\x02\x03")
    (pdir / "big.txt").write_text("A" * (70 * 1024), encoding="utf-8")

    r_text = client.get(f"/challenges/{ch['id']}/workspace/preview", params={"path": "solve.py"})
    assert r_text.status_code == 200
    assert r_text.json()["binary"] is False
    assert r_text.json()["truncated"] is False
    assert "hello ctf" in r_text.json()["content"]

    r_bin = client.get(f"/challenges/{ch['id']}/workspace/preview", params={"path": "bin.dat"})
    assert r_bin.status_code == 200
    assert r_bin.json()["binary"] is True
    assert r_bin.json()["content"] == ""

    r_big = client.get(f"/challenges/{ch['id']}/workspace/preview", params={"path": "big.txt"})
    assert r_big.status_code == 200
    assert r_big.json()["truncated"] is True
    assert len(r_big.json()["content"]) == 64 * 1024


def test_scheduled_platform_auto_sync_imports_new_challenges_once(
    client: TestClient, monkeypatch
) -> None:
    from zorvyn.server.routers import importer as importer_router

    comp = client.post("/competitions", json={"name": "Night Cup"}).json()
    cid = comp["id"]
    put_resp = client.put(
        f"/competitions/{cid}/platform",
        json={
            "platform": "ctfd",
            "base_url": "https://ctf.example.com",
            "token": "tok-night",
            "auto_submit": False,
            "auto_sync_minutes": 15,
        },
    )
    assert put_resp.status_code == 200
    assert put_resp.json()["auto_sync_minutes"] == 15

    monkeypatch.setattr(
        importer_router,
        "_list_entries",
        lambda base_url, headers, platform: [{"id": 901, "name": "Wave2-Web"}],
    )
    monkeypatch.setattr(
        importer_router,
        "_draft_from_ctfd",
        lambda base_url, headers, entry: {
            "title": "Wave2-Web",
            "category": "web",
            "points": 300,
            "description": "new wave",
            "files": [],
        },
    )

    first = importer_router.run_scheduled_platform_syncs()
    assert len(first) == 1
    assert first[0]["ok"] is True
    assert first[0]["imported_count"] == 1
    assert len(client.get("/challenges", params={"competition_id": cid}).json()) == 1

    # Running immediately again should skip because interval (15 min) has not elapsed
    second = importer_router.run_scheduled_platform_syncs()
    assert second == []


def test_plan_todo_and_terminal_reason_in_export(client: TestClient) -> None:
    comp = client.post("/competitions", json={"name": "Chain Cup"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "MultiStep-Web", "category": "web"},
    ).json()
    pid = ch["project_id"]

    put_todo = client.put(
        f"/projects/{pid}/todo",
        json={
            "items": [
                {"step": "泄源码", "status": "done", "depends_on": "origin"},
                {"step": "伪造 JWT", "status": "in_progress", "depends_on": "f001"},
            ]
        },
    )
    assert put_todo.status_code == 200, put_todo.text
    assert len(client.get(f"/projects/{pid}/todo").json()["items"]) == 2

    intent = client.post(
        f"/projects/{pid}/intents",
        json={"from": ["origin"], "description": "探测接口", "creator": "w1", "worker": "w1"},
    ).json()
    concluded = client.post(
        f"/projects/{pid}/intents/{intent['id']}/conclude",
        json={"worker": "w1", "description": "API 限流未完成", "terminal_reason": "blocked"},
    )
    assert concluded.status_code == 200, concluded.text
    assert concluded.json()["intent"]["terminal_reason"] == "blocked"

    exported = client.get(f"/projects/{pid}/export", params={"format": "yaml", "compact": True}).text
    assert "plan_todo:" in exported
    assert "伪造 JWT" in exported
    assert "terminal_reason: blocked" in exported


def test_cross_worker_trace_search_excludes_self(client: TestClient) -> None:
    comp = client.post("/competitions", json={"name": "Trace Cup"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Trace-1", "category": "web"},
    ).json()
    pid = ch["project_id"]

    client.post(
        "/events",
        json={
            "kind": "task.output",
            "project_id": pid,
            "payload": {"intent_id": "i001", "worker": "w1", "text": "found JWT_SECRET=alpha_key in app.py"},
        },
    )
    client.post(
        "/events",
        json={
            "kind": "task.output",
            "project_id": pid,
            "payload": {"intent_id": "i002", "worker": "w2", "text": "checking JWT_SECRET again"},
        },
    )
    resp = client.get(
        f"/projects/{pid}/traces/search",
        params={"q": "JWT_SECRET", "exclude_intent": "i002"},
    )
    assert resp.status_code == 200, resp.text
    hits = resp.json()["hits"]
    assert len(hits) == 1
    assert hits[0]["intent_id"] == "i001"
    assert "alpha_key" in hits[0]["snippet"]


def test_system_logs_llm_records_and_challenge_archive_zip(
    client: TestClient, tmp_path, monkeypatch
) -> None:
    import io
    import zipfile

    # 1. /system/logs
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    (logs_dir / "dispatcher-error.log").write_text("line1\nline2 error\nline3 ok\n", encoding="utf-8")
    monkeypatch.setenv("ZORVYN_RUNTIME_LOGS_DIR", str(logs_dir))
    log_resp = client.get("/system/logs", params={"file": "dispatcher-error", "lines": 10})
    assert log_resp.status_code == 200
    assert log_resp.json()["exists"] is True
    assert "line2 error" in log_resp.json()["content"]
    assert client.get("/system/logs", params={"file": "../secret"}).status_code == 400

    # 2. /system/llm-records + /challenges/{id}/archive.zip
    ws_root = tmp_path / "ws_arch"
    ws_root.mkdir()
    cfg = client.get("/config").json()
    client.put(
        "/config",
        json={
            "runtime": {**cfg["runtime"], "execution": "local"},
            "tasks": cfg["tasks"],
            "container": None,
            "local": {"workspace_root": str(ws_root)},
            "common_env": cfg["common_env"],
        },
    )
    comp = client.post("/competitions", json={"name": "Archive Cup"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Arch-Pwn", "category": "pwn"},
    ).json()
    pid = ch["project_id"]
    (ws_root / pid).mkdir(parents=True)
    (ws_root / pid / "exp.py").write_text("print('pwn')\n", encoding="utf-8")
    client.put(
        f"/challenges/{ch['id']}/writeup",
        json={"mode": "submit", "markdown": "# Arch-Pwn\n\nSolved!"},
    )
    client.post(
        "/events",
        json={
            "kind": "task.usage",
            "project_id": pid,
            "payload": {"worker": "deepseek", "total_tokens": 1234, "cost_usd": 0.01},
        },
    )

    rec_resp = client.get("/system/llm-records", params={"project_id": pid})
    assert rec_resp.status_code == 200
    assert any(r["worker"] == "deepseek" and r["total_tokens"] == 1234 for r in rec_resp.json()["records"])

    arch_resp = client.get(f"/challenges/{ch['id']}/archive.zip")
    assert arch_resp.status_code == 200
    assert arch_resp.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(arch_resp.content)) as zf:
        names = set(zf.namelist())
        assert {"challenge.json", "graph.yaml", "timeline.txt", "writeup.md", "workspace/exp.py"}.issubset(names)


def test_http_traffic_record_filter_detail_and_clear(client: TestClient) -> None:
    r1 = client.post(
        "/traffic/record",
        json={
            "project_id": "p1",
            "method": "POST",
            "url": "http://target.local/api/login?next=/admin",
            "status_code": 200,
            "req_body": '{"user":"admin"}',
            "resp_body": '{"token":"eyJ_secret_jwt"}',
            "duration_ms": 42,
        },
    )
    assert r1.status_code == 201, r1.text
    rec_id = r1.json()["id"]

    r2 = client.post(
        "/traffic/record",
        json={
            "project_id": "p1",
            "method": "GET",
            "url": "http://target.local/missing",
            "status_code": 404,
            "resp_body": "Not Found",
        },
    )
    assert r2.status_code == 201

    hits = client.get("/traffic", params={"q": "eyJ_secret_jwt", "status": "2xx"}).json()["items"]
    assert len(hits) == 1
    assert hits[0]["id"] == rec_id

    detail = client.get(f"/traffic/{rec_id}").json()
    assert detail["resp_body"] == '{"token":"eyJ_secret_jwt"}'

    cleared = client.delete("/traffic", params={"project_id": "p1"}).json()
    assert cleared["deleted"] == 2


def test_retest_exploit_and_adopt_qa_hint(client: TestClient, tmp_path) -> None:
    ws_root = tmp_path / "ws_retest"
    ws_root.mkdir()
    cfg = client.get("/config").json()
    client.put(
        "/config",
        json={
            "runtime": {**cfg["runtime"], "execution": "local"},
            "tasks": cfg["tasks"],
            "container": None,
            "local": {"workspace_root": str(ws_root)},
            "common_env": cfg["common_env"],
        },
    )
    comp = client.post("/competitions", json={"name": "Retest Cup", "flag_prefix": "RTF{"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Dyn-Web", "category": "web"},
    ).json()
    pid = ch["project_id"]
    (ws_root / pid).mkdir(parents=True)
    (ws_root / pid / "exp.py").write_text(
        "import os; print('target=' + os.environ.get('TARGET_URL','')); print('RTF{retest_verified_99}')\n",
        encoding="utf-8",
    )

    retest = client.post(
        f"/challenges/{ch['id']}/retest",
        json={"env_url": "http://10.0.0.5:8080"},
    )
    assert retest.status_code == 200, retest.text
    body = retest.json()
    assert body["ok"] is True
    assert body["script_path"] == "exp.py"
    assert body["detected_flags"] == ["RTF{retest_verified_99}"]
    assert "http://10.0.0.5:8080" in body["stdout"]

    adopt = client.post(
        f"/challenges/{ch['id']}/ask/adopt-hint",
        json={"content": "先检查 /api/v2/debug 路由"},
    )
    assert adopt.status_code == 201, adopt.text
    proj = client.get(f"/projects/{pid}").json()
    assert any("[协同对话采纳] 先检查 /api/v2/debug 路由" in h["content"] for h in proj["hints"])
