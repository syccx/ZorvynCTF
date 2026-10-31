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


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.configure(db.DEFAULT_DB)
    _startup_housekeeping()
    _periodic_housekeeping()
    yield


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
app.include_router(qa.router)
app.include_router(system.router)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
