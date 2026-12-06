"""FastAPI application entry point."""
import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import engine, telemetry
from .config import settings
from .db import Base, SessionLocal, engine as db_engine
from .routers import assets, auth, backtests, incidents, ingest, oncall, stats

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("opspulse")


async def _housekeeping():
    """Escalate unacknowledged incidents and prune old readings."""
    ticks = 0
    while True:
        await asyncio.sleep(15)
        ticks += 1
        if settings.demo_mode:
            from . import demo
            if not demo.READY.is_set():
                continue  # backfill sets its own escalation times
        try:
            with SessionLocal() as db:
                n = await asyncio.to_thread(engine.escalate_overdue, db)
                if n:
                    log.info("escalated %d incident(s)", n)
                if ticks % 20 == 0:
                    await asyncio.to_thread(engine.prune, db)
        except Exception:
            log.exception("housekeeping failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.demo_mode:
        from . import demo
        demo.restore_seed()  # baked demo history, if any (before the first connection)
    Base.metadata.create_all(db_engine)
    tasks = [asyncio.create_task(_housekeeping())]
    if settings.demo_mode:
        from . import demo
        demo.start()
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="OpsPulse", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                   allow_methods=["*"], allow_headers=["*"])
for r in (auth.router, ingest.router, assets.router, incidents.router, oncall.router, stats.router, backtests.router):
    app.include_router(r)


@app.middleware("http")
async def measure(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if path and path.startswith("/api"):  # route template, e.g. /api/incidents/{incident_id}
        telemetry.HTTP_SECONDS.labels(request.method, path, str(response.status_code)).observe(time.perf_counter() - start)
    return response


@app.get("/api/health")
def health():
    with SessionLocal() as db:
        open_incidents = engine.open_incident_count(db)
    return {"ok": True, "demo": settings.demo_mode, "open_incidents": open_incidents}


@app.get("/metrics", include_in_schema=False)
def metrics():
    with SessionLocal() as db:
        telemetry.OPEN_INCIDENTS.set(engine.open_incident_count(db))
    return Response(generate_latest(telemetry.REGISTRY), media_type=CONTENT_TYPE_LATEST)


# Single-container deployment: serve the built React app for every non-API path.
if (settings.static_dir / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=settings.static_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        file = (settings.static_dir / path).resolve()
        if path and file.is_file() and settings.static_dir.resolve() in file.parents:
            return FileResponse(file)
        return FileResponse(settings.static_dir / "index.html")
