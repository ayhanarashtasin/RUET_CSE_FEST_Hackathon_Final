"""Golden Hour: one process with the event route and the background workers."""

import asyncio
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, HTTPException

from . import db, worker
from .api import events
from .config import settings
from .logging_utils import log, setup_logging

setup_logging()


@asynccontextmanager
async def lifespan(_: FastAPI):
    log("startup", db=settings.db_label, source=settings.source_label)
    await db.start()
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


@app.head("/health", include_in_schema=False)  # UptimeRobot's free checks use HEAD
@app.get("/health")
async def health() -> dict[str, str]:
    try:
        async with db.pool.connection() as conn:
            await conn.execute("SELECT 1")
    except psycopg.Error:
        raise HTTPException(503, "The database does not answer.") from None
    return {"status": "ok", "database": "ok"}
