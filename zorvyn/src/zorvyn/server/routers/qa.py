from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from zorvyn.server import qa as qa_service
from zorvyn.server import writeup as writeup_service
from zorvyn.server.db import get_conn

router = APIRouter(tags=["qa"])


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


def _challenge_or_404(conn, challenge_id: str) -> None:
    row = conn.execute(
        "SELECT id FROM challenges WHERE id = ?", (challenge_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Challenge not found")


@router.post("/challenges/{challenge_id}/ask")
def ask_challenge_question(challenge_id: str, body: AskRequest):
    """Ask a question about this challenge with full progress context attached.

    Synchronous: a flash-tier model answers in seconds; reasoning models may
    take a minute. The pair is persisted and returned."""
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Question must not be blank")
    with get_conn() as conn:
        _challenge_or_404(conn, challenge_id)
    try:
        return qa_service.answer_question(challenge_id, question)
    except LookupError:
        raise HTTPException(404, "Challenge not found")
    except qa_service.QaError as exc:
        raise HTTPException(502, f"模型调用失败：{exc}")


class AdoptHintRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    creator: str = "operator"


@router.post("/challenges/{challenge_id}/ask/adopt-hint", status_code=201)
def adopt_qa_as_hint(challenge_id: str, body: AdoptHintRequest):
    """Promote a Q&A answer or operator steering message directly into the project's hints."""
    from zorvyn.server.services import next_hint_id, record_event, utcnow

    text = body.content.strip()
    if not text:
        raise HTTPException(422, "Hint content must not be blank")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT project_id FROM challenges WHERE id = ?", (challenge_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Challenge not found")
        project_id = row["project_id"]
        hid = next_hint_id(conn, project_id)
        now = utcnow()
        conn.execute(
            "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, ?, ?)",
            (hid, project_id, f"[协同对话采纳] {text}", body.creator, now),
        )
        record_event(
            conn,
            "hint.created",
            project_id=project_id,
            challenge_id=challenge_id,
            payload={"hint_id": hid, "creator": body.creator, "source": "qa_adopt"},
        )
        return {"id": hid, "project_id": project_id, "created_at": now}


@router.post("/challenges/{challenge_id}/ask/stream")
def ask_challenge_question_stream(challenge_id: str, body: AskRequest):
    """Same as POST /ask but streams the answer token-by-token as SSE events:

    data: {"type":"delta","text":"..."}  (repeated)
    data: {"type":"done","model":"..."}  (answer persisted before this)
    data: {"type":"error","message":"..."}  (nothing persisted)
    """
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Question must not be blank")
    with get_conn() as conn:
        _challenge_or_404(conn, challenge_id)

    def sse_event(payload: dict) -> str:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    def sse():
        try:
            prompt = qa_service.gather_prompt(challenge_id, question)
        except LookupError:
            yield sse_event({"type": "error", "message": "challenge not found"})
            return
        answer_parts: list[str] = []
        model = ""
        errors: list[str] = []
        for label, env in writeup_service.llm_candidates():
            try:
                if env.get("ANTHROPIC_MODEL") and (
                    env.get("ANTHROPIC_BASE_URL") or env.get("ANTHROPIC_LOCAL_BASE_URL")
                ):
                    for delta in qa_service.iter_anthropic_stream(env, prompt, qa_service.QA_TIMEOUT):
                        answer_parts.append(delta)
                        yield sse_event({"type": "delta", "text": delta})
                else:
                    # Non-Anthropic wire (codex chat/completions): single-shot,
                    # surfaced as one delta.
                    text = writeup_service.call_worker_llm(
                        env,
                        prompt,
                        timeout=qa_service.QA_TIMEOUT,
                        system_prompt=qa_service.SYSTEM_PROMPT,
                    )
                    answer_parts.append(text)
                    yield sse_event({"type": "delta", "text": text})
                model = label
                break
            except Exception as exc:  # noqa: BLE001 — any provider failure falls through
                if answer_parts:
                    # Mid-stream failure after partial output: report it; the
                    # partial answer is shown but not persisted.
                    yield sse_event({"type": "error", "message": str(exc)[:200]})
                    return
                errors.append(f"{label}: {str(exc)[:200]}")
        if not answer_parts:
            detail = "；".join(errors[-2:]) if errors else "没有已启用的模型 worker"
            yield sse_event({"type": "error", "message": detail})
            return
        answer = "".join(answer_parts)
        qa_service.persist_qa(challenge_id, question, answer, model)
        yield sse_event({"type": "done", "model": model})

    return StreamingResponse(
        sse(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/challenges/{challenge_id}/qa")
def list_challenge_qa(challenge_id: str):
    with get_conn() as conn:
        _challenge_or_404(conn, challenge_id)
    return qa_service.list_qa(challenge_id)


@router.delete("/challenges/{challenge_id}/qa", status_code=204)
def clear_challenge_qa(challenge_id: str):
    with get_conn() as conn:
        _challenge_or_404(conn, challenge_id)
    qa_service.clear_qa(challenge_id)
