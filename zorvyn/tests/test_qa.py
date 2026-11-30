from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from zorvyn.server import db, qa as qa_service
from zorvyn.server.app import app


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def _create_challenge(client: TestClient) -> str:
    competition = client.post(
        "/competitions", json={"name": "demo", "notes": ""}
    ).json()
    challenge = client.post(
        "/challenges",
        json={
            "competition_id": competition["id"],
            "title": "VaultNotes",
            "category": "web",
            "difficulty": 5,
            "points": 300,
            "description": "一个看起来人畜无害的记事本应用",
            "env_url": "",
            "goal_text": "",
        },
    ).json()
    return challenge["id"]


def _mock_llm(monkeypatch, answer: str = "先试 SQL 注入。") -> None:
    monkeypatch.setattr(
        qa_service.writeup_service,
        "_llm_candidates",
        lambda: [("GLM(glm-5.3-flash)", {"ANTHROPIC_BASE_URL": "http://x", "ANTHROPIC_MODEL": "m"})],
    )
    monkeypatch.setattr(
        qa_service.writeup_service, "call_worker_llm", lambda env, prompt, **_: answer
    )


def test_ask_persists_and_answers_with_context(client: TestClient, monkeypatch) -> None:
    challenge_id = _create_challenge(client)
    captured: dict = {}

    def fake_call(env, prompt, **_):
        captured["prompt"] = prompt
        return "题目描述里暗示了记事本，优先测试存储型 XSS。"

    monkeypatch.setattr(
        qa_service.writeup_service,
        "_llm_candidates",
        lambda: [("GLM(glm-5.3-flash)", {"ANTHROPIC_BASE_URL": "http://x", "ANTHROPIC_MODEL": "m"})],
    )
    monkeypatch.setattr(qa_service.writeup_service, "call_worker_llm", fake_call)

    response = client.post(
        f"/challenges/{challenge_id}/ask", json={"question": "第一步该做什么？"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["answer"].startswith("题目描述")
    assert body["model"] == "GLM(glm-5.3-flash)"
    # Prompt must carry the challenge's own material.
    assert "记事本应用" in captured["prompt"]
    assert "第一步该做什么？" in captured["prompt"]

    history = client.get(f"/challenges/{challenge_id}/qa").json()
    assert len(history) == 1
    assert history[0]["question"] == "第一步该做什么？"

    # Follow-up: history is fed back into the next prompt.
    client.post(f"/challenges/{challenge_id}/ask", json={"question": "为什么不是 CSRF？"})
    second_prompt = captured["prompt"]
    assert "为什么不是 CSRF？" in second_prompt
    assert "第一步该做什么？" in second_prompt


def test_ask_502_when_no_worker_answers(client: TestClient, monkeypatch) -> None:
    challenge_id = _create_challenge(client)
    monkeypatch.setattr(qa_service.writeup_service, "_llm_candidates", lambda: [])

    response = client.post(
        f"/challenges/{challenge_id}/ask", json={"question": "有思路吗？"}
    )
    assert response.status_code == 502
    assert "模型调用失败" in response.json()["detail"]
    # Failed asks are not persisted.
    assert client.get(f"/challenges/{challenge_id}/qa").json() == []


def test_ask_404_and_validation(client: TestClient) -> None:
    assert client.post("/challenges/ch_nope/ask", json={"question": "hi"}).status_code == 404
    assert client.get("/challenges/ch_nope/qa").status_code == 404
    assert client.delete("/challenges/ch_nope/qa").status_code == 404
    assert client.post("/challenges/ch_nope/ask", json={"question": "  "}).status_code == 422


def test_clear_qa_history(client: TestClient, monkeypatch) -> None:
    challenge_id = _create_challenge(client)
    _mock_llm(monkeypatch)
    client.post(f"/challenges/{challenge_id}/ask", json={"question": "q1"})
    assert len(client.get(f"/challenges/{challenge_id}/qa").json()) == 1

    assert client.delete(f"/challenges/{challenge_id}/qa").status_code == 204
    assert client.get(f"/challenges/{challenge_id}/qa").json() == []


def test_ask_stream_deltas_persist_and_finish(client: TestClient, monkeypatch) -> None:
    import json as _json

    challenge_id = _create_challenge(client)
    monkeypatch.setattr(
        qa_service.writeup_service,
        "_llm_candidates",
        lambda: [("GLM(glm-5.3-flash)", {"ANTHROPIC_BASE_URL": "http://x", "ANTHROPIC_MODEL": "m"})],
    )
    monkeypatch.setattr(
        qa_service,
        "iter_anthropic_stream",
        lambda env, prompt, timeout: iter(["先看 ", "题目描述。"]),
    )

    response = client.post(f"/challenges/{challenge_id}/ask/stream", json={"question": "从哪开始？"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = [
        _json.loads(line[5:])
        for line in response.text.splitlines()
        if line.startswith("data:")
    ]
    deltas = [e["text"] for e in events if e["type"] == "delta"]
    assert deltas == ["先看 ", "题目描述。"]
    assert events[-1] == {"type": "done", "model": "GLM(glm-5.3-flash)"}

    history = client.get(f"/challenges/{challenge_id}/qa").json()
    assert len(history) == 1
    assert history[0]["answer"] == "先看 题目描述。"


def test_ask_stream_error_when_no_worker(client: TestClient, monkeypatch) -> None:
    import json as _json

    challenge_id = _create_challenge(client)
    monkeypatch.setattr(qa_service.writeup_service, "_llm_candidates", lambda: [])

    response = client.post(f"/challenges/{challenge_id}/ask/stream", json={"question": "hi"})
    events = [
        _json.loads(line[5:])
        for line in response.text.splitlines()
        if line.startswith("data:")
    ]
    assert events[-1]["type"] == "error"
    assert client.get(f"/challenges/{challenge_id}/qa").json() == []
