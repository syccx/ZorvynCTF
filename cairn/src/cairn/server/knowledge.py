"""M8 复盘知识库：把解过的题沉淀成技法卡，喂给下一场同类题。

三件事：
1. 沉淀 —— WP 生成成功后（writeup.generate_and_store 尾部钩子）让 LLM 从
   攻坚记录提炼 1-3 张技法卡落库；失败静默（WP 已成，别让它白干）。
2. 注入 —— dispatcher 渲染 {techniques_section} 时，server 在
   /projects/{id}/export?format=techniques 里给出「该分类下的技法卡 TopN」；
   prompting.techniques_section 通过 load_techniques 拿不到 DB，所以注入走
   export 端点——dispatcher 拿 export_yaml 的同一处再加一个轻量调用。
3. 管理 —— UI 增删改查 + 每卡「被注入次数」计数。

技法卡刻意保持小（title + points 两段文本）：注入 prompt 时只拼要点，
不灌全文，避免把上下文撑爆。
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from cairn.server.db import get_conn
from cairn.server.services import next_technique_id, record_event, utcnow

LOG = logging.getLogger("cairn.server.knowledge")

# 注入 prompt 的技法卡上限：静态技法要点之外，历史卡只取命中最多的前 3 张。
MAX_INJECTED_CARDS = 3
# 注入候选池：放宽到每批注入量的 3 倍，rotate_cards_for_injection 池内轮转，
# 避免 Top3 自我强化把新卡永久挡在注入集合之外。
TOP_POOL = MAX_INJECTED_CARDS * 3
# 新卡保障位：TOP_POOL 里预留给 0 次新卡的名额。每次池构建时重算——
# 新卡被注入涨了 used 就自然让位回主体排序，不占名额（2026-11-07 鲲鹏杯
# 实测：misc 池 22 张时新卡排第 10 位池外锁死，主体排序永远轮不到 0 次卡）。
FRESH_SLOTS = 2

# 提炼调用走 writeup 的 LLM 通道，超时给得保守（WP 都等得起，这个更短）。
DISTILL_TIMEOUT: tuple[float, float] = (10, 180)

DISTILL_SYSTEM_PROMPT = (
    "你是一名 CTF 战队的知识管理官。请从给定的攻坚记录中提炼可复用的「技法卡」。"
    "技法卡是下一场同分类题目的弹药：只提炼「换一道同类题也用得上」的通用打法，"
    "不要复述本题的具体 flag、具体域名、一次性细节。"
)

DISTILL_PROMPT_TEMPLATE = """请从下面这道 {category} 分类 CTF 题的攻坚记录中，提炼 1-3 张技法卡。

每张技法卡是 JSON 对象：{{"title": "一句话打法名（≤20字）", "points": "要点，2-4 条，每条一行，可含命令/工具名（≤400字）"}}

只输出一个 JSON 数组，不要输出其他内容。

