from __future__ import annotations

import threading
import time
from io import BytesIO

from docx import Document
from fastapi.testclient import TestClient
import pytest

from cairn.server import db, writeup as writeup_service
from cairn.server.routers.writeup import DOCX_MIME
from cairn.server.app import app
from cairn.server.docx_export import markdown_to_docx


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "cairn.db")
    with TestClient(app) as test_client:
        yield test_client


def _create_solved_challenge(client: TestClient) -> str:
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
            "env_url": "http://node5.buuoj.cn:3000",
            "goal_text": "",
        },
    ).json()
    return challenge["id"]


def _await_writeup(client: TestClient, challenge_id: str, tries: int = 100):
    for _ in range(tries):
        probe = client.get(f"/challenges/{challenge_id}/writeup")
        if probe.status_code == 200:
            return probe.json()
        time.sleep(0.05)
    return None


def test_codex_worker_env_is_supported(monkeypatch) -> None:
    env = {
        "CODEX_MODEL": "gpt-5.6-luna",
        "CODEX_BASE_URL": "https://example.test/v1",
        "OPENAI_API_KEY": "secret",
    }
    captured: dict = {}

    def fake_post(url, headers, payload, timeout=None):
        captured["url"] = url
        return {"output_text": "## generated\n\nFHL works"}

    monkeypatch.setattr(writeup_service, "_post_llm_json", fake_post)

    assert writeup_service.call_worker_llm(env, "write this") == "## generated\n\nFHL works"
    assert captured["url"] == "https://example.test/v1/responses"


def test_codex_wire_api_chat_skips_responses(monkeypatch) -> None:
    env = {
        "CODEX_MODEL": "gpt-5.6-luna",
        "CODEX_BASE_URL": "https://example.test/v1",
        "OPENAI_API_KEY": "secret",
        "CODEX_WIRE_API": "chat",
    }
    captured: dict = {}

    def fake_post(url, headers, payload, timeout=None):
        captured["url"] = url
        return {"choices": [{"message": {"content": "## generated\n\nvia chat"}}]}

    monkeypatch.setattr(writeup_service, "_post_llm_json", fake_post)

    assert writeup_service.call_worker_llm(env, "write this") == "## generated\n\nvia chat"
    assert captured["url"] == "https://example.test/v1/chat/completions"


def test_anthropic_local_base_url_used_for_host_side_calls(monkeypatch) -> None:
    env = {
        "ANTHROPIC_MODEL": "qwen2.5-ctf",
        "ANTHROPIC_BASE_URL": "http://host.docker.internal:11434",
        "ANTHROPIC_LOCAL_BASE_URL": "http://127.0.0.1:11434",
        "ANTHROPIC_AUTH_TOKEN": "ollama",
    }
    captured: dict = {}

    def fake_post(url, headers, payload, timeout=None):
        captured["url"] = url
        return {"content": [{"type": "text", "text": "## generated\n\nlocal"}]}

    monkeypatch.setattr(writeup_service, "_post_llm_json", fake_post)

    assert writeup_service.call_worker_llm(env, "write this") == "## generated\n\nlocal"
    assert captured["url"] == "http://127.0.0.1:11434/v1/messages"


def test_writeup_roundtrip_with_mocked_llm(client: TestClient, monkeypatch) -> None:
    challenge_id = _create_solved_challenge(client)
    markdown = "## 题目概览\n这是一道 **web** 题。\n\n```bash\ncurl -s http://target\n```"
    monkeypatch.setattr(
        writeup_service,
        "_llm_candidates",
        lambda: [("glm-4.6", {"ANTHROPIC_BASE_URL": "http://x", "ANTHROPIC_MODEL": "glm-4.6"})],
    )
    monkeypatch.setattr(
        writeup_service, "call_worker_llm", lambda env, prompt: markdown
    )

    # POST 只是入队（202），真正内容稍后经 GET 可见。
    generated = client.post(f"/challenges/{challenge_id}/writeup")
    assert generated.status_code == 202
    assert generated.json() == {"status": "generating", "already_running": False}

    stored = _await_writeup(client, challenge_id)
    assert stored is not None
    assert stored["generated_by"] == "llm"
    assert stored["model"] == "glm-4.6"
    assert stored["markdown"].startswith("## 题目概览")

    kinds = [
        event["kind"]
        for event in client.get("/events", params={"challenge_id": challenge_id}).json()
    ]
    assert "writeup.generating" in kinds
    assert "writeup.generated" in kinds


def test_writeup_falls_back_when_llm_unreachable(client: TestClient) -> None:
    challenge_id = _create_solved_challenge(client)
    # No workers configured at all: candidates list is empty.
    assert client.post(f"/challenges/{challenge_id}/writeup").status_code == 202
    body = _await_writeup(client, challenge_id)
    assert body is not None
    assert body["generated_by"] == "fallback"
    assert "VaultNotes" in body["markdown"]
    assert "自动整理" in body["markdown"]


