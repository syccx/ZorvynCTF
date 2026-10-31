from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from cairn.server import qa as qa_service
from cairn.server import writeup as writeup_service
from cairn.server.db import get_conn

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