# 攻坚记录（Writeup）
```
{writeup}
```
"""


def distill_from_writeup(challenge_id: str) -> int:
    """WP 落库后调用：提炼技法卡。返回新增张数；任何失败只打日志。"""
    try:
        return _distill_inner(challenge_id)
    except Exception:  # noqa: BLE001 — 提炼是锦上添花，绝不影响主流程
        LOG.exception("technique distillation failed for %s", challenge_id)
        return 0


def _distill_inner(challenge_id: str) -> int:
    from cairn.server.writeup import WriteupError, call_worker_llm, get_stored_writeup, _llm_candidates

    with get_conn() as conn:
        writeup_row = get_stored_writeup(challenge_id)
        if writeup_row is None or not writeup_row["markdown"]:
            return 0
        challenge = conn.execute(
            "SELECT id, title, category FROM challenges WHERE id = ?", (challenge_id,)
        ).fetchone()
        if challenge is None:
            return 0
        # 已经沉淀过的题不再重复提炼（重开再解算新题，WP 重新生成后可再沉淀）
        existing = conn.execute(
            "SELECT COUNT(*) AS n FROM technique_cards WHERE source_challenge_id = ?",
            (challenge_id,),
        ).fetchone()
        if existing["n"] > 0:
            return 0
        category = challenge["category"]

    markdown = writeup_row["markdown"][:6000]
    prompt = DISTILL_PROMPT_TEMPLATE.format(category=category, writeup=markdown)

    last_error: Exception | None = None
    for label, env in _llm_candidates():
        try:
            text = call_worker_llm(env, prompt, timeout=DISTILL_TIMEOUT)
        except WriteupError as exc:
            LOG.warning("technique distill: worker %s failed: %s", label, exc)
            last_error = exc
            continue
        cards = _parse_cards(text, category)
        if cards:
            stored = _store_deduped(cards, category, challenge_id, challenge["title"])
            if stored:
                LOG.info("distilled %s technique cards from %s (via %s)", stored, challenge_id, label)
            return stored
    if last_error is not None:
        LOG.warning("technique distill: all workers failed for %s", challenge_id)
    else:
        # 全部候选成功返回但没解析出任何卡：不打日志的话，「为什么没沉淀」无从排查。
        LOG.warning("technique distill: no cards parsed from any worker for %s", challenge_id)
    return 0


def _store_deduped(
    cards: list[dict[str, str]], category: str, challenge_id: str, challenge_title: str
) -> int:
    """P4 蒸馏去重：与库内既有卡逐张比对，高度重合的不落库、改为追加实战佐证。

    返回实际新增张数。追加佐证的卡记事件 technique.distill_merged，UI/复盘
    可追溯「这道题的经验并进了哪张卡」。佐证追加有总量上限（POINTS_MERGE_CAP）：
    热点卡反复合并会把 points 撑到失控，prompt 预算比佐证完整性更重要——
    佐证被丢弃时原经验仍在 WP 与 distill_merged 事件里。
    """
    from cairn.server import kb_bridge

    now = utcnow()
    stored = 0
    with get_conn() as conn:
        # 同题多卡防挤车：一张既有卡只接收本题的第一张蒸馏卡，
        # 后续卡即使相似也排它（FLUXVAULT 实测 kb_t007 被连灌两行佐证）。
        merged_targets: set[str] = set()
        for card in cards:
            similar = kb_bridge.find_similar_card(
                card["title"], card["points"], conn, exclude_ids=merged_targets
            )
            if similar is not None:
                existing = conn.execute(
                    "SELECT points FROM technique_cards WHERE id = ?", (similar["id"],)
                ).fetchone()
                addition = f"\n[实战佐证 {challenge_title}] {card['points']}"[:400]
                current_len = len(existing["points"]) if existing is not None else 0
                if existing is None or current_len + len(addition) > kb_bridge.POINTS_MERGE_CAP:
                    LOG.info(
                        "distill dedup: merge skipped for %s (points at cap %s)",
                        similar["id"], kb_bridge.POINTS_MERGE_CAP,
                    )
                    merged_targets.add(similar["id"])
                    continue
                conn.execute(
                    "UPDATE technique_cards SET points = points || ? WHERE id = ?",
                    (addition, similar["id"]),
                )
                merged_targets.add(similar["id"])
                record_event(
                    conn, "technique.distill_merged",
                    challenge_id=challenge_id,
                    payload={
                        "into_card": similar["id"], "similar_title": similar["title"],
                        "score": similar["score"],
                    },
                )
                LOG.info(
                    "distill dedup: card for %s merged into %s (score=%.2f)",
                    challenge_id, similar["id"], similar["score"],
                )
                continue
            stored += _store_cards(
                conn, [card], category,
                source_challenge_id=challenge_id,
                source_title=challenge_title,
            )
    return stored


def _parse_cards(text: str, category: str) -> list[dict[str, str]]:
    """LLM 输出 → 技法卡列表；解析失败返回空（宽松，不抛）。

    接受三种形态：裸 JSON 数组、{"cards": [...]}、markdown 代码围栏里夹的任一形态。
    """
    data: Any = None
    text = text.strip()
    # 代码围栏优先剥（LLM 爱加 ```json ... ```）
    if "```" in text:
        for segment in text.split("```"):
            segment = segment.strip()
            if segment.startswith("json"):
                segment = segment[4:].strip()
            if segment.startswith("[") or segment.startswith("{"):
                text = segment
                break
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        # 退而求其次：从文本里抠第一个 [...] 或 {...}
        decoder = json.JSONDecoder()
        for start_char, cast in (("[", list), ("{", dict)):
            start = text.find(start_char)
            if start < 0:
                continue
            try:
                parsed, _ = decoder.raw_decode(text[start:])
                if isinstance(parsed, cast):
                    data = parsed
                    break
            except json.JSONDecodeError:
                continue
    if isinstance(data, dict):
        data = data.get("cards") or data.get("data") or []
    if not isinstance(data, list):
        return []
    cards: list[dict[str, str]] = []
    for entry in data[:3]:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title", "")).strip()
        points = str(entry.get("points", "")).strip()
        if not title or not points:
            continue
        cards.append({"title": title[:60], "points": points[:800]})
    return cards


def _store_cards(
    conn: sqlite3.Connection,
    cards: list[dict[str, str]],
    category: str,
    *,
    source_challenge_id: str | None = None,
    source_title: str = "",
    origin: str = "llm",
) -> int:
    now = utcnow()
    stored = 0
    for card in cards:
        conn.execute(
            """
            INSERT INTO technique_cards (id, category, title, points, source_challenge_id,
                                         source_title, origin, times_used, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                next_technique_id(conn),
                category,
                card["title"],
                card["points"],
                source_challenge_id,
                source_title,
                origin,
                now,
            ),
        )
        stored += 1
    if stored:
        record_event(
            conn,
            "technique.distilled",
            challenge_id=source_challenge_id,
            payload={"count": stored, "category": category, "origin": origin},
        )
    return stored


