"""M8 技法卡管理 + 赛事归档包。"""
from __future__ import annotations

import io
import json
import zipfile

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from cairn.server import knowledge
from cairn.server.db import get_conn
from cairn.server.services import next_technique_id, record_event, utcnow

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
        return _card_or_404(conn, card_id)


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
        return _card_or_404(conn, card_id)


@router.delete("/techniques/{card_id}", status_code=204)
def delete_card(card_id: str):
    with get_conn() as conn:
        _card_or_404(conn, card_id)
        conn.execute("DELETE FROM technique_cards WHERE id = ?", (card_id,))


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
        from cairn.server.routers.export import _export_yaml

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
