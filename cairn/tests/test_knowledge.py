"""M8 复盘知识库：技法卡提炼 / 注入渲染 / CRUD / 归档 zip。"""
from __future__ import annotations

import io
import json
import zipfile

from fastapi.testclient import TestClient
import pytest

from cairn.server import db, knowledge
from cairn.server.app import app


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "cairn.db")
    with TestClient(app) as test_client:
        yield test_client


def _seed_solved_challenge(client: TestClient, category: str = "crypto", title: str = "RSA Easy", monkeypatch=None) -> dict:
    comp = client.post("/competitions", json={"name": "Knowledge CTF", "notes": ""}).json()["id"]
    challenge = client.post(
        "/challenges",
        json={
            "competition_id": comp,
            "title": title,
            "category": category,
            "points": 300,
            "description": "RSA with small e",
            "env_url": "",
            "goal_text": "get flag",
        },
    ).json()
    # 标 correct flag → 结题（自动 WP 由后台线程起草，与测试手插 WP 撞表，
    # 故 monkeypatch 掉 start_generation）
    monkeypatch.setattr(
        "cairn.server.writeup.start_generation", lambda _cid: True, raising=False
    )
    client.post(
        f"/challenges/{challenge['id']}/flags",
        json={"flag": "flag{test}", "result": "correct", "source": "manual"},
    )
    return challenge


# --------------------------------------------------------------------- 解析

def test_parse_cards_from_llm_output() -> None:
    text = '[{"title": "小指数开方", "points": "e=3 无填充时直接对 c 开三次方\\n配合 factordb"}]'
    cards = knowledge._parse_cards(text, "crypto")
    assert len(cards) == 1
    assert cards[0]["title"] == "小指数开方"
    assert "factordb" in cards[0]["points"]


def test_parse_cards_tolerates_wrapped_and_garbage() -> None:
    wrapped = '{"cards": [{"title": "t", "points": "p"}]}'
    assert len(knowledge._parse_cards(wrapped, "web")) == 1
    assert knowledge._parse_cards("not json at all", "web") == []
    assert knowledge._parse_cards('[{"title": "", "points": "p"}]', "web") == []


def test_parse_cards_caps_at_three() -> None:
    text = json.dumps([{"title": f"t{i}", "points": "p"} for i in range(6)])
    assert len(knowledge._parse_cards(text, "misc")) == 3


# --------------------------------------------------------------------- 沉淀

def test_distill_from_writeup_with_fake_llm(client: TestClient, monkeypatch) -> None:
    challenge = _seed_solved_challenge(client, monkeypatch=monkeypatch)
    # 先手动落一篇 WP（distill 的输入）
    with db.get_conn() as conn:
        now = "2026-01-01T00:00:00Z"
        conn.execute(
            "INSERT INTO challenge_writeups (challenge_id, markdown, model, generated_by, created_at, updated_at)"
            " VALUES (?, ?, 'test-model', 'llm', ?, ?)",
            (challenge["id"], "# WP\n用 factordb 分解了 n", now, now),
        )
        conn.commit()

    fake_output = json.dumps(
        [
            {"title": "小 e 直接开方", "points": "e 很小且无填充时对密文开 e 次方"},
            {"title": "先查 factordb", "points": "拿到 n 先丢 factordb，命中即白给"},
        ],
        ensure_ascii=False,
    )
    monkeypatch.setattr(
        "cairn.server.writeup.call_worker_llm", lambda env, prompt, timeout=None: fake_output
    )
    monkeypatch.setattr(
        "cairn.server.writeup._llm_candidates",
        lambda: [("fake", {"ANTHROPIC_MODEL": "m", "ANTHROPIC_BASE_URL": "http://x"})],
    )

    count = knowledge.distill_from_writeup(challenge["id"])
    assert count == 2
    cards = client.get("/techniques", params={"category": "crypto"}).json()
    titles = {card["title"] for card in cards}
    assert titles == {"小 e 直接开方", "先查 factordb"}
    assert all(card["origin"] == "llm" for card in cards)
    assert all(card["source_challenge_id"] == challenge["id"] for card in cards)


def test_distill_skips_challenge_without_writeup(client: TestClient, monkeypatch) -> None:
    challenge = _seed_solved_challenge(client, monkeypatch=monkeypatch)
    assert knowledge.distill_from_writeup(challenge["id"]) == 0


def test_distill_does_not_duplicate(client: TestClient, monkeypatch) -> None:
    challenge = _seed_solved_challenge(client, monkeypatch=monkeypatch)
    with db.get_conn() as conn:
        now = "2026-01-01T00:00:00Z"
        conn.execute(
            "INSERT INTO challenge_writeups (challenge_id, markdown, model, generated_by, created_at, updated_at)"
            " VALUES (?, '# WP', 'm', 'llm', ?, ?)",
            (challenge["id"], now, now),
        )
        conn.commit()
    monkeypatch.setattr(
        "cairn.server.writeup.call_worker_llm",
        lambda env, prompt, timeout=None: json.dumps([{"title": "t", "points": "p"}]),
    )
    monkeypatch.setattr(
        "cairn.server.writeup._llm_candidates",
        lambda: [("fake", {"ANTHROPIC_MODEL": "m", "ANTHROPIC_BASE_URL": "http://x"})],
    )
    assert knowledge.distill_from_writeup(challenge["id"]) == 1
    # 第二次调用：已有该题沉淀 → 0
    assert knowledge.distill_from_writeup(challenge["id"]) == 0
    assert len(client.get("/techniques").json()) == 1


