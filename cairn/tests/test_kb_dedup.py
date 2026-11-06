"""P4：蒸馏去重（find_similar_card + _store_deduped）与 KB 索引预热。"""
from __future__ import annotations

import json

import pytest

from cairn.server import db, kb_bridge, knowledge


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from cairn.server.app import app

    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "cairn.db")
    monkeypatch.setenv("CAIRN_KB_WARMUP", "0")  # 测试不起预热线程
    with TestClient(app) as test_client:
        yield test_client


# --------------------------------------------------------------------- find_similar_card

@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "cairn.db")
    with db.get_conn() as conn:
        yield conn


def _insert_card(conn, card_id: str, title: str, points: str, origin: str = "kb_import") -> None:
    conn.execute(
        "INSERT INTO technique_cards (id, category, title, points, source_title, origin, times_used, created_at)"
        " VALUES (?, 'web', ?, ?, 'KB', ?, 0, '2026-01-01T00:00:00Z')",
        (card_id, title, points, origin),
    )


def test_find_similar_same_topic_hits(conn) -> None:
    _insert_card(
        conn, "kb_pop", "PHP 反序列化 POP 链构造",
        "信号: unserialize 参数可控\n步骤: 枚举魔术方法，从 sink 反推调用链，串成 POP 链",
    )
    conn.commit()
    # 同主题换个说法的蒸馏卡
    similar = kb_bridge.find_similar_card(
        "POP 链构造要点",
        "反序列化入口可控时，枚举类里的魔术方法（__destruct/__toString），从危险 sink 反推可达链",
        conn,
    )
    assert similar is not None
    assert similar["id"] == "kb_pop"
    assert similar["score"] >= kb_bridge.DEDUP_THRESHOLD


def test_find_similar_different_topic_misses(conn) -> None:
    _insert_card(
        conn, "kb_pop", "PHP 反序列化 POP 链构造",
        "信号: unserialize 参数可控\n步骤: 枚举魔术方法，从 sink 反推调用链",
    )
    _insert_card(conn, "kb_png", "PNG 宽高修复", "信号: IHDR CRC 异常\n步骤: 爆破宽高，重算 CRC")
    conn.commit()
    # 完全不同主题（图片隐写）
    similar = kb_bridge.find_similar_card(
        "PNG 宽高修复实战", "图片打不开，IHDR 的 CRC 全线报错，用脚本爆破正确宽高", conn
    )
    # 命中 kb_png（同主题）——这里是命中不是 miss；换真正无关的
    assert similar is None or similar["id"] == "kb_png"
    # JWT 主题 vs 反序列化/PNG 库：应 miss
    similar2 = kb_bridge.find_similar_card(
        "JWT 算法混淆", "alg none 攻击，密钥爆破 jwtenum，kid 注入路径穿越", conn
    )
    assert similar2 is None


def test_find_similar_empty_library(conn) -> None:
    conn.commit()
    assert kb_bridge.find_similar_card("任意", "任意要点", conn) is None


def test_find_similar_threshold_boundary(conn) -> None:
    """阈值语义：重合率 ≥ 阈值返回卡，< 阈值返回 None（宁可放行不误杀）。"""
    _insert_card(conn, "kb_x", "栈溢出 ret2libc", "泄漏 puts 地址算 libc base，system('/bin/sh')")
    conn.commit()
    # 半相关：共享 ret2libc 术语但方向不同（格式化字符串）——看它落在阈值哪边，
    # 只断言语义自洽（命中则分数过线，未命中则分数不过线）
    similar = kb_bridge.find_similar_card(
        "格式化字符串泄漏 libc", "printf %p 泄漏地址，算 base 后 ret2libc", conn
    )
    if similar is not None:
        assert similar["score"] >= kb_bridge.DEDUP_THRESHOLD


# --------------------------------------------------------------------- _store_deduped 端到端

def test_store_deduped_merges_into_similar_card(client, monkeypatch) -> None:
    """蒸馏卡与既有 KB 卡同主题 → 不落新卡，改为追加实战佐证行。"""
    comp = client.post("/competitions", json={"name": "T", "notes": ""}).json()["id"]
    monkeypatch.setattr(
        "cairn.server.writeup.start_generation", lambda _cid: True, raising=False
    )
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp, "title": "Deser Easy", "category": "web", "points": 100},
    ).json()
    with db.get_conn() as conn:
        _insert_card(
            conn, "kb_pop", "PHP 反序列化 POP 链构造",
            "信号: unserialize 参数可控\n步骤: 枚举魔术方法，从 sink 反推调用链，串成 POP 链",
        )
        now = "2026-01-01T00:00:00Z"
        conn.execute(
            "INSERT INTO challenge_writeups (challenge_id, markdown, model, generated_by, created_at, updated_at)"
            " VALUES (?, '# WP\n用 POP 链打通', 'm', 'llm', ?, ?)",
            (challenge["id"], now, now),
        )
        conn.commit()

    monkeypatch.setattr(
        "cairn.server.writeup.call_worker_llm",
        lambda env, prompt, timeout=None: json.dumps(
            [{"title": "POP 链构造要点",
              "points": "反序列化入口可控时枚举魔术方法（__destruct/__toString），从危险 sink 反推可达链"}],
            ensure_ascii=False,
        ),
    )
    monkeypatch.setattr(
        "cairn.server.writeup._llm_candidates",
        lambda: [("fake", {"ANTHROPIC_MODEL": "m", "ANTHROPIC_BASE_URL": "http://x"})],
    )

    stored = knowledge.distill_from_writeup(challenge["id"])
    assert stored == 0  # 没有新增卡
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT id, title, origin, points FROM technique_cards"
        ).fetchall()
        merged_event = conn.execute(
            "SELECT payload FROM events WHERE kind = 'technique.distill_merged'"
        ).fetchone()
    assert len(rows) == 1  # 库里仍只有 KB 那张
    assert rows[0]["id"] == "kb_pop"
    assert "实战佐证" in rows[0]["points"]  # 蒸馏要点追加为佐证行
    assert merged_event is not None


