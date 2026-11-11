from __future__ import annotations

import json
import logging
import re

from fastapi import APIRouter, HTTPException

from cairn.server.db import get_conn
from cairn.server.models import (
    Challenge,
    ChallengeFlag,
    ChallengeSummary,
    Competition,
    CompetitionSummary,
    CompleteRequest,
    CreateChallengeFlagRequest,
    CreateChallengeRequest,
    CreateCompetitionRequest,
    PLATFORM_TOKEN_MASK,
    PlatformConfigRequest,
    PlatformConfigView,
    PlatformSubmitRequest,
    PlatformTestRequest,
    ProjectSummary,
    ReopenRequest,
    RestartChallengeRequest,
    UpdateChallengeStatusRequest,
    UpdateChallengeRequest,
    UpdateCompetitionRequest,
    UpdateProjectStatusRequest,
)
from cairn.server.platform import submit_flag, test_connection
from cairn.server.routers.projects import (
    complete_project,
    reopen_project,
    update_project_status,
)
from cairn.server.services import (
    next_challenge_id,
    next_competition_id,
    next_hint_id,
    next_project_id,
    project_reason_from_row,
    record_event,
    utcnow,
)

router = APIRouter(tags=["ctf"])

LOG = logging.getLogger("cairn.server.ctf")

# CTF 平台的 flag 前缀五花八门：flag{..}、CTF2{..}、NSSCTF{..}，还有 0xGame{..}
# 这类前缀完全不带 flag/ctf 关键字的；括号内也可能带空格和引号（如 0xGame{master's touch}）。
# 统一按「短标识符 + 花括号包一段非换行串」宽匹配。误报没关系——候选只做建议，弹窗先给用户过目。
_FLAG_RE = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9_]{1,31}\{[^{}\n]{2,80}\}")
# agent 解释 flag 格式时会举例 "CTF2{...}" / "flag{xxxx}"——纯占位符，不是真 flag。
_PLACEHOLDER_RE = re.compile(r"[.x×*…]+", re.IGNORECASE)


