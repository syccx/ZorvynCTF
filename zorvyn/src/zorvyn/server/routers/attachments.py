from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile

from zorvyn.server import db
from zorvyn.server.db import get_conn
from zorvyn.server.services import next_attachment_id, next_hint_id, record_event, utcnow

router = APIRouter(tags=["attachments"])

LOG = logging.getLogger("zorvyn.server.attachments")

# 覆盖绝大多数 CTF 附件（镜像/虚机盘可能上百 MB，pcap/apk/zip 都远小于此）。
MAX_ATTACHMENT_BYTES = 200 * 1024 * 1024
_CHUNK = 1024 * 1024
# 只保留文件名主体，防路径穿越与 Windows 非法字符。
_UNSAFE_NAME_RE = re.compile(r"[^\w.\-()+=\[\] ]+", re.UNICODE)

# 容器模式挂载点：dispatcher 把 attachments/<project_id> 只读挂到这里。
CONTAINER_MOUNT_POINT = "/home/kali/attachments"


def sanitize_filename(name: str) -> str:
    name = Path(name.replace("\\", "/")).name.strip().lstrip(".")
    cleaned = _UNSAFE_NAME_RE.sub("_", name).strip()
    return cleaned[:150] or "attachment.bin"


def _challenge_or_404(conn, challenge_id: str):
    row = conn.execute("SELECT * FROM challenges WHERE id = ?", (challenge_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Challenge not found")
    return row


def _attachment_from_row(row) -> dict:
    return {
        "id": row["id"],
        "challenge_id": row["challenge_id"],
        "project_id": row["project_id"],
        "filename": row["filename"],
        "size": row["size"],
        "sha256": row["sha256"],
        "created_at": row["created_at"],
    }


def list_attachments_for_challenge(conn, challenge_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM challenge_attachments WHERE challenge_id = ? ORDER BY created_at, id",
        (challenge_id,),
    ).fetchall()
    return [_attachment_from_row(row) for row in rows]


def _runtime_execution(conn=None) -> str:
    if conn is not None:
        row = conn.execute("SELECT runtime_json FROM app_config WHERE id = 1").fetchone()
    else:
        with get_conn() as local_conn:
            row = local_conn.execute("SELECT runtime_json FROM app_config WHERE id = 1").fetchone()
    if row:
        try:
            return str(json.loads(row["runtime_json"]).get("execution", "container"))
        except ValueError:
            pass
    return "container"


def _mount_hint_text(filename: str, project_id: str | None, conn=None) -> str:
    if _runtime_execution(conn=conn) == "container":
        return (
            f"题目附件「{filename}」已就绪：worker 容器内路径 {CONTAINER_MOUNT_POINT}/{filename}"
            "（attachments 目录只读挂载，上传后立即可见）。请下载后的第一时间查看并分析它。"
        )
    host_dir = db.attachments_dir_for(project_id or "")
    return f"题目附件「{filename}」已存放在宿主机目录 {host_dir}/{filename}，可直接读取分析。"


@router.post("/challenges/{challenge_id}/attachments", status_code=201)
def upload_attachment(challenge_id: str, file: UploadFile):
    with get_conn() as conn:
        challenge = _challenge_or_404(conn, challenge_id)

    filename = sanitize_filename(file.filename or "")
    project_id = challenge["project_id"]
    if not project_id:
        raise HTTPException(409, "Challenge has no agent project attached")
    directory = db.attachments_dir_for(project_id)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / filename

    sha256 = hashlib.sha256()
    size = 0
    tmp_path: Path | None = None
    try:
        fd, raw_tmp = tempfile.mkstemp(prefix=f".{filename}.", suffix=".part", dir=directory)
        tmp_path = Path(raw_tmp)
        with os.fdopen(fd, "wb") as sink:
            while chunk := file.file.read(_CHUNK):
                size += len(chunk)
                if size > MAX_ATTACHMENT_BYTES:
                    raise HTTPException(413, f"Attachment larger than {MAX_ATTACHMENT_BYTES} bytes")
                sha256.update(chunk)
                sink.write(chunk)
        os.replace(tmp_path, target)
        tmp_path = None
    except HTTPException:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise
    except OSError as exc:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        LOG.warning("attachment write failed challenge=%s error=%s", challenge_id, exc)
        raise HTTPException(500, "Failed to store attachment") from exc

    now = utcnow()
    with get_conn() as conn:
        # 同名重新上传 = 覆盖旧记录（文件已原子替换），保持列表整洁。
        conn.execute(
            "DELETE FROM challenge_attachments WHERE challenge_id = ? AND filename = ?",
            (challenge_id, filename),
        )
        attachment_id = next_attachment_id(conn)
        conn.execute(
            """
            INSERT INTO challenge_attachments (id, challenge_id, project_id, filename, size, sha256, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (attachment_id, challenge_id, project_id, filename, size, sha256.hexdigest(), now),
        )
        # 复用当前事务连接读取 execution，避免写事务内再开第二条数据库连接。
        conn.execute(
            "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, 'system', ?)",
            (next_hint_id(conn, project_id), project_id, _mount_hint_text(filename, project_id, conn=conn), now),
        )
        record_event(
            conn,
            "attachment.created",
            project_id=project_id,
            challenge_id=challenge_id,
            payload={"filename": filename, "size": size, "attachment_id": attachment_id},
        )
    # 大附件（≥100MB）后台预跑 binwalk 签名扫描，结果以 system hint 进黑板。
    # 线程内自己开连接，绝不阻塞/拖挂上传请求（见 attachment_probe 模块注释）。
    from zorvyn.server import attachment_probe

    attachment_probe.schedule_probe(project_id, target, size, _inject_system_hint)
    return {
        "id": attachment_id,
        "challenge_id": challenge_id,
        "project_id": project_id,
        "filename": filename,
        "size": size,
        "sha256": sha256.hexdigest(),
        "created_at": now,
    }


def _inject_system_hint(project_id: str, content: str) -> None:
    """attachment_probe 的 hint 通道：写 hints 表 + hint.created 事件。"""
    from zorvyn.server.services import next_hint_id

    with get_conn() as conn:
        conn.execute(
            "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, 'system', ?)",
            (next_hint_id(conn, project_id), project_id, content, utcnow()),
        )
        record_event(
            conn,
            "hint.created",
            project_id=project_id,
            payload={"creator": "system", "source": "attachment_probe"},
        )


@router.get("/challenges/{challenge_id}/attachments")
def list_attachments(challenge_id: str):
    with get_conn() as conn:
        _challenge_or_404(conn, challenge_id)
        return list_attachments_for_challenge(conn, challenge_id)


@router.delete("/attachments/{attachment_id}", status_code=204)
def delete_attachment(attachment_id: str):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM challenge_attachments WHERE id = ?", (attachment_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Attachment not found")
        conn.execute("DELETE FROM challenge_attachments WHERE id = ?", (attachment_id,))
        record_event(
            conn,
            "attachment.deleted",
            project_id=row["project_id"],
            challenge_id=row["challenge_id"],
            payload={"filename": row["filename"]},
        )
    if row["project_id"]:
        stale = db.attachments_dir_for(row["project_id"]) / row["filename"]
        try:
            stale.unlink(missing_ok=True)
        except OSError as exc:
            LOG.warning("attachment file unlink failed id=%s error=%s", attachment_id, exc)
