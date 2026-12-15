from __future__ import annotations

import html
import logging
import re
from pathlib import Path

import requests
from fastapi import APIRouter, HTTPException

from zorvyn.server import db
from zorvyn.server.db import get_conn
from zorvyn.server.models import ChallengeCategory, ImportFromPlatformRequest
from zorvyn.server.routers.attachments import (
    MAX_ATTACHMENT_BYTES,
    _inject_system_hint,
    _mount_hint_text,
    sanitize_filename,
)
from zorvyn.server.routers.ctf import create_challenge, update_challenge
from zorvyn.server.models import CreateChallengeRequest, UpdateChallengeRequest
from zorvyn.server.services import next_attachment_id, next_hint_id, record_event, utcnow

router = APIRouter(tags=["importer"])

LOG = logging.getLogger("zorvyn.server.importer")

_TIMEOUT = (10, 60)
_MAX_DESCRIPTION_CHARS = 4000

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _strip_html(raw: str) -> str:
    """CTFd/GZCTF descriptions are rich HTML; keep readable text for the agent prompt."""
    text = _TAG_RE.sub(" ", raw or "")
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()[:_MAX_DESCRIPTION_CHARS]


def _normalize_category(raw: str) -> ChallengeCategory:
    lowered = (raw or "").lower()
    for needle, category in (
        ("web", "web"),
        ("渗透", "web"),
        ("pwn", "pwn"),
        ("二进制", "pwn"),
        ("crypto", "crypto"),
        ("密码", "crypto"),
        ("reverse", "reverse"),
        ("逆向", "reverse"),
        ("android", "reverse"),
        ("mobile", "reverse"),
        ("移动", "reverse"),
        ("apk", "reverse"),
        ("forensic", "misc"),
        ("取证", "misc"),
        ("隐写", "misc"),
        ("杂项", "misc"),
        ("misc", "misc"),
        ("osint", "misc"),
        ("ppc", "misc"),
        ("blockchain", "other"),
    ):
        if needle in lowered:
            return category
    return "other"


def _plain_error(response: requests.Response, action: str) -> str:
    return f"{action} -> HTTP {response.status_code}: {response.text[:200]}"


def _headers(platform: str, token: str) -> dict[str, str]:
    if platform == "gzctf":
        headers = {"Authorization": f"Bearer {token}"}
    else:
        headers = {"Authorization": f"Token {token}"}
    headers["Accept"] = "application/json"
    return headers


def _draft_from_ctfd(base_url: str, headers: dict[str, str], entry: dict) -> dict:
    challenge_id = entry.get("id")
    detail_resp = requests.get(
        f"{base_url}/api/v1/challenges/{challenge_id}", headers=headers, timeout=_TIMEOUT
    )
    detail_resp.raise_for_status()
    detail = detail_resp.json().get("data", {})
    return {
        "title": str(entry.get("name") or detail.get("name") or f"challenge-{challenge_id}"),
        "category": _normalize_category(str(entry.get("category") or detail.get("category") or "")),
        "points": int(entry.get("value") or detail.get("value") or 0),
        "description": _strip_html(str(detail.get("description") or "")),
        "files": [f"{base_url}{path}" if path.startswith("/") else path for path in detail.get("files") or []],
    }


def _draft_from_gzctf(base_url: str, headers: dict[str, str], entry: dict) -> dict:
    challenge_id = entry.get("id")
    detail_resp = requests.get(
        f"{base_url}/api/v1/challenges/{challenge_id}", headers=headers, timeout=_TIMEOUT
    )
    detail_resp.raise_for_status()
    detail = detail_resp.json()
    files = []
    for item in detail.get("files") or []:
        url = item.get("url") or ""
        if not url:
            continue
        files.append(f"{base_url}{url}" if url.startswith("/") else url)
    return {
        "title": str(entry.get("title") or detail.get("title") or f"challenge-{challenge_id}"),
        "category": _normalize_category(str(entry.get("category") or "")),
        "points": int(entry.get("value") or detail.get("score") or 0),
        "description": _strip_html(str(detail.get("content") or "")),
        "files": files,
    }


def _draft_from_ctfplus(entry: dict) -> dict:
    title = str(entry.get("name") or entry.get("title") or entry.get("id") or "Untitled").strip()
    category = _normalize_category(str(entry.get("category") or ""))
    desc = _strip_html(str(entry.get("description") or ""))
    kind = str(entry.get("kind") or "").strip().lower()
    tags = [str(t) for t in (entry.get("tags") or []) if t]
    meta_parts = []
    if kind:
        meta_parts.append(f"类型: {kind}")
    if tags:
        meta_parts.append(f"标签: {', '.join(tags)}")
    if meta_parts:
        desc = f"[{' | '.join(meta_parts)}]\n{desc}" if desc else f"[{' | '.join(meta_parts)}]"
    # 等权二元制刷分策略：静态题不占 3 个动态靶机槽位，优先安排高优先级。
    priority = 8 if kind == "static" else 4
    ctfplus_attachments = [
        {"id": str(a.get("id") or ""), "name": str(a.get("name") or "attachment.bin")}
        for a in (entry.get("attachments") or [])
        if isinstance(a, dict) and a.get("id")
    ]
    return {
        "title": title,
        "category": category,
        "points": 100,
        "priority": priority,
        "description": desc,
        "env_url": "",
        "files": [],
        "ctfplus_attachments": ctfplus_attachments,
        "hints": [],
    }


