"""Competition replay archive: one ZIP mirroring a manual review folder layout.

    <赛事名>/
      <题名>/
        题目/题目信息.docx + 附件原文件（无附件则只有 docx）
        WP/<题名>-WP-{submit,rookie}.{md,docx} + assets/证据图片

Only solved challenges (solved_at IS NOT NULL) are included. The challenge
info doc deliberately omits the flag — the WP already carries it (user call,
2026-11-10). Attachment sourcing is strictly challenge_attachments + the
project's attachment dir; worker workspaces must never leak in (they contain
pulled libraries and intermediate junk, e.g. jabcode's allshapes.png).
"""

from __future__ import annotations

import os
import re
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

from zorvyn.server import db, writeup_assets
from zorvyn.server.docx_export import docx_bytes

# 已压缩格式二次 DEFLATE 几乎零收益且极耗 CPU/内存，直接原样 STORED 打包。
_PRECOMPRESSED_EXTS = frozenset({
    ".zip", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".apk", ".jar", ".whl",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".mkv", ".mp3", ".flac",
    ".pdf", ".docx", ".xlsx", ".pptx",
})

# Windows 禁止字符 + 保留名；macOS/Linux 解压后传回 Windows 同样会炸，统一清洗。
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"COM{i}" for i in range(1, 10)
} | {f"LPT{i}" for i in range(1, 10)}
_MAX_SEGMENT = 80  # 每段留足余量，整路径远低于 Windows 260 上限


def safe_name(name: str, fallback: str) -> str:
    """Clean one path segment: strip unsafe chars, trailing dots/spaces, reserved names."""
    cleaned = _UNSAFE.sub("_", name).strip().rstrip(". ")
    if not cleaned:
        cleaned = fallback
    if cleaned.upper() in _RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned[:_MAX_SEGMENT]


def _dedupe(seen: set[str], name: str, fallback: str) -> str:
    """Case-insensitive dedupe (Windows filesystems treat a/A as the same name)."""
    candidate = name
    index = 2
    while candidate.lower() in seen:
        candidate = f"{name}({index})"
        index += 1
    candidate = safe_name(candidate, fallback)
    seen.add(candidate.lower())
    return candidate


def challenge_info_markdown(row) -> str:
    """题面信息块（不含 flag——WP 里已经有了）。"""
    from zorvyn.server.routers.export import format_export_timestamp

    parts = [f"# {row['title']}", ""]
    meta = [f"- 分类：{str(row['category'] or 'misc').upper()}"]
    if row["points"]:
        meta.append(f"- 分值：{row['points']}")
    if row["difficulty"]:
        meta.append(f"- 难度：{row['difficulty']}/10")
    solved_at = format_export_timestamp(row["solved_at"])
    if solved_at:
        meta.append(f"- 解决时间：{solved_at}")
    parts.append("\n".join(meta))
    parts.append("")
    if row["description"] and row["description"].strip():
        parts += ["## 题面描述", "", row["description"].strip(), ""]
    if row["env_url"] and row["env_url"].strip():
        parts += ["## 环境地址", "", row["env_url"].strip(), ""]
    if row["goal_text"] and row["goal_text"].strip():
        parts += ["## 目标", "", row["goal_text"].strip(), ""]
    return "\n".join(parts)


def _stored_versions(conn, challenge_id: str) -> dict:
    rows = conn.execute(
        "SELECT mode, markdown, model, created_at, status FROM challenge_writeup_versions "
        "WHERE challenge_id = ?", (challenge_id,),
    ).fetchall()
    if rows:
        return {row["mode"]: row for row in rows
                if row["status"] == "ready" and row["markdown"].strip()}
    # Older integrations may still insert directly into the compatibility table.
    # Such a historical WP has rookie semantics; never relabel it as submission.
    legacy = conn.execute(
        "SELECT markdown, model, created_at FROM challenge_writeups WHERE challenge_id = ?",
        (challenge_id,),
    ).fetchone()
    return {"rookie": legacy} if legacy and legacy["markdown"].strip() else {}


