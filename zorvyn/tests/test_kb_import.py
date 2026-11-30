"""KB 技法卡导入：解析过滤 / points 组装 / 幂等同步 / CLI 端到端。"""
from __future__ import annotations

import json

import pytest

from zorvyn.server import db, kb_import


# --------------------------------------------------------------------- points 组装

def test_build_points_full_structure() -> None:
    raw = {
        "signal": "PNG 打不开且 IHDR CRC 报错",
        "steps": ["检查文件头", "修宽高", "重算 CRC"],
        "traps": ["不要只看前 8 字节", "工具版本差异"],
        "auto_traps": [{"case": "手写 CRC 脚本 → 失败：用现成的更快", "source": "x.full.md"}],
        "tools": ["pngcheck", "TweakPNG"],
    }
    points = kb_import._build_points(raw)
    assert points.startswith("信号: PNG 打不开且 IHDR CRC 报错")
    assert "步骤:" in points and "- 检查文件头" in points
    assert "常见坑:" in points
    assert "失败案例: 手写 CRC 脚本" in points
    assert "工具: pngcheck, TweakPNG" in points
    # traps 只取前 2 条
    assert "第三" not in points


def test_build_points_truncates_whole_lines() -> None:
    long_step = "x" * 300
    raw = {"signal": "s", "steps": [long_step, long_step, long_step]}
    points = kb_import._build_points(raw)
    assert len(points) <= kb_import.POINTS_BUDGET
    # 超预算的行整行丢弃，不出现半句
    assert points.count(long_step) < 3


def test_build_points_drops_dangling_section_header() -> None:
    # 步骤段被截光时，"步骤:" 段头不应残留
    raw = {"signal": "s" * 60, "steps": ["y" * 790, "z" * 60]}
    points = kb_import._build_points(raw)
    assert not points.rstrip().endswith("步骤:")
    # 常见坑同理
    raw2 = {"signal": "s", "steps": ["ok"], "traps": ["t" * 790, "u" * 60]}
    points2 = kb_import._build_points(raw2)
    assert not points2.rstrip().endswith("常见坑:")


def test_build_points_empty_steps_only() -> None:
    # 全空字段也能出个信号行，不至于空 points
    assert kb_import._build_points({"signal": "只有信号"}) == "信号: 只有信号"


# --------------------------------------------------------------------- 解析过滤

def _kb_json(cards: list[dict]) -> str:
    return json.dumps({"techniques": cards, "coverage": {}}, ensure_ascii=False)


def test_parse_kb_techniques_filters_and_maps() -> None:
    text = _kb_json([
        {
            "id": "t001-png-crc",
            "name": "PNG 宽高修复",
            "domain": "misc",
            "signal": "PNG IHDR CRC 异常",
            "steps": ["改宽高", "重算 CRC"],
            "traps": [],
            "tools": ["TweakPNG"],
            "review_status": "verified",
        },
        {
            "id": "t002-unverified",
            "name": "没核验的卡",
            "domain": "web",
            "signal": "s",
            "steps": ["x"],
            "review_status": "unverified",
        },
        {
            "id": "t003-forensic",
            "name": "取证卡",
            "domain": "forensic",
            "signal": "内存镜像",
            "steps": ["volatility"],
            "review_status": "verified",
        },
    ])
    cards = kb_import.parse_kb_techniques(text)
    assert len(cards) == 2  # unverified 被过滤
    assert cards[0]["id"] == "kb_t001-png-crc"
    assert cards[0]["category"] == "misc"
    assert cards[1]["category"] == "misc"  # forensic → misc
    assert cards[0]["source_title"] == kb_import.KB_SOURCE_TITLE


def test_parse_kb_techniques_accepts_bare_list() -> None:
    text = json.dumps([{"id": "t1", "name": "n", "domain": "web",
                        "signal": "s", "steps": ["x"], "review_status": "verified"}])
    cards = kb_import.parse_kb_techniques(text)
    assert len(cards) == 1 and cards[0]["category"] == "web"


def test_parse_kb_techniques_skips_malformed_entries() -> None:
    text = _kb_json([
        {"id": "", "name": "无 id", "domain": "web", "signal": "s", "review_status": "verified"},
        {"id": "t2", "name": "", "domain": "web", "signal": "s", "review_status": "verified"},
        "not a dict",
    ])
    assert kb_import.parse_kb_techniques(text) == []