def _mask_token(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 6:
        return PLATFORM_TOKEN_MASK
    return f"{token[:3]}***{token[-2:]}"


# --------------------------------------------------------------------- 平台绑定


def _platform_view(row) -> PlatformConfigView:
    return PlatformConfigView(
        platform=row["platform_type"] or "none",
        base_url=row["platform_url"] or "",
        token_masked=_mask_token(row["platform_token"] or ""),
        auto_submit=bool(row["platform_auto_submit"]),
    )


@router.get("/competitions/{competition_id}/platform", response_model=PlatformConfigView)
def get_platform_config(competition_id: str):
    with get_conn() as conn:
        return _platform_view(_get_competition_or_404(conn, competition_id))


@router.post("/competitions/{competition_id}/platform/test")
def test_platform_connection(competition_id: str, body: PlatformTestRequest | None = None):
    """用（表单值或已保存的）绑定配置实测平台连通性与 token 有效性。"""
    with get_conn() as conn:
        row = _get_competition_or_404(conn, competition_id)
    platform = (body.platform if body is not None else None) or row["platform_type"] or "none"
    base_url = (
        (body.base_url.strip().rstrip("/") if body is not None and body.base_url else "")
        or row["platform_url"]
        or ""
    )
    token = body.token if body is not None and body.token else ""
    if token in ("", PLATFORM_TOKEN_MASK):
        token = row["platform_token"] or ""
    if platform not in ("ctfd", "gzctf"):
        raise HTTPException(409, "请先选择 CTFd 或 GZCTF 平台类型")
    return test_connection(platform, base_url, token)


@router.put("/competitions/{competition_id}/platform", response_model=PlatformConfigView)
def update_platform_config(competition_id: str, body: PlatformConfigRequest):
    if body.platform != "none":
        base_url = body.base_url.strip().rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise HTTPException(422, "base_url 必须以 http:// 或 https:// 开头")
    else:
        base_url = ""
    with get_conn() as conn:
        row = _get_competition_or_404(conn, competition_id)
        token = row["platform_token"] or ""
        # None / 掩码哨兵 = 未修改；空串 = 清除；其余 = 覆盖。
        if body.token is not None and body.token != PLATFORM_TOKEN_MASK:
            token = body.token.strip()
        if body.platform == "none":
            token = ""
        conn.execute(
            """
            UPDATE competitions
            SET platform_type = ?, platform_url = ?, platform_token = ?, platform_auto_submit = ?
            WHERE id = ?
            """,
            (
                body.platform,
                base_url,
                token,
                1 if body.auto_submit and body.platform != "none" else 0,
                competition_id,
            ),
        )
        record_event(
            conn,
            "competition.platform_updated",
            payload={"competition_id": competition_id, "platform": body.platform},
        )
        return _platform_view(_get_competition_or_404(conn, competition_id))


# --------------------------------------------------------------------- competitions


@router.get("/competitions", response_model=list[CompetitionSummary])
def list_competitions():
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.*,
                (SELECT COUNT(*) FROM challenges WHERE competition_id = c.id) AS challenge_count,
                (SELECT COUNT(*) FROM challenges WHERE competition_id = c.id AND solved_at IS NOT NULL) AS solved_count
            FROM competitions c
            ORDER BY c.created_at
            """
        ).fetchall()
        return [
            CompetitionSummary(
                id=row["id"],
                name=row["name"],
                notes=row["notes"],
                created_at=row["created_at"],
                challenge_count=row["challenge_count"],
                solved_count=row["solved_count"],
            )
            for row in rows
        ]


@router.post("/competitions", response_model=Competition, status_code=201)
def create_competition(body: CreateCompetitionRequest):
    with get_conn() as conn:
        competition_id = next_competition_id(conn)
        now = utcnow()
        conn.execute(
            "INSERT INTO competitions (id, name, notes, created_at) VALUES (?, ?, ?, ?)",
            (competition_id, body.name, body.notes, now),
        )
        record_event(
            conn,
            "competition.created",
            payload={"competition_id": competition_id, "name": body.name},
        )
        return Competition(
            id=competition_id, name=body.name, notes=body.notes, created_at=now
        )


@router.put("/competitions/{competition_id}", response_model=Competition)
def update_competition(competition_id: str, body: UpdateCompetitionRequest):
    with get_conn() as conn:
        _get_competition_or_404(conn, competition_id)
        row = conn.execute(
            "SELECT * FROM competitions WHERE id = ?", (competition_id,)
        ).fetchone()
        name = body.name if body.name is not None else row["name"]
        notes = body.notes if body.notes is not None else row["notes"]
        conn.execute(
            "UPDATE competitions SET name = ?, notes = ? WHERE id = ?",
            (name, notes, competition_id),
        )
        record_event(
            conn,
            "competition.updated",
            payload={"competition_id": competition_id, "name": name},
        )
        updated = conn.execute(
            "SELECT * FROM competitions WHERE id = ?", (competition_id,)
        ).fetchone()
        return Competition(**dict(updated))


@router.delete("/competitions/{competition_id}", status_code=204)
def delete_competition(competition_id: str):
    with get_conn() as conn:
        _get_competition_or_404(conn, competition_id)
        challenge_count = conn.execute(
            "SELECT COUNT(*) AS n FROM challenges WHERE competition_id = ?",
            (competition_id,),
        ).fetchone()["n"]
        record_event(
            conn,
            "competition.deleted",
            payload={
                "competition_id": competition_id,
                "challenge_count": challenge_count,
            },
        )
        # Projects back the challenges but are only referenced BY them, so remove
        # them explicitly; the competition delete then cascades the rest.
        project_rows = conn.execute(
            """
            SELECT project_id FROM challenges
            WHERE competition_id = ? AND project_id IS NOT NULL
            """,
            (competition_id,),
        ).fetchall()
        for row in project_rows:
            conn.execute("DELETE FROM projects WHERE id = ?", (row["project_id"],))
        conn.execute("DELETE FROM competitions WHERE id = ?", (competition_id,))


# --------------------------------------------------------------------- challenges

# Joined view of a challenge plus its backing project's live summary. Every
# challenge read goes through this so the card wall never needs a second request.
_CHALLENGE_SELECT = """
    SELECT c.id, c.competition_id, c.project_id, c.title, c.category, c.difficulty,
           c.points, c.description, c.env_url, c.goal_text, c.solved_at,
           c.created_at, c.updated_at,
           p.status AS project_status,
           p.bootstrap_enabled AS project_bootstrap_enabled,
           p.created_at AS project_created_at,
           p.reason_worker, p.reason_trigger, p.reason_started_at, p.reason_last_heartbeat_at,
           (SELECT COUNT(*) FROM facts WHERE project_id = p.id) AS fact_count,
           (SELECT COUNT(*) FROM intents WHERE project_id = p.id) AS intent_count,
           (SELECT COUNT(*) FROM intents WHERE project_id = p.id AND concluded_at IS NULL AND worker IS NOT NULL) AS working_intent_count,
           (SELECT COUNT(*) FROM intents WHERE project_id = p.id AND concluded_at IS NULL AND worker IS NULL) AS unclaimed_intent_count,
           (SELECT COUNT(*) FROM hints WHERE project_id = p.id) AS hint_count,
           (SELECT COUNT(*) FROM challenge_attachments WHERE challenge_id = c.id) AS attachment_count,
           (SELECT flag FROM challenge_flags
            WHERE challenge_id = c.id AND result = 'correct'
            ORDER BY id DESC LIMIT 1) AS solved_flag
    FROM challenges c
    LEFT JOIN projects p ON p.id = c.project_id
"""


def _assemble_origin(body: CreateChallengeRequest) -> str:
    """Compose the agent-facing origin fact from the CTF metadata."""
    lines = [
        f"CTF challenge: {body.title}",
        f"Category: {body.category} | Difficulty: {body.difficulty}/10 | Points: {body.points}",
    ]
    if body.description.strip():
        lines += ["", "# Challenge description", body.description.strip()]
    if body.env_url.strip():
        lines += ["", "# Remote environment", body.env_url.strip()]
    return "\n".join(lines)


def _assemble_goal(body: CreateChallengeRequest) -> str:
    if body.goal_text.strip():
        return body.goal_text.strip()
    return "解决这道 CTF 题目，拿到 flag 并回报验证。"


def _get_competition_or_404(conn, competition_id: str):
    row = conn.execute(
        "SELECT * FROM competitions WHERE id = ?", (competition_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Competition not found")
    return row


def _get_challenge_or_404(conn, challenge_id: str):
    row = conn.execute(
        _CHALLENGE_SELECT + " WHERE c.id = ?", (challenge_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Challenge not found")
    return row


def _challenge_from_row(row) -> ChallengeSummary:
    project: ProjectSummary | None = None
    if row["project_status"] is not None:
        project = ProjectSummary(
            id=row["project_id"],
            title=row["title"],
            status=row["project_status"],
            bootstrap_enabled=bool(row["project_bootstrap_enabled"]),
            created_at=row["project_created_at"],
            reason=project_reason_from_row(row),
            category=row["category"],
            fact_count=row["fact_count"] or 0,
            intent_count=row["intent_count"] or 0,
            working_intent_count=row["working_intent_count"] or 0,
            unclaimed_intent_count=row["unclaimed_intent_count"] or 0,
            hint_count=row["hint_count"] or 0,
        )
    if row["solved_at"] is not None:
        status = "solved"
    elif row["project_status"] == "stopped":
        status = "paused"
    else:
        status = "running"
    return ChallengeSummary(
        id=row["id"],
        competition_id=row["competition_id"],
        project_id=row["project_id"],
        title=row["title"],
        category=row["category"],
        difficulty=row["difficulty"],
        points=row["points"],
        description=row["description"],
        env_url=row["env_url"],
        goal_text=row["goal_text"],
        solved_at=row["solved_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        status=status,
        project=project,
        attachment_count=row["attachment_count"],
        flag=row["solved_flag"],
    )


@router.get("/challenges", response_model=list[ChallengeSummary])
def list_challenges(competition_id: str | None = None):
    with get_conn() as conn:
        query = _CHALLENGE_SELECT
        params: tuple = ()
        if competition_id is not None:
            _get_competition_or_404(conn, competition_id)
            query += " WHERE c.competition_id = ?"
            params = (competition_id,)
        query += " ORDER BY c.created_at"
        rows = conn.execute(query, params).fetchall()
        return [_challenge_from_row(row) for row in rows]


@router.post("/challenges", response_model=ChallengeSummary, status_code=201)
def create_challenge(body: CreateChallengeRequest):
    with get_conn() as conn:
        _get_competition_or_404(conn, body.competition_id)
        now = utcnow()
        project_id = next_project_id(conn)
        challenge_id = next_challenge_id(conn)

        # The challenge and its agent project are one transaction: the dispatcher
        # can never observe a challenge without its graph, or vice versa.
        # category 冗余写入 project：M6 分类路由让 dispatcher 按分类选 worker 和注入技法。
        conn.execute(
            "INSERT INTO projects (id, title, status, bootstrap_enabled, category, created_at) VALUES (?, ?, 'active', 1, ?, ?)",
            (project_id, body.title, body.category, now),
        )
        conn.execute(
            "INSERT INTO facts (id, project_id, description) VALUES ('origin', ?, ?)",
            (project_id, _assemble_origin(body)),
        )
        conn.execute(
            "INSERT INTO facts (id, project_id, description) VALUES ('goal', ?, ?)",
            (project_id, _assemble_goal(body)),
        )
        if body.hints:
            for hint in body.hints:
                conn.execute(
                    "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, ?, ?)",
                    (next_hint_id(conn, project_id), project_id, hint.content, hint.creator, now),
                )
        conn.execute(
            """
            INSERT INTO challenges (id, competition_id, project_id, title, category,
                                    difficulty, points, description, env_url, goal_text,
                                    created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                challenge_id,
                body.competition_id,
                project_id,
                body.title,
                body.category,
                body.difficulty,
                body.points,
                body.description,
                body.env_url,
                body.goal_text,
                now,
                now,
            ),
        )
        record_event(
            conn,
            "challenge.created",
            project_id=project_id,
            challenge_id=challenge_id,
            payload={
                "title": body.title,
                "category": body.category,
                "points": body.points,
                "competition_id": body.competition_id,
            },
        )
        row = conn.execute(
            _CHALLENGE_SELECT + " WHERE c.id = ?", (challenge_id,)
        ).fetchone()
        return _challenge_from_row(row)


