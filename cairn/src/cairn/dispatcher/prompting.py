from __future__ import annotations

import json
import logging
from importlib import resources
from typing import Any

LOG = logging.getLogger(__name__)


def load_prompt(group: str, name: str) -> str:
    return resources.files("cairn.dispatcher.prompts").joinpath(group).joinpath(name).read_text(encoding="utf-8")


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
        return resources.files("cairn.dispatcher.prompts").joinpath("techniques").joinpath(f"{category}.md").read_text(encoding="utf-8")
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
    has_notes = bool(notes.strip())
    has_cards = bool(cards_block.strip())
    if not has_notes and not has_cards:
        return ""
    parts = [
        "\n## Category Techniques\n"
        "Battle-tested notes for this challenge category. Apply them when relevant; "
        "they are hints, not a checklist — think independently.\n"
    ]
    if has_notes:
        parts.append(f"\n{notes.strip()}\n")
    if has_cards:
        parts.append(cards_block if cards_block.startswith("\n") else "\n" + cards_block)
    return "".join(parts)


def format_fact_ids(fact_ids: list[str]) -> str:
    return format_json_block(fact_ids)


def format_open_intents(intents: list[dict[str, Any]]) -> str:
    return format_json_block(intents)


def format_hints(hints: list[dict[str, Any]]) -> str:
    return format_json_block(hints)


def format_json_block(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)
