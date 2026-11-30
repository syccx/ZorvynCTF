from __future__ import annotations

import threading
import time
from io import BytesIO

from docx import Document
from fastapi.testclient import TestClient
import pytest

from zorvyn.server import db, writeup as writeup_service
from zorvyn.server.routers.writeup import DOCX_MIME
from zorvyn.server.app import app
from zorvyn.server.docx_export import markdown_to_docx


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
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
        if probe.status_code == 200 and probe.json()['markdown'] and not writeup_service.is_generating(challenge_id):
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
        writeup_service, "call_worker_llm", lambda env, prompt, **kwargs: markdown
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
    assert status.json() == {"status": "idle", "has_writeup": False, 'generating_modes':[], 'variants':{}}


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
    assert _await_writeup(client, challenge_id) is not None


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
    from zorvyn.server.db import get_conn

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


# ---------------------------------------------------------------- 复盘包导出 --

def _prepare_archive_competition(client: TestClient) -> dict:
    """两道已解出题：一道有 WP+附件，一道只有 WP；一道未解出（不应收录）。"""
    import io

    competition = client.post(
        "/competitions", json={"name": "复盘杯", "notes": ""}
    ).json()
    with_wp = _bundle_challenge(client, competition["id"], "有Writeup的题")
    no_wp = _bundle_challenge(client, competition["id"], "缺WP/的题")
    unsolved = _bundle_challenge(client, competition["id"], "未解出的题")
    for challenge_id in (with_wp, no_wp):
        assert (
            client.post(
                f"/challenges/{challenge_id}/flags",
                json={"flag": f"flag{{{challenge_id}}}", "result": "correct"},
            ).status_code
            == 201
        )
    assert _await_writeup(client, with_wp) is not None
    assert _await_writeup(client, no_wp) is not None
    # 模拟 no_wp 的 WP 丢失；unsolved 保持无 WP 也未解出
    from zorvyn.server.db import get_conn

    with get_conn() as conn:
        conn.execute("DELETE FROM challenge_writeups WHERE challenge_id = ?", (no_wp,))
        conn.execute("DELETE FROM challenge_writeup_versions WHERE challenge_id = ?", (no_wp,))
    # 有 WP 的题传一个附件
    assert (
        client.post(
            f"/challenges/{with_wp}/attachments",
            files={"file": ("chall.zip", io.BytesIO(b"PK\x03\x04fake"), "application/zip")},
        ).status_code
        == 201
    )
    return {"competition_id": competition["id"], "with_wp": with_wp, "no_wp": no_wp}


def test_export_archive_layout_and_contents(client: TestClient) -> None:
    import zipfile

    data = _prepare_archive_competition(client)
    response = client.get(
        f"/competitions/{data['competition_id']}/export-archive.zip"
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"

    zf = zipfile.ZipFile(BytesIO(response.content))
    names = zf.namelist()
    # 根 = 赛事名；题目文件夹按题名；题目/ 有信息 docx + 附件；WP/ 只在有 WP 的题
    assert "复盘杯/有Writeup的题/题目/题目信息.docx" in names
    assert "复盘杯/有Writeup的题/题目/chall.zip" in names
    assert "复盘杯/有Writeup的题/WP/有Writeup的题-WP.docx" in names
    # 文件名含非法字符 / 被清洗
    assert "复盘杯/缺WP_的题/题目/题目信息.docx" in names
    assert "复盘杯/缺WP_的题/WP" not in " ".join(names)
    # 未解出题不收录
    assert not any("未解出的题" in n for n in names)
    # 缺 WP 清单
    listing = [n for n in names if n.endswith("缺WP清单.txt")]
    assert listing, "missing-wp listing should exist"
    assert "缺WP/的题" in zf.read(listing[0]).decode("utf-8")
    # 题目信息里不出现 flag（flag 只在 WP 里）
    import re as _re

    from docx import Document as _Doc

    info_doc = _Doc(BytesIO(zf.read("复盘杯/有Writeup的题/题目/题目信息.docx")))
    info_text = "\n".join(p.text for p in info_doc.paragraphs)
    assert "flag{" not in info_text
    assert "题面描述" in info_text
    # 附件字节原样
    assert zf.read("复盘杯/有Writeup的题/题目/chall.zip") == b"PK\x03\x04fake"


def test_export_archive_404_when_nothing_solved_or_unknown_competition(
    client: TestClient,
) -> None:
    competition = client.post("/competitions", json={"name": "空杯", "notes": ""}).json()
    _bundle_challenge(client, competition["id"], "没解出")
    assert (
        client.get(f"/competitions/{competition['id']}/export-archive.zip").status_code
        == 404
    )
    assert client.get("/competitions/comp_nope/export-archive.zip").status_code == 404


def test_export_archive_duplicate_titles_get_distinct_folders(
    client: TestClient,
) -> None:
    import zipfile

    competition = client.post("/competitions", json={"name": "重名杯", "notes": ""}).json()
    ids = [
        _bundle_challenge(client, competition["id"], "同名题"),
        _bundle_challenge(client, competition["id"], "同名题"),
    ]
    for challenge_id in ids:
        assert (
            client.post(
                f"/challenges/{challenge_id}/flags",
                json={"flag": "flag{x}", "result": "correct"},
            ).status_code
            == 201
        )
        assert _await_writeup(client, challenge_id) is not None

    response = client.get(f"/competitions/{competition['id']}/export-archive.zip")
    zf = zipfile.ZipFile(BytesIO(response.content))
    folders = {n.split("/")[1] for n in zf.namelist() if n.count('/') >= 2}
    assert folders == {"同名题", "同名题(2)"}


# ------------------------------------------------- 效果归因（2026-11-19）

def test_build_prompt_includes_injected_cards_section() -> None:
    """context 里有注入卡时，WP prompt 带上「攻坚时注入的技法卡」字段。"""
    context = {
        "challenge": {"title": "t", "category": "web", "difficulty": None,
                      "points": 100, "description": "", "env_url": "",
                      "goal_text": "", "solved_at": None, "id": "ch1"},
        "facts": [], "intents": [], "hints": [], "flags": [],
        "event_digest": {}, "recent_outcomes": [],
        "injected_cards": [{"id": "kb_t004-ssti", "title": "SSTI 引擎识别"}],
    }
    prompt = writeup_service.build_prompt(context)
    assert "攻坚时注入的技法卡" in prompt
    assert "SSTI 引擎识别" in prompt


def test_build_prompt_omits_cards_section_when_empty() -> None:
    """没有注入卡记录时不带该字段（旧题/手动题不受影响）。"""
    context = {
        "challenge": {"title": "t", "category": "web", "difficulty": None,
                      "points": 100, "description": "", "env_url": "",
                      "goal_text": "", "solved_at": None, "id": "ch1"},
        "facts": [], "intents": [], "hints": [], "flags": [],
        "event_digest": {}, "recent_outcomes": [],
    }
    prompt = writeup_service.build_prompt(context)
    assert "攻坚时注入的技法卡" not in prompt


def test_techniques_injection_recorded_for_attribution(client: TestClient) -> None:
    """export?format=techniques 注入选卡后落 technique.injected 事件。"""
    comp = client.post("/competitions", json={"name": "Attr CTF", "notes": ""}).json()["id"]
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp, "title": "A", "category": "web",
              "points": 100, "description": "", "env_url": "", "goal_text": ""},
    ).json()
    project_id = challenge["project_id"]
    with db.get_conn() as conn:
        for i in range(12):
            conn.execute(
                "INSERT INTO technique_cards (id, category, title, points, times_used, created_at)"
                " VALUES (?, 'web', ?, 'p', 0, '2026-01-01T00:00:00Z')",
                (f"tc{i:03d}", f"卡{i}"),
            )
        conn.commit()

    resp = client.get(f"/projects/{project_id}/export", params={"format": "techniques"})
    assert resp.status_code == 200
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT payload FROM events WHERE project_id = ? AND kind = 'technique.injected'",
            (project_id,),
        ).fetchall()
    assert len(rows) == 1
    import json as _json
    payload = _json.loads(rows[0]["payload"])
    assert payload["category"] == "web"
    assert 1 <= len(payload["card_ids"]) <= 3
    assert len(payload["card_ids"]) == len(payload["card_titles"])


