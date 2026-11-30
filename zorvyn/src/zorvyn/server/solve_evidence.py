"""Bounded solve evidence and challenge-scoped raster assets; never raw stdout."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from docx.image.image import Image
from docx.image.exceptions import InvalidImageStreamError, UnexpectedEndOfFileError, UnrecognizedImageError
from pydantic import BaseModel, Field, field_validator

from zorvyn.server.db import current_db_path
from zorvyn.server.services import utcnow

Stage = Literal['init', 'trigger', 'flag']
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 16 * 1024 * 1024
_FILENAME = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,160}\.(?:png|jpe?g|webp)', re.I)


class EvidenceStep(BaseModel):
    stage: Stage = 'trigger'
    summary: str = Field(max_length=4000)
    command: str = Field(default='', max_length=16000)
    output: str = Field(default='', max_length=16000)


class EvidenceScreenshot(BaseModel):
    filename: str
    caption: str = Field(default='', max_length=1000)
    stage: Stage = 'trigger'
    content_base64: str = Field(max_length=((MAX_IMAGE_BYTES + 2) // 3) * 4)

    @field_validator('filename')
    @classmethod
    def validate_filename(cls, value):
        if not _FILENAME.fullmatch(value) or '..' in value:
            raise ValueError('Only plain raster filenames are allowed')
        return value


class SolveEvidenceInput(BaseModel):
    task_id: str = Field(min_length=1, max_length=200)
    task_type: Literal['bootstrap', 'explore', 'reason']
    worker: str = Field(default='', max_length=200)
    steps: list[EvidenceStep] = Field(default_factory=list, max_length=100)
    exploit_code: str | None = Field(default=None, max_length=128000)
    flag_output: str = Field(default='', max_length=32000)
    screenshots: list[EvidenceScreenshot] = Field(default_factory=list, max_length=12)


@dataclass
class SolveContext:
    challenge_name: str
    category: str
    flag: str = ''
    description: str = ''
    attachments: list[str] = field(default_factory=list)
    key_steps_summary: str = ''
    final_exp_code: str | None = None
    flag_output: str = ''
    screenshots: list[dict] = field(default_factory=list)
    evidence_matches_confirmed_flag: bool = False


def _asset_dir(challenge_id: str) -> Path:
    return current_db_path().parent / 'writeup-assets' / hashlib.sha256(challenge_id.encode()).hexdigest()


def resolve_asset(conn, challenge_id: str, filename: str) -> Path | None:
    if not _FILENAME.fullmatch(filename) or '..' in filename:
        return None
    if conn.execute('SELECT 1 FROM challenge_writeup_assets WHERE challenge_id=? AND filename=?',
                    (challenge_id, filename)).fetchone() is None:
        return None
    root = _asset_dir(challenge_id).resolve()
    target = root / filename
    if target.is_symlink() or not target.resolve().is_relative_to(root) or not target.is_file():
        return None
    return target


def _decode_image(screenshot: EvidenceScreenshot) -> tuple[bytes, str, str]:
    try:
        content = base64.b64decode(screenshot.content_base64, validate=True)
    except ValueError as exc:
        raise ValueError('Invalid screenshot base64') from exc
    if not content or len(content) > MAX_IMAGE_BYTES:
        raise ValueError('Screenshot exceeds size limit')
    suffix = Path(screenshot.filename).suffix.lower()
    if suffix in ('.png', '.jpg', '.jpeg'):
        try:
            image = Image.from_blob(content)
            if not 0 < image.px_width <= 30000 or not 0 < image.px_height <= 30000:
                raise ValueError('Screenshot dimensions exceed limit')
        except (InvalidImageStreamError, UnexpectedEndOfFileError, UnrecognizedImageError, OSError, struct.error) as exc:
            raise ValueError('Invalid screenshot image') from exc
    if suffix == '.png' and content.startswith(b'\x89PNG\r\n\x1a\n'):
        return content, 'image/png', '.png'
    if suffix in ('.jpg', '.jpeg') and content.startswith(b'\xff\xd8\xff'):
        return content, 'image/jpeg', '.jpg'
    if suffix == '.webp' and content.startswith(b'RIFF') and content[8:12] == b'WEBP':
        return content, 'image/webp', '.webp'
    raise ValueError('Screenshot content does not match a supported raster format')


def store_evidence(conn, challenge_id: str, evidence: SolveEvidenceInput) -> tuple[dict, bool]:
    decoded = [(shot, *_decode_image(shot)) for shot in evidence.screenshots]
    if sum(len(item[1]) for item in decoded) > MAX_TOTAL_IMAGE_BYTES:
        raise ValueError('Total screenshot size exceeds limit')
    payload = evidence.model_dump(exclude={'screenshots'})
    payload['screenshots'] = []
    now = utcnow()
    for shot, content, mime_type, suffix in decoded:
        filename = hashlib.sha256(evidence.task_id.encode() + shot.filename.encode() + content).hexdigest() + suffix
        directory = _asset_dir(challenge_id)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / filename
        if target.is_symlink():
            raise ValueError('Invalid asset destination')
        if not target.exists():
            target.write_bytes(content)
        conn.execute('INSERT OR IGNORE INTO challenge_writeup_assets VALUES (?,?,?,?)',
                     (challenge_id, filename, mime_type, now))
        payload['screenshots'].append({'filename': filename, 'caption': shot.caption,
            'stage': shot.stage, 'path': f'/challenges/{challenge_id}/writeup/assets/{filename}'})
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    old = conn.execute('SELECT payload FROM challenge_solve_evidence WHERE challenge_id=? AND task_id=?',
                       (challenge_id, evidence.task_id)).fetchone()
    changed = old is None or old['payload'] != serialized
    if changed:
        conn.execute('''INSERT INTO challenge_solve_evidence VALUES (?,?,?,?,?)
            ON CONFLICT(challenge_id,task_id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at''',
                     (challenge_id, evidence.task_id, serialized, now, now))
    return payload, changed


def evidence_revision(conn, challenge_id: str) -> str:
    records = conn.execute('SELECT task_id,payload FROM challenge_solve_evidence WHERE challenge_id=? ORDER BY task_id',
                           (challenge_id,)).fetchall()
    return hashlib.sha256(json.dumps([tuple(row) for row in records], ensure_ascii=False).encode()).hexdigest()


def build_solve_context(conn, challenge_row, flags: list[dict]) -> dict:
    ctx = SolveContext(challenge_name=challenge_row['title'], category=challenge_row['category'],
                       description=challenge_row['description'] or '')
    correct = [flag['flag'] for flag in flags if flag['result'] == 'correct']
    ctx.flag = correct[-1] if correct else ''
    ctx.attachments = [row['filename'] for row in conn.execute(
        'SELECT filename FROM challenge_attachments WHERE challenge_id=? ORDER BY created_at,id', (challenge_row['id'],))]
    rows = conn.execute('''SELECT payload FROM (
        SELECT rowid,payload FROM challenge_solve_evidence WHERE challenge_id=? ORDER BY rowid DESC LIMIT 50
        ) ORDER BY rowid''', (challenge_row['id'],)).fetchall()
    records = [json.loads(row['payload']) for row in rows]
    matching = [evidence for evidence in records if ctx.flag and ctx.flag in evidence.get('flag_output', '')]
    candidates = matching or [evidence for evidence in records if evidence.get('flag_output')] or [
        evidence for evidence in records if evidence.get('exploit_code')]
    if candidates:
        selected = candidates[-1]
        ctx.final_exp_code = selected.get('exploit_code') or None
        ctx.flag_output = selected.get('flag_output', '')
        ctx.evidence_matches_confirmed_flag = bool(matching)
    summaries = []
    for evidence in records:
        for step in evidence.get('steps', []):
            summaries.append(f"[{step['stage']}] {step['summary']}\n命令：{step['command']}\n回显：{step['output']}")
        for shot in evidence.get('screenshots', []):
            if resolve_asset(conn, challenge_row['id'], shot['filename']):
                ctx.screenshots.append(shot)
    ctx.key_steps_summary = '\n\n'.join(summaries)[-64000:]
    return asdict(ctx)
