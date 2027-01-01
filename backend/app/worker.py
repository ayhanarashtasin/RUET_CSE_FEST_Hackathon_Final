"""Runs due jobs from Postgres. If the process dies, the job's lease runs out and it is taken again.

So a handler can run twice and must give the same result both times.
"""

import asyncio
import logging
import time

from .city_client import CityClient, CityError
from .config import settings
from .db import pool
from .logging_utils import log

WORKERS = 4
JOB_SECONDS = 50  # less than the 60-second lease, so the same job never runs twice at once

city = CityClient()

# From ARCHITECTURE.md, "Which jobs a worker may take".
CLAIM = """
UPDATE jobs SET status='running', attempts=attempts+1, lease_until=now()+interval '60 seconds'
WHERE id = (
  SELECT id FROM jobs
  WHERE starts_with(run_key, %(source_id)s || ':')
    AND due_at <= now()
    AND (status='queued' OR (status='running' AND lease_until < now()))
  ORDER BY priority, due_at
  LIMIT 1
  FOR UPDATE SKIP LOCKED)
RETURNING *;
"""
# attempts: a worker that lost its lease must not overwrite the one that has the job now.
FINISH = """
WITH job AS (
    UPDATE jobs SET status = %(status)s, last_error = %(error)s, lease_until = NULL, updated_at = now(),
                    due_at = COALESCE(now() + make_interval(secs => %(wait)s), due_at)
    WHERE id = %(id)s AND attempts = %(attempts)s
    RETURNING run_key, payload)
UPDATE inbox_events SET status = CASE WHEN %(status)s = 'dead' THEN 'failed' ELSE %(status)s END
FROM job WHERE inbox_events.run_key = job.run_key AND inbox_events.n = (job.payload->>'n')::int
"""


async def on_bank_joined(event: dict) -> None:
    joined = event["payload"]
    await city.connect_bank(joined["run_id"], joined["bank"], joined["token"])
    async with pool.connection() as conn:
        await conn.execute(
            """UPDATE runs SET connected_banks = connected_banks || to_jsonb(%(bank)s::text), updated_at = now()
               WHERE run_key = %(run_key)s AND NOT connected_banks ? %(bank)s""",
            {"bank": joined["bank"], "run_key": event["run_key"]},
        )


async def on_run_started(event: dict) -> None:
    started = event["payload"]
    async with pool.connection() as conn:
        await conn.execute(
            """UPDATE runs SET status = CASE status WHEN 'joining' THEN 'running' ELSE status END,
                   starts_at = %(starts_at)s, ends_at = %(ends_at)s, seconds_per_minute = %(seconds_per_minute)s,
                   clock_city_at = %(city_time)s, clock_real_at = %(received_at)s, updated_at = now()
               WHERE run_key = %(run_key)s""",
            {**started, **event},
        )


async def on_run_ended(event: dict) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE runs SET status = 'ended', updated_at = now() WHERE run_key = %(run_key)s", event
        )


HANDLERS = {"BANK_JOINED": on_bank_joined, "RUN_STARTED": on_run_started, "RUN_ENDED": on_run_ended}


async def handle_event(job: dict) -> None:
    handler = HANDLERS.get(job["payload"]["kind"])
    if handler is None:
        log("event_has_no_handler_yet", run=job["run_key"], kind=job["payload"]["kind"], n=job["payload"]["n"])
        return
    async with pool.connection() as conn:
        found = await conn.execute(
            "SELECT * FROM inbox_events WHERE run_key = %s AND n = %s", [job["run_key"], job["payload"]["n"]]
        )
        event = await found.fetchone()
    await handler(event)


async def finish(job: dict, status: str, error: str | None = None, wait: int | None = None) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            FINISH, {"status": status, "error": error, "wait": wait, "id": job["id"], "attempts": job["attempts"]}
        )


async def run_one_job() -> bool:
    """Take the next due job and run it. False if none is due."""
    async with pool.connection() as conn:
        job = await (await conn.execute(CLAIM, {"source_id": settings.source_id})).fetchone()
    if job is None:
        return False
    started = time.perf_counter()
    status, error, wait = "done", None, None
    try:
        if job["attempts"] > job["max_attempts"]:
            status, error = "dead", "lease ran out every time"
        else:
            async with asyncio.timeout(JOB_SECONDS):
                await handle_event(job)
    except asyncio.CancelledError:  # the server is stopping: free the job now, not after its lease
        await finish(job, "queued", "server stopped", 0)
        raise
    except Exception as problem:
        refused = isinstance(problem, CityError) and problem.status < 500 and problem.status != 429
        error = str(problem) if isinstance(problem, CityError) else type(problem).__name__
        if refused:  # the City would give the same answer again
            status = "failed"
        elif job["attempts"] >= job["max_attempts"]:
            status = "dead"
        else:
            status, wait = "queued", min(2 ** job["attempts"], 30)
        log("job_problem", level=logging.WARNING, exc_info=True, job=job["id"], error=error)
    await finish(job, status, error, wait)
    log("job_finished", run=job["run_key"], job=job["id"], kind=job["payload"].get("kind"), status=status,
        attempt=job["attempts"], ms=round((time.perf_counter() - started) * 1000))
    return True


async def work() -> None:
    while True:
        try:
            if not await run_one_job():
                await asyncio.sleep(1)
        except Exception as problem:  # for example the database is away for a moment
            log("worker_problem", level=logging.WARNING, exc_info=True, error=type(problem).__name__)
            await asyncio.sleep(3)