def _collect_archive_snapshot(conn, competition_id: str, mode: str = "both") -> dict[str, Any]:
    if mode not in ("submit", "rookie", "both"):
        raise ValueError("Supported writeup modes: submit, rookie, both")
    selected_modes = ("submit", "rookie") if mode == "both" else (mode,)
    comp = conn.execute(
        "SELECT id, name FROM competitions WHERE id = ?", (competition_id,)
    ).fetchone()
    if comp is None:
        raise LookupError("Competition not found")

    rows = conn.execute(
        """
        SELECT c.id, c.title, c.category, c.points, c.difficulty, c.description,
               c.env_url, c.goal_text, c.solved_at, c.project_id
        FROM challenges c
        WHERE c.competition_id = ? AND c.solved_at IS NOT NULL
        ORDER BY c.solved_at, c.id
        """,
        (competition_id,),
    ).fetchall()

    items: list[dict[str, Any]] = []
    for row in rows:
        row_dict = dict(row)
        att_files: list[str] = []
        if row_dict["project_id"]:
            att_rows = conn.execute(
                "SELECT filename FROM challenge_attachments WHERE challenge_id = ? "
                "ORDER BY created_at, id",
                (row_dict["id"],),
            ).fetchall()
            att_files = [att["filename"] for att in att_rows]

        versions_raw = _stored_versions(conn, row_dict["id"])
        versions = {k: dict(v) for k, v in versions_raw.items()}
        resolver = writeup_assets.challenge_image_resolver(conn, row_dict["id"])
        exported_versions: dict[str, dict[str, Any]] = {}
        resolved_images: dict[str, Path] = {}
        for wp_mode in selected_modes:
            version = versions.get(wp_mode)
            if version is None:
                continue
            exported_markdown, assets = writeup_assets.export_markdown(
                version["markdown"], resolver,
            )
            # 预先在短事务内解析全部图片路径，后续写 ZIP 无需再触碰 SQLite。
            local_map: dict[str, Path] = {}
            for match in re.finditer(r"!\[[^\]]*\]\(([^)\s]+)", version["markdown"]):
                src = match.group(1)
                resolved = resolver(src)
                if resolved is not None:
                    local_map[src] = resolved
            resolved_images.update(local_map)
            exported_versions[wp_mode] = {
                "markdown": version["markdown"],
                "exported_markdown": exported_markdown,
                "assets": assets,
                "model": version.get("model") or "",
                "created_at": version.get("created_at") or "",
            }
        items.append({
            "row": row_dict,
            "att_files": att_files,
            "versions": exported_versions,
            "resolved_images": resolved_images,
        })

    return {
        "comp_id": comp["id"],
        "comp_name": comp["name"],
        "mode": mode,
        "selected_modes": selected_modes,
        "items": items,
    }


