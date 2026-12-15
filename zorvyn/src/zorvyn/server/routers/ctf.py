from __future__ import annotations

import json
import logging
import re
import shutil

from fastapi import APIRouter, BackgroundTasks, HTTPException

from zorvyn.server import db
from zorvyn.server.db import get_conn
from zorvyn.server.models import (
    BulkChallengeStatusRequest,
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
from zorvyn.server.platform import submit_flag, test_connection
from zorvyn.server.routers.projects import (
    complete_project,
    reopen_project,
    update_project_status,
)
from zorvyn.server.services import (
    next_challenge_id,
    next_competition_id,
    next_hint_id,
    next_project_id,
    project_reason_from_row,
    record_event,
    utcnow,
)

router = APIRouter(tags=["ctf"])

LOG = logging.getLogger("zorvyn.server.ctf")

# CTF 平台的 flag 前缀五花八门：flag{..}、CTF2{..}、NSSCTF{..}，还有 0xGame{..}
# 这类前缀完全不带 flag/ctf 关键字的；括号内也可能带空格和引号（如 0xGame{master's touch}）。
# 统一按「短标识符 + 花括号包一段非换行串」宽匹配。误报没关系——候选只做建议，弹窗先给用户过目。
_FLAG_RE = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9_]{1,31}\{[^{}\n]{2,80}\}")
# agent 解释 flag 格式时会举例 "CTF2{...}" / "flag{xxxx}"——纯占位符，不是真 flag。
_PLACEHOLDER_RE = re.compile(r"[.x×*…]+", re.IGNORECASE)


def _compile_flag_regex(flag_prefix: str) -> re.Pattern[str]:
    prefix = (flag_prefix or "").strip()
    if not prefix:
        return _FLAG_RE
    if prefix.startswith("re:"):
        raw_pattern = prefix[3:].strip()
        if raw_pattern:
            try:
                return re.compile(raw_pattern)
            except re.error:
                return _FLAG_RE
        return _FLAG_RE
    if prefix.endswith("{"):
        return re.compile(re.escape(prefix) + r"[^{}\n]{2,120}\}", re.IGNORECASE)
    return re.compile(r"\b" + re.escape(prefix) + r"\{[^{}\n]{2,120}\}", re.IGNORECASE)


