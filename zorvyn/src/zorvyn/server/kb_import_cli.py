"""kb_import 的命令行入口：python -m zorvyn.server.kb_import_cli

环境变量：
- ZORVYN_KB_ROOT   知识库根目录（默认 Desktop/项目/CTF知识库，本机约定路径）
- ZORVYN_DB        Zorvyn 数据库路径（默认 %USERPROFILE%\\.local\\share\\zorvyn\\zorvyn.db）
- KB_IMPORT_DRY_RUN  置 1 时只统计不写库

为什么走环境变量而不是 argparse：scripts/import-kb-cards.ps1 已经做了参数
归一化，CLI 保持零参数即幂等运行；脚本/CI/手工三种入口行为完全一致。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from zorvyn.server import db, kb_import

DEFAULT_KB_ROOT = Path(r"C:\Users\30357\Desktop\项目\CTF知识库")


def main() -> int:
    kb_root = Path(os.environ.get("ZORVYN_KB_ROOT", str(DEFAULT_KB_ROOT)))
    json_path = kb_root / "techniques" / "techniques.json"
    if not json_path.is_file():
        print(f"[kb-import] techniques.json not found: {json_path}", file=sys.stderr)
        return 1

    # 显式 utf-8：techniques.json 含大量中文，Windows 默认 GBK 会炸。
    text = json_path.read_text(encoding="utf-8")
    cards = kb_import.parse_kb_techniques(text)
    if not cards:
        print("[kb-import] no verified cards parsed — nothing to do", file=sys.stderr)
        return 1

    by_category: dict[str, int] = {}
    for card in cards:
        by_category[card["category"]] = by_category.get(card["category"], 0) + 1
    print(f"[kb-import] parsed {len(cards)} verified cards: " + ", ".join(
        f"{cat}={n}" for cat, n in sorted(by_category.items())
    ))

    if os.environ.get("KB_IMPORT_DRY_RUN") == "1":
        print("[kb-import] dry run — database untouched")
        return 0

    # 与 db.configure 同款默认路径；tests 用 tmp_path 覆盖，CLI 用真实库。
    db_path = Path(os.environ.get("ZORVYN_DB", str(db.DEFAULT_DB)))
    db._db_path = db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with db.get_conn() as conn:
        upserted, removed = kb_import.sync_kb_cards(conn, cards)
    print(f"[kb-import] synced: {upserted} upserted, {removed} removed -> {db_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