def _write_archive_from_snapshot(
    snapshot: dict[str, Any], target
) -> tuple[str, int, list[str]]:
    comp_name = safe_name(snapshot["comp_name"], snapshot["comp_id"])
    mode = snapshot["mode"]
    selected_modes = snapshot["selected_modes"]
    items = snapshot["items"]
    seen_challenges: set[str] = set()
    missing_wp: list[str] = []

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        # UTF-8 文件名：Python zipfile 对非 ASCII 名自动置 UTF-8 标志位，
        # Windows 11 资源管理器 / 7-Zip / WinRAR / macOS 均正常解压。
        for item in items:
            row = item["row"]
            title = safe_name(row["title"], row["id"])
            folder = _dedupe(seen_challenges, title, row["id"])

            # ---- 题目/：题目信息.docx + 附件 ----
            info_doc = docx_bytes(
                f"{row['title']} · 题目信息",
                f"{str(row['category'] or 'misc').upper()} · {row['points'] or 0} pts",
                challenge_info_markdown(row),
            )
            zf.writestr(f"{comp_name}/{folder}/题目/题目信息.docx", info_doc)

            if row["project_id"]:
                att_dir = db.attachments_dir_for(row["project_id"])
                seen_att: set[str] = set()
                for orig_name in item["att_files"]:
                    filename = safe_name(orig_name, "attachment.bin")
                    filename = _dedupe(seen_att, filename, "attachment.bin")
                    path = att_dir / orig_name
                    if not path.is_file():
                        continue  # 库里有记录但盘上已丢：跳过，不阻塞整包
                    compress_type = (
                        zipfile.ZIP_STORED
                        if path.suffix.lower() in _PRECOMPRESSED_EXTS
                        else zipfile.ZIP_DEFLATED
                    )
                    # 按原字节写入，只重命名不重编码
                    zf.write(
                        path,
                        f"{comp_name}/{folder}/题目/{filename}",
                        compress_type=compress_type,
                    )

            # ---- WP/：各版本各自导出，图片随 Markdown 离线打包并嵌入 Word ----
            versions = item["versions"]
            resolved_images: dict[str, Path] = item["resolved_images"]
            written_assets: set[str] = set()
            alias_written = False
            for wp_mode in selected_modes:
                version = versions.get(wp_mode)
                if version is None:
                    continue
                wp_folder = f"{comp_name}/{folder}/WP"
                stem = f"{title}-WP-{wp_mode}"
                zf.writestr(f"{wp_folder}/{stem}.md", version["exported_markdown"])
                wp_doc = docx_bytes(
                    f"{row['title']} · Writeup · {'提交版' if wp_mode == 'submit' else '小白版'}",
                    f"由 {version['model'] or 'Zorvyn CTF 操作台'} 生成 · "
                    f"{(version['created_at'] or '')[:10]}",
                    version["markdown"],
                    image_resolver=resolved_images.get,
                )
                zf.writestr(f"{wp_folder}/{stem}.docx", wp_doc)
                if mode == "both" and not alias_written:
                    # Preserve the historical filename for existing consumers.
                    zf.writestr(f"{wp_folder}/{title}-WP.docx", wp_doc)
                    alias_written = True
                for relative, path in version["assets"].items():
                    if relative not in written_assets:
                        compress_type = (
                            zipfile.ZIP_STORED
                            if path.suffix.lower() in _PRECOMPRESSED_EXTS
                            else zipfile.ZIP_DEFLATED
                        )
                        zf.write(
                            path,
                            f"{wp_folder}/{relative}",
                            compress_type=compress_type,
                        )
                        written_assets.add(relative)
            # ---- WP/解题产物/：打包工作区里解题生成的所有脚本、截图与产物 ----
            if row["project_id"]:
                _write_workspace_artifacts(zf, row["project_id"], f"{comp_name}/{folder}/WP/解题产物")
            missing_modes = [value for value in selected_modes if value not in versions]
            if len(missing_modes) == len(selected_modes):
                missing_wp.append(row["title"])
            elif missing_modes:
                missing_wp.append(f"{row['title']}（缺 {', '.join(missing_modes)}）")

        if missing_wp:
            listing = "\n".join(f"- {t}" for t in missing_wp)
            zf.writestr(
                f"{comp_name}/缺WP清单.txt",
                "以下题目已解出，但 WP 尚未生成（可在题目详情页生成后重新导出）：\n\n"
                + listing
                + "\n",
            )

    return snapshot["comp_name"], len(items), missing_wp


_WS_SKIP_DIRS = frozenset({".git", ".agents", ".claude", "__pycache__", "node_modules", ".venv", ".cache"})
_WS_MAX_FILE_BYTES = 10 * 1024 * 1024
_WS_MAX_TOTAL_BYTES = 30 * 1024 * 1024


