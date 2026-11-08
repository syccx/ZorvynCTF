"""AI writeup generation for solved CTF challenges.

Pulls the challenge's whole attack-graph story (facts, intents, hints, event
digest, flags), asks the strongest configured worker LLM to turn it into a
beginner-friendly Chinese writeup, and falls back to a deterministic digest if
no LLM is reachable. The result is stored as markdown; routers/writeup.py
serves it as JSON or converts it to a downloadable Word document.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

import requests

from cairn.server.db import get_conn
from cairn.server.docx_export import docx_bytes  # re-exported for routers/writeup
from cairn.server.services import record_event, utcnow

LOG = logging.getLogger("cairn.server.writeup")

MAX_FACT_CHARS = 1500
MAX_INTENT_CHARS = 1000
MAX_HINT_CHARS = 600
MAX_TOKENS = 16000  # reasoning models spend part of this on thinking blocks
# Full writeups make reasoning models think + emit 10k+ tokens, which routinely
# takes over 4 minutes on GLM-4.6; a too-tight read timeout silently downgrades
# every generation to the fallback digest.
LLM_TIMEOUT: tuple[float, float] = (10, 600)

ANTHROPIC_VERSION = "2023-06-01"

SYSTEM_PROMPT = """你是一名 CTF 战队的技术写手。请根据用户提供的「攻坚记录」（攻击图事实、意图推进过程、提示、事件统计），\
用中文写一篇详细、通俗、零基础也能看懂的 Writeup（攻略）。

硬性要求：
1. 受众是完全没接触过安全的小白：每个术语第一次出现时，用一句大白话解释（例：SQL 注入——就像在填表时偷偷把自己的指令夹带进数据库）。
2. 结构必须包含以下章节（Markdown 二级标题）：
   ## 题目概览（题目说了什么、给了什么）
   ## 侦察：我们先摸到了什么
   ## 逐步攻击过程（每一步：做了什么 / 为什么这么做 / 关键命令 / 看到了什么 / 说明了什么）
   ## 关键一步（整道题的胜负手）
   ## 拿到 Flag
   ## 复盘：这类题的通用套路