def test_writeup_endpoints_404_without_generation(client: TestClient) -> None:
    challenge_id = _create_solved_challenge(client)
    assert client.get(f"/challenges/{challenge_id}/writeup").status_code == 404
    assert client.get(f"/challenges/{challenge_id}/writeup.docx").status_code == 404
    assert client.post("/challenges/ch_nope/writeup").status_code == 404
    assert client.get("/challenges/ch_nope/writeup/status").status_code == 404

    status = client.get(f"/challenges/{challenge_id}/writeup/status")
    assert status.status_code == 200
    assert status.json() == {"status": "idle", "has_writeup": False}


def test_writeup_generation_is_single_flight(client: TestClient, monkeypatch) -> None:
    challenge_id = _create_solved_challenge(client)
    release = threading.Event()
    real_generation = writeup_service.generate_and_store

    def slow_generation(challenge_id: str):
        release.wait(timeout=5)
        return real_generation(challenge_id)

    monkeypatch.setattr(writeup_service, "generate_and_store", slow_generation)

    first = client.post(f"/challenges/{challenge_id}/writeup")
    assert first.json()["already_running"] is False
    second = client.post(f"/challenges/{challenge_id}/writeup")
    assert second.json()["already_running"] is True

    status = client.get(f"/challenges/{challenge_id}/writeup/status")
    assert status.json()["status"] == "generating"

    release.set()
    assert _await_writeup(client, challenge_id) is not None
    # 生成结束后任务标记清理，状态回到 idle。
    assert client.get(f"/challenges/{challenge_id}/writeup/status").json()["status"] == "idle"


