"""P2 KB 桥：分词/打分/切块/渲染预算 + /kb/hint 端点 + dispatcher 插槽。"""
from __future__ import annotations

import json

import pytest

from zorvyn.server import kb_bridge


# --------------------------------------------------------------------- 分词与打分

def test_tokens_mixed_zh_en() -> None:
    toks = kb_bridge._tokens("PNG 宽高修复 unquote 路径穿越")
    assert "png" in toks and "unquote" in toks
    assert "宽高" in toks  # 中文 2-gram
    # 停用词/噪声不进
    assert "一个" not in toks


def test_detect_domain_anchors() -> None:
    dom, strength = kb_bridge.detect_domain("tcache poisoning 劫持堆指针")
    assert dom == "pwn" and strength >= 2
    dom2, _ = kb_bridge.detect_domain("php 反序列化 pop 链")
    assert dom2 == "web"


# --------------------------------------------------------------------- 索引与检索（真实 KB）

@pytest.fixture
def kb_ready():
    kb_bridge.reset_cache()
    if not kb_bridge.KB_ROOT.is_dir():
        pytest.skip(f"KB not present at {kb_bridge.KB_ROOT}")
    yield
    kb_bridge.reset_cache()


def test_index_build_from_real_kb(kb_ready) -> None:
    blocks, error = kb_bridge._ensure_index()
    assert error is None
    assert blocks is not None and len(blocks) > 500  # KB 自检口径：567 idx 条目


def test_search_hits_sql_section(kb_ready) -> None:
    outcome = kb_bridge.search_sections("宽字节注入 magic_quotes 绕过", "web")
    results = outcome["results"]
    assert results, "宽字节注入 should hit SQL.md sections"
    top = results[0]
    assert "SQL.md" in top["file"]
    assert top["L"].split("-")[0].isdigit()  # 出处带行号


def test_search_domain_demotion(kb_ready) -> None:
    # PWN 查询不应让 web 文章的 BigInt溢出 排前面（领域打压）
    outcome = kb_bridge.search_sections("tcache fastbin 堆溢出 劫持", "pwn", limit=5)
    assert outcome["results"]
    files = {r["file"] for r in outcome["results"][:3]}
    assert "SQL.md" not in files or outcome["results"][0]["file"] != "SQL.md"


def test_search_empty_query_returns_empty(kb_ready) -> None:
    assert kb_bridge.search_sections("   ")["results"] == []


def test_build_kb_hint_budget(kb_ready) -> None:
    block = kb_bridge.build_kb_hint("PHP 反序列化 phar 触发 __destruct", "web")
    assert block.startswith("\n")  # 渲染以换行开头，插槽拼接干净
    assert len(block) <= kb_bridge.KB_HINT_BUDGET + 200  # 头尾行余量
    assert "（" in block and ".md:" in block  # 带出处


def test_build_kb_hint_strips_dangling_tail() -> None:
    # 无索引环境下的纯渲染逻辑：命中全部超预算时返回空块
    from zorvyn.dispatcher import prompting

    assert prompting.kb_section("") == ""
    assert prompting.kb_section("   \n  ") == ""
    rendered = prompting.kb_section("\n### 参考打法\n- 测试（SQL.md:12）\n")
    assert "Knowledge Base Hits" in rendered
    assert "测试" in rendered


# --------------------------------------------------------------------- /kb/hint 端点

@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from zorvyn.server import db
    from zorvyn.server.app import app

    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def test_kb_hint_without_challenge_project(client) -> None:
    pid = client.post("/projects", json={"title": "p", "origin": "o", "goal": "g"}).json()["project"]["id"]
    payload = client.get("/kb/hint", params={"project_id": pid}).json()
    assert payload["kb_hint_available"] is False
    assert payload["reason"] == "no_challenge"


def test_kb_hint_by_query_direct(client, kb_ready) -> None:
    payload = client.get("/kb/hint", params={"q": "sqlmap tamper 空格过滤"}).json()
    assert payload["kb_hint_available"] is True
    assert payload["results"]
    assert ".md:" in payload["block"]


def test_kb_hint_unknown_kb_root_is_graceful(client, monkeypatch, tmp_path) -> None:
    # KB 根目录不存在：200 + 空块 + available=false，绝不 500
    monkeypatch.setattr(kb_bridge, "KB_ROOT", tmp_path / "nonexistent")
    kb_bridge.reset_cache()
    try:
        payload = client.get("/kb/hint", params={"q": "rsa small e"}).json()
        assert payload["kb_hint_available"] is False
        assert payload["block"] == ""
        assert payload.get("error")
    finally:
        kb_bridge.reset_cache()


def test_kb_hint_with_challenge_project(client, kb_ready) -> None:
    comp = client.post("/competitions", json={"name": "T", "notes": ""}).json()["id"]
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp, "title": "easy sqli",
              "category": "web", "points": 100,
              "description": "登录框存在报错注入，过滤了空格"},
    ).json()
    payload = client.get("/kb/hint", params={"project_id": challenge["project_id"]}).json()
    assert payload["kb_hint_available"] is True
    assert payload["domain_guess"] == "web"
    assert "SQL.md" in payload["block"]