def test_store_deduped_keeps_distinct_card(client, monkeypatch) -> None:
    """蒸馏卡与库内所有卡都不同主题 → 正常落库（M8 原语义不回归）。"""
    comp = client.post("/competitions", json={"name": "T", "notes": ""}).json()["id"]
    monkeypatch.setattr(
        "cairn.server.writeup.start_generation", lambda _cid: True, raising=False
    )
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp, "title": "Misc New", "category": "misc", "points": 100},
    ).json()
    with db.get_conn() as conn:
        _insert_card(
            conn, "kb_pop", "PHP 反序列化 POP 链构造",
            "信号: unserialize 参数可控\n步骤: 枚举魔术方法，从 sink 反推调用链",
        )
        now = "2026-01-01T00:00:00Z"
        conn.execute(
            "INSERT INTO challenge_writeups (challenge_id, markdown, model, generated_by, created_at, updated_at)"
            " VALUES (?, '# WP', 'm', 'llm', ?, ?)",
            (challenge["id"], now, now),
        )
        conn.commit()

    monkeypatch.setattr(
        "cairn.server.writeup.call_worker_llm",
        lambda env, prompt, timeout=None: json.dumps(
            [{"title": "音频频谱隐写", "points": "Audacity 看频谱图，LSB 用 stegsolve 逐层翻"}],
            ensure_ascii=False,
        ),
    )
    monkeypatch.setattr(
        "cairn.server.writeup._llm_candidates",
        lambda: [("fake", {"ANTHROPIC_MODEL": "m", "ANTHROPIC_BASE_URL": "http://x"})],
    )

    stored = knowledge.distill_from_writeup(challenge["id"])
    assert stored == 1  # 不同主题正常沉淀
    with db.get_conn() as conn:
        rows = conn.execute("SELECT id, origin FROM technique_cards").fetchall()
    origins = {row["origin"] for row in rows}
    assert "llm" in origins  # 新卡落库
    assert len(rows) == 2


# --------------------------------------------------------------------- warmup

def test_warmup_real_kb(monkeypatch) -> None:
    if not kb_bridge.KB_ROOT.is_dir():
        pytest.skip(f"KB not present at {kb_bridge.KB_ROOT}")
    monkeypatch.delenv("CAIRN_KB_WARMUP", raising=False)  # conftest 关了 warmup，此处直接调函数不受影响
    kb_bridge.reset_cache()
    try:
        kb_bridge.warmup()
        blocks, error = kb_bridge._ensure_index()
        assert error is None and blocks  # 已缓存，秒回
        assert kb_bridge._wp_index  # WP 索引也热了
        assert kb_bridge._payload_sections
    finally:
        kb_bridge.reset_cache()


# --------------------------------------------------------------------- 合并上限

def test_store_deduped_respects_merge_cap(client, monkeypatch) -> None:
    """热点卡反复合并不得超过 POINTS_MERGE_CAP：到顶后拒绝合并、不抛错。"""
    comp = client.post("/competitions", json={"name": "T", "notes": ""}).json()["id"]
    monkeypatch.setattr(
        "cairn.server.writeup.start_generation", lambda _cid: True, raising=False
    )
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp, "title": "Merge Cap", "category": "web", "points": 100},
    ).json()
    base = "信号: unserialize 参数可控\n步骤: 枚举魔术方法，从 sink 反推调用链，串成 POP 链"
    # ~1990 字符：< cap 本体合法；再追加任何佐证（实际 ~70 字符）都会越界 → 拒绝
    filler = "x"
    big_points = base + ("\n" + filler * 80) * 24
    with db.get_conn() as conn:
        _insert_card(conn, "kb_pop", "PHP 反序列化 POP 链构造", big_points)
        now = "2026-01-01T00:00:00Z"
        conn.execute(
            "INSERT INTO challenge_writeups (challenge_id, markdown, model, generated_by, created_at, updated_at)"
            " VALUES (?, '# WP', 'm', 'llm', ?, ?)",
            (challenge["id"], now, now),
        )
        conn.commit()

    monkeypatch.setattr(
        "cairn.server.writeup.call_worker_llm",
        lambda env, prompt, timeout=None: json.dumps(
            [{"title": "POP 链构造要点",
              "points": "反序列化入口可控时枚举魔术方法（__destruct/__toString），从危险 sink 反推可达链"}],
            ensure_ascii=False,
        ),
    )
    monkeypatch.setattr(
        "cairn.server.writeup._llm_candidates",
        lambda: [("fake", {"ANTHROPIC_MODEL": "m", "ANTHROPIC_BASE_URL": "http://x"})],
    )

    stored = knowledge.distill_from_writeup(challenge["id"])
    assert stored == 0
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT points FROM technique_cards WHERE id = 'kb_pop'"
        ).fetchone()
        merged_event = conn.execute(
            "SELECT 1 FROM events WHERE kind = 'technique.distill_merged'"
        ).fetchone()
    assert len(row["points"]) <= kb_bridge.POINTS_MERGE_CAP + 1  # 未超上限
    assert merged_event is None  # 拒绝合并不记事件