def _list_entries(base_url: str, headers: dict[str, str], platform: str) -> list[dict]:
    if platform == "gzctf":
        resp = requests.get(f"{base_url}/api/v1/challenges", headers=headers, timeout=_TIMEOUT)
        if not resp.ok:
            raise RuntimeError(_plain_error(resp, "拉取题目列表失败"))
        return list(resp.json())
    # CTFd：先试 admin 视角（能看到隐藏题），被拒就退回普通视角。
    resp = requests.get(
        f"{base_url}/api/v1/challenges", params={"view": "admin"}, headers=headers, timeout=_TIMEOUT
    )
    if resp.status_code in (401, 403):
        resp = requests.get(f"{base_url}/api/v1/challenges", headers=headers, timeout=_TIMEOUT)
    if not resp.ok:
        raise RuntimeError(_plain_error(resp, "拉取题目列表失败"))
    payload = resp.json()
    return list(payload.get("data") or payload.get("results") or [])


def _download_into_project(url: str, headers: dict[str, str], project_id: str) -> tuple[str, int]:
    """Stream one platform attachment into the project's attachment dir. Returns (filename, size)."""
    directory = db.attachments_dir_for(project_id)
    directory.mkdir(parents=True, exist_ok=True)
    raw_name = sanitize_filename(url.split("?")[0].rstrip("/").split("/")[-1] or "attachment.bin")
    target = directory / raw_name
    size = 0
    with requests.get(url, headers=headers, stream=True, timeout=(10, 120)) as resp:
        resp.raise_for_status()
        with target.open("wb") as sink:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                size += len(chunk)
                if size > MAX_ATTACHMENT_BYTES:
                    raise RuntimeError(f"附件超过 {MAX_ATTACHMENT_BYTES} 字节，已跳过")
                sink.write(chunk)
    return raw_name, size


