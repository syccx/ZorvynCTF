from fastapi import APIRouter

from zorvyn.server.db import get_conn
from zorvyn.server.models import CreateHintRequest, Hint
from zorvyn.server.services import check_project_hint_writable, next_hint_id, record_event, utcnow

router = APIRouter(tags=["hints"])


@router.post(
    "/projects/{project_id}/hints",
    response_model=Hint,
    status_code=201,
)
def create_hint(project_id: str, body: CreateHintRequest):
    with get_conn() as conn:
        check_project_hint_writable(conn, project_id)

        now = utcnow()
        hid = next_hint_id(conn, project_id)
        conn.execute(
            "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, ?, ?)",
            (hid, project_id, body.content, body.creator, now),
        )
        record_event(
            conn,
            "hint.created",
            project_id=project_id,
            payload={"hint_id": hid, "creator": body.creator},
        )
        return Hint(id=hid, content=body.content, creator=body.creator, created_at=now)
