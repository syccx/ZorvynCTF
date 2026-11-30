from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from zorvyn.server import db
from zorvyn.server.app import app


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def _create_competition(client: TestClient, name: str = "Test CTF 2026") -> str:
    response = client.post("/competitions", json={"name": name, "notes": "unit test"})
    assert response.status_code == 201
    return response.json()["id"]


def _create_challenge(client: TestClient, competition_id: str, **overrides) -> dict:
    payload = {
        "competition_id": competition_id,
        "title": "Baby SQLi",
        "category": "web",
        "difficulty": 2,
        "points": 100,
        "description": "Login bypass at /login.",
        "env_url": "http://challenge.example.com:8080",
        "goal_text": "Dump the admin password and capture the flag.",
    }
    payload.update(overrides)
    response = client.post("/challenges", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_competition_crud(client: TestClient) -> None:
    competition_id = _create_competition(client)
    assert competition_id == "comp001"

    response = client.get("/competitions")
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["name"] == "Test CTF 2026"
    assert body[0]["challenge_count"] == 0
    assert body[0]["solved_count"] == 0

    response = client.put(
        f"/competitions/{competition_id}", json={"name": "Renamed CTF", "notes": "spring"}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed CTF"
    assert response.json()["notes"] == "spring"

    response = client.delete(f"/competitions/{competition_id}")
    assert response.status_code == 204
    assert client.get("/competitions").json() == []
    assert client.put(f"/competitions/{competition_id}", json={"name": "x"}).status_code == 404


def test_create_challenge_creates_active_project_with_assembled_origin(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)

    assert challenge["id"] == "ch001"
    assert challenge["status"] == "running"
    assert challenge["solved_at"] is None
    assert challenge["project_id"] == "proj_001"
    project = challenge["project"]
    assert project is not None
    assert project["status"] == "active"
    assert project["bootstrap_enabled"] is True
    assert project["fact_count"] == 2  # origin + goal
    assert project["intent_count"] == 0

    # The project is a regular project the dispatcher can already schedule.
    projects = client.get("/projects").json()
    assert [p["id"] for p in projects] == ["proj_001"]
    assert projects[0]["title"] == "Baby SQLi"

    detail = client.get("/projects/proj_001").json()
    origin = next(f for f in detail["facts"] if f["id"] == "origin")
    goal = next(f for f in detail["facts"] if f["id"] == "goal")
    assert "CTF challenge: Baby SQLi" in origin["description"]
    assert "Category: web | Difficulty: 2/10 | Points: 100" in origin["description"]
    assert "# Challenge description\nLogin bypass at /login." in origin["description"]
    assert "# Remote environment\nhttp://challenge.example.com:8080" in origin["description"]
    assert goal["description"] == "Dump the admin password and capture the flag."


def test_create_challenge_without_goal_uses_default_and_supports_hints(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(
        client,
        competition_id,
        title="No Goal Pwn",
        category="pwn",
        goal_text="",
        env_url="",
        hints=[{"content": "check stack canary", "creator": "human"}],
    )
    assert challenge["project"]["hint_count"] == 1

    detail = client.get(f"/projects/{challenge['project_id']}").json()
    goal = next(f for f in detail["facts"] if f["id"] == "goal")
    assert "拿到 flag" in goal["description"]
    assert detail["hints"][0]["content"] == "check stack canary"


def test_list_challenges_with_project_summary_and_competition_filter(client: TestClient) -> None:
    comp_a = _create_competition(client, "Comp A")
    comp_b = _create_competition(client, "Comp B")
    _create_challenge(client, comp_a, title="One")
    _create_challenge(client, comp_a, title="Two")
    challenge_b = _create_challenge(client, comp_b, title="Three")

    response = client.get(f"/challenges?competition_id={comp_a}")
    assert response.status_code == 200
    assert [c["title"] for c in response.json()] == ["One", "Two"]

    response = client.get(f"/challenges?competition_id={comp_b}")
    assert [c["id"] for c in response.json()] == [challenge_b["id"]]

    assert len(client.get("/challenges").json()) == 3
    assert client.get("/challenges?competition_id=comp999").status_code == 404
    assert client.get("/challenges/ch999").status_code == 404

    # Competition stats reflect the new challenges.
    stats = {c["name"]: c for c in client.get("/competitions").json()}
    assert stats["Comp A"]["challenge_count"] == 2
    assert stats["Comp A"]["solved_count"] == 0


def test_update_challenge_metadata_appends_hint_only_for_text_changes(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)

    response = client.put(
        f"/challenges/{challenge['id']}",
        json={"title": "Baby SQLi v2", "points": 150},
    )
    assert response.status_code == 200
    assert response.json()["title"] == "Baby SQLi v2"
    assert response.json()["points"] == 150
    assert response.json()["project"]["hint_count"] == 0  # metadata edits stay silent

    response = client.put(
        f"/challenges/{challenge['id']}",
        json={"description": "Now with WAF. Focus on /api.", "env_url": "http://v2.example.com"},
    )
    assert response.status_code == 200
    assert response.json()["description"] == "Now with WAF. Focus on /api."

    detail = client.get(f"/projects/{challenge['project_id']}").json()
    assert len(detail["hints"]) == 1
    hint = detail["hints"][0]
    assert hint["creator"] == "human"
    assert "# Updated description\nNow with WAF. Focus on /api." in hint["content"]
    assert "# Updated remote environment\nhttp://v2.example.com" in hint["content"]


def test_challenge_pause_resume_restart_flow(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)
    project_id = challenge["project_id"]

    response = client.put(f"/challenges/{challenge['id']}/status", json={"status": "stopped"})
    assert response.status_code == 200
    assert response.json()["status"] == "paused"
    assert response.json()["project"]["status"] == "stopped"
    assert client.get(f"/projects/{project_id}").json()["project"]["status"] == "stopped"

    response = client.put(f"/challenges/{challenge['id']}/status", json={"status": "active"})
    assert response.status_code == 200
    assert response.json()["status"] == "running"

    # Agents reach the goal on their own.
    response = client.post(
        f"/projects/{project_id}/complete",
        json={"from": ["origin"], "description": "flag{ai_found_it}", "worker": "explorer"},
    )
    assert response.status_code == 200

    # A completed project cannot be paused through the challenge.
    assert (
        client.put(f"/challenges/{challenge['id']}/status", json={"status": "stopped"}).status_code
        == 409
    )

    # Human verifies the flag -> challenge solved, stays completed.
    response = client.post(
        f"/challenges/{challenge['id']}/flags", json={"flag": "flag{ai_found_it}", "result": "correct"}
    )
    assert response.status_code == 201
    assert response.json()["result"] == "correct"
    challenge_now = client.get(f"/challenges/{challenge['id']}").json()
    assert challenge_now["status"] == "solved"
    assert challenge_now["solved_at"] is not None
    assert challenge_now["project"]["status"] == "completed"

    # Restart reopens the graph and clears the solved marker.
    response = client.post(f"/challenges/{challenge['id']}/restart")
    assert response.status_code == 200
    assert response.json()["status"] == "running"
    assert response.json()["solved_at"] is None
    assert response.json()["project"]["status"] == "active"
    assert response.json()["project"]["fact_count"] == 3  # reopen added a fact


def test_correct_flag_auto_completes_running_project(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)

    response = client.post(
        f"/challenges/{challenge['id']}/flags", json={"flag": "flag{human_got_it}", "result": "correct"}
    )
    assert response.status_code == 201

    body = client.get(f"/challenges/{challenge['id']}").json()
    assert body["status"] == "solved"
    assert body["project"]["status"] == "completed"

    detail = client.get(f"/projects/{challenge['project_id']}").json()
    completion = [i for i in detail["intents"] if i["to"] == "goal"][0]
    assert completion["worker"] == "human"
    assert "flag{human_got_it}" in completion["description"]


def test_wrong_flag_never_marks_solved(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)

    response = client.post(
        f"/challenges/{challenge['id']}/flags", json={"flag": "flag{nope}", "result": "wrong", "note": "typo"}
    )
    assert response.status_code == 201
    assert response.json()["note"] == "typo"

    body = client.get(f"/challenges/{challenge['id']}").json()
    assert body["status"] == "running"
    assert body["solved_at"] is None
    assert body["project"]["status"] == "active"
    assert len(client.get(f"/challenges/{challenge['id']}/flags").json()) == 1


def test_delete_challenge_cascades_project(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)

    response = client.delete(f"/challenges/{challenge['id']}")
    assert response.status_code == 204
    assert client.get("/challenges").json() == []
    assert client.get("/projects").json() == []
    assert client.get(f"/projects/{challenge['project_id']}").status_code == 404


def test_delete_competition_cascades_challenges_and_projects(client: TestClient) -> None:
    competition_id = _create_competition(client)
    first = _create_challenge(client, competition_id, title="A")
    second = _create_challenge(client, competition_id, title="B")

    response = client.delete(f"/competitions/{competition_id}")
    assert response.status_code == 204
    assert client.get("/competitions").json() == []
    assert client.get("/challenges").json() == []
    assert client.get("/projects").json() == []
    assert client.get(f"/projects/{first['project_id']}").status_code == 404
    assert client.get(f"/projects/{second['project_id']}").status_code == 404


def test_challenge_and_flag_events_are_recorded(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)

    events = client.get(f"/events?challenge_id={challenge['id']}").json()
    kinds = [event["kind"] for event in events]
    assert "challenge.created" in kinds

    client.put(f"/challenges/{challenge['id']}/status", json={"status": "stopped"})
    client.post(f"/challenges/{challenge['id']}/flags", json={"flag": "flag{x}", "result": "correct"})

    events = client.get(f"/events?challenge_id={challenge['id']}").json()
    kinds = [event["kind"] for event in events]
    assert "challenge.status_changed" in kinds
    assert "challenge.flag_recorded" in kinds

    # Flag events also carry the project id so the challenge timeline and the
    # project timeline stay linkable.
    flag_event = next(e for e in events if e["kind"] == "challenge.flag_recorded")
    assert flag_event["project_id"] == challenge["project_id"]
    assert flag_event["payload"]["result"] == "correct"

    # Competition events land on the global feed.
    global_events = client.get("/events").json()
    assert "competition.created" in [e["kind"] for e in global_events]


def test_create_challenge_with_unknown_competition_404(client: TestClient) -> None:
    response = client.post(
        "/challenges", json={"competition_id": "comp404", "title": "Ghost"}
    )
    assert response.status_code == 404

def test_flag_candidates_scan_broad_prefixes(client: TestClient) -> None:
    """候选扫描要认得 0xGame{}/CTF2{} 这类前缀不带 flag/ctf 关键字的 flag。"""
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)
    challenge_id = challenge["id"]
    project_id = challenge["project_id"]

    client.post(
        "/events",
        json={
            "kind": "task.output",
            "project_id": project_id,
            "payload": {
                "type": "result",
                "text": "captured flag{real_one_2026} and 0xGame{f8afb8ab-1c61} (示例 flag{...} 不算)",
            },
        },
    )
    client.post(
        f"/projects/{project_id}/complete",
        json={"from": ["origin"], "description": "done: CTF2{b9244047-1ea1-4025}", "worker": "human"},
    )

    flags = [entry["flag"] for entry in client.get(f"/challenges/{challenge_id}/flag-candidates").json()]
    assert "flag{real_one_2026}" in flags
    assert "0xGame{f8afb8ab-1c61}" in flags
    assert "CTF2{b9244047-1ea1-4025}" in flags
    assert "flag{...}" not in flags  # 占位示例

    # 已记录过的 flag 不再重复作为候选。
    response = client.post(
        f"/challenges/{challenge_id}/flags",
        json={"flag": "flag{real_one_2026}", "result": "correct"},
    )
    assert response.status_code == 201
    flags_after = [
        entry["flag"] for entry in client.get(f"/challenges/{challenge_id}/flag-candidates").json()
    ]
    assert "flag{real_one_2026}" not in flags_after
    assert "0xGame{f8afb8ab-1c61}" in flags_after


def test_manual_container_cleanup_refuses_active_then_requests_when_stopped(
    client: TestClient,
) -> None:
    """手动删除容器：进行中的题拒绝（容器在用），暂停后放行并落事件。"""
    challenge = _create_challenge(client, _create_competition(client))
    challenge_id = challenge["id"]

    blocked = client.post(f"/challenges/{challenge_id}/container/cleanup")
    assert blocked.status_code == 409
    assert "running" in blocked.json()["detail"] or "运行" in blocked.json()["detail"]

    assert (
        client.put(
            f"/challenges/{challenge_id}/status", json={"status": "stopped"}
        ).status_code
        == 200
    )
    response = client.post(f"/challenges/{challenge_id}/container/cleanup")
    assert response.status_code == 202
    assert response.json() == {"status": "requested", "challenge_id": challenge_id}

    events = [
        event
        for event in client.get("/events", params={"challenge_id": challenge_id}).json()
        if event["kind"] == "container.cleanup_requested"
    ]
    assert len(events) == 1
    assert events[0]["payload"] == {"reason": "manual"}
    assert events[0]["project_id"] == challenge["project_id"]

    assert client.post("/challenges/ch_nope/container/cleanup").status_code == 404


def test_flag_candidates_match_flags_with_spaces_and_quotes(
    client: TestClient,
) -> None:
    """0xGame{master's touch} 这类括号内带空格/撇号的 flag 也要能被扫出来。"""
    challenge = _create_challenge(
        client, _create_competition(client), title="ECC with spaces"
    )
    challenge_id = challenge["id"]
    project_id = challenge["project_id"]

    client.post(
        "/events",
        json={
            "kind": "task.output",
            "project_id": project_id,
            "payload": {
                "type": "result",
                "text": (
                    "Flag recovered: `0xGame{master's touch}`. "
                    "flag 格式一般是 flag{xxxx} 或 0xGame{...}。"
                ),
            },
        },
    )
    flags = [
        entry["flag"]
        for entry in client.get(f"/challenges/{challenge_id}/flag-candidates").json()
    ]
    assert "0xGame{master's touch}" in flags
    assert "flag{xxxx}" not in flags      # x 串是占位符示例，有意排除
    assert "0xGame{...}" not in flags     # 纯占位符
    assert "flag{ }" not in flags         # 纯空白内括号


def test_wrong_flag_injects_system_hint_and_reopens_completed_project(
    client: TestClient,
) -> None:
    """wrong flag 反馈必须进黑板 + 完结项目要被复活。

    真实事故（2026-11-11 秘笈壹·飞九宫）：agent 解出 decoy flag 抢先 conclude
    goal → project completed；用户提交判 wrong 时项目已停摆，且 agent 全程
    不知情。两个缺陷各打一个补丁。
    """
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)
    project_id = challenge["project_id"]

    # agent 抢先宣告 goal（绕过真实调度）
    response = client.post(
        f"/projects/{project_id}/complete",
        json={"from": ["origin"], "description": "解出 fake{decoy}", "worker": "explorer"},
    )
    assert response.status_code == 200

    # 用户提交平台判 wrong 的 flag
    response = client.post(
        f"/challenges/{challenge['id']}/flags",
        json={"flag": "fake{decoy}", "result": "wrong"},
    )
    assert response.status_code == 201

    # ① system hint 注入了判错反馈
    detail = client.get(f"/projects/{project_id}").json()
    system_hints = [
        h for h in detail.get("hints", []) if h.get("creator") == "system"
    ]
    assert any("fake{decoy}" in h["content"] for h in system_hints), system_hints
    assert any("错误答案" in h["content"] for h in system_hints)

    # ② completed 项目被复活为 active，goal 结论作废
    body = client.get(f"/projects/{project_id}").json()
    assert body["project"]["status"] == "active"
    goal_intents = [i for i in body["intents"] if i["to"] == "goal"]
    assert goal_intents == [], goal_intents

    # 项目重新可派活：challenge 状态回到 running（非 solved）
    ch = client.get(f"/challenges/{challenge['id']}").json()
    assert ch["solved_at"] is None


def test_wrong_flag_hint_not_injected_for_correct(client: TestClient) -> None:
    """correct flag 不产生 wrong-feedback hint（只走正常完成路径）。"""
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id)
    client.post(
        f"/challenges/{challenge['id']}/flags",
        json={"flag": "flag{yes}", "result": "correct"},
    )
    detail = client.get(f"/projects/{challenge['project_id']}").json()
    system_hints = [h for h in detail.get("hints", []) if h.get("creator") == "system"]
    assert system_hints == []