def _mask_token(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 6:
        return PLATFORM_TOKEN_MASK
    return f"{token[:3]}***{token[-2:]}"


# --------------------------------------------------------------------- 平台绑定


def _platform_view(row) -> PlatformConfigView:
    keys = row.keys()
    return PlatformConfigView(
        platform=row["platform_type"] or "none",
        base_url=row["platform_url"] or "",
        token_masked=_mask_token(row["platform_token"] or ""),
        auto_submit=bool(row["platform_auto_submit"]),
        auto_sync_minutes=int(row["platform_auto_sync_minutes"] or 0) if "platform_auto_sync_minutes" in keys else 0,
        last_sync_at=row["platform_last_sync_at"] if "platform_last_sync_at" in keys else None,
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
    if platform not in ("ctfd", "gzctf", "ctfplus"):
        raise HTTPException(409, "请先选择 CTFd、GZCTF 或 CTF+ 平台类型")
    return test_connection(platform, base_url, token)


@router.put("/competitions/{competition_id}/platform", response_model=PlatformConfigView)
def update_platform_config(competition_id: str, body: PlatformConfigRequest):
    if body.platform != "none":
        base_url = body.base_url.strip().rstrip("/")
        if body.platform != "ctfplus" and not base_url.startswith(("http://", "https://")):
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
            SET platform_type = ?, platform_url = ?, platform_token = ?,
                platform_auto_submit = ?, platform_auto_sync_minutes = ?
            WHERE id = ?
            """,
            (
                body.platform,
                base_url,
                token,
                1 if body.auto_submit and body.platform != "none" else 0,
                body.auto_sync_minutes if body.platform != "none" else 0,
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
                flag_prefix=row["flag_prefix"] if "flag_prefix" in row.keys() else "",
                auto_writeup=bool(row["auto_writeup"]) if "auto_writeup" in row.keys() else True,
                auto_cleanup_container=bool(row["auto_cleanup_container"]) if "auto_cleanup_container" in row.keys() else True,
                archived_at=row["archived_at"] if "archived_at" in row.keys() else None,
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
        flag_prefix = body.flag_prefix.strip()
        conn.execute(
            "INSERT INTO competitions (id, name, notes, flag_prefix, auto_writeup, auto_cleanup_container, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                competition_id,
                body.name,
                body.notes,
                flag_prefix,
                1 if body.auto_writeup else 0,
                1 if body.auto_cleanup_container else 0,
                now,
            ),
        )
        record_event(
            conn,
            "competition.created",
            payload={"competition_id": competition_id, "name": body.name},
        )
        return Competition(
            id=competition_id,
            name=body.name,
            notes=body.notes,
            flag_prefix=flag_prefix,
            auto_writeup=body.auto_writeup,
            auto_cleanup_container=body.auto_cleanup_container,
            created_at=now,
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
        flag_prefix = (
            body.flag_prefix.strip()
            if body.flag_prefix is not None
            else (row["flag_prefix"] if "flag_prefix" in row.keys() else "")
        )
        current_auto_wp = bool(row["auto_writeup"]) if "auto_writeup" in row.keys() else True
        current_auto_clean = bool(row["auto_cleanup_container"]) if "auto_cleanup_container" in row.keys() else True
        auto_writeup = body.auto_writeup if body.auto_writeup is not None else current_auto_wp
        auto_cleanup_container = (
            body.auto_cleanup_container if body.auto_cleanup_container is not None else current_auto_clean
        )
        current_archived_at = row["archived_at"] if "archived_at" in row.keys() else None
        if body.archived is True:
            archived_at = current_archived_at or utcnow()
        elif body.archived is False:
            archived_at = None
        else:
            archived_at = current_archived_at
        conn.execute(
            "UPDATE competitions SET name = ?, notes = ?, flag_prefix = ?, auto_writeup = ?, auto_cleanup_container = ?, archived_at = ? WHERE id = ?",
            (
                name,
                notes,
                flag_prefix,
                1 if auto_writeup else 0,
                1 if auto_cleanup_container else 0,
                archived_at,
                competition_id,
            ),
        )
        record_event(
            conn,
            "competition.updated",
            payload={
                "competition_id": competition_id,
                "name": name,
                "archived": archived_at is not None,
            },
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
        project_ids = [row["project_id"] for row in project_rows]
        for pid in project_ids:
            conn.execute("DELETE FROM projects WHERE id = ?", (pid,))
        conn.execute("DELETE FROM competitions WHERE id = ?", (competition_id,))
    for pid in project_ids:
        _cleanup_project_attachments(pid)


def _cleanup_project_attachments(project_id: str | None) -> None:
    if not project_id:
        return
    try:
        shutil.rmtree(db.attachments_dir_for(project_id), ignore_errors=True)
    except Exception:  # noqa: BLE001 — 磁盘清理失败绝不影响删题响应
        LOG.warning("failed to remove attachment dir for project=%s", project_id, exc_info=True)


# --------------------------------------------------------------------- challenges

# Joined view of a challenge plus its backing project's live summary. Every
# challenge read goes through this so the card wall never needs a second request.
_CHALLENGE_SELECT = """
    SELECT c.id, c.competition_id, c.project_id, c.title, c.category, c.difficulty,
           c.points, c.priority, c.description, c.env_url, c.goal_text, c.solved_at,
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


def _assemble_goal(body: CreateChallengeRequest, flag_prefix: str = "") -> str:
    base = (
        body.goal_text.strip()
        if body.goal_text.strip()
        else "解决这道 CTF 题目，拿到 flag 并回报验证。"
    )
    prefix = (flag_prefix or "").strip()
    if prefix:
        sample = prefix if prefix.startswith("re:") else (f"{prefix}...}}" if prefix.endswith("{") else f"{prefix}{{...}}")
        return f"{base}\n本场赛事 Flag 格式参考：{sample}"
    return base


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
            priority=row["priority"] or 0,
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
        priority=row["priority"] or 0,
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


@router.get("/challenges/flag-candidates")
def list_all_flag_candidates(competition_id: str | None = None):
    """Batch scan active/unsolved challenges for flag-shaped candidates in one request.

    Eliminates the frontend N+1 request storm (30-50 concurrent calls per competition).
    Returns { challenge_id: [candidate, ...] } only for challenges that have >=1 candidate.
    """
    with get_conn() as conn:
        query = (
            "SELECT c.id, c.project_id, c.updated_at, COALESCE(comp.flag_prefix, '') AS flag_prefix "
            "FROM challenges c "
            "LEFT JOIN competitions comp ON comp.id = c.competition_id "
            "WHERE c.solved_at IS NULL AND c.project_id IS NOT NULL"
        )
        params: tuple = ()
        if competition_id is not None:
            query += " AND c.competition_id = ?"
            params = (competition_id,)
        challenges = conn.execute(query, params).fetchall()
        result: dict[str, list[dict]] = {}
        for ch in challenges:
            found = _scan_challenge_flag_candidates(
                conn,
                ch["id"],
                ch["project_id"],
                ch["updated_at"],
                flag_prefix=ch["flag_prefix"],
            )
            if found:
                result[ch["id"]] = found
        return result


@router.get("/challenges", response_model=list[ChallengeSummary])
def list_challenges(competition_id: str | None = None):
    with get_conn() as conn:
        query = _CHALLENGE_SELECT
        params: tuple = ()
        if competition_id is not None:
            _get_competition_or_404(conn, competition_id)
            query += " WHERE c.competition_id = ?"
            params = (competition_id,)
        query += " ORDER BY c.priority DESC, c.created_at"
        rows = conn.execute(query, params).fetchall()
        return [_challenge_from_row(row) for row in rows]


@router.put("/competitions/{competition_id}/challenges/status")
def bulk_update_competition_challenges_status(
    competition_id: str, body: BulkChallengeStatusRequest
):
    """批量启停某场赛事下未解题目的底层项目（可选按 challenge_ids 精确限定范围）。"""
    with get_conn() as conn:
        _get_competition_or_404(conn, competition_id)
        query = """
            SELECT c.id AS challenge_id, c.project_id, p.status AS project_status
            FROM challenges c
            JOIN projects p ON p.id = c.project_id
            WHERE c.competition_id = ?
              AND c.solved_at IS NULL
              AND p.status IN ('active', 'stopped')
              AND p.status != ?
        """
        params: list[object] = [competition_id, body.status]
        if body.challenge_ids is not None:
            cleaned = [cid.strip() for cid in body.challenge_ids if cid and cid.strip()]
            if not cleaned:
                return {"updated": 0, "status": body.status}
            placeholders = ", ".join("?" for _ in cleaned)
            query += f" AND c.id IN ({placeholders})"
            params.extend(cleaned)
        rows = conn.execute(query, params).fetchall()
        now = utcnow()
        updated = 0
        for row in rows:
            conn.execute(
                "UPDATE projects SET status = ? WHERE id = ?",
                (body.status, row["project_id"]),
            )
            conn.execute(
                "UPDATE challenges SET updated_at = ? WHERE id = ?",
                (now, row["challenge_id"]),
            )
            record_event(
                conn,
                "project.status",
                project_id=row["project_id"],
                challenge_id=row["challenge_id"],
                payload={"status": body.status, "bulk": True},
            )
            updated += 1
        return {"updated": updated, "status": body.status}


@router.post("/challenges", response_model=ChallengeSummary, status_code=201)
def create_challenge(body: CreateChallengeRequest):
    with get_conn() as conn:
        comp = _get_competition_or_404(conn, body.competition_id)
        flag_prefix = comp["flag_prefix"] if "flag_prefix" in comp.keys() else ""
        now = utcnow()
        project_id = next_project_id(conn)
        challenge_id = next_challenge_id(conn)

        # The challenge and its agent project are one transaction: the dispatcher
        # can never observe a challenge without its graph, or vice versa.
        # category 冗余写入 project：M6 分类路由让 dispatcher 按分类选 worker 和注入技法。
        conn.execute(
            """
            INSERT INTO projects (id, title, status, bootstrap_enabled, category, priority, created_at)
            VALUES (?, ?, ?, 1, ?, ?, ?)
            """,
            (project_id, body.title, body.initial_status, body.category, body.priority, now),
        )
        conn.execute(
            "INSERT INTO facts (id, project_id, description) VALUES ('origin', ?, ?)",
            (project_id, _assemble_origin(body)),
        )
        conn.execute(
            "INSERT INTO facts (id, project_id, description) VALUES ('goal', ?, ?)",
            (project_id, _assemble_goal(body, flag_prefix=flag_prefix)),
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
                                    difficulty, points, priority, description, env_url, goal_text,
                                    created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                challenge_id,
                body.competition_id,
                project_id,
                body.title,
                body.category,
                body.difficulty,
                body.points,
                body.priority,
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
        for key in ("title", "category", "difficulty", "points", "priority"):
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

        # 分类和优先级也冗余在 project 上（dispatcher 按它们选 worker 和调度顺序），改动要同步。
        if "category" in fields and row["project_id"] is not None and fields["category"] != row["category"]:
            conn.execute(
                "UPDATE projects SET category = ? WHERE id = ?",
                (fields["category"], row["project_id"]),
            )
        if "priority" in fields and row["project_id"] is not None and fields["priority"] != row["priority"]:
            conn.execute(
                "UPDATE projects SET priority = ? WHERE id = ?",
                (fields["priority"], row["project_id"]),
            )

        # Facts are immutable in Zorvyn, so text edits reach the agents as hints.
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
        unsolved = row["solved_at"] is None
        failure_snapshot = None
        if unsolved and row["project_id"] is not None:
            from zorvyn.server.knowledge import capture_failure_context

            failure_snapshot = capture_failure_context(conn, challenge_id)
        record_event(
            conn,
            "challenge.deleted",
            challenge_id=challenge_id,
            payload={"title": row["title"], "project_id": row["project_id"]},
        )
        conn.execute("DELETE FROM challenges WHERE id = ?", (challenge_id,))
        deleted_project_id = row["project_id"]
        if deleted_project_id is not None:
            # 级联清理：请 dispatcher 强删该项目的派发容器。删题只删库行的话，
            # 正在跑的容器会无人过问到自然结束（心跳 404 只记日志不终止），
            # 白占 worker 槽位（真实事故：两个僵尸容器占掉 magpie 4 槽中 2 槽）。
            record_event(
                conn,
                "container.cleanup_requested",
                project_id=deleted_project_id,
                payload={"reason": "challenge_deleted"},
            )
            conn.execute("DELETE FROM projects WHERE id = ?", (deleted_project_id,))
    _cleanup_project_attachments(deleted_project_id)
    if failure_snapshot is not None:
        # The challenge FK is gone by the time the async distillation stores a card.
        failure_snapshot["source_challenge_id"] = None
    # 未解出就删题 = 用户判定放弃。攻坚记录（facts/intents）刚随级联删除消失
    # 了一半（projects 行删了但 facts 表还在），趁现在后台提炼一张避坑卡——
    # 失败经验与解出经验同池注入（2026-11-19 失败复盘改造）。
    if failure_snapshot is not None:
        import threading

        threading.Thread(
            target=_distill_failure_card_safe,
            args=(challenge_id, failure_snapshot),
            daemon=True,
            name=f"failure-distill-{challenge_id}",
        ).start()


def _distill_failure_card_safe(challenge_id: str, snapshot: dict | None = None) -> None:
    from zorvyn.server.knowledge import distill_failure_card

    distill_failure_card(challenge_id, snapshot=snapshot)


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
    # 停摆且未解出 = 一次失败的攻坚：后台提炼避坑卡（失败复盘改造）。
    # 重开不触发（restart 走的是 reopen 路径）；completed 未解出不可能。
    if (
        body.status == "stopped"
        and row["solved_at"] is None
        and row["project_status"] != "stopped"
    ):
        import threading

        threading.Thread(
            target=_distill_failure_card_safe,
            args=(challenge_id,),
            daemon=True,
            name=f"failure-distill-{challenge_id}",
        ).start()
    with get_conn() as conn:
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


def _record_flag_and_apply_side_effects(
    challenge_id: str,
    flag: str,
    result: str,
    *,
    source: str,
    note: str,
    background_tasks: BackgroundTasks,
    trigger_auto_submit: bool,
) -> ChallengeFlag:
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
        now = utcnow()
        cursor = conn.execute(
            """
            INSERT INTO challenge_flags (challenge_id, flag, result, source, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (challenge_id, flag, result, source, note, now),
        )
        if result == "correct" and row["solved_at"] is None:
            conn.execute(
                "UPDATE challenges SET solved_at = ?, updated_at = ? WHERE id = ?",
                (now, now, challenge_id),
            )
        # wrong flag 反馈必须进黑板：agent 不知道平台判错就会抱着假 flag 冲 goal
        # （真实事故 2026-11-11 秘笈壹·飞九宫：agent 解出 decoy flag 宣告完成，
        # 用户提交判 wrong 后项目已 completed，全场停摆且 agent 毫不知情）。
        if result == "wrong" and row["project_id"] is not None:
            conn.execute(
                "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, 'system', ?)",
                (
                    next_hint_id(conn, row["project_id"]),
                    row["project_id"],
                    f"[操作员反馈] 平台已判定 flag {flag} 为错误答案，不要再次提交或把它当作最终结论。"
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
            payload={"flag_id": cursor.lastrowid, "result": result, "flag": flag, "title": row["title"]},
        )
        flag_row = conn.execute(
            "SELECT * FROM challenge_flags WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        project_id = row["project_id"]
        project_status = row["project_status"]

    # A confirmed flag means the agents are done: complete the project so the
    # dispatcher stops spending workers on it. Best-effort — the project may
    # have raced to completed/stopped on its own.
    if result == "correct" and project_id is not None and project_status == "active":
        try:
            complete_project(
                project_id,
                CompleteRequest(
                    from_=_latest_fact_ids(project_id),
                    description=f"Flag verified as correct: {flag}",
                    worker="human",
                ),
            )
        except HTTPException as exc:
            if exc.status_code not in (403, 409):
                raise
    # 反向场景：agent 抱着假 flag 抢先宣告 goal → project completed，但平台判 wrong。
    # 此时复活项目（completed→active、goal 结论作废），配合上面的 wrong-flag hint
    # 让 agent 带着反馈继续；否则项目永远停在 completed，用户「再怎么等都没动静」。
    if result == "wrong" and project_id is not None and project_status == "completed":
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
                    flag,
                )
    # 赛事级规则：是否自动生成 WP、是否解题后自动清理容器。
    auto_wp_enabled = True
    auto_clean_enabled = True
    with get_conn() as conn_rules:
        rule_row = conn_rules.execute(
            """
            SELECT comp.auto_writeup, comp.auto_cleanup_container
            FROM challenges ch
            JOIN competitions comp ON comp.id = ch.competition_id
            WHERE ch.id = ?
            """,
            (challenge_id,),
        ).fetchone()
        if rule_row is not None:
            auto_wp_enabled = bool(rule_row["auto_writeup"])
            auto_clean_enabled = bool(rule_row["auto_cleanup_container"])

    # 自动生成攻略：仅在赛事开启 auto_writeup 时触发。
    if result == "correct":
        if auto_wp_enabled:
            try:
                from zorvyn.server import writeup as writeup_service

                writeup_service.start_generation(challenge_id)
            except Exception:  # noqa: BLE001 — must never break flag recording
                LOG.exception("failed to queue auto writeup for %s", challenge_id)
        if auto_clean_enabled and project_id is not None:
            with get_conn() as conn_clean:
                record_event(
                    conn_clean,
                    "container.cleanup_requested",
                    project_id=project_id,
                    challenge_id=challenge_id,
                    payload={"reason": "solved_auto_cleanup"},
                )
        if trigger_auto_submit:
            background_tasks.add_task(_maybe_auto_submit, challenge_id, flag)
    elif result == "pending" and trigger_auto_submit:
        # 评测平台模式：agent 提交候选 flag 时也自动回传验证，通过即结题换下一题。
        background_tasks.add_task(_maybe_auto_submit, challenge_id, flag)
    return ChallengeFlag(**dict(flag_row))


@router.post("/challenges/{challenge_id}/flags", response_model=ChallengeFlag, status_code=201)
def create_challenge_flag(
    challenge_id: str,
    body: CreateChallengeFlagRequest,
    background_tasks: BackgroundTasks,
):
    return _record_flag_and_apply_side_effects(
        challenge_id,
        body.flag,
        body.result,
        source="manual",
        note=body.note,
        background_tasks=background_tasks,
        trigger_auto_submit=True,
    )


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
        if platform not in ("ctfd", "gzctf", "ctfplus") or not auto:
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
            if result["ok"]:
                now = utcnow()
                conn.execute(
                    "UPDATE challenges SET solved_at = COALESCE(solved_at, ?), updated_at = ? WHERE id = ?",
                    (now, now, challenge_id),
                )
                conn.execute(
                    "UPDATE challenge_flags SET result = 'correct' WHERE challenge_id = ? AND flag = ? AND result = 'pending'",
                    (challenge_id, flag),
                )
                if project_id is not None:
                    conn.execute(
                        "UPDATE projects SET status = 'completed' WHERE id = ? AND status != 'completed'",
                        (project_id,),
                    )
                    conn.execute(
                        "UPDATE intents SET worker = NULL WHERE project_id = ? AND concluded_at IS NULL",
                        (project_id,),
                    )
                    comp_rule = conn.execute(
                        "SELECT auto_cleanup_container FROM competitions WHERE id = ?",
                        (ch["competition_id"],),
                    ).fetchone()
                    if comp_rule is None or bool(comp_rule["auto_cleanup_container"]):
                        record_event(
                            conn,
                            "container.cleanup_requested",
                            project_id=project_id,
                            challenge_id=challenge_id,
                            payload={"reason": "platform_accepted_auto_cleanup"},
                        )
    except Exception as exc:  # noqa: BLE001 — 回传失败绝不阻断 flag 记录
        LOG.warning("auto submit to platform failed for %s: %s", challenge_id, exc)
        try:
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
        except Exception:  # noqa: BLE001
            LOG.warning("failed to record auto-submit failure event for %s", challenge_id, exc_info=True)


@router.post("/challenges/{challenge_id}/platform/submit")
def submit_flag_to_platform(
    challenge_id: str,
    background_tasks: BackgroundTasks,
    body: PlatformSubmitRequest | None = None,
):
    """把一道题的 flag 手动提交到绑定的 CTF 平台。

    body.flag 缺省时用最新一条已验证正确的本地记录；提交结果落 platform.submitted 事件。
    当 sync_local=True（默认）时，根据平台明确返回结果（correct / already_solved / incorrect / wrong）
    自动同步本地 challenge_flags 状态并触发停题/写 WP 或 decoy 反馈。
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
    if platform not in ("ctfd", "gzctf", "ctfplus"):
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

    sync_local = body.sync_local if body is not None else True
    synced_result: str | None = None
    if sync_local:
        status_lower = str(result.get("status", "")).strip().lower()
        target_result: str | None = None
        if result.get("ok") is True or status_lower == "already_solved":
            target_result = "correct"
        elif result.get("ok") is False and status_lower in ("incorrect", "wrong"):
            target_result = "wrong"
        if target_result is not None:
            with get_conn() as conn:
                existing = conn.execute(
                    """
                    SELECT id FROM challenge_flags
                    WHERE challenge_id = ? AND flag = ? AND result = ?
                    LIMIT 1
                    """,
                    (challenge_id, flag, target_result),
                ).fetchone()
            if existing is None:
                _record_flag_and_apply_side_effects(
                    challenge_id,
                    flag,
                    target_result,
                    source="platform",
                    note=str(result.get("detail") or f"platform:{platform}:{status_lower or target_result}"),
                    background_tasks=background_tasks,
                    trigger_auto_submit=False,
                )
            synced_result = target_result

    return {**result, "synced_result": synced_result}


# ------------------------------------------------------------------ flag 捕获


_CODE_PREFIX_RE = re.compile(r"^(?:do|for|if|while|else|try|catch|switch|function|return)\{", re.I)


def _is_plausible_flag(flag: str) -> bool:
    """过滤明显的代码块（如 do{...}）或截断占位符（...），避免自动提交浪费次数。"""
    s = (flag or "").strip()
    if not s or len(s) < 6 or len(s) > 128:
        return False
    if any(ch in s for ch in ("\n", "\r", ";", "...")):
        return False
    if _CODE_PREFIX_RE.match(s):
        return False
    return True


def sweep_auto_submit_candidates() -> int:
    """扫描所有开启自动回传的未解题目，发现 Agent 新产出的候选 Flag 立即自动提交判题。

    通过则立刻结题（project -> completed，释放算力换下一题）并按赛事规则清理容器/生成 WP；
    失败则记为 wrong 防止重复提交。返回本次尝试提交的数量。
    """
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT ch.id AS challenge_id,
                   ch.competition_id,
                   ch.project_id,
                   ch.platform_remote_id,
                   ch.title,
                   ch.updated_at,
                   comp.platform_type,
                   comp.platform_url,
                   comp.platform_token,
                   comp.flag_prefix,
                   comp.auto_writeup,
                   comp.auto_cleanup_container
            FROM challenges ch
            JOIN competitions comp ON comp.id = ch.competition_id
            WHERE ch.solved_at IS NULL
              AND ch.platform_remote_id IS NOT NULL
              AND comp.platform_type IN ('ctfd', 'gzctf', 'ctfplus')
              AND comp.platform_auto_submit = 1
            """
        ).fetchall()
        tasks: list[tuple[dict, list[str]]] = []
        for row in rows:
            cands = _scan_challenge_flag_candidates(
                conn,
                row["challenge_id"],
                row["project_id"],
                row["updated_at"],
                row["flag_prefix"] or "",
            )
            valid_flags = [c["flag"] for c in cands if _is_plausible_flag(c["flag"])]
            if valid_flags:
                tasks.append((dict(row), valid_flags))

    submitted = 0
    for ch, flags in tasks:
        cid = ch["challenge_id"]
        pid = ch["project_id"]
        for flag in flags:
            submitted += 1
            try:
                res = submit_flag(
                    ch["platform_type"],
                    ch["platform_url"],
                    ch["platform_token"],
                    ch["platform_remote_id"],
                    flag,
                )
            except Exception as exc:  # noqa: BLE001
                LOG.warning("auto-submit sweep failed for %s: %s", cid, exc)
                continue

            ok = bool(res.get("ok"))
            now = utcnow()
            with get_conn() as conn:
                conn.execute(
                    """
                    INSERT INTO challenge_flags (challenge_id, flag, result, source, note, created_at)
                    VALUES (?, ?, ?, 'auto_agent', ?, ?)
                    """,
                    (cid, flag, "correct" if ok else "wrong", str(res.get("detail") or ""), now),
                )
                record_event(
                    conn,
                    "platform.submitted",
                    project_id=pid,
                    challenge_id=cid,
                    payload={
                        "platform": ch["platform_type"],
                        "ok": ok,
                        "status": res.get("status", ""),
                        "flag": flag,
                        "title": ch["title"],
                        "auto": True,
                    },
                )
                if ok:
                    conn.execute(
                        "UPDATE challenges SET solved_at = COALESCE(solved_at, ?), updated_at = ? WHERE id = ?",
                        (now, now, cid),
                    )
                    if pid is not None:
                        conn.execute(
                            "UPDATE projects SET status = 'completed' WHERE id = ? AND status != 'completed'",
                            (pid,),
                        )
                        conn.execute(
                            "UPDATE intents SET worker = NULL WHERE project_id = ? AND concluded_at IS NULL",
                            (pid,),
                        )
                        if bool(ch.get("auto_cleanup_container", 1)):
                            record_event(
                                conn,
                                "container.cleanup_requested",
                                project_id=pid,
                                challenge_id=cid,
                                payload={"reason": "auto_submit_accepted"},
                            )
            if ok:
                if bool(ch.get("auto_writeup", 1)):
                    try:
                        from zorvyn.server import writeup as writeup_service

                        writeup_service.start_generation(cid)
                    except Exception:  # noqa: BLE001
                        LOG.exception("failed to queue auto writeup for %s", cid)
                break
    return submitted


def sweep_ctfplus_runtimes(max_concurrent: int = 3) -> None:
    """管理 CTF+ 动态靶机生命周期：
    1. 已解出或已暂停但仍占着 env_url 的动态题 -> 自动 stop_runtime 释放名额；
    2. 正在运行且缺少 env_url 的动态题 -> 在并发 <= max_concurrent(3) 内自动 start_runtime 并注入 endpoints 提示。
    """
    from zorvyn.server import ctfplus

    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT ch.id AS challenge_id,
                   ch.project_id,
                   ch.platform_remote_id,
                   ch.env_url,
                   ch.description,
                   ch.solved_at,
                   p.status AS project_status,
                   comp.platform_url,
                   comp.platform_token
            FROM challenges ch
            JOIN competitions comp ON comp.id = ch.competition_id
            LEFT JOIN projects p ON p.id = ch.project_id
            WHERE comp.platform_type = 'ctfplus'
              AND ch.platform_remote_id IS NOT NULL
              AND (ch.description LIKE '%类型: dynamic%' OR ch.env_url != '')
            """
        ).fetchall()

    items = [dict(r) for r in rows]
    # 若该赛事的所有静态题已全部解完/暂停，自动恢复暂停中的动态题继续冲榜。
    with get_conn() as conn:
        comps_with_dynamic = {
            r["competition_id"]
            for r in conn.execute(
                """
                SELECT DISTINCT ch.competition_id
                FROM challenges ch
                JOIN competitions comp ON comp.id = ch.competition_id
                WHERE comp.platform_type = 'ctfplus'
                  AND ch.solved_at IS NULL
                  AND ch.description LIKE '%类型: dynamic%'
                """
            ).fetchall()
        }
        for comp_id in comps_with_dynamic:
            active_static = conn.execute(
                """
                SELECT COUNT(*) FROM challenges ch
                JOIN projects p ON p.id = ch.project_id
                WHERE ch.competition_id = ?
                  AND ch.solved_at IS NULL
                  AND p.status = 'active'
                  AND ch.description NOT LIKE '%类型: dynamic%'
                """,
                (comp_id,),
            ).fetchone()[0]
            if active_static == 0:
                conn.execute(
                    """
                    UPDATE projects SET status = 'active'
                    WHERE status = 'stopped'
                      AND id IN (
                          SELECT project_id FROM challenges
                          WHERE competition_id = ?
                            AND solved_at IS NULL
                            AND description LIKE '%类型: dynamic%'
                            AND project_id IS NOT NULL
                      )
                    """,
                    (comp_id,),
                )

    # 1. 先释放已结题或已暂停的动态靶机
    for item in items:
        if item["env_url"] and (item["solved_at"] is not None or item["project_status"] != "active"):
            try:
                ctfplus.stop_runtime(item["platform_url"], item["platform_token"], item["platform_remote_id"])
            except Exception as exc:  # noqa: BLE001
                LOG.warning("ctfplus stop_runtime failed for %s: %s", item["challenge_id"], exc)
            with get_conn() as conn:
                conn.execute("UPDATE challenges SET env_url = '' WHERE id = ?", (item["challenge_id"],))
            item["env_url"] = ""

    # 2. 统计当前占用的活跃动态靶机数，在 <= 3 上限内为 active 动态题自动起靶
    active_used = sum(
        1 for it in items if it["env_url"] and it["solved_at"] is None and it["project_status"] == "active"
    )
    for item in items:
        if active_used >= max_concurrent:
            break
        if item["solved_at"] is not None or item["project_status"] != "active" or item["env_url"]:
            continue
        try:
            rt = ctfplus.start_runtime(item["platform_url"], item["platform_token"], item["platform_remote_id"])
            ep_str = ctfplus.format_endpoints(rt)
            if not ep_str:
                continue
            now = utcnow()
            with get_conn() as conn:
                conn.execute(
                    "UPDATE challenges SET env_url = ?, updated_at = ? WHERE id = ?",
                    (ep_str, now, item["challenge_id"]),
                )
                if item["project_id"]:
                    hid = next_hint_id(conn, item["project_id"])
                    conn.execute(
                        "INSERT INTO hints (id, project_id, content, creator, created_at) VALUES (?, ?, ?, 'system', ?)",
                        (hid, item["project_id"], f"CTF+ 动态靶机已就绪，端点列表：{ep_str}", now),
                    )
            active_used += 1
        except Exception as exc:  # noqa: BLE001
            LOG.warning("ctfplus start_runtime failed for %s: %s", item["challenge_id"], exc)


def _scan_challenge_flag_candidates(
    conn,
    challenge_id: str,
    project_id: str | None,
    fallback_ts: str,
    flag_prefix: str = "",
) -> list[dict]:
    recorded = {
        entry["flag"]
        for entry in conn.execute(
            "SELECT flag FROM challenge_flags WHERE challenge_id = ?",
            (challenge_id,),
        )
    }
    pattern = _compile_flag_regex(flag_prefix)
    candidates: dict[str, dict] = {}

    def _scan(text: str, source: str, found_at: str) -> None:
        for raw_match in pattern.findall(text or ""):
            match = raw_match if isinstance(raw_match, str) else raw_match[0]
            if not match:
                continue
            if "{" in match and match.endswith("}"):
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
            _scan(entry["description"], "攻击图事实", fallback_ts)

        intent_rows = conn.execute(
            "SELECT description FROM intents WHERE project_id = ? ORDER BY rowid DESC",
            (project_id,),
        ).fetchall()
        for entry in intent_rows:
            _scan(entry["description"], "攻击图事实", fallback_ts)

    return list(candidates.values())[:6]


@router.get("/challenges/{challenge_id}/flag-candidates")
def list_flag_candidates(challenge_id: str):
    """Scan the agent's live output and the attack graph for flag-shaped strings.

    The agents routinely print the captured flag in their result output and
    final facts; this spares the user from copy-pasting it by hand. Already
    recorded flags are excluded, newest sources first, capped at 6.
    """
    with get_conn() as conn:
        row = _get_challenge_or_404(conn, challenge_id)
        comp_row = conn.execute(
            "SELECT flag_prefix FROM competitions WHERE id = ?",
            (row["competition_id"],),
        ).fetchone()
        flag_prefix = comp_row["flag_prefix"] if comp_row is not None else ""
        return _scan_challenge_flag_candidates(
            conn,
            challenge_id,
            row["project_id"],
            row["updated_at"],
            flag_prefix=flag_prefix,
        )