3. 关键命令和输出一律用代码块（```）呈现；重要结论加粗。
4. 忠实于攻坚记录里真实发生的事，不要编造记录中不存在的步骤；记录不详的地方用「从结果反推」的方式解释。
5. 只输出 Markdown 正文，不要任何开场白或总结性寒暄。"""

FALLBACK_NOTE = (
    "> 本篇由 CairnCTF 从攻击图与时间线自动整理生成（未调用模型）。"
    "配置好可用模型后，点击「重新生成」即可获得更通俗易懂的完整叙述版。\n\n"
)

FAILED_NOTE_PREFIX = (
    "> 本篇由 CairnCTF 从攻击图与时间线自动整理生成：模型配置正常，但这次调用没有成功"
    "（{}）。点击「重新生成」即可再次尝试 AI 版。\n\n"
)


class WriteupError(RuntimeError):
    """Raised when no configured worker could produce a writeup."""


def _clip(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "…(截断)"


def gather_context(conn, challenge_row) -> dict[str, Any]:
    """Collect every storytelling signal the challenge's project has produced."""
    project_id = challenge_row["project_id"]
    context: dict[str, Any] = {
        "challenge": {
            "id": challenge_row["id"],
            "title": challenge_row["title"],
            "category": challenge_row["category"],
            "difficulty": challenge_row["difficulty"],
            "points": challenge_row["points"],
            "description": _clip(challenge_row["description"], 2000),
            "env_url": challenge_row["env_url"],
            "goal_text": challenge_row["goal_text"],
            "solved_at": challenge_row["solved_at"],
        },
        "facts": [],
        "intents": [],
        "hints": [],
        "flags": [],
        "event_digest": {},
        "recent_outcomes": [],
    }
    if not project_id:
        return context

    for row in conn.execute(
        "SELECT id, description FROM facts WHERE project_id = ? ORDER BY rowid",
        (project_id,),
    ):
        context["facts"].append(
            {"id": row["id"], "description": _clip(row["description"], MAX_FACT_CHARS)}
        )

    from cairn.server.routers.projects import build_intents

    for intent in build_intents(conn, project_id):
        context["intents"].append(
            {
                "id": intent.id,
                "from": intent.from_,
                "to": intent.to,
                "description": _clip(intent.description, MAX_INTENT_CHARS),
                "worker": intent.worker,
                "concluded": intent.concluded_at is not None,
            }
        )

    for row in conn.execute(
        "SELECT content, creator, created_at FROM hints WHERE project_id = ? ORDER BY created_at",
        (project_id,),
    ):
        context["hints"].append(
            {"creator": row["creator"], "content": _clip(row["content"], MAX_HINT_CHARS)}
        )

    for row in conn.execute(
        "SELECT flag, result FROM challenge_flags WHERE challenge_id = ? ORDER BY id",
        (challenge_row["id"],),
    ):
        context["flags"].append({"flag": row["flag"], "result": row["result"]})

    for row in conn.execute(
        """
        SELECT kind, COUNT(*) AS n FROM events WHERE project_id = ?
        GROUP BY kind ORDER BY n DESC
        """,
        (project_id,),
    ):
        context["event_digest"][row["kind"]] = row["n"]

    for row in conn.execute(
        """
        SELECT payload FROM events
        WHERE project_id = ? AND kind = 'task.finished'
        ORDER BY id DESC LIMIT 20
        """,
        (project_id,),
    ):
        try:
            payload = json.loads(row["payload"])
        except json.JSONDecodeError:
            continue
        context["recent_outcomes"].append(
            {
                "task": payload.get("task_type"),
                "worker": payload.get("worker"),
                "outcome": payload.get("outcome"),
            }
        )
    return context


def build_prompt(context: dict[str, Any]) -> str:
    correct = [f["flag"] for f in context["flags"] if f["result"] == "correct"]
    record = {
        "题目信息": context["challenge"],
        "正确的 Flag": correct or "（记录中暂无确认 flag，请以「拿到 Flag」章节说明）",
        "攻击图事实（按产生顺序）": context["facts"],
        "意图推进（agent 的行动步骤）": context["intents"],
        "人类提示": context["hints"],
        "任务执行统计": context["event_digest"],
        "最近任务结果": context["recent_outcomes"],
    }
    return (
        "以下是这道 CTF 题目的完整攻坚记录（JSON）。请据此写出符合系统要求的 Writeup。\n\n"
        "```json\n"
        + json.dumps(record, ensure_ascii=False, indent=1)
        + "\n```"
    )


def _post_llm_json(
    url: str, headers: dict[str, str], payload: dict, timeout=LLM_TIMEOUT
) -> dict:
    """POST once bypassing env proxies, once honoring them (some setups need a
    proxy). A second round rides out brief network blips (flaky DNS etc.) — but
    only when the first round failed fast on pure connection errors; read
    timeouts have already burned minutes and must not be doubled.
    """
    last_error: Exception | None = None
    for round_index in range(2):
        round_errors: list[Exception] = []
        for trust_env in (False, True):
            session = requests.Session()
            session.trust_env = trust_env
            try:
                response = session.post(
                    url, headers=headers, json=payload, timeout=timeout
                )
                response.raise_for_status()
                return response.json()
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_error = exc
                round_errors.append(exc)
            except requests.HTTPError as exc:
                detail = ""
                if exc.response is not None:
                    detail = exc.response.text[:300]
                raise WriteupError(f"LLM API {exc.response.status_code if exc.response else ''}: {detail}") from exc
        if round_index == 0 and round_errors and all(
            isinstance(e, requests.ConnectionError)
            and not isinstance(e, requests.Timeout)
            for e in round_errors
        ):
            time.sleep(3)
            continue
        break
    raise WriteupError(f"LLM API unreachable: {last_error}")


