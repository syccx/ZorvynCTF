from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

DEFAULT_DB = Path.home() / ".local" / "share" / "zorvyn" / "zorvyn.db"

_db_path: Path | None = None

SCHEMA = """\
CREATE TABLE IF NOT EXISTS settings (
    intent_timeout INTEGER NOT NULL DEFAULT 15,
    reason_timeout INTEGER NOT NULL DEFAULT 15,
    config_json TEXT
);

INSERT OR IGNORE INTO settings (rowid, intent_timeout, reason_timeout) VALUES (1, 15, 15);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    bootstrap_enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    reason_worker TEXT,
    reason_trigger TEXT,
    reason_started_at TEXT,
    reason_last_heartbeat_at TEXT,
    category TEXT,
    priority INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS facts (
    id TEXT NOT NULL,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    PRIMARY KEY (id, project_id)
);

CREATE TABLE IF NOT EXISTS intents (
    id TEXT NOT NULL,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    to_fact_id TEXT,
    description TEXT NOT NULL,
    creator TEXT NOT NULL,
    worker TEXT,
    last_heartbeat_at TEXT,
    created_at TEXT NOT NULL,
    concluded_at TEXT,
    terminal_reason TEXT,
    PRIMARY KEY (id, project_id)
);

CREATE TABLE IF NOT EXISTS intent_sources (
    intent_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    fact_id TEXT NOT NULL,
    PRIMARY KEY (intent_id, project_id, fact_id),
    FOREIGN KEY (intent_id, project_id) REFERENCES intents(id, project_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS hints (
    id TEXT NOT NULL,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    creator TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (id, project_id)
);

CREATE TABLE IF NOT EXISTS http_traffic (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT,
    challenge_id TEXT,
    method TEXT NOT NULL,
    url TEXT NOT NULL,
    host TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '/',
    status_code INTEGER NOT NULL DEFAULT 0,
    req_headers TEXT NOT NULL DEFAULT '',
    req_body TEXT NOT NULL DEFAULT '',
    resp_headers TEXT NOT NULL DEFAULT '',
    resp_body TEXT NOT NULL DEFAULT '',
    resp_length INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_http_traffic_project ON http_traffic(project_id, id DESC);

CREATE TABLE IF NOT EXISTS counters (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL DEFAULT 0
);

INSERT OR IGNORE INTO counters (name, value) VALUES ('project', 0);

CREATE TABLE IF NOT EXISTS scoped_counters (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    value INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (project_id, kind)
);

CREATE TABLE IF NOT EXISTS worker_configs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    task_types TEXT NOT NULL,
    categories TEXT NOT NULL DEFAULT '[]',
    max_running INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 0,
    env TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    runtime_json TEXT NOT NULL,
    tasks_json TEXT NOT NULL,
    container_json TEXT,
    local_json TEXT,
    common_env_json TEXT NOT NULL DEFAULT '{}',
    config_version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    dispatch_last_poll_at TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT,
    challenge_id TEXT,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_project_id ON events(project_id);
CREATE INDEX IF NOT EXISTS idx_events_challenge_id ON events(challenge_id);
-- 停滞扫描与通知 sweep 都按 kind 过滤：没有这个索引就是每 10 分钟两次全表扫描
--（实测 50 万行时 sweep 20.6ms → 有索引 0.02ms）。
CREATE INDEX IF NOT EXISTS idx_events_kind_id ON events(kind, id);

CREATE TABLE IF NOT EXISTS dispatcher_retry_state (
    state_type TEXT NOT NULL,
    state_key TEXT NOT NULL,
    graph_signature TEXT,
    failure_count INTEGER NOT NULL DEFAULT 0,
    retry_after REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (state_type, state_key)
);

CREATE TABLE IF NOT EXISTS competitions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    flag_prefix TEXT NOT NULL DEFAULT '',
    auto_writeup INTEGER NOT NULL DEFAULT 1,
    auto_cleanup_container INTEGER NOT NULL DEFAULT 1,
    archived_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS challenges (
    id TEXT PRIMARY KEY,
    competition_id TEXT NOT NULL REFERENCES competitions(id) ON DELETE CASCADE,
    project_id TEXT UNIQUE REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'misc',
    difficulty INTEGER NOT NULL DEFAULT 0,
    points INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    env_url TEXT NOT NULL DEFAULT '',
    goal_text TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 0,
    solved_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS challenge_flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    challenge_id TEXT NOT NULL REFERENCES challenges(id) ON DELETE CASCADE,
    flag TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT 'pending',
    source TEXT NOT NULL DEFAULT 'manual',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS challenge_writeups (
    challenge_id TEXT PRIMARY KEY REFERENCES challenges(id) ON DELETE CASCADE,
    markdown TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    generated_by TEXT NOT NULL DEFAULT 'llm',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS challenge_qa (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    challenge_id TEXT NOT NULL REFERENCES challenges(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_challenge_qa_challenge
    ON challenge_qa(challenge_id, id);

CREATE TABLE IF NOT EXISTS challenge_writeup_versions (
    challenge_id TEXT NOT NULL REFERENCES challenges(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK (mode IN ('submit', 'rookie')),
    markdown TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    generated_by TEXT NOT NULL DEFAULT 'fallback',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready',
    error TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (challenge_id, mode)
);

CREATE TABLE IF NOT EXISTS challenge_solve_evidence (
    challenge_id TEXT NOT NULL REFERENCES challenges(id) ON DELETE CASCADE,
    task_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (challenge_id, task_id)
);

CREATE TABLE IF NOT EXISTS challenge_writeup_assets (
    challenge_id TEXT NOT NULL REFERENCES challenges(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (challenge_id, filename)
);

CREATE TABLE IF NOT EXISTS challenge_attachments (
    id TEXT PRIMARY KEY,
    challenge_id TEXT NOT NULL REFERENCES challenges(id) ON DELETE CASCADE,
    project_id TEXT,
    filename TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS technique_cards (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    points TEXT NOT NULL,
    source_challenge_id TEXT REFERENCES challenges(id) ON DELETE SET NULL,
    source_challenge_key TEXT,
    source_title TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT 'llm',
    times_used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_technique_cards_category
    ON technique_cards(category, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_facts_project_id
    ON facts(project_id);
CREATE INDEX IF NOT EXISTS idx_intents_project_open
    ON intents(project_id, to_fact_id, worker);
CREATE INDEX IF NOT EXISTS idx_hints_project_created
    ON hints(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_events_project_kind_id
    ON events(project_id, kind, id);
CREATE INDEX IF NOT EXISTS idx_events_created_at
    ON events(created_at);
CREATE INDEX IF NOT EXISTS idx_challenges_competition_id
    ON challenges(competition_id);
CREATE INDEX IF NOT EXISTS idx_challenge_flags_lookup
    ON challenge_flags(challenge_id, result, id);
CREATE INDEX IF NOT EXISTS idx_challenge_attachments_challenge_id
    ON challenge_attachments(challenge_id);
"""