@router.get("/challenges/{challenge_id}", response_model=ChallengeSummary)
def get_challenge(challenge_id: str):
    with get_conn() as conn:
        return _challenge_from_row(_get_challenge_or_404(conn, challenge_id))


@router.put("/challenges/{challenge_id}", response_model=ChallengeSummary)
def update_challenge(challenge_id: str, body: UpdateChallengeRequest):
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
        now = utcnow()

        fields: dict[str, object] = {}
        for key in ("title", "category", "difficulty", "points"):
            value = getattr(body, key)
            if value is not None:
                fields[key] = value
        description = body.description if body.description is not None else row["description"]
        env_url = body.env_url if body.env_url is not None else row["env_url"]
        goal_text = body.goal_text if body.goal_text is not None else row["goal_text"]
        fields.update(description=description, env_url=env_url, goal_text=goal_text)

        sets = ", ".join(f"{key} = ?" for key in fields)
        conn.execute(
            f"UPDATE challenges SET {sets}, updated_at = ? WHERE id = ?",
            (*fields.values(), now, challenge_id),
        )

        # 分类也冗余在 project 上（dispatcher 按它选 worker/注入技法），改动要同步。
        if "category" in fields and row["project_id"] is not None and fields["category"] != row["category"]:
            conn.execute(
                "UPDATE projects SET category = ? WHERE id = ?",
                (fields["category"], row["project_id"]),
            )

        # Facts are immutable in Cairn, so text edits reach the agents as hints.
        changed_sections = []
        parts = []
        if description != row["description"] and description.strip():
            changed_sections.append("description")
            parts.append("# Updated description\n" + description.strip())
        if env_url != row["env_url"] and env_url.strip():
            changed_sections.append("remote environment")
            parts.append("# Updated remote environment\n" + env_url.strip())
        if goal_text != row["goal_text"] and goal_text.strip():
            changed_sections.append("goal")
            parts.append("# Updated goal\n" + goal_text.strip())
        if changed_sections and row["project_id"] is not None:
            content = (
                "[human update] Challenge info updated: "
                + ", ".join(changed_sections)
                + "\n\n"
                + "\n\n".join(parts)
            )
            hint_id = next_hint_id(conn, row["project_id"])
            conn.execute(
                "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, 'human', ?)",
                (hint_id, row["project_id"], content, now),
            )
            record_event(
                conn,
                "hint.created",
                project_id=row["project_id"],
                challenge_id=challenge_id,
                payload={"hint_id": hint_id, "creator": "human"},
            )

        record_event(
            conn,
            "challenge.updated",
            project_id=row["project_id"],
            challenge_id=challenge_id,
            payload={"fields": list(fields)},
        )
        return _challenge_from_row(_get_challenge_or_404(conn, challenge_id))