def test_distill_llm_failure_is_silent(client: TestClient, monkeypatch) -> None:
    challenge = _seed_solved_challenge(client, monkeypatch=monkeypatch)
    with db.get_conn() as conn:
        now = "2026-01-01T00:00:00Z"
        conn.execute(
            "INSERT INTO challenge_writeups (challenge_id, markdown, model, generated_by, created_at, updated_at)"
            " VALUES (?, '# WP', 'm', 'llm', ?, ?)",
            (challenge["id"], now, now),
        )
        conn.commit()

    from cairn.server.writeup import WriteupError

    def boom(env, prompt, timeout=None):
        raise WriteupError("LLM API unreachable")

    monkeypatch.setattr("cairn.server.writeup.call_worker_llm", boom)
    monkeypatch.setattr(
        "cairn.server.writeup._llm_candidates", lambda: [("fake", {"ANTHROPIC_MODEL": "m"})]
    )
    assert knowledge.distill_from_writeup(challenge["id"]) == 0  # 不抛、0 张


# --------------------------------------------------------------------- 注入

def test_cards_for_category_ranking_and_cap(client: TestClient) -> None:
    with db.get_conn() as conn:
        for i in range(5):
            conn.execute(
                "INSERT INTO technique_cards (id, category, title, points, times_used, created_at)"
                " VALUES (?, 'web', ?, 'p', ?, ?)",
                (f"tc{i:03d}", f"card-{i}", 5 - i, f"2026-01-0{min(i + 1, 9)}T00:00:00Z"),
            )
        conn.commit()
    with db.get_conn() as conn:
        cards = knowledge.cards_for_category(conn, "web")
    # 候选池放宽到 TOP_POOL（排序仍按 times_used DESC），池内由
    # rotate_cards_for_injection 轮转取注入批——防 Top3 自我强化。
    # 卡数少于 TOP_POOL 时返回全部。
    assert len(cards) == 5
    assert [card["title"] for card in cards] == ["card-0", "card-1", "card-2", "card-3", "card-4"]


def test_rotate_cards_for_injection_round_robin(client: TestClient) -> None:
    """池 > 注入量时轮转：连取三批，第一批 tc0-2、第二批 tc3-4+tc0，第三批 tc1-3。"""
    with db.get_conn() as conn:
        for i in range(5):
            conn.execute(
                "INSERT INTO technique_cards (id, category, title, points, times_used, created_at)"
                " VALUES (?, 'web', ?, 'p', ?, ?)",
                (f"tc{i:03d}", f"card-{i}", 5 - i, f"2026-01-0{min(i + 1, 9)}T00:00:00Z"),
            )
        # 轮转游标是全局 counters——其他测试可能已推过，归零保证确定性
        conn.execute("DELETE FROM counters WHERE name = 'technique_injection_round'")
        conn.commit()
        pool = knowledge.cards_for_category(conn, "web")
        first = knowledge.rotate_cards_for_injection(conn, pool)
        second = knowledge.rotate_cards_for_injection(conn, pool)
        third = knowledge.rotate_cards_for_injection(conn, pool)
    assert [c["title"] for c in first] == ["card-0", "card-1", "card-2"]
    assert [c["title"] for c in second] == ["card-3", "card-4", "card-0"]
    assert [c["title"] for c in third] == ["card-1", "card-2", "card-3"]
    # 池不大于注入量时全取，不轮转
    with db.get_conn() as conn:
        small = knowledge.rotate_cards_for_injection(conn, pool[:2])
    assert [c["title"] for c in small] == ["card-0", "card-1"]


def test_mark_used_only_counts_injected_cards(client: TestClient) -> None:
    """显式 card_ids 时只对实际注入的卡计数，池内其他卡不动。"""
    with db.get_conn() as conn:
        for i in range(4):
            conn.execute(
                "INSERT INTO technique_cards (id, category, title, points, times_used, created_at)"
                " VALUES (?, 'web', ?, 'p', 0, ?)",
                (f"tc{i:03d}", f"card-{i}", f"2026-01-0{min(i + 1, 9)}T00:00:00Z"),
            )
        conn.commit()
        knowledge.mark_used(conn, "web", ["tc000", "tc001"])
        conn.commit()
        rows = {
            row["id"]: row["times_used"]
            for row in conn.execute("SELECT id, times_used FROM technique_cards")
        }
    assert rows["tc000"] == 1 and rows["tc001"] == 1
    assert rows["tc002"] == 0 and rows["tc003"] == 0