# Seed rows for the config center. These mirror dispatch.example.yaml so a fresh
# install boots with the same defaults the YAML workflow used to provide.
_DEFAULT_RUNTIME_JSON = (
    '{"max_workers": 5, "max_running_projects": 3, "max_project_workers": 2, '
    '"interval": 3, "healthcheck_timeout": 15, "worker_healthcheck": "startup_only", '
    '"execution": "container", "prompt_group": "default"}'
)
_DEFAULT_TASKS_JSON = (
    '{"bootstrap": {"timeout": 300, "conclude_timeout": 90}, '
    '"reason": {"timeout": 300, "max_intents": 3}, '
    '"explore": {"timeout": 600, "conclude_timeout": 120}}'
)
_DEFAULT_CONTAINER_JSON = (
    '{"image": "ghcr.io/oritera/zorvyn-worker-container:latest", '
    '"network_mode": "host", "completed_action": "stop", "cap_add": []}'
)

SCHEMA += f"""
INSERT OR IGNORE INTO counters (name, value) VALUES ('worker', 0);
INSERT OR IGNORE INTO counters (name, value) VALUES ('competition', 0);
INSERT OR IGNORE INTO counters (name, value) VALUES ('challenge', 0);
INSERT OR IGNORE INTO counters (name, value) VALUES ('attachment', 0);
INSERT OR IGNORE INTO counters (name, value) VALUES ('technique', 0);
INSERT OR IGNORE INTO app_config (
    id, runtime_json, tasks_json, container_json, local_json, common_env_json, config_version, updated_at
) VALUES (
    1, '{_DEFAULT_RUNTIME_JSON}', '{_DEFAULT_TASKS_JSON}', '{_DEFAULT_CONTAINER_JSON}',
    NULL, '{{}}', 1, '1970-01-01T00:00:00Z'
);
"""


