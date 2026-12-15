from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class Settings(BaseModel):
    intent_timeout: int = Field(ge=5)
    reason_timeout: int = Field(ge=5)


class Fact(BaseModel):
    id: str
    description: str


class Intent(BaseModel):
    id: str
    from_: list[str] = Field(alias="from")
    to: str | None = None
    description: str
    creator: str
    worker: str | None = None
    last_heartbeat_at: str | None = None
    created_at: str
    concluded_at: str | None = None
    # 最近一次 task.dispatched 的时间（前端过程轨用它与 concluded_at 切时间窗
    # 过滤 task.output；未派发为 None）。从 events 表反查，见 intent_to_model。
    dispatched_at: str | None = None
    terminal_reason: str | None = None

    model_config = {"populate_by_name": True}


class Hint(BaseModel):
    id: str
    content: str
    creator: str
    created_at: str


class ProjectReason(BaseModel):
    worker: str
    trigger: str
    started_at: str
    last_heartbeat_at: str


class ProjectMeta(BaseModel):
    id: str
    title: str
    status: Literal["active", "stopped", "completed"]
    bootstrap_enabled: bool
    created_at: str
    reason: ProjectReason | None = None
    # CTF 分类（web/pwn/...），由建题的 challenge 冗余写入；纯 agent 项目为 None。
    category: str | None = None
    priority: int = 0


class ProjectSummary(ProjectMeta):
    fact_count: int
    intent_count: int
    working_intent_count: int
    unclaimed_intent_count: int
    hint_count: int


class ProjectDetail(BaseModel):
    project: ProjectMeta
    facts: list[Fact]
    intents: list[Intent]
    hints: list[Hint]


class CreateHintInline(BaseModel):
    content: str
    creator: str

    @field_validator("content", "creator")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class CreateProjectRequest(BaseModel):
    title: str
    origin: str
    goal: str
    bootstrap_enabled: bool = True
    hints: list[CreateHintInline] | None = None

    @field_validator("title", "origin", "goal")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class CreateHintRequest(BaseModel):
    content: str
    creator: str

    @field_validator("content", "creator")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class CreateIntentRequest(BaseModel):
    from_: list[str] = Field(alias="from", min_length=1)
    description: str
    creator: str
    worker: str | None = None

    model_config = {"populate_by_name": True}

    @field_validator("description", "creator", "worker")
    @classmethod
    def validate_non_empty_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text

    @field_validator("from_")
    @classmethod
    def validate_fact_ids(cls, value: list[str]) -> list[str]:
        cleaned = []
        for item in value:
            text = item.strip()
            if not text:
                raise ValueError("fact ids must not be empty")
            cleaned.append(text)
        return cleaned


class HeartbeatRequest(BaseModel):
    worker: str
    # True 时仅允许已持有该 intent 的 worker 续租，拒绝在已被 release 置 NULL 后幽灵重认领。
    renew_only: bool = False

    @field_validator("worker")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class ReasonClaimRequest(BaseModel):
    worker: str
    trigger: str

    @field_validator("worker", "trigger")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class ConcludeRequest(BaseModel):
    worker: str
    description: str
    terminal_reason: str | None = None

    @field_validator("worker", "description")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class PlanTodoItem(BaseModel):
    step: str
    status: Literal["pending", "in_progress", "done", "blocked"] = "pending"
    depends_on: str = ""


class UpdatePlanTodoRequest(BaseModel):
    items: list[PlanTodoItem] = Field(default_factory=list, max_length=30)


class CompleteRequest(BaseModel):
    from_: list[str] = Field(alias="from", min_length=1)
    description: str
    worker: str

    model_config = {"populate_by_name": True}

    @field_validator("description", "worker")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text

    @field_validator("from_")
    @classmethod
    def validate_fact_ids(cls, value: list[str]) -> list[str]:
        cleaned = []
        for item in value:
            text = item.strip()
            if not text:
                raise ValueError("fact ids must not be empty")
            cleaned.append(text)
        return cleaned


class ConcludeResponse(BaseModel):
    fact: Fact
    intent: Intent


class UpdateProjectStatusRequest(BaseModel):
    status: Literal["active", "stopped"]


class UpdateProjectTitleRequest(BaseModel):
    title: str

    @field_validator("title")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class ReopenRequest(BaseModel):
    description: str
    creator: str

    @field_validator("description", "creator")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class ReopenResponse(BaseModel):
    project: ProjectMeta
    fact: Fact
    intent: Intent


# --------------------------------------------------------------------------- events


class Event(BaseModel):
    id: int
    project_id: str | None = None
    challenge_id: str | None = None
    kind: str
    payload: dict = Field(default_factory=dict)
    created_at: str


class CreateEventRequest(BaseModel):
    kind: str
    project_id: str | None = None
    challenge_id: str | None = None
    payload: dict = Field(default_factory=dict)

    @field_validator("kind")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


# --------------------------------------------------------------------------- config center


class WorkerConfigOut(BaseModel):
    id: str
    name: str
    type: str
    task_types: list[str]
    # 擅长的 CTF 分类；空 = 万能（任意分类都会派给它）。
    categories: list[str] = Field(default_factory=list)
    max_running: int
    priority: int
    enabled: bool
    env: dict[str, str] = Field(default_factory=dict)  # secrets masked
    created_at: str
    updated_at: str


class AppConfigOut(BaseModel):
    config_version: int
    runtime: dict
    tasks: dict
    container: dict | None = None
    local: dict | None = None
    common_env: dict[str, str] = Field(default_factory=dict)
    workers: list[WorkerConfigOut] = Field(default_factory=list)
    updated_at: str


