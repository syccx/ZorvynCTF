"""Regression tests for P0/P1/P2 stability, performance, and correctness hardening."""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from zorvyn.dispatcher.config import LocalConfig
from zorvyn.dispatcher.protocol.client import ZorvynClient
from zorvyn.dispatcher.runtime.local_backend import LocalBackend
from zorvyn.dispatcher.runtime.process import ManagedProcess
from zorvyn.dispatcher.scheduler.retry_state import (
    parse_retry_state_entries,
    serialize_retry_state_entries,
)
from zorvyn.server import db, knowledge, qa as qa_service, stagnation
from zorvyn.server.app import app
from zorvyn.server.export_archive import build_archive_file


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def test_events_before_id_paginates_backward_in_ascending_order(client: TestClient) -> None:
    ids = []
    for i in range(6):
        resp = client.post(
            "/events",
            json={"kind": "task.output", "project_id": "proj_x", "payload": {"text": f"line-{i}"}},
        )
        assert resp.status_code == 201
        ids.append(resp.json()["id"])

    latest_two = client.get(
        "/events",
        params={"project_id": "proj_x", "include_kind": "task.output", "latest": "true", "limit": 2},
    ).json()
    assert [e["id"] for e in latest_two] == ids[-2:]

    prev_two = client.get(
        "/events",
        params={
            "project_id": "proj_x",
            "include_kind": "task.output",
            "before_id": latest_two[0]["id"],
            "limit": 2,
        },
    ).json()
    assert [e["id"] for e in prev_two] == ids[-4:-2]


def test_sse_stream_uses_thread_offload_and_emits_events(client: TestClient) -> None:
    from zorvyn.server.routers.events import stream_events

    created = client.post(
        "/events",
        json={"kind": "task.finished", "project_id": "proj_sse", "payload": {"ok": True}},
    ).json()

    resp = stream_events(
        since_id=created["id"] - 1,
        project_id="proj_sse",
        exclude_kind=None,
        include_kind=None,
    )

    async def _first_chunk() -> str:
        gen = resp.body_iterator
        chunk = await gen.__anext__()
        await gen.aclose()
        return chunk.decode("utf-8") if isinstance(chunk, bytes) else str(chunk)

    line = asyncio.run(_first_chunk())
    assert line.startswith("data: ")
    payload = json.loads(line[6:].strip())
    assert payload["id"] == created["id"]


def test_zorvyn_client_reuses_single_shared_session_across_threads() -> None:
    c = ZorvynClient("http://127.0.0.1:8000")
    seen_ids: list[int] = []

    def worker() -> None:
        seen_ids.append(id(c._session()))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(set(seen_ids)) == 1
    c.close()
    assert c._shared_session is None


def test_intent_heartbeat_renew_only_rejects_released_intent(client: TestClient) -> None:
    proj = client.post(
        "/projects", json={"title": "t", "origin": "o", "goal": "g"}
    ).json()
    pid = proj["project"]["id"]
    intent = client.post(
        f"/projects/{pid}/intents",
        json={"from": ["origin"], "description": "probe", "creator": "reasoner", "worker": None},
    ).json()
    iid = intent["id"]

    # First claim (renew_only=False default) succeeds
    claim = client.post(f"/projects/{pid}/intents/{iid}/heartbeat", json={"worker": "w1"})
    assert claim.status_code == 200
    assert claim.json()["worker"] == "w1"

    # Renew while owned succeeds
    renew = client.post(
        f"/projects/{pid}/intents/{iid}/heartbeat",
        json={"worker": "w1", "renew_only": True},
    )
    assert renew.status_code == 200

    # Release clears worker
    rel = client.post(f"/projects/{pid}/intents/{iid}/release", json={"worker": "w1"})
    assert rel.status_code == 200
    assert rel.json()["worker"] is None

    # Stale renew_only heartbeat must NOT silently re-claim
    stale = client.post(
        f"/projects/{pid}/intents/{iid}/heartbeat",
        json={"worker": "w1", "renew_only": True},
    )
    assert stale.status_code == 409


def test_local_backend_implements_orphan_cleanup(tmp_path) -> None:
    backend = LocalBackend(LocalConfig(workspace_root=str(tmp_path)))
    assert backend.needs_orphan_cleanup("zorvyn-dispatch-proj_001") is False
    assert backend.cleanup_orphan("zorvyn-dispatch-proj_001") is True


def test_managed_process_kill_uses_recursive_tree_script() -> None:
    recorded_cmds: list[list[str]] = []

    class FakeContainer:
        name = "zorvyn-dispatch-test"
        id = "cid"
        client = type("Client", (), {"api": object()})()

        def exec_run(self, cmd, stdout=False, stderr=False):
            recorded_cmds.append(cmd)
            return type("Res", (), {"exit_code": 0})()

    proc = ManagedProcess(FakeContainer(), ["timeout", "-k", "5s", "10s", "sleep", "99"], {})
    proc._kill_pid(4242)

    assert len(recorded_cmds) == 1
    assert recorded_cmds[0][:2] == ["/bin/sh", "-lc"]
    assert "kill_tree 4242" in recorded_cmds[0][2]
    assert "/proc/$p/task/*/children" in recorded_cmds[0][2]