def _write_workspace_artifacts(zf: zipfile.ZipFile, project_id: str, zip_prefix: str) -> None:
    """Copy solve artifacts (scripts, recovered files, screenshots) into WP/解题产物/."""
    import io
    import json
    import subprocess
    import tarfile

    try:
        with db.get_conn() as conn:
            cfg_row = conn.execute("SELECT runtime_json, local_json FROM app_config WHERE id = 1").fetchone()
    except Exception:  # noqa: BLE001
        cfg_row = None
    runtime = json.loads(cfg_row["runtime_json"]) if (cfg_row and cfg_row["runtime_json"]) else {}
    local_cfg = json.loads(cfg_row["local_json"]) if (cfg_row and cfg_row["local_json"]) else {}
    execution = runtime.get("execution", "container")

    written_total = 0
    if execution == "local":
        ws_root = Path(local_cfg.get("workspace_root") or (Path.home() / ".local" / "share" / "zorvyn" / "workspaces"))
        pdir = ws_root / project_id
        if not pdir.is_dir():
            return
        root_resolved = pdir.resolve()
        for dirpath, dirnames, filenames in os.walk(pdir, followlinks=False):
            dirnames[:] = [d for d in dirnames if d not in _WS_SKIP_DIRS]
            for fn in filenames:
                if fn in ("AGENTS.md", "CLAUDE.md"):
                    continue
                full = Path(dirpath) / fn
                if full.is_symlink() or not full.is_file():
                    continue
                try:
                    resolved = full.resolve()
                    if not resolved.is_relative_to(root_resolved):
                        continue
                    sz = resolved.stat().st_size
                    if sz > _WS_MAX_FILE_BYTES or written_total + sz > _WS_MAX_TOTAL_BYTES:
                        continue
                    rel_posix = resolved.relative_to(root_resolved).as_posix()
                    compress_type = (
                        zipfile.ZIP_STORED
                        if resolved.suffix.lower() in _PRECOMPRESSED_EXTS
                        else zipfile.ZIP_DEFLATED
                    )
                    zf.write(resolved, f"{zip_prefix}/{rel_posix}", compress_type=compress_type)
                    written_total += sz
                except OSError:
                    continue
    else:
        cname = f"zorvyn-dispatch-{project_id}"
        try:
            # docker cp works on BOTH running and stopped containers!
            cp_proc = subprocess.run(
                ["docker", "cp", f"{cname}:/home/kali/workspace/.", "-"],
                capture_output=True,
                timeout=15,
            )
            if cp_proc.returncode != 0 or not cp_proc.stdout:
                return
            with tarfile.open(fileobj=io.BytesIO(cp_proc.stdout), mode="r:*") as tf:
                for member in tf.getmembers():
                    if not member.isfile():
                        continue
                    rel = member.name.lstrip("./")
                    if not rel or rel in ("AGENTS.md", "CLAUDE.md"):
                        continue
                    parts = rel.split("/")
                    if any(p in _WS_SKIP_DIRS for p in parts):
                        continue
                    if member.size > _WS_MAX_FILE_BYTES or written_total + member.size > _WS_MAX_TOTAL_BYTES:
                        continue
                    fh = tf.extractfile(member)
                    if fh is None:
                        continue
                    data = fh.read()
                    compress_type = (
                        zipfile.ZIP_STORED
                        if Path(rel).suffix.lower() in _PRECOMPRESSED_EXTS
                        else zipfile.ZIP_DEFLATED
                    )
                    zf.writestr(f"{zip_prefix}/{rel}", data, compress_type=compress_type)
                    written_total += len(data)
        except Exception:  # noqa: BLE001
            return


def build_archive(conn, competition_id: str, mode: str = "both") -> tuple[bytes, str, int, list[str]]:
    """Return (zip_bytes, competition_name, included_count, missing_wp_titles)."""
    snapshot = _collect_archive_snapshot(conn, competition_id, mode=mode)
    buffer = BytesIO()
    comp_name, included, missing_wp = _write_archive_from_snapshot(snapshot, buffer)
    return buffer.getvalue(), comp_name, included, missing_wp


def build_archive_file(competition_id: str, mode: str = "both") -> tuple[Path, str, int, list[str]]:
    """Build the replay ZIP into a temporary file on disk so large attachments
    never blow up server RAM or hold a SQLite read snapshot during compression.
    Caller owns cleanup of the returned Path.
    """
    with db.get_conn() as conn:
        snapshot = _collect_archive_snapshot(conn, competition_id, mode=mode)

    fd, raw_path = tempfile.mkstemp(prefix=f"zorvyn-archive-{competition_id}-", suffix=".zip")
    os.close(fd)
    temp_path = Path(raw_path)
    try:
        comp_name, included, missing_wp = _write_archive_from_snapshot(snapshot, temp_path)
        return temp_path, comp_name, included, missing_wp
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