def test_mark_used_increments_hit_cards(client: TestClient) -> None:
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO technique_cards (id, category, title, points, times_used, created_at)"
            " VALUES ('tc100', 'pwn', 'top', 'p', 2, '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO technique_cards (id, category, title, points, times_used, created_at)"
            " VALUES ('tc101', 'crypto', 'other', 'p', 0, '2026-01-01T00:00:00Z')"
        )
        conn.commit()
    with db.get_conn() as conn:
        knowledge.mark_used(conn, "pwn")
        row = conn.execute("SELECT times_used FROM technique_cards WHERE id = 'tc100'").fetchone()
        untouched = conn.execute("SELECT times_used FROM technique_cards WHERE id = 'tc101'").fetchone()
    assert row["times_used"] == 3
    assert untouched["times_used"] == 0


def test_render_cards_block_format() -> None:
    block = knowledge.render_cards_block(
        [{"title": "小 e 开方", "points": "第一行\n第二行", "source_title": "RSA Easy", "times_used": 1}]
    )
    assert "历史技法卡" in block
    assert "小 e 开方" in block
    assert "来自「RSA Easy」" in block
    assert "- 第一行" in block and "- 第二行" in block


# --------------------------------------------------------------------- 注入端到端（export 端点）

def test_techniques_export_returns_cards(client: TestClient) -> None:
    comp = client.post("/competitions", json={"name": "T", "notes": ""}).json()["id"]
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp, "title": "Web Card", "category": "web", "points": 100},
    ).json()
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO technique_cards (id, category, title, points, source_challenge_id, source_title, origin, created_at)"
            " VALUES ('tc200', 'web', '先看备份文件', '.git .bak 优先', NULL, '', 'manual', '2026-01-01T00:00:00Z')"
        )
        conn.commit()

    response = client.get(f"/projects/{challenge['project_id']}/export", params={"format": "techniques"})
    assert response.status_code == 200
    assert "先看备份文件" in response.text

    # times_used 被计数
    cards = client.get("/techniques", params={"category": "web"}).json()
    assert cards[0]["times_used"] == 1


def test_techniques_export_empty_for_plain_project(client: TestClient) -> None:
    pid = client.post("/projects", json={"title": "p", "origin": "o", "goal": "g"}).json()["project"]["id"]
    response = client.get(f"/projects/{pid}/export", params={"format": "techniques"})
    assert response.status_code == 200
    assert response.text == ""


# --------------------------------------------------------------------- CRUD

def test_technique_crud_and_validation(client: TestClient) -> None:
    created = client.post(
        "/techniques",
        json={"category": "misc", "title": "手写卡", "points": "要点 A\\n要点 B"},
    )
    assert created.status_code == 201, created.text
    card = created.json()
    assert card["origin"] == "manual"
    assert card["id"].startswith("tc")

    updated = client.put(
        f"/techniques/{card['id']}",
        json={"category": "misc", "title": "改名", "points": "新要点", "source_title": "来源"},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "改名"

    assert client.post("/techniques", json={"category": "stego", "title": "x", "points": "y"}).status_code == 422

    assert client.delete(f"/techniques/{card['id']}").status_code == 204
    assert client.delete(f"/techniques/{card['id']}").status_code == 404


# --------------------------------------------------------------------- 归档

def test_competition_archive_zip(client: TestClient, monkeypatch) -> None:
    challenge = _seed_solved_challenge(client, monkeypatch=monkeypatch)
    # 落 WP + 技法卡让归档有内容
    with db.get_conn() as conn:
        now = "2026-01-01T00:00:00Z"
        conn.execute(
            "INSERT INTO challenge_writeups (challenge_id, markdown, model, generated_by, created_at, updated_at)"
            " VALUES (?, '# WP 正文', 'm', 'llm', ?, ?)",
            (challenge["id"], now, now),
        )
        conn.execute(
            "INSERT INTO technique_cards (id, category, title, points, source_challenge_id, source_title, origin, created_at)"
            " VALUES ('tc300', 'crypto', '归档卡', 'p', ?, 'RSA Easy', 'llm', ?)",
            (challenge["id"], now),
        )
        conn.commit()

    response = client.get("/competitions/comp001/archive")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert "competition.json" in names
        payload = json.loads(archive.read("competition.json"))
        assert payload["competition"]["id"] == "comp001"
        assert len(payload["challenges"]) == 1
        assert payload["writeups"][0]["markdown"] == "# WP 正文"
        assert payload["technique_cards"][0]["title"] == "归档卡"
        graphs = [name for name in names if name.startswith("graphs/")]
        assert graphs, "attack graph YAML should be archived"
        yaml_text = archive.read(graphs[0]).decode("utf-8")
        assert "facts" in yaml_text


def test_competition_archive_404(client: TestClient) -> None:
    assert client.get("/competitions/comp999/archive").status_code == 404
