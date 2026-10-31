"""Per-challenge real-time Q&A against the strongest configured worker LLM.

Reuses the writeup service's context gathering and model-calling plumbing, but
answers a specific question instead of writing a full writeup, and keeps a
persisted history so follow-up questions stay conversational.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from cairn.server import writeup as writeup_service
from cairn.server.db import get_conn
from cairn.server.services import utcnow

LOG = logging.getLogger("cairn.server.qa")

# Previous Q&A pairs fed back into the prompt so follow-ups keep context.
QA_HISTORY_TURNS = 4
# Cap on the serialized progress context (facts/intents can get long).
CONTEXT_LIMIT = 12000
# Q&A is interactive: don't let a slow reasoning model hold the browser for
# the full writeup budget (600s) — fail fast instead.
QA_TIMEOUT: tuple[float, float] = (10, 120)

SYSTEM_PROMPT = """你是一名 CTF 实时攻坚助手。选手正在做一道题，会针对这道题的细节向你实时提问。
请基于「题目信息与当前攻坚进度」用中文回答，要求：
1. 可以给思路方向、解释术语、分析已知线索、指出下一步该试什么并给出具体命令。
2. 忠实于进度记录：记录里没有的结论要说明「进度里还没有」，可以推测但必须标注是推测；绝对不要编造 flag 或谎称已解出。
3. 代码和命令一律用代码块，重要结论加粗，回答紧凑不啰嗦。"""


class QaError(RuntimeError):
    """Raised when no configured worker could answer the question."""


def build_prompt(context: dict[str, Any], history: list[dict[str, str]], question: str) -> str:
    recent = ""
    if history:
        turns = "\n\n".join(
            f"问：{turn['question']}\n答：{turn['answer'][:800]}" for turn in history
        )
        recent = f"\n## 最近的问答（延续上下文）\n{turns}\n"
    return (
        "## 题目信息与当前攻坚进度\n"
        f"```json\n{json.dumps(context, ensure_ascii=False)[:CONTEXT_LIMIT]}\n```\n"
        f"{recent}"
        "## 选手的提问\n"
        f"{question}"
    )


def answer_question(challenge_id: str, question: str) -> dict[str, Any]:
    """Ask the strongest enabled worker; persists and returns the Q&A pair."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM challenges WHERE id = ?", (challenge_id,)
        ).fetchone()
        if row is None:
            raise LookupError("challenge not found")
        context = writeup_service.gather_context(conn, row)
        history = [
            {"question": r["question"], "answer": r["answer"]}
            for r in conn.execute(
                "SELECT question, answer FROM challenge_qa WHERE challenge_id = ? "
                "ORDER BY id DESC LIMIT ?",
                (challenge_id, QA_HISTORY_TURNS),
            )
        ]
    history.reverse()

    prompt = build_prompt(context, history, question)
    answer = ""
    model = ""
    errors: list[str] = []
    for label, env in writeup_service._llm_candidates():
        try:
            answer = writeup_service.call_worker_llm(env, prompt, timeout=QA_TIMEOUT)
            model = label
            break
        except writeup_service.WriteupError as exc:
            errors.append(f"{label}: {exc}")
            LOG.warning("qa: worker %s failed: %s", label, exc)
    if not answer:
        detail = "；".join(errors[-2:]) if errors else "没有已启用的模型 worker"
        raise QaError(detail)

    with get_conn() as conn:
        conn.execute(
            "INSERT INTO challenge_qa (challenge_id, question, answer, model, created_at) "
            "VALUES (?,?,?,?,?)",
            (challenge_id, question, answer, model, utcnow()),
        )
    return {"question": question, "answer": answer, "model": model}


def list_qa(challenge_id: str) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, question, answer, model, created_at FROM challenge_qa "
            "WHERE challenge_id = ? ORDER BY id DESC LIMIT 100",
            (challenge_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def clear_qa(challenge_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM challenge_qa WHERE challenge_id = ?", (challenge_id,))