def cards_for_category(conn: sqlite3.Connection, category: str | None) -> list[dict[str, Any]]:
    """注入用候选池：该分类的技法卡，最多 TOP_POOL 张。

    池构成 = 主体（times_used 降序）+ 新卡保障位（times_used == 0 按创建
    时间倒序补齐到池沿）。只留主体会自我强化：mark_used 只给「被注入的
    卡」+1，而池按 used 排序——0 次的新卡（含刚导入的 KB 卡、刚蒸馏的
    实战卡）永远进不了池，永远拿不到曝光，知识库对新卡失效。鲲鹏杯实测
    （2026-11-07）：misc 池 22 张、tc001-003 used=5 卡在池沿，新卡排第
    10 位池外锁死。保障位保证每张新卡至少有机会被注入几次，被用起来
    自然挤进主体；被跳过则维持 0 次但占位轮换，不会永久埋没。
    """
    if not category:
        return []
    # 新卡保障位：从池沿预留 FRESH_SLOTS 张给 0 次新卡（按 created_at 倒
    # 序取最新的），主体用 TOP_POOL - FRESH_SLOTS 张。不能做成「主体取满
    # 后补空位」——主体恰好占满池沿时补位逻辑永远不触发，等于没修。
    fresh_rows = conn.execute(
        """
        SELECT id, title, points, source_title, times_used
        FROM technique_cards
        WHERE category = ? AND times_used = 0
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (category, FRESH_SLOTS),
    ).fetchall()
    fresh_ids = {row["id"] for row in fresh_rows}
    rows = conn.execute(
        """
        SELECT id, title, points, source_title, times_used
        FROM technique_cards
        WHERE category = ?
        ORDER BY times_used DESC, created_at DESC
        LIMIT ?
        """,
        (category, TOP_POOL),
    ).fetchall()
    pool = [dict(row) for row in fresh_rows]
    for row in rows:
        if len(pool) >= TOP_POOL:
            break
        if row["id"] in fresh_ids:
            continue
        pool.append(dict(row))
    return pool


def render_cards_block(cards: list[dict[str, Any]]) -> str:
    """技法卡 → prompt 附加块（title + points，紧凑）。"""
    if not cards:
        return ""
    lines = ["", "### 历史技法卡（本战队解同类题沉淀的实战打法）"]
    for index, card in enumerate(cards, start=1):
        source = f"（来自「{card['source_title']}」）" if card.get("source_title") else ""
        lines.append(f"{index}. **{card['title']}**{source}")
        for point_line in card["points"].splitlines():
            point_line = point_line.strip()
            if point_line:
                lines.append(f"   - {point_line}")
    return "\n".join(lines) + "\n"


def mark_used(conn: sqlite3.Connection, category: str | None, card_ids: list[str] | None = None) -> None:
    """技法卡被注入一次 → 计数 +1。

    card_ids 显式指定本次注入的卡（export 端点从 rotate 结果传入）；
    未指定时退回旧语义（Top-Pool 各 +1，仅为兼容旧调用方）。只对
    实际参与注入的卡计数，计数才配得上「实战验证过」这个排序含义。
    """
    if not category:
        return
    if card_ids:
        placeholders = ",".join("?" for _ in card_ids)
        conn.execute(
            f"UPDATE technique_cards SET times_used = times_used + 1 "
            f"WHERE id IN ({placeholders}) AND category = ?",
            (*card_ids, category),
        )
        return
    conn.execute(
        """
        UPDATE technique_cards SET times_used = times_used + 1
        WHERE id IN (
            SELECT id FROM technique_cards WHERE category = ?
            ORDER BY times_used DESC, created_at DESC LIMIT ?
        )
        """,
        (category, MAX_INJECTED_CARDS),
    )


_ROTATION_COUNTER = "technique_injection_round"


def rotate_cards_for_injection(
    conn: sqlite3.Connection, cards: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """从候选池里轮转选出一批注入卡（≤ MAX_INJECTED_CARDS 张）。

    池不大于每批注入量时全取（轮转无意义）。轮转游标存 counters 表，
    服务端单写者（export 端点线程），counters 单行 UPDATE 原子推进。
    解决「富者愈富」：候选池内每轮换一批上场，新卡也有曝光机会，
    曝光带来使用，使用再抬排序——飞轮转起来而不是锁死在最初 3 张。
    """
    if len(cards) <= MAX_INJECTED_CARDS:
        return cards
    row = conn.execute(
        "SELECT value FROM counters WHERE name = ?", (_ROTATION_COUNTER,)
    ).fetchone()
    start = (int(row["value"]) if row is not None else 0) % len(cards)
    picked = [cards[(start + offset) % len(cards)] for offset in range(MAX_INJECTED_CARDS)]
    conn.execute(
        "INSERT INTO counters (name, value) VALUES (?, ?) "
        "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
        (_ROTATION_COUNTER, start + MAX_INJECTED_CARDS),
    )
    return picked
