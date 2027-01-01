"""Runs due jobs from Postgres. If the process dies, the job's lease runs out and it is taken again.

So a handler can run twice and must give the same result both times. There are two kinds of jobs:
- "event": one for each event of the City. It saves what the event says and wakes the case.
- "case": one for each case, used again and again. It calls decisions.advance() and sleeps until the next look.
"""

import asyncio
import hashlib
import json
import logging
import os
import time
from collections import defaultdict

import httpx

from .api.events import Event, save
from .city_client import CityError, city
from .config import settings
from .db import execute, pool
from .domain import rules
from .domain.cases import add_step, save_evidence, statement, taka, take_result, wake
from .domain.decisions import NotYet, advance, download, receive_message
from .llm.router import check_keys
from .logging_utils import log

WORKERS = 6
JOB_SECONDS = 50  # less than the 60-second lease, so the same job never runs twice at once
AFTER_FAILURE = 8  # seconds until a case is looked at again

_one_at_a_time: dict[int | str, asyncio.Lock] = defaultdict(asyncio.Lock)  # for each case, and for the rule changes of each run
_recovery_started = False
_background: set[asyncio.Task] = set()  # asyncio itself keeps no strong reference to a task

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
# running: if something woke the case during the work, the job is queued again already and must stay so.
FINISH = """
WITH job AS (
    UPDATE jobs SET status = %(status)s, last_error = %(error)s, lease_until = NULL, updated_at = now(),
                    due_at = COALESCE(now() + make_interval(secs => %(wait)s), due_at)
    WHERE id = %(id)s AND attempts = %(attempts)s AND status = 'running'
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
    await execute("UPDATE runs SET status = 'ended', updated_at = now() WHERE run_key = %(run_key)s", event)
    await wake_open_cases(event["run_key"])


async def wake_open_cases(run_key: str) -> None:
    await wake(*(c["id"] for c in await execute("SELECT id FROM cases WHERE run_key = %s AND status = 'open'", [run_key])))


async def on_action_result(event: dict) -> None:
    case_id = await take_result(event["run_key"], event["payload"]["action_id"], event["payload"]["result"], event["city_time"])
    if case_id is None:
        raise NotYet  # the result was faster than the answer to our request
    await wake(case_id)


async def on_caller_update(event: dict) -> None:
    update = event["payload"]
    found = await execute("SELECT case_id, bank_id FROM case_messages WHERE run_key = %s AND message_id = %s", [event["run_key"], update["message_id"]])
    if not found or not found[0]["case_id"]:
        raise NotYet
    case_id, bank = found[0]["case_id"], found[0]["bank_id"]
    rows = statement(update["message_id"], update["info"], update)
    async with pool.connection() as conn, conn.transaction():
        await save_evidence(conn, event["run_key"], case_id, rows, event["city_time"])
    await add_step(event["run_key"], case_id, f"update:{event['n']}", "CALLER_UPDATE", "The caller sent what was missing",
                   "A file came with it." if update["attachments"] else "", at=event["city_time"], banks=[bank], bank=bank,
                   evidence=[r["evidence_id"] for r in rows])
    await wake(case_id)


async def on_transfer_seen(event: dict) -> None:
    seen = event["payload"]
    watch = await execute("SELECT case_id, bank_id FROM actions WHERE run_key = %s AND city_action_id = %s", [event["run_key"], seen["action_id"]])
    if not watch:
        raise NotYet
    transfer, bank = seen["transfer"], watch[0]["bank_id"]
    await add_step(event["run_key"], watch[0]["case_id"], f"seen:{transfer['ref']}", "TRANSFER_SEEN",
                   f"{taka(transfer['amount'])} {'left' if transfer['dir'] == 'OUT' else 'reached'} a watched account at {bank}", "", at=event["city_time"],
                   banks=[bank], bank=bank, evidence=[transfer["ref"]])
    await wake(watch[0]["case_id"])


async def on_freeze_lapsed(event: dict) -> None:
    lapsed = await execute("UPDATE freezes SET status = 'LAPSED', updated_at = now() WHERE run_key = %s AND freeze_id = %s RETURNING *",
                           [event["run_key"], event["payload"]["freeze_id"]])
    for freeze in lapsed:
        if freeze["case_id"]:
            await add_step(event["run_key"], freeze["case_id"], f"lapsed:{event['n']}", "FREEZE_LAPSED", f"The temporary freeze at {freeze['bank_id']} ended",
                           "Nobody could confirm it in time.", at=event["city_time"], banks=[freeze["bank_id"]], bank=freeze["bank_id"],
                           evidence=[freeze["freeze_id"]], result="lapsed")
            await wake(freeze["case_id"])


async def on_rule_change(event: dict) -> None:
    """The new document counts in this run only. Also freezes of closed cases must meet it."""
    change = event["payload"]
    attachment = change["document"].get("attachment")
    async with _one_at_a_time[event["run_key"]]:  # the second of two changes builds on the first
        await rules.apply_change(event["run_key"], change, await download(attachment) if attachment else None)
    await execute("UPDATE freezes SET status = 'UNDER_REVIEW', updated_at = now() WHERE run_key = %s AND freeze_id = ANY(%s) AND status <> 'UNDER_REVIEW'",
                  [event["run_key"], change["freezes_under_review"]])
    reviewed = await execute("SELECT DISTINCT case_id FROM freezes WHERE run_key = %s AND status = 'UNDER_REVIEW'", [event["run_key"]])
    await wake(*(f["case_id"] for f in reviewed))
    await wake_open_cases(event["run_key"])


HANDLERS = {
    "BANK_JOINED": on_bank_joined, "RUN_STARTED": on_run_started, "RUN_ENDED": on_run_ended, "MESSAGE": receive_message,
    "ACTION_RESULT": on_action_result, "CALLER_UPDATE": on_caller_update, "TRANSFER_SEEN": on_transfer_seen,
    "FREEZE_LAPSED": on_freeze_lapsed, "RULE_CHANGE": on_rule_change,
}


async def handle_event(job: dict) -> None:
    handler = HANDLERS.get(job["payload"]["kind"])
    if handler is None:
        log("event_without_handler", run=job["run_key"], kind=job["payload"]["kind"], n=job["payload"]["n"])
        return
    async with pool.connection() as conn:
        found = await conn.execute(
            "SELECT * FROM inbox_events WHERE run_key = %s AND n = %s", [job["run_key"], job["payload"]["n"]]
        )
        event = await found.fetchone()
    await handler(event)


async def finish(job: dict, status: str, error: str | None = None, wait: float | None = None) -> None:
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
    is_case = job["job_type"] == "case"
    try:
        if is_case:
            async with _one_at_a_time[job["case_id"]], asyncio.timeout(JOB_SECONDS):
                wait = await advance(job["case_id"])
            status = "done" if wait is None else "queued"
        elif job["attempts"] > job["max_attempts"]:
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
        if is_case:  # never given up while the run lasts
            status, wait = "queued", AFTER_FAILURE
        elif isinstance(problem, NotYet):
            status, wait = ("queued", 1) if job["attempts"] < job["max_attempts"] else ("dead", None)
        elif refused:  # the City would give the same answer again
            status = "failed"
        elif job["attempts"] >= job["max_attempts"]:
            status = "dead"
        else:
            status, wait = "queued", min(2 ** job["attempts"], 30)
        if not isinstance(problem, NotYet) or status == "dead":  # waiting a moment is normal
            log("job_problem", level=logging.WARNING, exc_info=True, job=job["id"], error=error)
    await finish(job, status, error, wait)
    log("job_finished", run=job["run_key"], job=job["id"], kind=job["payload"].get("kind") or f"case {job['case_id']}", status=status,
        attempt=job["attempts"], ms=round((time.perf_counter() - started) * 1000))
    return True


async def recover() -> None:
    """After a restart: fetch the events we missed, set the clock, and look at every open case again.

    Jobs that were running are taken again by CLAIM, and advance() looks up or repeats requests without an answer.
    """
    newest = await execute("SELECT DISTINCT ON (city_run_id) * FROM runs WHERE source_id = %s ORDER BY city_run_id, epoch DESC", [settings.source_id])
    for run in newest:
        if run["status"] == "ended":
            continue
        path = f"/runs/{run['city_run_id']}"
        try:
            there = (await city.request("GET", path)).json()
            inbox = (await city.request("GET", f"{path}/inbox", params={"after": 0})).json()["events"]
        except CityError as problem:
            if problem.status == 404:  # the Runner container is gone
                await on_run_ended(run)
                continue
            raise
        saved = {e["n"] for e in await execute("SELECT n FROM inbox_events WHERE run_key = %s", [run["run_key"]])}
        tokens = {e["bank"]: hashlib.sha256(e["token"].encode()).hexdigest() for e in inbox if e["kind"] == "BANK_JOINED"}
        if any(run["bank_tokens_meta"].get(bank, token) != token for bank, token in tokens.items()):
            await on_run_ended(run)  # a new container started again at R-1: all its events are new
            saved = set()
        elif there["status"] == "RUNNING":
            await execute("UPDATE runs SET clock_city_at = %s, clock_real_at = now() WHERE run_key = %s AND clock_city_at IS NOT NULL", [there["at"], run["run_key"]])
        missed = [e for e in inbox if e["n"] not in saved]
        for event in missed:
            await save(Event.model_validate(event), json.dumps(event))
        await wake_open_cases(run["run_key"])
        log("recovered", run=run["run_key"], count=len(missed), status=there["status"])


async def stay_awake(pause: float = 300) -> None:
    """Render's free plan stops a service that gets no request from outside for 15 minutes. One to our own public address counts."""
    async with httpx.AsyncClient(timeout=30) as web:
        while True:
            await asyncio.sleep(pause)
            try:
                log("stay_awake", status=(await web.get(f"{os.environ['RENDER_EXTERNAL_URL']}/health")).status_code)
            except httpx.HTTPError as problem:
                log("stay_awake", level=logging.WARNING, error=type(problem).__name__)


async def check_city() -> None:
    """Shows at start whether CITY_URL and CITY_KEY work. Otherwise a wrong key would show only when the judges' run begins."""
    try:
        status = (await city.request("GET", "/documents", params={"limit": 1})).status_code
    except CityError as problem:
        status = problem
    except httpx.HTTPError as problem:
        status = type(problem).__name__
    log("city_check", status=status)


async def work() -> None:
    global _recovery_started
    if not _recovery_started:  # main.py starts several workers. The first one recovers, the others work already
        _recovery_started = True
        if "RENDER_EXTERNAL_URL" in os.environ:  # set by Render itself
            _background.update(asyncio.create_task(check) for check in (stay_awake(), check_city(), check_keys()))
        for _ in range(5):
            try:
                await recover()
                break
            except Exception as problem:
                log("recovery_problem", level=logging.WARNING, exc_info=True, error=type(problem).__name__)
                await asyncio.sleep(5)
    while True:
        try:
            if not await run_one_job():
                await asyncio.sleep(1)
        except Exception as problem:  # for example the database is away for a moment
            log("worker_problem", level=logging.WARNING, exc_info=True, error=type(problem).__name__)
            await asyncio.sleep(3)
