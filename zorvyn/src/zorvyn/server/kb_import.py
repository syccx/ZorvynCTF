"""KB 技法卡导入：把 Des-CTF-Knowledge 的结构化技法卡灌进 technique_cards。

数据源：知识库 techniques/techniques.json（67 张卡，字段 signal/steps/traps/
tools/auto_traps/review_status/domain）。与 M8 的 distill_from_writeup 互补：

- distill（origin='llm'）沉淀本战队实战；KB 导入（origin='kb_import'）提供
  先验弹药——新比赛开打前就有 60+ 张 verified 卡参与轮转注入。
- 注入侧零改动：cards_for_category / rotate_cards_for_injection / mark_used
  对卡来源无感知，导入即生效。

同步语义（sync_kb_cards）：
- 卡 id 取 "kb_" + 知识库 id（稳定），重跑 = upsert：字段刷新，
  times_used / created_at 保留（实战计数不因重导归零）。
- 知识库里已删除的卡自动从本库移除；origin != 'kb_import' 的卡永不触碰。
- 只导 review_status == 'verified' 的卡——unverified 的 signal/steps
  未过人工核验，不配进实战 prompt。

domain 映射：知识库有 7 个 domain，Zorvyn 分类只有 web/pwn/crypto/reverse/misc，
forensic/ai-agent 及未来新增 domain 一律落 misc（CTF 语境下的杂项兜底，
与 challenges.category 的默认值一致）。
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from zorvyn.server.services import utcnow

# 与 knowledge._parse_cards 的 points[:800] 同一纪律：注入 prompt 的卡刻意做小。
POINTS_BUDGET = 800

# 知识库 domain → Zorvyn ChallengeCategory。未知 domain 兜底 misc。
DOMAIN_MAP: dict[str, str] = {
    "web": "web",
    "pwn": "pwn",
    "crypto": "crypto",
    "reverse": "reverse",
    "misc": "misc",
    "forensic": "misc",
    "ai-agent": "misc",
}

# 所有导入卡的统一出处。证据 WP 文件名留在知识库侧（卡的 id 可反查），
# 不塞进 source_title——那会在 prompt 里渲染成一行噪音。
KB_SOURCE_TITLE = "Des-CTF-Knowledge"

# 悬空段头检测用：整行装不下时，末尾只剩段头比只剩半句话体面。
_SECTION_HEADERS = ("步骤:", "常见坑:")


def _build_points(raw: dict[str, Any]) -> str:
    """知识库卡 → technique_cards.points 文本（≤ POINTS_BUDGET，整行截断）。

    结构：信号 → 步骤 → 常见坑(前2条) → 失败案例(auto_traps[0]) → 工具。
    超预算时整行丢弃而不是切半句——半句进 prompt 比少一条更糟。
    """
    sections: list[list[str]] = []
    signal = str(raw.get("signal", "")).strip()
    if signal:
        sections.append([f"信号: {signal}"])
    steps = [str(s).strip() for s in raw.get("steps", []) if str(s).strip()]
    if steps:
        sections.append(["步骤:"] + [f"- {s}" for s in steps])
    traps = [str(t).strip() for t in raw.get("traps", []) if str(t).strip()][:2]
    if traps:
        sections.append(["常见坑:"] + [f"- {t}" for t in traps])
    auto_traps = raw.get("auto_traps") or []
    if auto_traps and isinstance(auto_traps[0], dict):
        case = str(auto_traps[0].get("case", "")).strip()
        if case:
            sections.append([f"失败案例: {case}"])
    tools = [str(t).strip() for t in raw.get("tools", []) if str(t).strip()]
    if tools:
        sections.append([f"工具: {', '.join(tools)}"])

    flat = [line for section in sections for line in section]
    kept: list[str] = []
    used = 0
    for line in flat:
        cost = len(line) + (1 if kept else 0)  # 行间换行
        if used + cost > POINTS_BUDGET:
            break
        kept.append(line)
        used += cost
    while kept and kept[-1] in _SECTION_HEADERS:
        kept.pop()  # 段头留下了、段内容被截掉：把悬空段头退场
    return "\n".join(kept)


def parse_kb_techniques(text: str) -> list[dict[str, str]]:
    """techniques.json 全文 → 可入库的卡列表。

    过滤：非 verified 跳过、缺 name/id 跳过、points 组装后为空跳过。
    返回字段与 technique_cards 列一一对应（不含 times_used/created_at）。
    """
    data: Any = json.loads(text)
    raw_cards = data.get("techniques") if isinstance(data, dict) else data
    if not isinstance(raw_cards, list):
        return []
    cards: list[dict[str, str]] = []
    for raw in raw_cards:
        if not isinstance(raw, dict):
            continue
        if str(raw.get("review_status", "")).strip() != "verified":
            continue
        kb_id = str(raw.get("id", "")).strip()
        name = str(raw.get("name", "")).strip()
        if not kb_id or not name:
            continue
        points = _build_points(raw)
        if not points:
            continue
        cards.append(
            {
                "id": f"kb_{kb_id}",
                "category": DOMAIN_MAP.get(str(raw.get("domain", "")).strip(), "misc"),
                "title": name[:60],
                "points": points,
                "source_title": KB_SOURCE_TITLE,
            }
        )
    return cards


def sync_kb_cards(
    conn: sqlite3.Connection, cards: list[dict[str, str]]
) -> tuple[int, int]:
    """卡列表 → technique_cards 全量同步。返回 (upserted, removed)。

    upsert 保留既有行的 times_used / created_at（ON CONFLICT 不更新这两列），
    所以「导入 → 打几场 → 知识库更新 → 重导」不会清零实战计数。
    """
    now = utcnow()
    upserted = 0
    for card in cards:
        conn.execute(
            """
            INSERT INTO technique_cards (id, category, title, points, source_challenge_id,
                                         source_title, origin, times_used, created_at)
            VALUES (?, ?, ?, ?, NULL, ?, 'kb_import', 0, ?)
            ON CONFLICT(id) DO UPDATE SET
                category = excluded.category,
                title = excluded.title,
                points = excluded.points,
                source_title = excluded.source_title
            """,
            (
                card["id"],
                card["category"],
                card["title"],
                card["points"],
                card["source_title"],
                now,
            ),
        )
        upserted += 1
    removed = 0
    if cards:
        placeholders = ",".join("?" for _ in cards)
        cursor = conn.execute(
            f"DELETE FROM technique_cards "
            f"WHERE origin = 'kb_import' AND id NOT IN ({placeholders})",
            tuple(card["id"] for card in cards),
        )
        removed = cursor.rowcount if cursor.rowcount > 0 else 0
    return upserted, removed
