from __future__ import annotations

import logging
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from cairn.server import writeup as writeup_service
from cairn.server.db import get_conn
from cairn.server.services import utcnow

LOG = logging.getLogger("cairn.server.writeup")

router = APIRouter(tags=["writeup"])

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _challenge_or_404(conn, challenge_id: str):
    row = conn.execute(
        "SELECT * FROM challenges WHERE id = ?", (challenge_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Challenge not found")
    return row


@router.get("/challenges/{challenge_id}/writeup")
def get_writeup(challenge_id: str):
    record = writeup_service.get_stored_writeup(challenge_id)
    if record is None:
        raise HTTPException(404, "Writeup not generated yet")
    return record


@router.post("/challenges/{challenge_id}/writeup", status_code=202)
def generate_writeup(challenge_id: str):
    """Queue writeup generation in a background thread; poll GET /writeup or
    GET /writeup/status. A full reasoning-model round-trip takes minutes."""
    try:
        with get_conn() as conn:
            _challenge_or_404(conn, challenge_id)
    except HTTPException:
        raise
    started = writeup_service.start_generation(challenge_id)
    return {"status": "generating", "already_running": not started}


@router.get("/challenges/{challenge_id}/writeup/status")
def writeup_status(challenge_id: str):
    with get_conn() as conn:
        _challenge_or_404(conn, challenge_id)
    return {
        "status": "generating" if writeup_service.is_generating(challenge_id) else "idle",
        "has_writeup": writeup_service.get_stored_writeup(challenge_id) is not None,
    }


@router.get("/challenges/{challenge_id}/writeup.docx")
def download_writeup_docx(challenge_id: str):
    record = writeup_service.get_stored_writeup(challenge_id)
    if record is None:
        raise HTTPException(404, "Writeup not generated yet")
    with get_conn() as conn:
        challenge = _challenge_or_404(conn, challenge_id)

    generated = record["created_at"][:10]
    by = record["model"] if record["model"] else "CairnCTF 自动整理"
    subtitle = (
        f"{challenge['category'].upper()} · {challenge['points']} pts · "
        f"由 {by} 生成 · {generated}"
    )
    content = writeup_service.docx_bytes(
        challenge["title"] + " · Writeup", subtitle, record["markdown"]
    )
    ascii_name = f"writeup-{challenge_id}.docx"
    pretty_name = quote(f"{challenge['title']}-WP.docx")
    return Response(
        content=content,
        media_type=DOCX_MIME,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{pretty_name}"
            )
        },
    )


@router.get("/competitions/{competition_id}/writeup.docx")
def download_competition_writeup_docx(competition_id: str):
    """Bundle every stored writeup in the competition into one Word file.

    Solved challenges whose writeup is missing (generation failed or still
    queued) are listed in a closing section instead of blocking the export."""
    with get_conn() as conn:
        competition = conn.execute(
            "SELECT id, name FROM competitions WHERE id = ?", (competition_id,)
        ).fetchone()
        if competition is None:
            raise HTTPException(404, "Competition not found")

        rows = conn.execute(
            """
            SELECT c.title, c.category, c.points, c.difficulty, c.solved_at,
                   w.markdown, w.model, w.created_at AS wp_created_at
            FROM challenges c
            JOIN challenge_writeups w ON w.challenge_id = c.id
            WHERE c.competition_id = ?
            ORDER BY c.solved_at, c.id
            """,
            (competition_id,),
        ).fetchall()
        missing = conn.execute(
            """
            SELECT title FROM challenges
            WHERE competition_id = ? AND solved_at IS NOT NULL
              AND id NOT IN (SELECT challenge_id FROM challenge_writeups)
            ORDER BY solved_at, id
            """,
            (competition_id,),
        ).fetchall()

    if not rows and not missing:
        raise HTTPException(404, "No writeups available for this competition yet")

    total_solved = len(rows) + len(missing)
    sections: list[str] = []
    for index, row in enumerate(rows, start=1):
        generated = row["wp_created_at"][:10]
        by = row["model"] if row["model"] else "CairnCTF 自动整理"
        meta = (
            f"{str(row['category']).upper()} · {row['points']} pts · "
            f"难度 {row['difficulty']}/10 · 由 {by} 生成 · {generated}"
        )
        sections.append(f"# {index:02d}. {row['title']}\n\n{meta}\n\n{row['markdown']}")
    if missing:
        listed = "\n".join(f"- {entry['title']}" for entry in missing)
        sections.append(
            "# 未收录的已解决题目\n\n以下题目已解出，但 WP 尚未生成（可在题目详情页重新生成）：\n\n"
            + listed
        )
    combined = "\n\n---\n\n".join(sections)

    today = utcnow()[:10]
    subtitle = (
        f"已解决 {total_solved} 题 · 收录 WP {len(rows)} 篇 · 导出于 {today}"
    )
    content = writeup_service.docx_bytes(
        f"{competition['name']} · WP 合集", subtitle, combined
    )
    ascii_name = f"writeup-{competition['id']}.docx"
    pretty_name = quote(f"{competition['name']}-WP合集.docx")
    return Response(
        content=content,
        media_type=DOCX_MIME,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{pretty_name}"
            )
        },
    )


@router.get("/competitions/{competition_id}/export-archive.zip")
def download_competition_archive(competition_id: str):
    """赛后复盘包：ZIP 内按 赛事/题目/{题目,WP} 组织，只含已解出的题。

    与单文件 WP 合集互补：这个给按题归档的复盘流程，附件原样进包。
    """
    from cairn.server.export_archive import build_archive

    with get_conn() as conn:
        try:
            content, comp_name, included, missing = build_archive(conn, competition_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    if included == 0 and not missing:
        raise HTTPException(404, "No solved challenges in this competition yet")

    ascii_name = f"archive-{competition_id}.zip"
    pretty_name = quote(f"{comp_name}-复盘包.zip")
    return Response(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{pretty_name}"
            )
        },
    )