def test_parse_kb_techniques_unknown_domain_falls_to_misc() -> None:
    text = _kb_json([{"id": "t9", "name": "新领域", "domain": "quantum",
                      "signal": "s", "steps": ["x"], "review_status": "verified"}])
    cards = kb_import.parse_kb_techniques(text)
    assert cards[0]["category"] == "misc"


# --------------------------------------------------------------------- 同步

@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with db.get_conn() as conn:
        yield conn


def test_sync_insert_and_upsert_keeps_usage(conn) -> None:
    cards = [
        {"id": "kb_t1", "category": "web", "title": "卡一", "points": "p1", "source_title": "KB"},
        {"id": "kb_t2", "category": "pwn", "title": "卡二", "points": "p2", "source_title": "KB"},
    ]
    upserted, removed = kb_import.sync_kb_cards(conn, cards)
    assert (upserted, removed) == (2, 0)

    # 实战打了几场：times_used 被注入计数推高
    conn.execute("UPDATE technique_cards SET times_used = 7 WHERE id = 'kb_t1'")

    # 知识库更新：kb_t1 改名、kb_t2 删除、新增 kb_t3 → 重导不清零计数
    cards2 = [
        {"id": "kb_t1", "category": "web", "title": "卡一 v2", "points": "p1 new", "source_title": "KB"},
        {"id": "kb_t3", "category": "crypto", "title": "卡三", "points": "p3", "source_title": "KB"},
    ]
    upserted, removed = kb_import.sync_kb_cards(conn, cards2)
    assert (upserted, removed) == (2, 1)  # kb_t2 被移除
    row1 = conn.execute("SELECT * FROM technique_cards WHERE id = 'kb_t1'").fetchone()
    assert row1["title"] == "卡一 v2" and row1["points"] == "p1 new"
    assert row1["times_used"] == 7  # 实战计数保留
    ids = {row["id"] for row in conn.execute("SELECT id FROM technique_cards")}
    assert ids == {"kb_t1", "kb_t3"}


def test_sync_never_touches_non_kb_cards(conn) -> None:
    # 实战卡（origin=llm）与手动卡不被「知识库已删除」逻辑误伤
    now = "2026-01-01T00:00:00Z"
    conn.execute(
        "INSERT INTO technique_cards (id, category, title, points, source_title, origin, times_used, created_at)"
        " VALUES ('tc001', 'misc', '实战卡', 'p', '某题', 'llm', 3, ?)",
        (now,),
    )
    conn.execute(
        "INSERT INTO technique_cards (id, category, title, points, source_title, origin, times_used, created_at)"
        " VALUES ('tc002', 'misc', '手写卡', 'p', '', 'manual', 0, ?)",
        (now,),
    )
    upserted, removed = kb_import.sync_kb_cards(conn, [{"id": "kb_t1", "category": "misc",
                                                       "title": "k", "points": "p", "source_title": "KB"}])
    assert (upserted, removed) == (1, 0)
    remaining = {row["id"] for row in conn.execute("SELECT id FROM technique_cards")}
    assert remaining == {"tc001", "tc002", "kb_t1"}


def test_sync_empty_list_noop(conn) -> None:
    upserted, removed = kb_import.sync_kb_cards(conn, [])
    assert (upserted, removed) == (0, 0)


# --------------------------------------------------------------------- 注入端到端

def test_imported_cards_flow_into_injection(tmp_path, monkeypatch) -> None:
    """导入的卡与实战卡同池：轮转注入对 origin 无感知（P1 的验收标准）。"""
    from fastapi.testclient import TestClient
    from zorvyn.server.app import app

    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    comp = {"id": "comp999"}
    with TestClient(app) as client:
        challenge = client.post(
            "/challenges",
            json={"competition_id": client.post("/competitions", json={"name": "T", "notes": ""}).json()["id"],
                  "title": "Web 题", "category": "web", "points": 100},
        ).json()
        with db.get_conn() as conn:
            upserted, _ = kb_import.sync_kb_cards(conn, [
                {"id": "kb_w1", "category": "web", "title": "先看备份文件", "points": ".git .bak 优先",
                 "source_title": "KB"},
            ])
            assert upserted == 1
        response = client.get(f"/projects/{challenge['project_id']}/export",
                              params={"format": "techniques"})
        assert response.status_code == 200
        assert "先看备份文件" in response.text
        cards = client.get("/techniques", params={"category": "web"}).json()
        assert any(card["origin"] == "kb_import" for card in cards)
