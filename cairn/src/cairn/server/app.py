from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from cairn import __version__
from cairn.server import db
from cairn.server.routers import (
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
    settings,
    stats,
    system,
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

    log = logging.getLogger("cairn.server.housekeeping")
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


def _startup_housekeeping() -> None:
    """Trim the event log on boot: it grows unbounded while agents stream output."""
    import logging

    log = logging.getLogger("cairn.server.housekeeping")
    try:
        _prune_events()
    except Exception as exc:  # 清理失败不阻碍启动
        log.warning("startup housekeeping failed: %s", exc)


def _periodic_housekeeping() -> None:
    """Prune events every few hours so multi-day sessions don't grow the DB
    unbounded (startup-only pruning misses long-running processes)."""
    import logging
    import threading
    import time

    log = logging.getLogger("cairn.server.housekeeping")

    def loop() -> None:
        while True:
            time.sleep(EVENT_PRUNE_INTERVAL_SECONDS)
            try:
                _prune_events()
            except Exception as exc:
                log.warning("periodic housekeeping failed: %s", exc)

    threading.Thread(target=loop, name="events-pruner", daemon=True).start()


def _run_watchdog_sweep() -> None:
    """One stagnation scan + notification sweep. All failures are logged, never raised."""
    import logging

    from cairn.server import notify, stagnation

    log = logging.getLogger("cairn.server.watchdog")
    # 停滞扫描的写入（project.stagnant + hint）与通知发送必须各自独立短事务：
    # 若共用一个连接，发送 HTTP（每目标最长 5+15s）期间会一直握着未提交的写锁，
    # 活跃比赛时所有请求线程 busy_timeout 耗尽后全部 500 "database is locked"。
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
        # worker 连续失败告警（同事务写入 worker.failing，通知走下一轮 sweep）
        failing = stagnation.find_failing_workers(conn)
        for entry in failing:
            from cairn.server.services import record_event

            record_event(conn, "worker.failing", project_id=entry["project_id"], payload=entry)
            log.error(
                "worker failing streak worker=%s outcomes=%s",
                entry["worker"],
                entry["outcomes"],
            )
        if failing:
            conn.commit()
    with db.get_conn() as conn:
        notify.sweep_and_notify(conn)


def _periodic_watchdog() -> None:
    """M7 无人值守：每 10 分钟扫描停滞项目（告警 + 注入换思路 Hint）并推送通知。"""
    import threading
    import time

    def loop() -> None:
        while True:
            time.sleep(WATCHDOG_INTERVAL_SECONDS)
            try:
                _run_watchdog_sweep()
            except Exception as exc:
                import logging

                logging.getLogger("cairn.server.watchdog").warning("watchdog sweep failed: %s", exc)

    threading.Thread(target=loop, name="stagnation-watchdog", daemon=True).start()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.configure(db.DEFAULT_DB)
    _startup_housekeeping()
    _periodic_housekeeping()
    _periodic_watchdog()
    _kb_warmup()
    yield


def _kb_warmup() -> None:
    """P4：后台预热 KB 索引，比赛开场第一个 /kb/* 请求不吃 13s 构建延迟。
    KB 缺席时 warmup 内部直接返回；CAIRN_KB_WARMUP=0 关闭（测试）。"""
    import os
    import threading

    if os.environ.get("CAIRN_KB_WARMUP") == "0":
        return

    def run() -> None:
        from cairn.server import kb_bridge

        kb_bridge.warmup()

    threading.Thread(target=run, name="kb-warmup", daemon=True).start()


app = FastAPI(
    title="CairnCTF",
    description="Fact-graph based collaborative exploration protocol",
    version=__version__,
    lifespan=lifespan,
)

app.include_router(settings.router)
app.include_router(projects.router)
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
app.include_router(system.router)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
