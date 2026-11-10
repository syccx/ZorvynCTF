"""Competition replay archive: one ZIP mirroring a manual review folder layout.

    <赛事名>/
      <题名>/
        题目/题目信息.docx + 附件原文件（无附件则只有 docx）
        WP/<题名>-WP.docx（仅已生成 WP 的题）

Only solved challenges (solved_at IS NOT NULL) are included. The challenge
info doc deliberately omits the flag — the WP already carries it (user call,
2026-11-10). Attachment sourcing is strictly challenge_attachments + the
project's attachment dir; worker workspaces must never leak in (they contain
pulled libraries and intermediate junk, e.g. jabcode's allshapes.png).
"""

from __future__ import annotations

import re
import zipfile
from io import BytesIO
from pathlib import Path

from cairn.server import db
from cairn.server.docx_export import docx_bytes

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
    from cairn.server.routers.export import format_export_timestamp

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


def build_archive(conn, competition_id: str) -> tuple[bytes, str, int, list[str]]:
    """Return (zip_bytes, competition_name, included_count, missing_wp_titles).

    Raises KeyError-equivalent via caller when the competition doesn't exist;
    returns an empty archive body when nothing is solved yet (caller decides
    whether that's a 404).
    """
    comp = conn.execute(
        "SELECT id, name FROM competitions WHERE id = ?", (competition_id,)
    ).fetchone()
    if comp is None:
        raise LookupError("Competition not found")

    rows = conn.execute(
        """
        SELECT c.id, c.title, c.category, c.points, c.difficulty, c.description,
               c.env_url, c.goal_text, c.solved_at, c.project_id,
               w.markdown AS wp_markdown, w.model AS wp_model,
               w.created_at AS wp_created_at
        FROM challenges c
        LEFT JOIN challenge_writeups w ON w.challenge_id = c.id
        WHERE c.competition_id = ? AND c.solved_at IS NOT NULL
        ORDER BY c.solved_at, c.id
        """,
        (competition_id,),
    ).fetchall()

    comp_name = safe_name(comp["name"], comp["id"])
    seen_challenges: set[str] = set()
    seen_files: set[str] = set()
    missing_wp: list[str] = []
    included = 0

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        # UTF-8 文件名：Python zipfile 对非 ASCII 名自动置 UTF-8 标志位，
        # Windows 11 资源管理器 / 7-Zip / WinRAR / macOS 均正常解压。
        for row in rows:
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
                att_rows = conn.execute(
                    "SELECT filename FROM challenge_attachments WHERE challenge_id = ? "
                    "ORDER BY created_at, id",
                    (row["id"],),
                ).fetchall()
                seen_att: set[str] = set()
                for att in att_rows:
                    filename = safe_name(att["filename"], "attachment.bin")
                    filename = _dedupe(seen_att, filename, "attachment.bin")
                    path = att_dir / att["filename"]
                    if not path.is_file():
                        continue  # 库里有记录但盘上已丢：跳过，不阻塞整包
                    # 按原字节写入，只重命名不重编码
                    zf.write(path, f"{comp_name}/{folder}/题目/{filename}")

            # ---- WP/：仅已生成 WP 的题 ----
            if row["wp_markdown"]:
                wp_doc = docx_bytes(
                    f"{row['title']} · Writeup",
                    f"由 {row['wp_model'] or 'CairnCTF 自动整理'} 生成 · "
                    f"{(row['wp_created_at'] or '')[:10]}",
                    row["wp_markdown"],
                )
                wp_name = _dedupe(seen_files, f"{title}-WP.docx", "WP.docx")
                zf.writestr(f"{comp_name}/{folder}/WP/{wp_name}", wp_doc)
                included += 1
            else:
                missing_wp.append(row["title"])

        if missing_wp:
            listing = "\n".join(f"- {t}" for t in missing_wp)
            zf.writestr(
                f"{comp_name}/缺WP清单.txt",
                "以下题目已解出，但 WP 尚未生成（可在题目详情页生成后重新导出）：\n\n"
                + listing
                + "\n",
            )

    return buffer.getvalue(), comp["name"], len(rows), missing_wp
