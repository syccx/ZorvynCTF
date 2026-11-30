"""M8 技法卡管理 + 赛事归档包。"""
from __future__ import annotations

import io
import json
import zipfile

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from zorvyn.server import knowledge
from zorvyn.server.db import get_conn
from zorvyn.server.services import next_technique_id, record_event, utcnow

router = APIRouter(tags=["knowledge"])

# 与 dispatcher 侧 CTF_CATEGORIES 一致（server 不 import dispatcher 模块，避免耦合）。
_CATEGORIES = frozenset({"web", "pwn", "crypto", "reverse", "misc", "other"})


class TechniqueCardRequest(BaseModel):
    category: str
    title: str = Field(min_length=1, max_length=60)
    points: str = Field(min_length=1, max_length=800)
    source_title: str = Field(default="", max_length=120)

    model_config = {"extra": "forbid"}


def _card_or_404(conn, card_id: str):
    row = conn.execute("SELECT * FROM technique_cards WHERE id = ?", (card_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Technique card not found")
    return row


def _card_out(row) -> dict:
    return {
        "id": row["id"],
        "category": row["category"],
        "title": row["title"],
        "points": row["points"],
        "source_challenge_id": row["source_challenge_id"],
        "source_title": row["source_title"],
        "origin": row["origin"],
        "times_used": row["times_used"],
        "created_at": row["created_at"],
    }


@router.get("/techniques")
def list_cards(category: str | None = None):
    query = "SELECT * FROM technique_cards"
    params: tuple = ()
    if category:
        query += " WHERE category = ?"
        params = (category,)
    query += " ORDER BY times_used DESC, created_at DESC"
    with get_conn() as conn:
        return [_card_out(row) for row in conn.execute(query, params).fetchall()]


@router.post("/techniques", status_code=201)
def create_card(body: TechniqueCardRequest):
    if body.category not in _CATEGORIES:
        raise HTTPException(422, f"unknown category: {body.category}")
    with get_conn() as conn:
        card_id = next_technique_id(conn)
        conn.execute(
            """
            INSERT INTO technique_cards (id, category, title, points, source_challenge_id,
                                         source_title, origin, times_used, created_at)
            VALUES (?, ?, ?, ?, NULL, ?, 'manual', 0, ?)
            """,
            (card_id, body.category, body.title, body.points, body.source_title, utcnow()),
        )
        record_event(conn, "technique.created", payload={"id": card_id, "category": body.category})
        return _card_out(_card_or_404(conn, card_id))


@router.put("/techniques/{card_id}")
def update_card(card_id: str, body: TechniqueCardRequest):
    if body.category not in _CATEGORIES:
        raise HTTPException(422, f"unknown category: {body.category}")
    with get_conn() as conn:
        _card_or_404(conn, card_id)
        conn.execute(
            "UPDATE technique_cards SET category = ?, title = ?, points = ?, source_title = ? WHERE id = ?",
            (body.category, body.title, body.points, body.source_title, card_id),
        )
        return _card_out(_card_or_404(conn, card_id))


@router.delete("/techniques/{card_id}", status_code=204)
def delete_card(card_id: str):
    with get_conn() as conn:
        _card_or_404(conn, card_id)
        conn.execute("DELETE FROM technique_cards WHERE id = ?", (card_id,))


@router.post("/challenges/{challenge_id}/distill-card")
def distill_challenge_card(challenge_id: str):
    """手动触发将某道题已生成的 Write-up 蒸馏沉淀为知识库技巧卡。"""
    with get_conn() as conn:
        ch = conn.execute(
            "SELECT id, title FROM challenges WHERE id = ?", (challenge_id,)
        ).fetchone()
        if ch is None:
            raise HTTPException(404, "Challenge not found")
        has_wp = conn.execute(
            """
            SELECT 1 FROM challenge_writeup_versions
            WHERE challenge_id = ? AND LENGTH(TRIM(markdown)) > 0
            LIMIT 1
            """,
            (challenge_id,),
        ).fetchone() or conn.execute(
            "SELECT 1 FROM challenge_writeups WHERE challenge_id = ? AND LENGTH(TRIM(markdown)) > 0",
            (challenge_id,),
        ).fetchone()
        if has_wp is None:
            raise HTTPException(409, "请先生成或编写该题的 Write-up，再沉淀技巧卡")
    created = knowledge.distill_from_writeup(challenge_id)
    return {"ok": True, "challenge_id": challenge_id, "created": created}


# --------------------------------------------------------------------- KB 桥（P2/P3）

def _challenge_query_text(row) -> str:
    """challenge 行 → 检索 query。SKILL.md 纪律：查证据（特征词），不查题名。"""
    parts = [row["description"] or "", row["title"] or ""]
    return " ".join(p for p in parts if p.strip())[:600]


@router.get("/kb/stats")
def kb_stats():
    """返回外挂 Des-CTF-Knowledge 知识库的真实可用状态与条目统计。"""
    from zorvyn.server import kb_bridge

    return kb_bridge.get_stats()


@router.get("/kb/hint")
def kb_hint(project_id: str | None = None, q: str | None = None):
    """按题面信号在 Des-CTF-Knowledge 里检索章节，返回 {kb_section} 渲染块。

    两种用法：
    - dispatcher（P2）：传 project_id，服务端取 challenge 的 description+title
      当 query，category 做领域加成；
    - 人工/worker（P3）：传 q 直接检索（可再带 category）。

    KB 缺失/读挂 → 200 + 空块（kb_hint_available=false）：知识库是锦上添花，
    对端拿空串直接跳过，绝不因它失败。
    """
    from zorvyn.server import kb_bridge

    category: str | None = None
    query = (q or "").strip()
    if project_id:
        with get_conn() as conn:
            row = conn.execute(
                """
                SELECT c.title, c.description, c.category
                FROM challenges c WHERE c.project_id = ?
                """,
                (project_id,),
            ).fetchone()
            if row is None:
                # 纯 agent 项目（无 challenge）：没有题面信号可查，空块。
                return {"kb_hint_available": False, "block": "", "reason": "no_challenge"}
        if not query:
            query = _challenge_query_text(row)
        category = row["category"]

    if not query:
        return {"kb_hint_available": False, "block": "", "reason": "no_query"}

    outcome = kb_bridge.search_sections(query, category)
    results = outcome.get("results") or []
    block = kb_bridge.render_kb_hint(results)
    return {
        "kb_hint_available": bool(results),
        "query": query,
        "domain_guess": kb_bridge.detect_domain(query)[0],
        "results": results,
        "block": block,
        # KB 不可用时的原因（目录缺失/索引失败），可用时为 None——
        # 操作员排查「为什么没命中」直接看这里。
        "error": outcome.get("error"),
    }


@router.get("/kb/search")
def kb_search(q: str, category: str | None = None, limit: int = 8):
    """混合检索：专题章节 + 历史 WP + 失败尝试（P3 worker 自助入口）。

    worker 在容器里 curl 本端点（network_mode=host 直达 server）。只读、
    无副作用；limit 上限 20 防止单次拉爆。
    """
    from zorvyn.server import kb_bridge

    query = (q or "").strip()
    if not query:
        raise HTTPException(422, "q is required")
    return kb_bridge.search_all(query, category, limit=limit)


@router.get("/kb/payload")
def kb_payload(vuln: str):
    """按漏洞类型取 KB 的 PAYLOAD-CHEATSHEET 节正文。

    vuln 支持别名（sql/ssti/rce/deser…），未命中返回 available 列表供
    调用方纠正。正文截断 3000 字符并附原文行号。
    """
    from zorvyn.server import kb_bridge

    key = (vuln or "").strip()
    if not key:
        raise HTTPException(422, "vuln is required")
    return kb_bridge.payload_section(key)


@router.get("/kb/wp")
def kb_wp(q: str, contest: str | None = None, year: int | None = None, limit: int = 8):
    """检索历史 WP（frontmatter 结构化过滤）。

    q 全文打分；contest/year 为可选过滤（如 contest=KCTF&year=2023）。
    返回文件名 + one_liner，worker 需要细节时按文件名精读原文。
    """
    from zorvyn.server import kb_bridge

    query = (q or "").strip()
    if not query:
        raise HTTPException(422, "q is required")
    hits = kb_bridge.search_wp(query, limit=limit)
    if contest:
        hits = [h for h in hits if contest.lower() in h["contest"].lower()]
    if year is not None:
        hits = [h for h in hits if str(h["year"]) == str(year)]
    return {"query": query, "count": len(hits), "results": hits}


# --------------------------------------------------------------------- 赛事归档

@router.get("/competitions/{competition_id}/archive")
def export_competition_archive(competition_id: str):
    """赛后一键带走：赛事数据切片（JSON）+ 攻击图 YAML + 技法卡，打 zip。

    WP docx 不重复打包——UI 已有单独的 writeup.docx 下载，zip 里放 JSON 数据
    （含全部 WP markdown），机器可读、人也能看。
    """
    from urllib.parse import quote

    with get_conn() as conn:
        competition = conn.execute(
            "SELECT id, name, notes, created_at FROM competitions WHERE id = ?",
            (competition_id,),
        ).fetchone()
        if competition is None:
            raise HTTPException(404, "Competition not found")

        challenges = conn.execute(
            "SELECT * FROM challenges WHERE competition_id = ? ORDER BY created_at",
            (competition_id,),
        ).fetchall()
        project_ids = [row["project_id"] for row in challenges if row["project_id"]]

        facts, intents, hints, flags, writeups = {}, {}, {}, {}, []
        for pid in project_ids:
            facts[pid] = [dict(r) for r in conn.execute(
                "SELECT id, description FROM facts WHERE project_id = ?", (pid,)
            ).fetchall()]
            intents[pid] = [dict(r) for r in conn.execute(
                "SELECT id, to_fact_id, description, creator, worker, created_at, concluded_at"
                " FROM intents WHERE project_id = ?", (pid,)
            ).fetchall()]
            hints[pid] = [dict(r) for r in conn.execute(
                "SELECT id, content, creator, created_at FROM hints WHERE project_id = ?", (pid,)
            ).fetchall()]
        challenge_ids = [row["id"] for row in challenges]
        for cid in challenge_ids:
            flags[cid] = [dict(r) for r in conn.execute(
                "SELECT flag, result, source, created_at FROM challenge_flags"
                " WHERE challenge_id = ?", (cid,)
            ).fetchall()]
            writeup = conn.execute(
                "SELECT markdown, model, generated_by FROM challenge_writeups WHERE challenge_id = ?",
                (cid,),
            ).fetchone()
            if writeup is not None:
                writeups.append({"challenge_id": cid, **dict(writeup)})

        techniques = [dict(r) for r in conn.execute(
            """
            SELECT t.* FROM technique_cards t
            JOIN challenges c ON c.id = t.source_challenge_id
            WHERE c.competition_id = ?
            """,
            (competition_id,),
        ).fetchall()]

        # 攻击图 YAML（复用 export 的 builder）
        from zorvyn.server.routers.export import _export_yaml

        yaml_by_project: dict[str, str] = {}
        for pid in project_ids:
            try:
                yaml_by_project[pid] = _export_yaml(conn, pid)
            except Exception:  # noqa: BLE001 — 单图失败不阻断归档
                pass

        payload = {
            "competition": dict(competition),
            "challenges": [dict(row) for row in challenges],
            "graphs": {"facts": facts, "intents": intents, "hints": hints},
            "flags": flags,
            "writeups": writeups,
            "technique_cards": techniques,
        }

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("competition.json", json.dumps(payload, ensure_ascii=False, indent=1))
        for pid, yaml_text in yaml_by_project.items():
            archive.writestr(f"graphs/{pid}.yaml", yaml_text)
    content = buffer.getvalue()

    ascii_name = f"archive-{competition_id}.zip"
    pretty_name = quote(f"{competition['name']}-归档.zip")
    return Response(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{pretty_name}"
            )
        },
    )
