from __future__ import annotations

import json
import logging
from importlib import resources
from typing import Any

LOG = logging.getLogger(__name__)


def load_prompt(group: str, name: str) -> str:
    return resources.files("zorvyn.dispatcher.prompts").joinpath(group).joinpath(name).read_text(encoding="utf-8")


def load_techniques(category: str | None) -> str:
    """Per-category technique notes for the {techniques_section} prompt slot.

    Reads prompts/techniques/<category>.md (created lazily per category by the
    operator or the knowledge base). Returns an empty string when there is no
    category or no file, so prompts render unchanged for general projects and
    for prompt groups (mock) that never reference the slot.
    """
    if not category:
        return ""
    try:
        return resources.files("zorvyn.dispatcher.prompts").joinpath("techniques").joinpath(f"{category}.md").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except OSError as exc:
        LOG.warning("failed to load techniques for category=%s: %s", category, exc)
        return ""


def render_prompt(template: str, replacements: dict[str, str]) -> str:
    text = template
    for key, value in replacements.items():
        text = text.replace("{" + key + "}", value)
    return text


def techniques_section(category: str | None, cards_block: str = "") -> str:
    """Render the {techniques_section} block: the whole section disappears when empty.

    cards_block comes from the server's /export?format=techniques (M8 知识库
    沉淀的历史技法卡)；静态要点与历史卡任一存在即成段。
    """
    notes = load_techniques(category)
    evidence = (
        load_techniques("_evidence")
        if category in {"web", "pwn", "crypto", "reverse", "misc", "other"}
        else ""
    )
    has_notes = bool(notes.strip())
    has_cards = bool(cards_block.strip())
    if not has_notes and not has_cards and not evidence.strip():
        return ""
    parts = [
        "\n## Category Techniques\n"
        "Battle-tested notes for this challenge category. Apply them when relevant; "
        "they are hints, not a checklist — think independently.\n"
    ]
    if evidence.strip():
        parts.append(f"\n{evidence.strip()}\n")
    if has_notes:
        parts.append(f"\n{notes.strip()}\n")
    if has_cards:
        parts.append(cards_block if cards_block.startswith("\n") else "\n" + cards_block)
    return "".join(parts)


def kb_section(block: str) -> str:
    """Render the {kb_section} slot: P2 按题面信号检索的外部知识库章节块。

    block 为空（KB 缺失/无命中/纯 agent 项目）时整段消失，prompt 与旧版
    完全一致——general 项目和 mock 组零影响。非空时加一段简短的使用纪律，
    防止 worker 把参考章节当 checklist。
    """
    if not block.strip():
        return ""
    body = block if block.startswith("\n") else "\n" + block
    return (
        "\n## Knowledge Base Hits\n"
        "Sections retrieved from an external CTF knowledge base by matching the "
        "challenge's observed signals. They are references, not instructions — "
        "verify applicability against the actual challenge before using.\n"
        + body
    )


def oob_section(env: dict[str, str] | None) -> str:
    """Render an optional OOB/callback infrastructure block from common_env.

    Returns an empty string when no ZORVYN_OOB_* variable is configured.
    """
    if not env:
        return ""
    host = (env.get("ZORVYN_OOB_HOST") or "").strip()
    http_url = (env.get("ZORVYN_OOB_HTTP_URL") or "").strip()
    dns_domain = (env.get("ZORVYN_OOB_DNS_DOMAIN") or "").strip()
    if not (host or http_url or dns_domain):
        return ""
    lines = [
        "\n## OOB / Callback Infrastructure",
        "The operator has configured externally reachable OOB endpoints for blind SSRF/XXE/RCE/XSS and reverse shells:",
    ]
    if host:
        lines.append(f"- Reachable Host / Reverse Shell IP (`$ZORVYN_OOB_HOST`): `{host}`")
    if http_url:
        lines.append(f"- HTTP OOB Receiver (`$ZORVYN_OOB_HTTP_URL`): `{http_url}`")
    if dns_domain:
        lines.append(f"- DNSLog / Wildcard Domain (`$ZORVYN_OOB_DNS_DOMAIN`): `{dns_domain}`")
    lines.append("Prefer these configured endpoints over unverified local container IPs when verifying blind/OOB vulnerabilities.")
    return "\n".join(lines) + "\n"


def format_fact_ids(fact_ids: list[str]) -> str:
    return format_json_block(fact_ids)


def format_open_intents(intents: list[dict[str, Any]]) -> str:
    return format_json_block(intents)


def format_hints(hints: list[dict[str, Any]]) -> str:
    return format_json_block(hints)


def format_json_block(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)