@router.post("/competitions/{competition_id}/import")
def import_from_platform(competition_id: str, body: ImportFromPlatformRequest):
    with get_conn() as conn:
        competition = conn.execute(
            "SELECT * FROM competitions WHERE id = ?", (competition_id,)
        ).fetchone()
        if competition is None:
            raise HTTPException(404, "Competition not found")

    # base_url/token 留空（或 token 原样传回掩码）时回退到赛事已保存的平台绑定。
    base_url = body.base_url.strip().rstrip("/") or competition["platform_url"] or ""
    if body.platform != "ctfplus" and base_url and not base_url.startswith(("http://", "https://")):
        raise HTTPException(422, "base_url 必须以 http:// 或 https:// 开头")
    if not base_url:
        raise HTTPException(422, "缺少平台地址：请先在赛事设置里绑定平台或填写地址")
    from zorvyn.server.models import PLATFORM_TOKEN_MASK

    token = body.token.strip()
    if not token or token == PLATFORM_TOKEN_MASK:
        token = competition["platform_token"] or ""
    headers = _headers(body.platform, token)
    try:
        if body.platform == "ctfplus":
            from zorvyn.server import ctfplus

            pages = max(1, (body.limit + 99) // 100)
            entries = ctfplus.list_challenges(base_url, token, max_pages=pages)
        else:
            entries = _list_entries(base_url, headers, body.platform)
    except requests.RequestException as exc:
        raise HTTPException(502, f"平台不可达：{exc}") from exc
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc

    with get_conn() as conn:
        existing_rows = conn.execute(
            """
            SELECT id, title, category, points, description, platform_remote_id
            FROM challenges
            WHERE competition_id = ?
            """,
            (competition_id,),
        ).fetchall()
    existing_by_remote: dict[str, dict] = {}
    existing_by_title: dict[str, dict] = {}
    for row in existing_rows:
        item = dict(row)
        if item["platform_remote_id"]:
            existing_by_remote[str(item["platform_remote_id"]).strip()] = item
        if item["title"]:
            existing_by_title[item["title"].strip().lower()] = item

    imported: list[dict] = []
    skipped: list[dict] = []
    updated: list[dict] = []
    errors: list[dict] = []
    attachment_count = 0
    for entry in entries[: body.limit]:
        remote_id = str(entry.get("id") or "").strip()
        raw_title = str(entry.get("name") or entry.get("title") or "").strip()
        existing = (
            existing_by_remote.get(remote_id)
            if remote_id and remote_id in existing_by_remote
            else existing_by_title.get(raw_title.lower())
            if raw_title
            else None
        )
        if existing is not None:
            if remote_id and not existing.get("platform_remote_id"):
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE challenges SET platform_remote_id = ? WHERE id = ?",
                        (remote_id, existing["id"]),
                    )
                existing["platform_remote_id"] = remote_id
                existing_by_remote[remote_id] = existing
            if body.update_existing:
                try:
                    draft = (
                        _draft_from_ctfplus(entry)
                        if body.platform == "ctfplus"
                        else _draft_from_gzctf(base_url, headers, entry)
                        if body.platform == "gzctf"
                        else _draft_from_ctfd(base_url, headers, entry)
                    )
                except Exception as exc:
                    errors.append({"title": raw_title or existing["title"], "detail": str(exc)[:200]})
                    continue
                new_title = draft["title"][:120]
                changed = (
                    new_title != existing["title"]
                    or draft["category"] != existing["category"]
                    or int(draft["points"]) != int(existing["points"])
                    or draft["description"].strip() != (existing["description"] or "").strip()
                )
                if changed:
                    try:
                        update_challenge(
                            existing["id"],
                            UpdateChallengeRequest(
                                title=new_title,
                                category=draft["category"],
                                points=draft["points"],
                                description=draft["description"],
                            ),
                        )
                        existing.update(
                            title=new_title,
                            category=draft["category"],
                            points=draft["points"],
                            description=draft["description"],
                        )
                        updated.append({"id": existing["id"], "title": new_title})
                    except Exception as exc:
                        errors.append({"title": new_title, "detail": f"更新失败：{exc}"})
                else:
                    skipped.append({"id": existing["id"], "title": existing["title"]})
                continue
            if body.skip_existing:
                skipped.append({"id": existing["id"], "title": existing["title"]})
                continue

        try:
            if body.platform == "ctfplus":
                draft = _draft_from_ctfplus(entry)
            elif body.platform == "gzctf":
                draft = _draft_from_gzctf(base_url, headers, entry)
            else:
                draft = _draft_from_ctfd(base_url, headers, entry)
        except Exception as exc:  # 单题失败不阻断整批导入
            errors.append({"title": raw_title or "?", "detail": str(exc)[:200]})
            continue
        try:
            summary = create_challenge(
                CreateChallengeRequest(
                    competition_id=competition_id,
                    title=draft["title"][:120],
                    category=draft["category"],
                    points=draft["points"],
                    priority=int(draft.get("priority", 0)),
                    description=draft["description"],
                    initial_status="stopped" if body.start_paused else "active",
                )
            )
        except Exception as exc:
            errors.append({"title": draft["title"], "detail": f"建题失败：{exc}"})
            continue

        # 记住平台远端 id（CTFd 数字 / GZCTF GUID / CTF+ challengeId），flag 验证正确后回传要用。
        if remote_id:
            with get_conn() as conn:
                conn.execute(
                    "UPDATE challenges SET platform_remote_id = ? WHERE id = ?",
                    (remote_id, summary.id),
                )

        # CTF+ 附件通过官方 CLI 下载到题目附件目录，并注入挂载提示。
        if body.platform == "ctfplus" and remote_id and summary.project_id:
            ctfplus_atts = draft.get("ctfplus_attachments") or []
            if ctfplus_atts:
                from zorvyn.server import ctfplus

                att_dir = db.attachments_dir_for(summary.project_id)
                att_dir.mkdir(parents=True, exist_ok=True)
                downloaded_names: list[str] = []
                for att in ctfplus_atts:
                    safe_name = sanitize_filename(att["name"])
                    target_path = att_dir / safe_name
                    try:
                        dl = ctfplus.download_attachment(
                            base_url, token, remote_id, att["id"], target_path
                        )
                        size = int(dl.get("bytes") or (target_path.stat().st_size if target_path.exists() else 0))
                        import hashlib

                        sha256 = hashlib.sha256(target_path.read_bytes()).hexdigest() if target_path.exists() else ""
                        with get_conn() as conn:
                            att_id = next_attachment_id(conn)
                            conn.execute(
                                """
                                INSERT INTO challenge_attachments
                                    (id, challenge_id, project_id, filename, size, sha256, created_at)
                                VALUES (?, ?, ?, ?, ?, ?, ?)
                                """,
                                (att_id, summary.id, summary.project_id, safe_name, size, sha256, utcnow()),
                            )
                        downloaded_names.append(safe_name)
                        attachment_count += 1
                    except Exception as exc:  # noqa: BLE001
                        LOG.warning("ctfplus attachment download failed challenge=%s att=%s: %s", summary.id, att["id"], exc)
                if downloaded_names:
                    _inject_system_hint(summary.project_id, _mount_hint_text(downloaded_names, summary.project_id))
        new_record = {
            "id": summary.id,
            "title": summary.title,
            "category": summary.category,
            "points": summary.points,
            "description": summary.description,
            "platform_remote_id": remote_id or None,
        }
        if remote_id:
            existing_by_remote[remote_id] = new_record
        existing_by_title[summary.title.strip().lower()] = new_record

        project_id = summary.project_id
        stored: list[str] = []
        for file_url in draft["files"][:10]:
            try:
                filename, size = _download_into_project(file_url, headers, project_id)
            except Exception as exc:
                errors.append({"title": draft["title"], "detail": f"附件下载失败 {file_url[:120]}：{exc}"})
                continue
            attachment_count += 1
            stored.append(filename)
            with get_conn() as conn:
                now = utcnow()
                conn.execute(
                    """
                    INSERT INTO challenge_attachments (id, challenge_id, project_id, filename, size, sha256, created_at)
                    VALUES (?, ?, ?, ?, ?, '', ?)
                    """,
                    (
                        next_attachment_id(conn),
                        summary.id,
                        project_id,
                        filename,
                        size,
                        now,
                    ),
                )
                conn.execute(
                    "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, 'system', ?)",
                    (next_hint_id(conn, project_id), project_id, _mount_hint_text(filename, project_id, conn=conn), now),
                )
        # 大附件后台预跑 binwalk（daemon 线程，不阻塞导入响应）
        from zorvyn.server import attachment_probe

        for filename in stored:
            path = db.attachments_dir_for(project_id) / filename
            if path.is_file():
                attachment_probe.schedule_probe(
                    project_id, path, path.stat().st_size, _inject_system_hint
                )
        imported.append({"title": draft["title"], "attachments": stored})
        if project_id:
            with get_conn() as conn:
                record_event(
                    conn,
                    "challenge.imported",
                    project_id=project_id,
                    challenge_id=summary.id,
                    payload={"platform": body.platform, "title": draft["title"]},
                )

    return {
        "platform": body.platform,
        "fetched": len(entries),
        "imported": imported,
        "imported_count": len(imported),
        "skipped": skipped,
        "skipped_count": len(skipped),
        "updated": updated,
        "updated_count": len(updated),
        "attachment_count": attachment_count,
        "errors": errors,
    }