def test_docx_download_is_valid_word_file(client: TestClient) -> None:
    challenge_id = _create_solved_challenge(client)
    client.post(f"/challenges/{challenge_id}/writeup")
    assert _await_writeup(client, challenge_id) is not None

    response = client.get(f"/challenges/{challenge_id}/writeup.docx")
    assert response.status_code == 200
    assert (
        response.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert "attachment" in response.headers["content-disposition"]

    document = Document(BytesIO(response.content))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "VaultNotes" in text
    assert "题目概览" in text
    assert len(document.tables) == 0  # fallback without intents has no md table


def test_flag_correct_auto_generates_writeup(client: TestClient) -> None:
    challenge_id = _create_solved_challenge(client)
    response = client.post(
        f"/challenges/{challenge_id}/flags",
        json={"flag": "flag{auto_wp}", "result": "correct"},
    )
    assert response.status_code == 201

    # The daemon thread should produce the fallback writeup within moments.
    record = _await_writeup(client, challenge_id)
    assert record is not None
    assert "flag{auto_wp}" in record["markdown"]


def test_solved_challenge_with_writeup_requests_container_cleanup(client: TestClient) -> None:
    """flag 确认 + WP 落库后，server 应向 dispatcher 发容器清理请求。"""
    challenge_id = _create_solved_challenge(client)
    assert (
        client.post(
            f"/challenges/{challenge_id}/flags",
            json={"flag": "flag{cleanup}", "result": "correct"},
        ).status_code
        == 201
    )
    assert _await_writeup(client, challenge_id) is not None

    detail = client.get(f"/challenges/{challenge_id}").json()
    events = client.get("/events", params={"challenge_id": challenge_id}).json()
    cleanups = [e for e in events if e["kind"] == "container.cleanup_requested"]
    assert len(cleanups) == 1
    assert cleanups[-1]["project_id"] == detail["project_id"]
    assert cleanups[-1]["payload"] == {"reason": "writeup_done"}


def test_writeup_without_correct_flag_skips_container_cleanup(client: TestClient) -> None:
    """没拿到正确 flag 的题（哪怕 WP 生成了）不自动删容器。"""
    challenge_id = _create_solved_challenge(client)
    assert client.post(f"/challenges/{challenge_id}/writeup").status_code == 202
    assert _await_writeup(client, challenge_id) is not None

    kinds = [
        event["kind"]
        for event in client.get("/events", params={"challenge_id": challenge_id}).json()
    ]
    assert "writeup.generated" in kinds
    assert "container.cleanup_requested" not in kinds


def test_flag_candidates_scan_output_and_facts(client: TestClient) -> None:
    challenge_id = _create_solved_challenge(client)
    detail = client.get(f"/challenges/{challenge_id}").json()
    project_id = detail["project_id"]

    # agent 在实时输出里打出了 flag（顺带一句格式说明 flag{xxxx}，应被当占位符忽略）
    client.post(
        "/events",
        json={
            "kind": "task.output",
            "project_id": project_id,
            "payload": {
                "task": "explore",
                "type": "result",
                "text": "flag 通常形如 flag{xxxx}。done. FLAG: CTF2{b9244047-aaaa}",
            },
        },
    )
    candidates = client.get(f"/challenges/{challenge_id}/flag-candidates").json()
    assert [c["flag"] for c in candidates] == ["CTF2{b9244047-aaaa}"]
    assert candidates[0]["source"] == "agent 输出"

    # 记录后不再重复建议
    client.post(
        f"/challenges/{challenge_id}/flags",
        json={"flag": "CTF2{b9244047-aaaa}", "result": "correct"},
    )
    assert client.get(f"/challenges/{challenge_id}/flag-candidates").json() == []


def test_docx_converter_renders_markdown_subset() -> None:
    markdown = (
        "## 逐步攻击过程\n"
        "先做 **端口扫描**，工具是 `nmap`。\n\n"
        "- 第一步看端口\n- 第二步看网站\n\n"
        "1. 打开首页\n2. 抓包分析\n\n"
        "```bash\nnmap -sV target\nsqlmap -u url\n```\n\n"
        "| 步骤 | 结果 |\n| --- | --- |\n| 扫描 | 22/80 开放 |\n"
    )
    document = markdown_to_docx("测试题目 WP", "web · 300 pts", markdown)
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "逐步攻击过程" in text
    assert "端口扫描" in text
    assert "nmap -sV target" in text
    assert "第一步看端口" in text
    assert "1. 打开首页" in text
    assert len(document.tables) == 1
    assert document.tables[0].cell(1, 1).text == "22/80 开放"


def _bundle_challenge(client: TestClient, competition_id: str, title: str) -> str:
    challenge = client.post(
        "/challenges",
        json={
            "competition_id": competition_id,
            "title": title,
            "category": "web",
            "difficulty": 3,
            "points": 100,
            "description": "合集测试题",
            "env_url": "http://target",
            "goal_text": "",
        },
    ).json()
    return challenge["id"]


def test_competition_writeup_bundle_downloads_all_writeups(client: TestClient) -> None:
    competition = client.post(
        "/competitions", json={"name": "Bundle Cup", "notes": ""}
    ).json()
    ids = [
        _bundle_challenge(client, competition["id"], "Bundle One"),
        _bundle_challenge(client, competition["id"], "Bundle Two"),
    ]
    for challenge_id in ids:
        assert (
            client.post(
                f"/challenges/{challenge_id}/flags",
                json={"flag": f"flag{{{challenge_id}}}", "result": "correct"},
            ).status_code
            == 201
        )
    for challenge_id in ids:
        assert _await_writeup(client, challenge_id) is not None

    response = client.get(f"/competitions/{competition['id']}/writeup.docx")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(DOCX_MIME)
    assert "attachment" in response.headers["content-disposition"]

    text = "\n".join(p.text for p in Document(BytesIO(response.content)).paragraphs)
    assert "Bundle Cup · WP 合集" in text
    assert "Bundle One" in text and "Bundle Two" in text
    assert "已解决 2 题" in text and "收录 WP 2 篇" in text


def test_competition_writeup_bundle_lists_missing_and_404s_when_empty(
    client: TestClient,
) -> None:
    from cairn.server.db import get_conn

    competition = client.post(
        "/competitions", json={"name": "Gap Cup", "notes": ""}
    ).json()
    assert client.get(f"/competitions/{competition['id']}/writeup.docx").status_code == 404
    assert client.get("/competitions/comp_nope/writeup.docx").status_code == 404

    challenge_id = _bundle_challenge(client, competition["id"], "Solved No WP")
    assert (
        client.post(
            f"/challenges/{challenge_id}/flags",
            json={"flag": "flag{gap}", "result": "correct"},
        ).status_code
        == 201
    )
    assert _await_writeup(client, challenge_id) is not None
    # 模拟 WP 生成失败/被清掉：已解决但没有可收录的 writeup
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM challenge_writeups WHERE challenge_id = ?", (challenge_id,)
        )

    response = client.get(f"/competitions/{competition['id']}/writeup.docx")
    assert response.status_code == 200
    text = "\n".join(p.text for p in Document(BytesIO(response.content)).paragraphs)
    assert "未收录的已解决题目" in text
    assert "Solved No WP" in text
    assert "已解决 1 题" in text


def test_call_worker_llm_passes_timeout_to_post(monkeypatch) -> None:
    """Regression: _post_llm_json must receive the caller's timeout (the QA
    120s budget) — a NameError here killed every non-stream WP generation."""
    captured = {}

    def fake_post(self, *args, **kwargs):
        captured["timeout"] = kwargs.get("timeout")

        class _Resp:
            def raise_for_status(self):
                pass

            def json(self):
                return {"content": [{"type": "text", "text": "ok"}]}

        return _Resp()

    monkeypatch.setattr(writeup_service.requests.Session, "post", fake_post)
    env = {
        "ANTHROPIC_MODEL": "m",
        "ANTHROPIC_BASE_URL": "http://x",
        "ANTHROPIC_AUTH_TOKEN": "t",
    }
    out = writeup_service.call_worker_llm(env, "p", timeout=(1, 99))
    assert out == "ok"
    assert captured["timeout"] == (1, 99)