@router.delete("/challenges/{challenge_id}", status_code=204)
def delete_challenge(challenge_id: str):
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
        record_event(
            conn,
            "challenge.deleted",
            challenge_id=challenge_id,
            payload={"title": row["title"], "project_id": row["project_id"]},
        )
        conn.execute("DELETE FROM challenges WHERE id = ?", (challenge_id,))
        if row["project_id"] is not None:
            project_id = row["project_id"]
            # 级联清理：请 dispatcher 强删该项目的派发容器。删题只删库行的话，
            # 正在跑的容器会无人过问到自然结束（心跳 404 只记日志不终止），
            # 白占 worker 槽位（真实事故：两个僵尸容器占掉 magpie 4 槽中 2 槽）。
            record_event(
                conn,
                "container.cleanup_requested",
                project_id=project_id,
                payload={"reason": "challenge_deleted"},
            )
            conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))


@router.post("/challenges/{challenge_id}/container/cleanup", status_code=202)
def request_container_cleanup(challenge_id: str):
    """Request removal of the challenge's worker container.

    The dispatcher polls ``container.cleanup_requested`` events and force-removes
    the container within a tick; the next task for this challenge simply starts a
    fresh one. Refuse while the project is active — its container is in use."""
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
        if row["project_id"] is None:
            raise HTTPException(409, "Challenge has no backing project, nothing to clean up")
        if row["project_status"] == "active":
            raise HTTPException(409, "Challenge is running — pause or finish it before deleting the container")
        record_event(
            conn,
            "container.cleanup_requested",
            project_id=row["project_id"],
            challenge_id=challenge_id,
            payload={"reason": "manual"},
        )
    return {"status": "requested", "challenge_id": challenge_id}