def configure(path: Path) -> None:
    global _db_path
    if _db_path is not None:
        return
    _db_path = path
    _db_path.parent.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        # auto_vacuum=INCREMENTAL 必须在库非空之前设置——已有数据的库改它要 VACUUM
        # 全量重建。app.py 的 _prune_events 依赖它让 incremental_vacuum 真正把空闲
        # 页归还 OS；不设的话那条 pragma 是 no-op，DB 文件只涨不缩（旧库若已为
        # NONE，保持现状也无害：空闲页仍会被内部复用，只是不还给 OS）。
        if conn.execute("PRAGMA auto_vacuum").fetchone()[0] == 0:
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
            # 空库：设置立即生效；非空旧库：PRAGMA 被忽略（SQLite 语义），
            # 由下面 VACUUM 兜底启用一次——只发生在这一个启动时刻。
            conn.execute("VACUUM")
        conn.executescript(SCHEMA)
        _ensure_project_columns(conn)
        _ensure_worker_columns(conn)
        _ensure_settings_columns(conn)
        _ensure_app_config_columns(conn)
        _ensure_platform_columns(conn)
        _ensure_technique_columns(conn)
        _migrate_writeup_versions(conn)
        conn.execute("""UPDATE challenge_writeup_versions SET status='error',
            error='服务重启中断了生成，请重新生成。' WHERE status='generating'""")


def _migrate_writeup_versions(conn: sqlite3.Connection) -> None:
    # The legacy table becomes a projection of the latest generated version.
    # Never re-import that projection as rookie after a submit-only generation.
    conn.execute("""
        INSERT INTO challenge_writeup_versions
            (challenge_id, mode, markdown, model, generated_by, created_at, updated_at)
        SELECT w.challenge_id, 'rookie', w.markdown, w.model, w.generated_by,
               w.created_at, w.updated_at
        FROM challenge_writeups w
        WHERE NOT EXISTS (
            SELECT 1 FROM challenge_writeup_versions v WHERE v.challenge_id = w.challenge_id
        )
    """)


def current_db_path() -> Path:
    assert _db_path is not None, "call configure() first"
    return _db_path


def attachments_root() -> Path:
    """Attachments live next to the database file so tests and production share one rule."""
    return current_db_path().parent / "attachments"


def attachments_dir_for(project_id: str) -> Path:
    # Per-project directory: the dispatcher bind-mounts this exact folder into the
    # worker container, so files uploaded later still show up live inside it.
    return attachments_root() / project_id


