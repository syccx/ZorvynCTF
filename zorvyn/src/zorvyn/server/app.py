from contextlib import asynccontextmanager
import hmac
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from zorvyn import __version__
from zorvyn.server import db
from zorvyn.server.routers import (
    attachments,
    ctf,
    config,
    events,
    export,
    hints,
    importer,
    intents,
    knowledge,
    projects,
    qa,
    retry_state,
    settings,
    stats,
    system,
    traffic,
    workspace,
    writeup,
)

STATIC_DIR = Path(__file__).parent / "static"


EVENT_RETENTION_DAYS = 14
EVENT_PRUNE_INTERVAL_SECONDS = 6 * 3600
WATCHDOG_INTERVAL_SECONDS = 600  # M7：停滞扫描 + 通知推送的节奏


def _prune_events() -> None:
    """Delete events older than the retention window; returns rows removed."""
    import logging
    from datetime import datetime, timezone

    log = logging.getLogger("zorvyn.server.housekeeping")
    cutoff = datetime.fromtimestamp(
        datetime.now(timezone.utc).timestamp() - EVENT_RETENTION_DAYS * 86400,
        tz=timezone.utc,
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db.get_conn() as conn:
        deleted = conn.execute(
            "DELETE FROM events WHERE created_at < ?", (cutoff,)
        ).rowcount
        # auto_vacuum=INCREMENTAL: hand the freed pages back to the OS instead
        # of letting the file stay hollow after event churn.
        conn.execute("PRAGMA incremental_vacuum")
    if deleted:
        log.info("housekeeping pruned %s events older than %s", deleted, cutoff)


def _backup_database(keep: int = 7) -> None:
    """Create a daily online SQLite snapshot under <db_dir>/backups/ and keep the latest N."""
    import logging
    import sqlite3
    from datetime import datetime, timezone

    log = logging.getLogger("zorvyn.server.housekeeping")
    db_path = db._db_path or db.DEFAULT_DB
    if not db_path.exists():
        return
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    day_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
    target = backup_dir / f"zorvyn-{day_tag}.db"
    if not target.exists():
        tmp = backup_dir / f".zorvyn-{day_tag}.db.tmp"
        with db.get_conn() as src_conn:
            dst_conn = sqlite3.connect(str(tmp))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        tmp.replace(target)
        log.info("housekeeping created daily DB backup: %s", target)
    backups = sorted(backup_dir.glob("zorvyn-*.db"), reverse=True)
    for stale in backups[keep:]:
        try:
            stale.unlink()
        except OSError:
            pass


def _startup_housekeeping() -> None:
    """Trim the event log and ensure today's DB backup exists on boot."""
    import logging

    log = logging.getLogger("zorvyn.server.housekeeping")
    try:
        _prune_events()
        _backup_database()
    except Exception as exc:  # 清理失败不阻碍启动
        log.warning("startup housekeeping failed: %s", exc)


def _periodic_housekeeping(stop_event) -> None:
    """Prune events and rotate daily backups so multi-day sessions stay healthy."""
    import logging
    import threading

    log = logging.getLogger("zorvyn.server.housekeeping")

    def loop() -> None:
        while not stop_event.wait(EVENT_PRUNE_INTERVAL_SECONDS):
            try:
                _prune_events()
                _backup_database()
            except Exception as exc:
                log.warning("periodic housekeeping failed: %s", exc)

    threading.Thread(target=loop, name="events-pruner", daemon=True).start()


def _run_watchdog_sweep() -> None:
    """One stagnation scan + notification sweep. All failures are logged, never raised."""
    import logging

    from zorvyn.server import notify, stagnation

    log = logging.getLogger("zorvyn.server.watchdog")
    # 停滞扫描的写入（project.stagnant + hint）与通知发送必须各自独立短事务：
    # notify.sweep_and_notify_detached() 仅在读写游标时短暂开库，发送 HTTP 期间零持锁。
    with db.get_conn() as conn:
        settings = stagnation.StagnationSettings.from_config_row(
            conn.execute("SELECT config_json FROM settings WHERE rowid = 1").fetchone()
        )
        stagnant = stagnation.handle_stagnant_projects(conn, settings)
        for entry in stagnant:
            log.warning(
                "stagnant project detected project=%s minutes_idle=%s",
                entry["project_id"],
                entry["minutes_idle"],
            )
        budget_paused = stagnation.handle_budget_limits(conn, settings)
        for entry in budget_paused:
            log.warning(
                "budget limit paused project=%s reason=%s cost=%s intents=%s",
                entry["project_id"],
                entry["reason"],
                entry["cost_usd"],
                entry["intent_count"],
            )
        # worker 连续失败告警（同事务写入 worker.failing，通知走下一轮 sweep）
        failing = stagnation.find_failing_workers(conn)
        for entry in failing:
            from zorvyn.server.services import record_event

            record_event(conn, "worker.failing", project_id=entry["project_id"], payload=entry)
            log.error(
                "worker failing streak worker=%s outcomes=%s",
                entry["worker"],
                entry["outcomes"],
            )
        if failing:
            conn.commit()
    notify.sweep_and_notify_detached()


def _periodic_watchdog(stop_event) -> None:
    """M7 无人值守：每 10 分钟扫描停滞项目（告警 + 注入换思路 Hint）并推送通知。"""
    import threading

    def loop() -> None:
        while not stop_event.wait(WATCHDOG_INTERVAL_SECONDS):
            try:
                _run_watchdog_sweep()
            except Exception as exc:
                import logging

                logging.getLogger("zorvyn.server.watchdog").warning("watchdog sweep failed: %s", exc)

    threading.Thread(target=loop, name="stagnation-watchdog", daemon=True).start()


def _periodic_platform_sync(stop_event) -> None:
    """定时检查开启了自动增量拉题的赛事，每 60 秒轮询一次到期赛事。"""
    import logging
    import threading

    def loop() -> None:
        while not stop_event.wait(60):
            try:
                from zorvyn.server.routers.importer import run_scheduled_platform_syncs

                run_scheduled_platform_syncs()
            except Exception as exc:  # noqa: BLE001
                logging.getLogger("zorvyn.server.importer").warning(
                    "periodic platform sync failed: %s", exc
                )

    threading.Thread(target=loop, name="platform-auto-sync", daemon=True).start()


def _periodic_flag_autosubmit(stop_event) -> None:
    """每 10 秒扫描开启了自动回传的未解题目，发现 Agent 产出候选 Flag 立即自动提交判题。"""
    import logging
    import threading

    def loop() -> None:
        while not stop_event.wait(10):
            try:
                from zorvyn.server.routers.ctf import sweep_auto_submit_candidates, sweep_ctfplus_runtimes

                sweep_ctfplus_runtimes()
                sweep_auto_submit_candidates()
            except Exception as exc:  # noqa: BLE001
                logging.getLogger("zorvyn.server.ctf").warning(
                    "flag autosubmit sweep failed: %s", exc
                )

    threading.Thread(target=loop, name="flag-autosubmit", daemon=True).start()


@asynccontextmanager
async def lifespan(app: FastAPI):
    import threading

    db.configure(db.DEFAULT_DB)
    stop_event = threading.Event()
    _startup_housekeeping()
    _periodic_housekeeping(stop_event)
    _periodic_watchdog(stop_event)
    _periodic_platform_sync(stop_event)
    _periodic_flag_autosubmit(stop_event)
    _kb_warmup()
    try:
        yield
    finally:
        stop_event.set()


def _kb_warmup() -> None:
    """P4：后台预热 KB 索引，比赛开场第一个 /kb/* 请求不吃 13s 构建延迟。
    KB 缺席时 warmup 内部直接返回；ZORVYN_KB_WARMUP=0 关闭（测试）。"""
    import os
    import threading

    if os.environ.get("ZORVYN_KB_WARMUP") == "0":
        return

    def run() -> None:
        from zorvyn.server import kb_bridge

        kb_bridge.warmup()

    threading.Thread(target=run, name="kb-warmup", daemon=True).start()


app = FastAPI(
    title="Zorvyn CTF 操作台",
    description="Fact-graph based collaborative exploration protocol",
    version=__version__,
    lifespan=lifespan,
)

_AUTH_COOKIE = "zorvyn_token"
_AUTH_EXEMPT_PATHS = frozenset({"/auth/status", "/auth/login", "/auth/logout"})


def _configured_access_token() -> str:
    return os.environ.get("ZORVYN_ACCESS_TOKEN", "").strip()


def _is_request_authorized(request: Request, expected: str) -> bool:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
        if candidate and hmac.compare_digest(candidate, expected):
            return True
    header_token = request.headers.get("x-zorvyn-token", "").strip()
    if header_token and hmac.compare_digest(header_token, expected):
        return True
    cookie_token = (request.cookies.get(_AUTH_COOKIE) or "").strip()
    if cookie_token and hmac.compare_digest(cookie_token, expected):
        return True
    return False


@app.middleware("http")
async def _access_token_guard(request: Request, call_next):
    expected = _configured_access_token()
    if not expected:
        return await call_next(request)
    path = request.url.path
    if path in _AUTH_EXEMPT_PATHS or path.startswith("/static/"):
        return await call_next(request)
    if _is_request_authorized(request, expected):
        return await call_next(request)
    return JSONResponse({"detail": "Unauthorized"}, status_code=401)


class AuthLoginRequest(BaseModel):
    token: str


@app.get("/auth/status")
def auth_status(request: Request):
    expected = _configured_access_token()
    if not expected:
        return {"auth_required": False, "authenticated": True}
    return {
        "auth_required": True,
        "authenticated": _is_request_authorized(request, expected),
    }


@app.post("/auth/login")
def auth_login(body: AuthLoginRequest):
    expected = _configured_access_token()
    if not expected:
        return {"ok": True, "auth_required": False}
    if not hmac.compare_digest(body.token.strip(), expected):
        raise HTTPException(401, "Invalid access token")
    resp = JSONResponse({"ok": True, "auth_required": True})
    resp.set_cookie(
        key=_AUTH_COOKIE,
        value=expected,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return resp


@app.post("/auth/logout")
def auth_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(key=_AUTH_COOKIE, path="/")
    return resp

app.include_router(settings.router)
app.include_router(projects.router)
app.include_router(retry_state.router)
app.include_router(hints.router)
app.include_router(intents.router)
app.include_router(export.router)
app.include_router(config.router)
app.include_router(events.router)
app.include_router(ctf.router)
app.include_router(attachments.router)
app.include_router(importer.router)
app.include_router(stats.router)
app.include_router(writeup.router)
app.include_router(knowledge.router)
app.include_router(qa.router)
app.include_router(workspace.router)
app.include_router(system.router)
app.include_router(traffic.router)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