def test_importer_falls_back_to_saved_competition_base_url(client: TestClient, monkeypatch) -> None:
    comp = client.post("/competitions", json={"name": "Import赛"}).json()
    cid = comp["id"]
    put_resp = client.put(
        f"/competitions/{cid}/platform",
        json={"platform": "ctfd", "base_url": "https://ctf.example.com/", "token": "tok123", "auto_submit": False},
    )
    assert put_resp.status_code == 200

    seen_urls: list[str] = []

    def fake_list(base_url, headers, platform):
        seen_urls.append(base_url)
        return [{"id": 10, "name": "Demo", "category": "web", "value": 100}]

    def fake_draft(base_url, headers, entry):
        seen_urls.append(base_url)
        return {"title": "Demo", "category": "web", "points": 100, "description": "desc", "files": []}

    monkeypatch.setattr("zorvyn.server.routers.importer._list_entries", fake_list)
    monkeypatch.setattr("zorvyn.server.routers.importer._draft_from_ctfd", fake_draft)

    resp = client.post(
        f"/competitions/{cid}/import",
        json={"platform": "ctfd", "base_url": "", "token": ""},
    )
    assert resp.status_code == 200
    assert seen_urls == ["https://ctf.example.com", "https://ctf.example.com"]
    assert len(resp.json()["imported"]) == 1


def test_qa_and_knowledge_pass_dedicated_system_prompts(client: TestClient, monkeypatch) -> None:
    comp = client.post("/competitions", json={"name": "Prompt赛"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "SysPrompt", "category": "web"},
    ).json()

    captured_prompts: list[str | None] = []

    def fake_llm(env, prompt, timeout=None, system_prompt=None):
        captured_prompts.append(system_prompt)
        return json.dumps([{"title": "t1", "points": "p1"}])

    monkeypatch.setattr("zorvyn.server.writeup.call_worker_llm", fake_llm)
    monkeypatch.setattr(
        "zorvyn.server.writeup._llm_candidates",
        lambda: [("fake", {"ANTHROPIC_MODEL": "m", "ANTHROPIC_BASE_URL": "http://x"})],
    )

    qa_service.answer_question(ch["id"], "下一步怎么打？")
    assert captured_prompts[-1] == qa_service.SYSTEM_PROMPT

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO challenge_writeups (challenge_id, markdown, model, generated_by, created_at, updated_at)"
            " VALUES (?, '# WP', 'm', 'llm', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (ch["id"],),
        )
    knowledge.distill_from_writeup(ch["id"])
    assert captured_prompts[-1] == knowledge.DISTILL_SYSTEM_PROMPT


def test_batch_flag_candidates_endpoint(client: TestClient) -> None:
    comp = client.post("/competitions", json={"name": "BatchFlag赛"}).json()
    ch1 = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "T1", "category": "web"},
    ).json()
    ch2 = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "T2", "category": "misc"},
    ).json()

    client.post(
        "/events",
        json={
            "kind": "task.output",
            "project_id": ch1["project_id"],
            "payload": {"text": "got it: flag{batch_found_123}"},
        },
    )

    resp = client.get("/challenges/flag-candidates", params={"competition_id": comp["id"]})
    assert resp.status_code == 200
    data = resp.json()
    assert ch1["id"] in data
    assert data[ch1["id"]][0]["flag"] == "flag{batch_found_123}"
    assert ch2["id"] not in data


def test_stagnation_ignores_watchdog_own_hint_for_cooldown(client: TestClient) -> None:
    proj = client.post(
        "/projects", json={"title": "Stuck", "origin": "o", "goal": "g"}
    ).json()
    pid = proj["project"]["id"]
    client.post(
        f"/projects/{pid}/intents",
        json={"from": ["origin"], "description": "try", "creator": "reasoner", "worker": None},
    )
    old_ts = "2020-01-01T00:00:00Z"
    with db.get_conn() as conn:
        conn.execute("UPDATE projects SET created_at = ? WHERE id = ?", (old_ts, pid))
        conn.execute("UPDATE events SET created_at = ? WHERE project_id = ?", (old_ts, pid))

        settings = stagnation.StagnationSettings(enabled=True, no_progress_minutes=60, inject_hint=True)
        first = stagnation.handle_stagnant_projects(conn, settings)
        assert len(first) == 1

        # Immediately re-scanning must respect cooldown even though watchdog injected a hint.
        second = stagnation.find_stagnant_projects(conn, settings)
        assert second == []


def test_build_archive_file_writes_valid_zip_on_disk(client: TestClient) -> None:
    comp = client.post("/competitions", json={"name": "ArchiveDisk"}).json()
    ch = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "Solved1", "category": "crypto"},
    ).json()
    client.post(
        f"/challenges/{ch['id']}/flags",
        json={"flag": "flag{ok}", "result": "correct"},
    )
    temp_path, name, included, _ = build_archive_file(comp["id"], mode="submit")
    try:
        assert isinstance(temp_path, Path) and temp_path.is_file()
        assert name == "ArchiveDisk"
        assert included == 1
        assert temp_path.stat().st_size > 0
    finally:
        temp_path.unlink(missing_ok=True)


def test_retry_state_roundtrip() -> None:
    entries = serialize_retry_state_entries(
        intent_failure_budgets={("p1", "explore", "i1"): ("sig1", 2, 123.5)},
        task_attempts={("p1", "explore", "i1"): ("sig1", 3)},
        failure_streaks={"w1": 4},
        worker_unhealthy_until={"w2": 456.0},
        worker_quota_error_until={"w3": 789.0},
        worker_rejected_until={("w1", "p1", "i1"): 321.0},
    )
    snap = parse_retry_state_entries(entries)
    assert snap.intent_failure_budgets == {("p1", "explore", "i1"): ("sig1", 2, 123.5)}
    assert snap.task_attempts == {("p1", "explore", "i1"): ("sig1", 3)}
    assert snap.failure_streaks == {"w1": 4}
    assert snap.worker_unhealthy_until == {"w2": 456.0}
    assert snap.worker_quota_error_until == {"w3": 789.0}
    assert snap.worker_rejected_until == {("w1", "p1", "i1"): 321.0}