# --------------------------------------------------------------------- dispatcher 插槽端到端

def test_explore_prompt_renders_kb_slot(tmp_path, monkeypatch, kb_ready) -> None:
    """mock 端到端粗粒度验证：explore prompt 含 KB 命中块（真实 KB 在场时）。"""
    from fastapi.testclient import TestClient

    from zorvyn.server import db
    from zorvyn.server.app import app

    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as client:
        comp = client.post("/competitions", json={"name": "T", "notes": ""}).json()["id"]
        challenge = client.post(
            "/challenges",
            json={"competition_id": comp, "title": "php 反序列化入口",
                  "category": "web", "points": 200,
                  "description": "unserialize 参数可控，存在 __destruct sink"},
        ).json()
        payload = client.get("/kb/hint", params={"project_id": challenge["project_id"]}).json()
        # 端到端跑 mock dispatcher 校验 prompt 组装是重活；这里验证插槽渲染函数
        # 与 client 返回的块能拼出完整段落即可（prompt 组装单测在 test_worker_tasks）。
        from zorvyn.dispatcher.prompting import kb_section

        rendered = kb_section(payload["block"])
        assert "Knowledge Base Hits" in rendered
        assert "PHP反序列化漏洞总结.md" in rendered or ".md:" in rendered


def test_kb_hint_json_shape(client) -> None:
    payload = client.get("/kb/hint", params={"q": ""}).json()
    assert set(payload.keys()) >= {"kb_hint_available", "block"}
    json.dumps(payload)  # 可序列化


# --------------------------------------------------------------------- P3：WP/traps/payload 检索

def test_search_wp_real_kb(kb_ready) -> None:
    hits = kb_bridge.search_wp("OLLVM flatten 混淆 state machine", limit=5)
    assert hits
    assert all(h["file"].endswith(".md") for h in hits)
    top = hits[0]
    assert top["one_liner"] or top["title"]  # 至少有一行简介
    # 打分排序
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True)


def test_search_wp_limit_cap(kb_ready) -> None:
    # limit 超上限被夹住
    hits = kb_bridge.search_wp("rsa", limit=999)
    assert len(hits) <= kb_bridge.SEARCH_LIMIT_CAP


def test_search_traps_real_kb(kb_ready) -> None:
    hits = kb_bridge.search_traps("filter 函数替换", limit=5)
    assert hits
    top = hits[0]
    assert top["attempt"] and top["reason"]


def test_search_all_mixed(kb_ready) -> None:
    outcome = kb_bridge.search_all("堆溢出 tcache 劫持", "pwn", limit=8)
    kinds = {r["kind"] for r in outcome["results"]}
    assert "wp" in kinds or "section" in kinds
    # PWN 领域加权后 WP 应该占前排
    assert outcome["domain_guess"] == "pwn"


def test_payload_section_by_alias(kb_ready) -> None:
    out = kb_bridge.payload_section("ssti")
    assert out["found"] is True
    assert "SSTI" in out["title"]
    assert out["source"].startswith("PAYLOAD-CHEATSHEET.md:")
    assert len(out["content"]) <= kb_bridge.PAYLOAD_SECTION_MAX_CHARS + 100


def test_payload_section_unknown_returns_available(kb_ready) -> None:
    out = kb_bridge.payload_section("不存在的漏洞类型xyz")
    assert out["found"] is False
    assert out["available"]  # 给调用方纠正用的列表


# --------------------------------------------------------------------- P3 端点

def test_kb_search_endpoint(client, kb_ready) -> None:
    payload = client.get("/kb/search", params={"q": "sqlmap tamper 空格过滤"}).json()
    assert payload["scope"] == "all"
    assert payload["results"]
    assert all("kind" in r for r in payload["results"])


def test_kb_search_requires_q(client) -> None:
    assert client.get("/kb/search").status_code == 422


def test_kb_payload_endpoint(client, kb_ready) -> None:
    payload = client.get("/kb/payload", params={"vuln": "deser"}).json()
    assert payload["found"] is True
    assert "反序列化" in payload["title"]
    # 别名表 + 截断提示
    assert "source" in payload and "content" in payload


def test_kb_wp_endpoint_with_filters(client, kb_ready) -> None:
    payload = client.get("/kb/wp", params={"q": "OLLVM flatten", "limit": 3}).json()
    assert payload["count"] <= 3
    if payload["count"]:
        top = payload["results"][0]
        assert "file" in top and "title" in top
    # year 过滤可用（不假设具体年份命中，只验证不 500 且结构对）
    payload2 = client.get("/kb/wp", params={"q": "rsa", "year": 2023}).json()
    assert all(str(r["year"]) == "2023" for r in payload2["results"])


def test_kb_hint_block_contains_selfserve_line(kb_ready) -> None:
    block = kb_bridge.build_kb_hint("php 反序列化 phar", "web")
    assert "/kb/search" in block  # P3 自助检索提示行在场