def call_worker_llm(env: dict[str, str], prompt: str, *, timeout: tuple[float, float] | None = None) -> str:
    """Single-shot completion through the worker's provider API."""
    llm_timeout = timeout or LLM_TIMEOUT
    # ANTHROPIC_LOCAL_BASE_URL: host-reachable alias for server-side calls when
    # ANTHROPIC_BASE_URL targets the container network (host.docker.internal).
    anthropic_base = env.get("ANTHROPIC_LOCAL_BASE_URL") or env.get("ANTHROPIC_BASE_URL")
    if anthropic_base and env.get("ANTHROPIC_MODEL"):
        data = _post_llm_json(
            anthropic_base.rstrip("/") + "/v1/messages",
            {
                "Authorization": f"Bearer {env.get('ANTHROPIC_AUTH_TOKEN', '')}",
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            {
                "model": env["ANTHROPIC_MODEL"],
                "max_tokens": MAX_TOKENS,
                # Reasoning-by-default models (GLM-4.6 等) can burn the whole
                # token budget on thinking and stop before writing a word
                # (stop_reason=max_tokens, no text). A writeup is summarization
                # of material we already provided — ask for the answer directly.
                "thinking": {"type": "disabled"},
                "system": SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=llm_timeout,
        )
        text = "".join(
            block.get("text", "")
            for block in data.get("content", [])
            if block.get("type") == "text"
        ).strip()
        if not text:
            # Reasoning models can burn the whole token budget on thinking
            # blocks; surface the stop reason so failures are explainable.
            raise WriteupError(
                f"LLM returned no text (stop_reason={data.get('stop_reason')})"
            )
    elif env.get("OPENAI_BASE_URL") and env.get("OPENAI_MODEL"):
        data = _post_llm_json(
            env["OPENAI_BASE_URL"].rstrip("/") + "/chat/completions",
            {
                "Authorization": f"Bearer {env.get('OPENAI_API_KEY', '')}",
                "content-type": "application/json",
            },
            {
                "model": env["OPENAI_MODEL"],
                "max_tokens": MAX_TOKENS,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=llm_timeout,
        )
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
    elif env.get("CODEX_BASE_URL") and env.get("CODEX_MODEL"):
        # CODEX_LOCAL_BASE_URL: host-reachable alias for server-side calls when
        # CODEX_BASE_URL targets the container network (host.docker.internal) —
        # the host often cannot loop back through that name (502/timeout).
        codex_base = env.get("CODEX_LOCAL_BASE_URL") or env["CODEX_BASE_URL"]
        headers = {
            "Authorization": f"Bearer {env.get('OPENAI_API_KEY', '')}",
            "content-type": "application/json",
        }
        chat_payload = {
            "model": env["CODEX_MODEL"],
            "max_tokens": MAX_TOKENS,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        }
        wire = (env.get("CODEX_WIRE_API") or "responses").strip().lower()
        if wire == "chat":
            # Gateway only speaks Chat Completions (FHL, Ollama /v1) — skip the
            # /responses attempt that would just burn a round-trip on a 404/502.
            data = _post_llm_json(
                codex_base.rstrip("/") + "/chat/completions", headers, chat_payload,
                timeout=llm_timeout,
            )
            text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
        else:
            response_payload = {
                "model": env["CODEX_MODEL"],
                "max_output_tokens": MAX_TOKENS,
                "input": [
                    {"role": "developer", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            }
            try:
                data = _post_llm_json(
                    codex_base.rstrip("/") + "/responses",
                    headers,
                    response_payload,
                    timeout=llm_timeout,
                )
                text = (data.get("output_text") or "").strip()
                if not text:
                    parts: list[str] = []
                    for item in data.get("output") or []:
                        for content in item.get("content") or []:
                            if content.get("type") in {"output_text", "text"}:
                                parts.append(content.get("text", ""))
                    text = "".join(parts).strip()
            except WriteupError:
                # Some OpenAI-compatible gateways accept Codex credentials but only
                # expose the Chat Completions wire format.
                data = _post_llm_json(
                    codex_base.rstrip("/") + "/chat/completions",
                    headers,
                    chat_payload,
                    timeout=llm_timeout,
                )
                text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
    else:
        raise WriteupError("worker env lacks ANTHROPIC_*/OPENAI_*/CODEX_* model keys")
    if not text:
        raise WriteupError("LLM returned an empty response")
    return text


def _llm_candidates() -> list[tuple[str, dict[str, str]]]:
    """Enabled HTTP-addressable workers, best priority first."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT name, type, priority, env FROM worker_configs
            WHERE enabled = 1 AND type IN ('claudecode', 'codex')
            ORDER BY priority DESC, id
            """
        ).fetchall()
    candidates: list[tuple[str, dict[str, str]]] = []
    for row in rows:
        try:
            env = json.loads(row["env"])
        except json.JSONDecodeError:
            continue
        if isinstance(env, dict) and env:
            candidates.append((
                f"{row['name']}({env.get('ANTHROPIC_MODEL') or env.get('OPENAI_MODEL') or env.get('CODEX_MODEL') or row['type']})",
                env,
            ))
    return candidates


def generate_markdown(context: dict[str, Any]) -> tuple[str, str, str]:
    """Returns (markdown, model_label, generated_by). Never raises: falls back."""
    prompt = build_prompt(context)
    errors: list[str] = []
    candidates = _llm_candidates()
    for label, env in candidates:
        try:
            return call_worker_llm(env, prompt), label, "llm"
        except WriteupError as exc:
            LOG.warning("writeup: worker %s failed: %s", label, exc)
            errors.append(f"{label}: {exc}")
    if candidates:
        # A model was configured but the call failed — say so (with the reason)
        # instead of implying the operator never configured one.
        digest = "；".join(error[:200] for error in errors[-2:])
        LOG.warning("writeup: falling back to deterministic digest (%s)", "; ".join(errors))
        return fallback_markdown(context, note=FAILED_NOTE_PREFIX.format(digest)), "", "fallback"
    LOG.warning("writeup: no LLM-capable worker configured, using deterministic digest")
    return fallback_markdown(context), "", "fallback"


def fallback_markdown(
    context: dict[str, Any], note: str = FALLBACK_NOTE
) -> str:
    """Deterministic digest — what the agents actually did, straight from the graph."""
    challenge = context["challenge"]
    lines = [
        note.rstrip(),
        "",
        "## 题目概览",
        f"- **题目**：{challenge['title']}",
        f"- **分类**：{challenge['category']} · **难度**：{challenge['difficulty']}/10 · **分值**：{challenge['points']}",
    ]
    if challenge["description"]:
        lines += ["", challenge["description"]]
    if challenge["env_url"]:
        lines += ["", f"**远程环境**：`{challenge['env_url']}`"]

    lines += ["", "## 攻击图复盘（Agent 实际执行路径）"]
    intents = context["intents"]
    if intents:
        lines.append("| 步骤 | 依据事实 | 结论 / 产出 | 状态 |")
        lines.append("| --- | --- | --- | --- |")
        for intent in intents:
            lines.append(
                f"| {intent['id']} | {', '.join(intent['from'])} | "
                f"{intent['description'].replace('|', '\\|')[:300]} | "
                f"{'已结论' if intent['concluded'] else ('执行中' if intent['worker'] else '待认领')} |"
            )
    else:
        lines.append("_攻击图尚未产生意图记录。_")

    lines += ["", "## 关键事实记录"]
    for fact in context["facts"]:
        if fact["id"] in ("origin", "goal"):
            continue
        lines.append(f"- **{fact['id']}**：{fact['description'][:400]}")
    if len(lines) == 6 + (2 if challenge["description"] else 0) + (2 if challenge["env_url"] else 0):
        lines.append("_（除 origin/goal 外暂无新事实）_")

    lines += ["", "## 拿到 Flag"]
    correct = [f["flag"] for f in context["flags"] if f["result"] == "correct"]
    if correct:
        lines.append(f"确认正确的 Flag：`{correct[-1]}`")
    else:
        lines.append("_尚未记录确认正确的 Flag。_")

    lines += ["", "## 任务执行统计"]
    for kind, count in context["event_digest"].items():
        lines.append(f"- {kind}：{count} 次")
    return "\n".join(lines)


def generate_and_store(challenge_id: str) -> dict[str, Any]:
    """Full pipeline: load challenge → gather → generate → upsert → event."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM challenges WHERE id = ?", (challenge_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"challenge {challenge_id} not found")
        context = gather_context(conn, row)

    markdown, model, generated_by = generate_markdown(context)
    now = utcnow()
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM challenge_writeups WHERE challenge_id = ?", (challenge_id,)
        )
        conn.execute(
            """
            INSERT INTO challenge_writeups
                (challenge_id, markdown, model, generated_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (challenge_id, markdown, model, generated_by, now, now),
        )
        record_event(
            conn,
            "writeup.generated",
            project_id=row["project_id"],
            challenge_id=challenge_id,
            payload={"model": model, "generated_by": generated_by},
        )
        # flag 已确认 + WP 落库 = 这道题彻底收工。发容器清理请求让 dispatcher
        # 回收 worker 容器（WP 由 server 直接调 LLM 生成，不依赖容器，先删不碍事）。
        if row["project_id"]:
            solved = conn.execute(
                """
                SELECT 1 FROM challenge_flags
                WHERE challenge_id = ? AND result = 'correct' LIMIT 1
                """,
                (challenge_id,),
            ).fetchone()
            if solved:
                record_event(
                    conn,
                    "container.cleanup_requested",
                    project_id=row["project_id"],
                    challenge_id=challenge_id,
                    payload={"reason": "writeup_done"},
                )
    return {
        "challenge_id": challenge_id,
        "markdown": markdown,
        "model": model,
        "generated_by": generated_by,
        "created_at": now,
        "updated_at": now,
    }


def get_stored_writeup(challenge_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM challenge_writeups WHERE challenge_id = ?", (challenge_id,)
        ).fetchone()
        if row is None:
            return None
        return dict(row)


# ------------------------------------------------------------------ job control
# Generation can take minutes (a full reasoning-model round-trip), so callers
# always go through start_generation() and poll — never a long-hanging request.

_jobs: dict[str, str] = {}
_jobs_lock = threading.Lock()


def is_generating(challenge_id: str) -> bool:
    with _jobs_lock:
        return _jobs.get(challenge_id) == "generating"


def start_generation(challenge_id: str) -> bool:
    """Kick off background generation. Returns False if one is already running."""
    with _jobs_lock:
        if _jobs.get(challenge_id) == "generating":
            return False
        _jobs[challenge_id] = "generating"
    with get_conn() as conn:
        record_event(conn, "writeup.generating", challenge_id=challenge_id)
    threading.Thread(
        target=_run_generation_job,
        args=(challenge_id,),
        daemon=True,
        name=f"writeup-gen-{challenge_id}",
    ).start()
    return True


def _run_generation_job(challenge_id: str) -> None:
    try:
        record = generate_and_store(challenge_id)
        LOG.info(
            "writeup for %s ready (by=%s)", challenge_id, record["generated_by"]
        )
        # M8：WP 成功后提炼技法卡（LLM 版才有提炼价值；兜底版跳过）。
        if record.get("generated_by") == "llm":
            from cairn.server.knowledge import distill_from_writeup

            distill_from_writeup(challenge_id)
    except Exception:  # noqa: BLE001 — a failed writeup must never crash a thread visibly
        LOG.exception("writeup generation failed for %s", challenge_id)
    finally:
        with _jobs_lock:
            _jobs.pop(challenge_id, None)
