"""Golden Hour: one process with the event route and the background workers."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler

from . import db, worker
from .api import admin, auth, events, portal
from .config import settings
from .logging_utils import log, setup_logging

setup_logging()


@asynccontextmanager
async def lifespan(_: FastAPI):
    log("startup", db=settings.db_label, source=settings.source_label)
    await db.start()
    await auth.seed()
    workers = [asyncio.create_task(worker.work()) for _ in range(worker.WORKERS)]
    yield
    for task in workers:
        task.cancel()
    await asyncio.gather(*workers, return_exceptions=True)
    await worker.city.close()
    await db.pool.close()


# redirect_slashes=False: the City counts a redirect as no answer.
app = FastAPI(title="Golden Hour", lifespan=lifespan, redirect_slashes=False)
app.include_router(events.router)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(portal.router)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # FastAPI's default validation response can echo an invalid password.
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Check the submitted fields."}, status_code=422)
    return await request_validation_exception_handler(request, exc)


@app.head("/health", include_in_schema=False)  # UptimeRobot's free checks use HEAD
@app.get("/health")
async def health() -> dict[str, str]:
    try:
        async with db.pool.connection() as conn:
            await conn.execute("SELECT 1")
    except psycopg.Error:
        raise HTTPException(503, "The database does not answer.") from None
    return {"status": "ok", "database": "ok"}


dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if (dist / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(dist / "index.html", headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": (
                "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                "object-src 'none'; form-action 'self'"
            ),
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        })