class WorkerTestResult(BaseModel):
    ok: bool
    status: int | None = None
    detail: str = ""
    latency_ms: int


class DispatcherStatus(BaseModel):
    """Liveness of the dispatcher process, derived from its config-poll heartbeat."""

    online: bool
    last_poll_at: str | None = None
    seconds_since_poll: int | None = None
    interval: int
    enabled_workers: int


# --------------------------------------------------------------------------- CTF domain


ChallengeCategory = Literal["web", "pwn", "crypto", "reverse", "misc", "other"]
FlagResult = Literal["pending", "correct", "wrong"]


class Competition(BaseModel):
    id: str
    name: str
    notes: str = ""
    flag_prefix: str = ""
    auto_writeup: bool = True
    auto_cleanup_container: bool = True
    archived_at: str | None = None
    created_at: str


class CreateCompetitionRequest(BaseModel):
    name: str
    notes: str = ""
    flag_prefix: str = ""
    auto_writeup: bool = True
    auto_cleanup_container: bool = True

    @field_validator("name")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class Challenge(BaseModel):
    id: str
    competition_id: str
    project_id: str | None = None
    title: str
    category: ChallengeCategory = "misc"
    difficulty: int = Field(ge=0, le=10, default=0)
    points: int = Field(ge=0, default=0)
    priority: int = Field(ge=0, le=10, default=0)
    description: str = ""
    env_url: str = ""
    goal_text: str = ""
    solved_at: str | None = None
    created_at: str
    updated_at: str


class CreateChallengeRequest(BaseModel):
    competition_id: str
    title: str
    category: ChallengeCategory = "misc"
    difficulty: int = Field(ge=0, le=10, default=0)
    points: int = Field(ge=0, default=0)
    priority: int = Field(ge=0, le=10, default=0)
    initial_status: Literal["active", "stopped"] = "active"
    description: str = ""
    env_url: str = ""
    goal_text: str = ""
    hints: list[CreateHintInline] | None = None

    @field_validator("title", "competition_id")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class ChallengeFlag(BaseModel):
    id: int
    challenge_id: str
    flag: str
    result: FlagResult = "pending"
    source: str = "manual"
    note: str = ""
    created_at: str


class CreateChallengeFlagRequest(BaseModel):
    flag: str
    result: FlagResult = "pending"
    note: str = ""

    @field_validator("flag")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class CompetitionSummary(Competition):
    challenge_count: int
    solved_count: int


class UpdateCompetitionRequest(BaseModel):
    name: str | None = None
    notes: str | None = None
    flag_prefix: str | None = None
    auto_writeup: bool | None = None
    auto_cleanup_container: bool | None = None
    archived: bool | None = None

    @field_validator("name")
    @classmethod
    def validate_non_empty_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class ChallengeSummary(Challenge):
    status: Literal["running", "paused", "solved"]
    project: ProjectSummary | None = None
    attachment_count: int = 0
    # 最新一条验证正确的 flag；未解决或仅有 pending/wrong 记录时为 None。
    flag: str | None = None


class UpdateChallengeRequest(BaseModel):
    title: str | None = None
    category: ChallengeCategory | None = None
    difficulty: int | None = Field(default=None, ge=0, le=10)
    points: int | None = Field(default=None, ge=0)
    priority: int | None = Field(default=None, ge=0, le=10)
    description: str | None = None
    env_url: str | None = None
    goal_text: str | None = None

    @field_validator("title")
    @classmethod
    def validate_non_empty_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class UpdateChallengeStatusRequest(BaseModel):
    status: Literal["active", "stopped"]


class BulkChallengeStatusRequest(BaseModel):
    status: Literal["active", "stopped"]
    challenge_ids: list[str] | None = None


class RestartChallengeRequest(BaseModel):
    description: str | None = None

    @field_validator("description")
    @classmethod
    def validate_non_empty_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text


class ImportFromPlatformRequest(BaseModel):
    """Pull challenges straight from a CTFd / GZCTF platform into one competition."""

    platform: Literal["ctfd", "gzctf", "ctfplus"]
    # 留空时回退到该赛事已保存的平台配置；token 掩码哨兵同理。
    base_url: str = ""
    token: str = ""
    limit: int = Field(ge=1, le=100, default=50)
    start_paused: bool = False
    skip_existing: bool = True
    update_existing: bool = False

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        text = value.strip().rstrip("/")
        if text and not text.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        return text


PlatformType = Literal["none", "ctfd", "gzctf", "ctfplus"]

# 回显给前端的 token 掩码：保存时原样传回哨兵即表示“未修改”。
PLATFORM_TOKEN_MASK = "***"


class PlatformConfigRequest(BaseModel):
    """Per-competition CTF platform binding (used for import + flag submission)."""

    platform: PlatformType = "none"
    base_url: str = ""
    # None = 不改；哨兵掩码 = 不改；空串 = 清除；其余 = 覆盖为新 token。
    token: str | None = None
    auto_submit: bool = False
    auto_sync_minutes: int = Field(ge=0, le=1440, default=0)


class PlatformConfigView(BaseModel):
    platform: PlatformType = "none"
    base_url: str = ""
    token_masked: str = ""
    auto_submit: bool = False
    auto_sync_minutes: int = 0
    last_sync_at: str | None = None


class PlatformSubmitRequest(BaseModel):
    flag: str | None = None
    sync_local: bool = True


class PlatformTestRequest(BaseModel):
    """测试连接入参：字段缺省（或 token 传掩码哨兵）时回退到已保存配置。"""

    platform: PlatformType | None = None
    base_url: str | None = None
    token: str | None = None