@router.put("/challenges/{challenge_id}/status", response_model=ChallengeSummary)
def update_challenge_status(challenge_id: str, body: UpdateChallengeStatusRequest):
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
    if row["project_id"] is None:
        raise HTTPException(409, "Challenge has no backing project")
    update_project_status(
        row["project_id"], UpdateProjectStatusRequest(status=body.status)
    )
    with get_conn() as conn:
        record_event(
            conn,
            "challenge.status_changed",
            project_id=row["project_id"],
            challenge_id=challenge_id,
            payload={"to": body.status},
        )
        return _challenge_from_row(_get_challenge_or_404(conn, challenge_id))


@router.post("/challenges/{challenge_id}/restart", response_model=ChallengeSummary)
def restart_challenge(challenge_id: str, body: RestartChallengeRequest | None = None):
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
    if row["project_id"] is None:
        raise HTTPException(409, "Challenge has no backing project")
    description = (
        body.description.strip()
        if body is not None and body.description is not None
        else "Human restart: the recorded flag was rejected or more exploration is needed"
    )
    reopen_project(
        row["project_id"], ReopenRequest(description=description, creator="human")
    )
    with get_conn() as conn:
        now = utcnow()
        conn.execute(
            "UPDATE challenges SET solved_at = NULL, updated_at = ? WHERE id = ?",
            (now, challenge_id),
        )
        record_event(
            conn,
            "challenge.restarted",
            project_id=row["project_id"],
            challenge_id=challenge_id,
            payload={"description": description},
        )
        return _challenge_from_row(_get_challenge_or_404(conn, challenge_id))


