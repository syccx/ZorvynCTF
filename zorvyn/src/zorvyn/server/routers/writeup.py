from __future__ import annotations

import logging
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response, FileResponse
from pydantic import BaseModel

from zorvyn.server import writeup as writeup_service
from zorvyn.server.db import get_conn
from zorvyn.server.services import utcnow
from zorvyn.server.solve_evidence import SolveEvidenceInput, store_evidence, resolve_asset
from zorvyn.server.writeup_assets import challenge_image_resolver

LOG = logging.getLogger("zorvyn.server.writeup")

router = APIRouter(tags=["writeup"])

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class GenerateWriteupInput(BaseModel):
    mode: writeup_service.WPMode = 'submit'


class UpdateWriteupInput(BaseModel):
    mode: writeup_service.WriteupMode = 'submit'
    markdown: str


def _challenge_or_404(conn, challenge_id: str):
    row = conn.execute(
        "SELECT * FROM challenges WHERE id = ?", (challenge_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Challenge not found")
    return row


@router.get("/challenges/{challenge_id}/writeup")
def get_writeup(challenge_id: str, mode: writeup_service.WriteupMode | None = None):
    record = writeup_service.get_stored_writeup(challenge_id, mode=mode)
    variants = writeup_service.get_writeup_versions(challenge_id)
    if mode is None and record is not None and not record['markdown']:
        raise HTTPException(404, 'Writeup not generated yet')
    if record is None:
        if not variants:
            raise HTTPException(404, "Writeup not generated yet")
        record = {'challenge_id':challenge_id, 'mode':mode, 'markdown':'','model':'',
                  'generated_by':'','created_at':'','updated_at':'','status':'missing','error':''}
    return {**record, 'variants':variants}


@router.put("/challenges/{challenge_id}/writeup")
def update_writeup(challenge_id: str, body: UpdateWriteupInput):
    """手动编辑并保存指定版本的 Write-up Markdown，同时刷新 Word 导出源。"""
    markdown = body.markdown.strip()
    if not markdown:
        raise HTTPException(422, "Writeup markdown must not be empty")
    now = utcnow()
    with get_conn() as conn:
        _challenge_or_404(conn, challenge_id)
        conn.execute(
            """
            INSERT INTO challenge_writeup_versions
                (challenge_id, mode, markdown, model, generated_by, created_at, updated_at, status, error)
            VALUES (?, ?, ?, 'manual', 'manual', ?, ?, 'ready', '')
            ON CONFLICT(challenge_id, mode) DO UPDATE SET
                markdown = excluded.markdown,
                model = 'manual',
                generated_by = 'manual',
                updated_at = excluded.updated_at,
                status = 'ready',
                error = ''
            """,
            (challenge_id, body.mode, markdown, now, now),
        )
        conn.execute(
            """
            INSERT INTO challenge_writeups
                (challenge_id, markdown, model, generated_by, created_at, updated_at)
            VALUES (?, ?, 'manual', 'manual', ?, ?)
            ON CONFLICT(challenge_id) DO UPDATE SET
                markdown = excluded.markdown,
                model = 'manual',
                generated_by = 'manual',
                updated_at = excluded.updated_at
            """,
            (challenge_id, markdown, now, now),
        )
    record = writeup_service.get_stored_writeup(challenge_id, mode=body.mode)
    variants = writeup_service.get_writeup_versions(challenge_id)
    return {**(record or {}), "variants": variants}


@router.post("/challenges/{challenge_id}/writeup", status_code=202)
@router.post("/challenges/{challenge_id}/writeup/generate", status_code=202)
def generate_writeup(challenge_id: str, body: GenerateWriteupInput | None = None):
    """Queue writeup generation in a background thread; poll GET /writeup or
    GET /writeup/status. A full reasoning-model round-trip takes minutes."""
    try:
        with get_conn() as conn:
            _challenge_or_404(conn, challenge_id)
    except HTTPException:
        raise
    started = writeup_service.start_generation(challenge_id, mode=body.mode if body else 'submit')
    return {"status": "generating", "already_running": not started}


@router.get("/challenges/{challenge_id}/writeup/status")
def writeup_status(challenge_id: str):
    with get_conn() as conn:
        _challenge_or_404(conn, challenge_id)
    return {
        "status": "generating" if writeup_service.is_generating(challenge_id) else "idle",
        "has_writeup": writeup_service.get_stored_writeup(challenge_id) is not None,
        "generating_modes": writeup_service.generating_modes(challenge_id),
        "variants": writeup_service.get_writeup_versions(challenge_id),
    }


@router.get("/challenges/{challenge_id}/writeup.docx")
def download_writeup_docx(challenge_id: str, mode: writeup_service.WriteupMode | None = None):
    record = writeup_service.get_stored_writeup(challenge_id, mode=mode)
    if record is None or not record['markdown']:
        raise HTTPException(404, "Writeup not generated yet")
    with get_conn() as conn:
        challenge = _challenge_or_404(conn, challenge_id)

    generated = record["created_at"][:10]
    by = record["model"] if record["model"] else "Zorvyn CTF 操作台"
    subtitle = (
        f"{challenge['category'].upper()} · {challenge['points']} pts · "
        f"由 {by} 生成 · {generated}"
    )
    with get_conn() as conn:
        content = writeup_service.docx_bytes(
            challenge["title"] + " · Writeup", subtitle, record["markdown"],
            image_resolver=challenge_image_resolver(conn, challenge_id)
        )
    ascii_name = f"writeup-{challenge_id}.docx"
    pretty_name = quote(f"{challenge['title']}-WP-{record['mode']}.docx")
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
def download_competition_writeup_docx(competition_id: str, mode: writeup_service.WPMode = 'both'):
    """Bundle every stored writeup in the competition into one Word file.

    Solved challenges whose writeup is missing (generation failed or still
    queued) are listed in a closing section instead of blocking the export."""
    with get_conn() as conn:
        competition = conn.execute(
            "SELECT id, name FROM competitions WHERE id = ?", (competition_id,)
        ).fetchone()
        if competition is None:
            raise HTTPException(404, "Competition not found")

        challenges = conn.execute('SELECT * FROM challenges WHERE competition_id=? ORDER BY solved_at,id',
                                  (competition_id,)).fetchall()
    rows, missing = [], []
    for challenge in challenges:
        versions = writeup_service.get_writeup_versions(challenge['id'])
        for version in writeup_service.selected_modes(mode):
            record = versions.get(version)
            if record and record['markdown']:
                rows.append({**dict(challenge), **record, 'wp_created_at':record['created_at']})
            elif challenge['solved_at']:
                missing.append({'title':f"{challenge['title']} ({version})"})

    if not rows and not missing:
        raise HTTPException(404, "No writeups available for this competition yet")

    total_solved = sum(bool(challenge['solved_at']) for challenge in challenges)
    sections: list[str] = []
    for index, row in enumerate(rows, start=1):
        generated = row["wp_created_at"][:10]
        by = row["model"] if row["model"] else "Zorvyn CTF 操作台"
        meta = (
            f"{str(row['category']).upper()} · {row['points']} pts · "
            f"难度 {row['difficulty']}/10 · 由 {by} 生成 · {generated}"
        )
        sections.append(f"# {index:02d}. {row['title']} ({row['mode']})\n\n{meta}\n\n{row['markdown']}")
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
    with get_conn() as conn:
        resolvers = {challenge['id']:challenge_image_resolver(conn, challenge['id']) for challenge in challenges}
        def image_resolver(source):
            for resolve in resolvers.values():
                # Combined documents require the canonical challenge URL.
                if source.startswith('/challenges/') and (path := resolve(source)):
                    return path
            return None
        content = writeup_service.docx_bytes(
            f"{competition['name']} · WP 合集", subtitle, combined, image_resolver=image_resolver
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
def download_competition_archive(competition_id: str, mode: writeup_service.WPMode = 'both'):
    """赛后复盘包：ZIP 内按 赛事/题目/{题目,WP} 组织，只含已解出的题。

    与单文件 WP 合集互补：这个给按题归档的复盘流程，附件原样进包。
    采用临时文件流式返回，避免大附件在内存拼装引发 OOM 或长事务阻断 WAL。
    """
    from starlette.background import BackgroundTask

    from zorvyn.server.export_archive import build_archive_file

    try:
        temp_path, comp_name, included, missing = build_archive_file(competition_id, mode=mode)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc

    if included == 0 and not missing:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(404, "No solved challenges in this competition yet")

    ascii_name = f"archive-{competition_id}.zip"
    pretty_name = quote(f"{comp_name}-复盘包.zip")
    return FileResponse(
        path=temp_path,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{pretty_name}"
            )
        },
        background=BackgroundTask(lambda p: p.unlink(missing_ok=True), temp_path),
    )


@router.post('/projects/{project_id}/solve-evidence', status_code=201)
def upload_solve_evidence(project_id: str, body: SolveEvidenceInput):
    with get_conn() as conn:
        challenge = conn.execute('SELECT id FROM challenges WHERE project_id=?', (project_id,)).fetchone()
        if challenge is None:
            raise HTTPException(404, 'Challenge for project not found')
        try:
            payload, changed = store_evidence(conn, challenge['id'], body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        solved = conn.execute("SELECT 1 FROM challenge_flags WHERE challenge_id=? AND result='correct' LIMIT 1",
                              (challenge['id'],)).fetchone()
    if changed and solved:
        try:
            writeup_service.refresh_after_evidence(challenge['id'])
        except Exception:
            LOG.exception('Could not refresh writeup after evidence upload for %s', challenge['id'])
    return {'task_id':body.task_id, 'changed':changed, 'screenshots':payload['screenshots']}


@router.get('/challenges/{challenge_id}/writeup/assets/{filename}')
def get_writeup_asset(challenge_id: str, filename: str):
    with get_conn() as conn:
        path = resolve_asset(conn, challenge_id, filename)
        if path is None:
            raise HTTPException(404, 'Screenshot not found')
        row = conn.execute('SELECT mime_type FROM challenge_writeup_assets WHERE challenge_id=? AND filename=?',
                           (challenge_id, filename)).fetchone()
    return FileResponse(path, media_type=row['mime_type'], headers={'X-Content-Type-Options':'nosniff',
                        'Cache-Control':'private, max-age=3600'})