def _due_for_sync(last_sync_at: str | None, interval_minutes: int) -> bool:
    if interval_minutes <= 0:
        return False
    if not last_sync_at:
        return True
    from datetime import datetime, timezone

    try:
        last_dt = datetime.strptime(last_sync_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
    return elapsed >= interval_minutes * 60


def run_scheduled_platform_syncs() -> list[dict]:
    """Pull newly released challenges for competitions with platform_auto_sync_minutes > 0."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, name, platform_type, platform_url, platform_auto_sync_minutes, platform_last_sync_at
            FROM competitions
            WHERE platform_type IN ('ctfd', 'gzctf', 'ctfplus')
              AND platform_url != ''
              AND platform_auto_sync_minutes > 0
            """
        ).fetchall()
    due = [
        dict(row)
        for row in rows
        if _due_for_sync(row["platform_last_sync_at"], int(row["platform_auto_sync_minutes"] or 0))
    ]
    results: list[dict] = []
    for comp in due:
        cid = comp["id"]
        now = utcnow()
        try:
            outcome = import_from_platform(
                cid,
                ImportFromPlatformRequest(
                    platform=comp["platform_type"],
                    base_url="",
                    token="",
                    limit=100,
                    start_paused=False,
                    skip_existing=True,
                    update_existing=False,
                ),
            )
            with get_conn() as conn:
                conn.execute(
                    "UPDATE competitions SET platform_last_sync_at = ? WHERE id = ?",
                    (now, cid),
                )
                if outcome.get("imported_count", 0) > 0:
                    record_event(
                        conn,
                        "platform.auto_synced",
                        payload={
                            "competition_id": cid,
                            "name": comp["name"],
                            "imported_count": outcome["imported_count"],
                            "skipped_count": outcome.get("skipped_count", 0),
                        },
                    )
            results.append({"competition_id": cid, "ok": True, "imported_count": outcome.get("imported_count", 0)})
        except Exception as exc:  # noqa: BLE001 — background sync must never crash thread
            LOG.warning("scheduled platform sync failed competition=%s error=%s", cid, exc)
            with get_conn() as conn:
                conn.execute(
                    "UPDATE competitions SET platform_last_sync_at = ? WHERE id = ?",
                    (now, cid),
                )
            results.append({"competition_id": cid, "ok": False, "error": str(exc)[:200]})
    return results
