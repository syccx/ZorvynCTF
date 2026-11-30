from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from datetime import datetime
import yaml

from zorvyn.server.db import get_conn
from zorvyn.server.services import expire_reason_leases, expire_workers, get_project_or_404, record_event

router = APIRouter(tags=["export"])


def format_export_timestamp(value: str | None) -> str | None:
    if not value:
        return value
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _load_project_data(conn, project_id: str):
    expire_workers(conn, project_id)
    expire_reason_leases(conn, project_id)
    proj = get_project_or_404(conn, project_id)

    facts = conn.execute(
        "SELECT id, description FROM facts WHERE project_id = ?", (project_id,)
    ).fetchall()
    hints = conn.execute(
        "SELECT content, creator, created_at FROM hints WHERE project_id = ? ORDER BY created_at",
        (project_id,),
    ).fetchall()
    intents = conn.execute(
        "SELECT * FROM intents WHERE project_id = ? ORDER BY created_at",
        (project_id,),
    ).fetchall()

    sources_by_intent = {}
    for i in intents:
        rows = conn.execute(
            "SELECT fact_id FROM intent_sources WHERE intent_id = ? AND project_id = ? ORDER BY rowid",
            (i["id"], project_id),
        ).fetchall()
        sources_by_intent[i["id"]] = [r["fact_id"] for r in rows]

    return proj, facts, hints, intents, sources_by_intent


def _export_yaml(conn, project_id: str, *, compact: bool = False) -> str:
    import json

    proj, facts, hints, intents, sources_by_intent = _load_project_data(conn, project_id)

    origin_desc = ""
    goal_desc = ""
    for f in facts:
        if f["id"] == "origin":
            origin_desc = f["description"]
        elif f["id"] == "goal":
            goal_desc = f["description"]

    data: dict = {
        "project": {
            "title": proj["title"],
            "origin": origin_desc,
            "goal": goal_desc,
            "bootstrap_enabled": bool(proj["bootstrap_enabled"]),
        }
    }

    raw_todo = proj["plan_todo_json"] if "plan_todo_json" in proj.keys() else None
    if raw_todo:
        try:
            todo_items = json.loads(raw_todo)
            if isinstance(todo_items, list) and todo_items:
                data["plan_todo"] = todo_items
        except Exception:  # noqa: BLE001
            pass

    if hints:
        data["hints"] = [
            {
                "content": h["content"],
                "creator": h["creator"],
                "created_at": format_export_timestamp(h["created_at"]),
            }
            for h in hints
        ]

    if compact and len(facts) > 20:
        pinned = [f for f in facts if f["id"] in ("origin", "goal")]
        others = [f for f in facts if f["id"] not in ("origin", "goal")]
        cold, hot = others[:-16], others[-16:]
        data["compacted_cold_facts"] = [
            {"id": f["id"], "summary": f["description"][:140]} for f in cold
        ]
        data["facts"] = [{"id": f["id"], "description": f["description"]} for f in (*pinned, *hot)]
    else:
        data["facts"] = [{"id": f["id"], "description": f["description"]} for f in facts]

    intent_list = []
    for i in intents:
        entry: dict = {
            "from": sources_by_intent.get(i["id"], []),
            "to": i["to_fact_id"],
            "description": i["description"],
            "creator": i["creator"],
            "worker": i["worker"],
            "created_at": format_export_timestamp(i["created_at"]),
            "concluded_at": format_export_timestamp(i["concluded_at"]),
        }
        term = i["terminal_reason"] if "terminal_reason" in i.keys() else None
        if term:
            entry["terminal_reason"] = term
        intent_list.append(entry)

    if intent_list:
        if compact and len(intent_list) > 16:
            open_or_recent = [e for e in intent_list if e["to"] is None]
            concluded = [e for e in intent_list if e["to"] is not None]
            if len(concluded) > 12:
                data["compacted_concluded_intents_count"] = len(concluded) - 12
                concluded = concluded[-12:]
            data["intents"] = concluded + open_or_recent
        else:
            data["intents"] = intent_list

    return yaml.dump(data, allow_unicode=True, default_flow_style=False, sort_keys=False)