def test_gather_context_dedupes_injected_cards(client: TestClient) -> None:
    """多轮注入同一张卡 → gather_context 去重保序。"""
    from zorvyn.server.services import record_event

    comp = client.post("/competitions", json={"name": "Dedup CTF", "notes": ""}).json()["id"]
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp, "title": "B", "category": "web",
              "points": 100, "description": "", "env_url": "", "goal_text": ""},
    ).json()
    project_id = challenge["project_id"]
    with db.get_conn() as conn:
        for i in range(3):  # 三轮注入，tc000 重复出现
            record_event(
                conn, "technique.injected", project_id=project_id,
                payload={"card_ids": ["tc000", f"tc{i+1:03d}"],
                         "card_titles": ["卡零", f"卡{i+1}"], "category": "web"},
            )
        conn.commit()

    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM challenges WHERE id = ?", (challenge["id"],)).fetchone()
        context = writeup_service.gather_context(conn, row)
    ids = [card["id"] for card in context["injected_cards"]]
    assert ids == ["tc000", "tc001", "tc002", "tc003"]


def test_gather_context_ignores_malformed_injected_card_payloads(client: TestClient) -> None:
    from zorvyn.server.services import record_event

    comp = client.post("/competitions", json={"name": "Malformed CTF", "notes": ""}).json()["id"]
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp, "title": "C", "category": "web", "points": 100,
              "description": "", "env_url": "", "goal_text": ""},
    ).json()
    with db.get_conn() as conn:
        record_event(conn, "technique.injected", project_id=challenge["project_id"],
                     payload={"card_ids": None, "card_titles": 7})
        record_event(conn, "technique.injected", project_id=challenge["project_id"],
                     payload=["not", "an", "object"])
        row = conn.execute("SELECT * FROM challenges WHERE id = ?", (challenge["id"],)).fetchone()
        context = writeup_service.gather_context(conn, row)
    assert context["injected_cards"] == []


def test_gather_context_caps_injected_cards(client: TestClient) -> None:
    from zorvyn.server.services import record_event

    comp = client.post("/competitions", json={"name": "Large CTF", "notes": ""}).json()["id"]
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp, "title": "D", "category": "web", "points": 100,
              "description": "", "env_url": "", "goal_text": ""},
    ).json()
    with db.get_conn() as conn:
        record_event(
            conn, "technique.injected", project_id=challenge["project_id"],
            payload={"card_ids": [f"tc{i}" for i in range(100)],
                     "card_titles": [f"card {i}" for i in range(100)]},
        )
        row = conn.execute("SELECT * FROM challenges WHERE id = ?", (challenge["id"],)).fetchone()
        context = writeup_service.gather_context(conn, row)
    assert len(context["injected_cards"]) <= writeup_service.MAX_WRITEUP_INJECTED_CARDS