# --------------------------------------------------------------------- flags


@router.get("/challenges/{challenge_id}/flags", response_model=list[ChallengeFlag])
def list_challenge_flags(challenge_id: str):
    with get_conn() as conn:
        _get_challenge_or_404(conn, challenge_id)
        rows = conn.execute(
            "SELECT * FROM challenge_flags WHERE challenge_id = ? ORDER BY id",
            (challenge_id,),
        ).fetchall()
        return [ChallengeFlag(**dict(row)) for row in rows]


def _latest_fact_ids(project_id: str) -> list[str]:
    """Newest non-goal fact, used as the anchor when auto-completing on a verified flag."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM facts WHERE project_id = ? AND id != 'goal' ORDER BY rowid DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        return [row["id"]] if row is not None else ["origin"]


@router.post("/challenges/{challenge_id}/flags", response_model=ChallengeFlag, status_code=201)
def create_challenge_flag(challenge_id: str, body: CreateChallengeFlagRequest):
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
        now = utcnow()
        cursor = conn.execute(
            """
            INSERT INTO challenge_flags (challenge_id, flag, result, source, note, created_at)
            VALUES (?, ?, ?, 'manual', ?, ?)
            """,
            (challenge_id, body.flag, body.result, body.note, now),
        )
        if body.result == "correct" and row["solved_at"] is None:
            conn.execute(
                "UPDATE challenges SET solved_at = ?, updated_at = ? WHERE id = ?",
                (now, now, challenge_id),
            )
        # wrong flag 反馈必须进黑板：agent 不知道平台判错就会抱着假 flag 冲 goal
        # （真实事故 2026-11-11 秘笈壹·飞九宫：agent 解出 decoy flag 宣告完成，
        # 用户提交判 wrong 后项目已 completed，全场停摆且 agent 毫不知情）。
        if body.result == "wrong" and row["project_id"] is not None:
            conn.execute(
                "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, 'system', ?)",
                (
                    next_hint_id(conn, row["project_id"]),
                    row["project_id"],
                    f"[操作员反馈] 平台已判定 flag {body.flag} 为错误答案，不要再次提交或把它当作最终结论。"
                    "已解出的结果若与它同源（同一解码/解密路径），说明那条路通向的是诱饵（decoy），"
                    "需要换方向或对该结果做进一步变换。",
                    now,
                ),
            )
            record_event(
                conn,
                "hint.created",
                project_id=row["project_id"],
                challenge_id=challenge_id,
                payload={"creator": "system", "reason": "wrong_flag_feedback"},
            )
        record_event(
            conn,
            "challenge.flag_recorded",
            project_id=row["project_id"],
            challenge_id=challenge_id,
            payload={"flag_id": cursor.lastrowid, "result": body.result, "flag": body.flag, "title": row["title"]},
        )
        flag_row = conn.execute(
            "SELECT * FROM challenge_flags WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        project_id = row["project_id"]
        project_status = row["project_status"]

    # A confirmed flag means the agents are done: complete the project so the
    # dispatcher stops spending workers on it. Best-effort — the project may
    # have raced to completed/stopped on its own.
    if body.result == "correct" and project_id is not None and project_status == "active":
        try:
            complete_project(
                project_id,
                CompleteRequest(
                    from_=_latest_fact_ids(project_id),
                    description=f"Flag verified as correct: {body.flag}",
                    worker="human",
                ),
            )
        except HTTPException as exc:
            if exc.status_code not in (403, 409):
                raise
    # 反向场景：agent 抱着假 flag 抢先宣告 goal → project completed，但平台判 wrong。
    # 此时复活项目（completed→active、goal 结论作废），配合上面的 wrong-flag hint
    # 让 agent 带着反馈继续；否则项目永远停在 completed，用户「再怎么等都没动静」。
    if body.result == "wrong" and project_id is not None and project_status == "completed":
        with get_conn() as conn2:
            reopened = conn2.execute(
                "UPDATE projects SET status = 'active' WHERE id = ? AND status = 'completed'",
                (project_id,),
            ).rowcount
            if reopened:
                conn2.execute(
                    """
                    UPDATE intents SET to_fact_id = NULL
                    WHERE project_id = ? AND to_fact_id = 'goal'
                    """,
                    (project_id,),
                )
                record_event(
                    conn2,
                    "project.reopened",
                    project_id=project_id,
                    challenge_id=challenge_id,
                    payload={"reason": "wrong_flag_after_completion"},
                )
                LOG.warning(
                    "project reopened after wrong flag project=%s challenge=%s flag=%s",
                    project_id,
                    challenge_id,
                    body.flag,
                )
    # 自动生成攻略：flag 确认后后台起草 WP，前端轮询 /writeup 展示。
    if body.result == "correct":
        try:
            from cairn.server import writeup as writeup_service

            writeup_service.start_generation(challenge_id)
        except Exception:  # noqa: BLE001 — must never break flag recording
            LOG.exception("failed to queue auto writeup for %s", challenge_id)
        _maybe_auto_submit(challenge_id, body.flag)
    return ChallengeFlag(**dict(flag_row))


# ------------------------------------------------------------------ 平台 flag 回传


def _competition_platform(conn, competition_id: str) -> tuple[str, str, str, bool]:
    row = conn.execute(
        "SELECT platform_type, platform_url, platform_token, platform_auto_submit FROM competitions WHERE id = ?",
        (competition_id,),
    ).fetchone()
    if row is None:
        return "none", "", "", False
    return (
        row["platform_type"] or "none",
        row["platform_url"] or "",
        row["platform_token"] or "",
        bool(row["platform_auto_submit"]),
    )


def _maybe_auto_submit(challenge_id: str, flag: str) -> None:
    """flag 确认正确后 best-effort 回传 CTFd/GZCTF；任何失败只打日志，绝不影响记录。"""
    try:
        with get_conn() as conn:
            ch = conn.execute(
                "SELECT competition_id, project_id, platform_remote_id, title FROM challenges WHERE id = ?",
                (challenge_id,),
            ).fetchone()
            if ch is None or ch["platform_remote_id"] is None:
                return
            platform, base_url, token, auto = _competition_platform(
                conn, ch["competition_id"]
            )
            remote_id = ch["platform_remote_id"]
            project_id = ch["project_id"]
            title = ch["title"]
        if platform not in ("ctfd", "gzctf") or not auto:
            return
        result = submit_flag(platform, base_url, token, remote_id, flag)
        with get_conn() as conn:
            record_event(
                conn,
                "platform.submitted",
                project_id=project_id,
                challenge_id=challenge_id,
                payload={
                    "platform": platform,
                    "ok": result["ok"],
                    "status": result.get("status", ""),
                    "flag": flag,
                    "title": title,
                    "auto": True,
                },
            )
    except Exception as exc:  # noqa: BLE001 — 回传失败绝不阻断 flag 记录
        LOG.warning("auto submit to platform failed for %s: %s", challenge_id, exc)
        with get_conn() as conn:
            ch = conn.execute(
                "SELECT project_id, title FROM challenges WHERE id = ?", (challenge_id,)
            ).fetchone()
            if ch is not None:
                record_event(
                    conn,
                    "platform.submitted",
                    project_id=ch["project_id"],
                    challenge_id=challenge_id,
                    payload={"ok": False, "error": str(exc)[:200], "title": ch["title"], "auto": True},
                )


@router.post("/challenges/{challenge_id}/platform/submit")
def submit_flag_to_platform(challenge_id: str, body: PlatformSubmitRequest | None = None):
    """把一道题的 flag 手动提交到绑定的 CTF 平台。

    body.flag 缺省时用最新一条已验证正确的本地记录；提交结果落 platform.submitted 事件。
    """
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
        platform, base_url, token, _ = _competition_platform(
            conn, row["competition_id"]
        )
        remote_row = conn.execute(
            "SELECT platform_remote_id FROM challenges WHERE id = ?", (challenge_id,)
        ).fetchone()
        remote_id = remote_row["platform_remote_id"] if remote_row is not None else None
        if body is not None and body.flag:
            flag = body.flag
        else:
            latest = conn.execute(
                "SELECT flag FROM challenge_flags WHERE challenge_id = ? AND result = 'correct' ORDER BY id DESC LIMIT 1",
                (challenge_id,),
            ).fetchone()
            flag = latest["flag"] if latest is not None else ""
        if not flag:
            raise HTTPException(409, "没有可回传的 flag：输入框填一个，或先在本地验证一条")
    if platform not in ("ctfd", "gzctf"):
        raise HTTPException(409, "该赛事未绑定 CTFd/GZCTF 平台")
    if remote_id is None:
        raise HTTPException(409, "该题没有平台远端 id（仅支持平台导入的题目）")
    try:
        result = submit_flag(platform, base_url, token, remote_id, flag)
    except RuntimeError as exc:
        result = {"ok": False, "status": "error", "detail": str(exc)}
    with get_conn() as conn:
        record_event(
            conn,
            "platform.submitted",
            project_id=row["project_id"],
            challenge_id=challenge_id,
            payload={
                "platform": platform,
                "ok": result["ok"],
                "status": result.get("status", ""),
                "flag": flag,
                "detail": result.get("detail", ""),
                "title": row["title"],
                "auto": False,
            },
        )
    return result


# ------------------------------------------------------------------ flag 捕获


@router.get("/challenges/{challenge_id}/flag-candidates")
def list_flag_candidates(challenge_id: str):
    """Scan the agent's live output and the attack graph for flag-shaped strings.

    The agents routinely print the captured flag in their result output and
    final facts; this spares the user from copy-pasting it by hand. Already
    recorded flags are excluded, newest sources first, capped at 6.
    """
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
        recorded = {
            entry["flag"]
            for entry in conn.execute(
                "SELECT flag FROM challenge_flags WHERE challenge_id = ?",
                (challenge_id,),
            )
        }
        candidates: dict[str, dict] = {}
        project_id = row["project_id"]

        def _scan(text: str, source: str, found_at: str) -> None:
            for match in _FLAG_RE.findall(text or ""):
                inner = match[match.index("{") + 1 : -1]
                if not inner.strip() or _PLACEHOLDER_RE.fullmatch(inner):
                    continue
                if match in recorded or match in candidates:
                    continue
                candidates[match] = {"flag": match, "source": source, "found_at": found_at}

        if project_id:
            output_rows = conn.execute(
                """
                SELECT payload, created_at FROM events
                WHERE project_id = ? AND kind = 'task.output'
                ORDER BY id DESC LIMIT 2000
                """,
                (project_id,),
            ).fetchall()
            for entry in output_rows:
                try:
                    payload = json.loads(entry["payload"])
                except json.JSONDecodeError:
                    continue
                _scan(str(payload.get("text", "")), "agent 输出", entry["created_at"])

            fact_rows = conn.execute(
                "SELECT description FROM facts WHERE project_id = ? ORDER BY rowid DESC",
                (project_id,),
            ).fetchall()
            for entry in fact_rows:
                _scan(entry["description"], "攻击图事实", row["updated_at"])

            # /complete 的收尾描述落在 intents（如 "Flag verified as correct: ..."），一并扫。
            intent_rows = conn.execute(
                "SELECT description FROM intents WHERE project_id = ? ORDER BY rowid DESC",
                (project_id,),
            ).fetchall()
            for entry in intent_rows:
                _scan(entry["description"], "攻击图事实", row["updated_at"])

        return list(candidates.values())[:6]