def _export_timeline(conn, project_id: str) -> str:
    proj, facts, hints, intents, sources_by_intent = _load_project_data(conn, project_id)

    facts_by_id = {f["id"]: f["description"] for f in facts}

    events: list[tuple[str, int, str]] = []  # (timestamp, order, text)
    order = 0

    origin_desc = facts_by_id.get("origin", "")
    goal_desc = facts_by_id.get("goal", "")
    ts = format_export_timestamp(proj["created_at"]) or ""
    block = f"[{ts}] PROJECT CREATED\n  origin: {origin_desc}\n  goal: {goal_desc}"
    events.append((proj["created_at"] or "", order, block))
    order += 1

    for h in hints:
        ts = format_export_timestamp(h["created_at"]) or ""
        block = f"[{ts}] HINT by {h['creator']}\n  {h['content']}"
        events.append((h["created_at"] or "", order, block))
        order += 1

    for i in intents:
        src = sources_by_intent.get(i["id"], [])
        from_str = ", ".join(src)

        ts = format_export_timestamp(i["created_at"]) or ""
        meta = f"  from: {from_str}"
        if i["worker"] and not i["concluded_at"]:
            meta += f"\n  worker: {i['worker']} (in progress)"
        block = f"[{ts}] INTENT DECLARED {i['id']} by {i['creator']}\n{meta}\n  {i['description']}"
        events.append((i["created_at"] or "", order, block))
        order += 1

        if not i["concluded_at"] or not i["to_fact_id"]:
            continue

        ts = format_export_timestamp(i["concluded_at"]) or ""
        actor = i["worker"] or i["creator"]

        if i["to_fact_id"] == "goal":
            block = f"[{ts}] PROJECT COMPLETED by {actor}\n  via: {i['id']} from {from_str}"
        else:
            fact_desc = facts_by_id.get(i["to_fact_id"], "")
            block = f"[{ts}] INTENT CONCLUDED {i['id']} by {actor}\n  from: {from_str}\n  produced: {i['to_fact_id']}\n  {fact_desc}"

        events.append((i["concluded_at"] or "", order, block))
        order += 1

    events.sort(key=lambda e: (e[0], e[1]))

    return "\n\n".join(e[2] for e in events) + "\n"


@router.get("/projects/{project_id}/export")
def export_project(project_id: str, format: str = "yaml", compact: bool = False):
    if format not in ("yaml", "timeline", "techniques"):
        raise HTTPException(400, "Supported formats: yaml, timeline, techniques")

    with get_conn() as conn:
        if format == "techniques":
            # M8：该项目的分类技法卡块。dispatcher 拿图时顺路取，拼进 {techniques_section}。
            # 候选池 → 池内轮选取批（新卡有曝光机会）→ 只对实际注入的卡计数。
            from zorvyn.server.knowledge import (
                cards_for_category,
                mark_used,
                render_cards_block,
                rotate_cards_for_injection,
            )

            row = conn.execute(
                "SELECT category FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            category = row["category"] if row is not None else None
            pool = cards_for_category(conn, category)
            cards = rotate_cards_for_injection(conn, pool)
            if cards:
                mark_used(conn, category, [card["id"] for card in cards])
                # 归因数据源：记录「本项目注入过哪些卡」。WP 生成时（writeup.py
                # gather_context）据此让 LLM 回答「哪张卡帮到了你」，把
                # 「注入了」升级为「注入了且有用」（2026-11-19 效果归因改造）。
                record_event(
                    conn,
                    "technique.injected",
                    project_id=project_id,
                    payload={
                        "card_ids": [card["id"] for card in cards],
                        "card_titles": [card["title"] for card in cards],
                        "category": category,
                    },
                )
            return Response(content=render_cards_block(cards), media_type="text/plain")
        if format == "timeline":
            text = _export_timeline(conn, project_id)
        else:
            text = _export_yaml(conn, project_id, compact=compact)

        return Response(content=text, media_type="text/plain")