def _ensure_app_config_columns(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(app_config)")}
    if "dispatch_last_poll_at" not in columns:
        conn.execute("ALTER TABLE app_config ADD COLUMN dispatch_last_poll_at TEXT")


def _ensure_platform_columns(conn: sqlite3.Connection) -> None:
    """CTFd/GZCTF 绑定存赛事上，导入的题记远端 id 供 flag 回传。"""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(competitions)")}
    for name, ddl in (
        ("platform_type", "TEXT NOT NULL DEFAULT 'none'"),
        ("platform_url", "TEXT NOT NULL DEFAULT ''"),
        ("platform_token", "TEXT NOT NULL DEFAULT ''"),
        ("platform_auto_submit", "INTEGER NOT NULL DEFAULT 0"),
        ("platform_auto_sync_minutes", "INTEGER NOT NULL DEFAULT 0"),
        ("platform_last_sync_at", "TEXT"),
        ("flag_prefix", "TEXT NOT NULL DEFAULT ''"),
        ("auto_writeup", "INTEGER NOT NULL DEFAULT 1"),
        ("auto_cleanup_container", "INTEGER NOT NULL DEFAULT 1"),
        ("archived_at", "TEXT"),
    ):
        if name not in columns:
            conn.execute(f"ALTER TABLE competitions ADD COLUMN {name} {ddl}")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(challenges)")}
    if "platform_remote_id" not in columns:
        # CTFd 是数字 id，GZCTF 是 GUID 字符串——统一按 TEXT 存。
        conn.execute("ALTER TABLE challenges ADD COLUMN platform_remote_id TEXT")
    if "priority" not in columns:
        conn.execute("ALTER TABLE challenges ADD COLUMN priority INTEGER NOT NULL DEFAULT 0")


def _ensure_technique_columns(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(technique_cards)")}
    if "source_challenge_key" not in columns:
        conn.execute("ALTER TABLE technique_cards ADD COLUMN source_challenge_key TEXT")
    conn.execute(
        """
        UPDATE technique_cards
        SET source_challenge_key = source_challenge_id
        WHERE origin = 'failure'
          AND source_challenge_key IS NULL
          AND source_challenge_id IS NOT NULL
          AND id = (
              SELECT MIN(existing.id) FROM technique_cards AS existing
              WHERE existing.origin = 'failure'
                AND existing.source_challenge_id = technique_cards.source_challenge_id
          )
        """
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_technique_failure_challenge_key
        ON technique_cards(source_challenge_key)
        WHERE origin = 'failure' AND source_challenge_key IS NOT NULL
        """
    )


def _ensure_project_columns(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(projects)")}
    if "bootstrap_enabled" not in columns:
        conn.execute("ALTER TABLE projects ADD COLUMN bootstrap_enabled INTEGER NOT NULL DEFAULT 1")
        if "bootstrap_mode" in columns:
            conn.execute(
                "UPDATE projects SET bootstrap_enabled = CASE WHEN bootstrap_mode = 'disabled' THEN 0 ELSE 1 END"
            )
    # M6 分类智能路由：建题时把 CTF category 冗余一份到 project 上，
    # dispatcher 的 /projects、/projects/{id}、export 因此天然带出分类。
    if "category" not in columns:
        conn.execute("ALTER TABLE projects ADD COLUMN category TEXT")
    if "priority" not in columns:
        conn.execute("ALTER TABLE projects ADD COLUMN priority INTEGER NOT NULL DEFAULT 0")
    if "plan_todo_json" not in columns:
        conn.execute("ALTER TABLE projects ADD COLUMN plan_todo_json TEXT")
    intent_columns = {row["name"] for row in conn.execute("PRAGMA table_info(intents)")}
    if "terminal_reason" not in intent_columns:
        conn.execute("ALTER TABLE intents ADD COLUMN terminal_reason TEXT")
    # 存量行没有建题事务那条冗余写入（challenges.project_id UNIQUE，子查询至多一行）。
    # 幂等自愈：v0.4 之前的老库即便已带上 category 列（列存在时不走上面的分支），
    # NULL 行也在每次启动时被回填；补齐后此语句空跑，代价一条无匹配查询。
    # 纯 agent 项目（无 challenge）保持 NULL，属设计内。
    conn.execute(
        """
        UPDATE projects SET category = (
            SELECT c.category FROM challenges c WHERE c.project_id = projects.id
        )
        WHERE category IS NULL AND id IN (SELECT project_id FROM challenges)
        """
    )


def _ensure_worker_columns(conn: sqlite3.Connection) -> None:
    # worker 技能标签：空数组 = 万能 worker。
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(worker_configs)")}
    if "categories" not in columns:
        conn.execute("ALTER TABLE worker_configs ADD COLUMN categories TEXT NOT NULL DEFAULT '[]'")


def _ensure_settings_columns(conn: sqlite3.Connection) -> None:
    # M7：停滞检测 + 通知的可调配置与游标，单行表 JSON 扩展字段。
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(settings)")}
    if "config_json" not in columns:
        conn.execute("ALTER TABLE settings ADD COLUMN config_json TEXT")


@contextmanager
def get_conn() -> Generator[sqlite3.Connection, None, None]:
    assert _db_path is not None
    # timeout=15.0 确保建连首条 PRAGMA 也享有 15s 等锁预算（非默认 5s）；
    # journal_mode=WAL 已持久化在库头并于 configure() 一次性启用。
    conn = sqlite3.connect(str(_db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
