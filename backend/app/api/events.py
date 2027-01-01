"""POST /events: check the key, save the event with its job, answer 200. The worker does the rest."""

import hashlib
import hmac
import time

from fastapi import APIRouter, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from ..config import settings
from ..db import pool
from ..logging_utils import log

router = APIRouter()

EXPECTED = f"Bearer {settings.city_key.get_secret_value()}".encode()
PRIORITY = {"BANK_JOINED": 0, "RUN_STARTED": 1, "RUN_ENDED": 1}  # everything else: 100

NEWEST_RUN = """
SELECT epoch, status, bank_tokens_meta,
       EXISTS (SELECT 1 FROM inbox_events i WHERE i.run_key = runs.run_key AND i.n = %(n)s) AS has_n
FROM runs WHERE source_id = %(source_id)s AND city_run_id = %(run_id)s
ORDER BY epoch DESC LIMIT 1
"""
SAVE_RUN = """
INSERT INTO runs (run_key, source_id, city_run_id, epoch, city_url, bank_tokens_meta, last_n)
VALUES (%(run_key)s, %(source_id)s, %(run_id)s, %(epoch)s, %(city_url)s, %(token_meta)s, %(n)s)
ON CONFLICT (run_key) DO UPDATE SET
    bank_tokens_meta = runs.bank_tokens_meta || EXCLUDED.bank_tokens_meta,
    last_n = GREATEST(runs.last_n, EXCLUDED.last_n),
    updated_at = now()
"""
# The job exists only if the event is new, so a repeated event is handled once.
SAVE_EVENT = """
WITH event AS (
    INSERT INTO inbox_events (run_key, n, kind, city_time, payload)
    VALUES (%(run_key)s, %(n)s, %(kind)s, %(at)s, %(body)s)
    ON CONFLICT (run_key, n) DO NOTHING
    RETURNING run_key, n, kind)
INSERT INTO jobs (run_key, job_type, dedupe_key, priority, payload)
SELECT run_key, 'event', run_key || ':event:' || n, %(priority)s, jsonb_build_object('n', n, 'kind', kind)
FROM event
"""


class Event(BaseModel):
    """The fields needed to save an event. The whole body is saved unchanged next to them."""

    run_id: str
    n: int
    kind: str
    at: str
    bank: str | None = None
    token: str | None = None


def pick_epoch(newest: dict | None, event: Event, token_meta: dict) -> int:
    """STACK.md §4: a new Runner container starts again at R-1, and only its bank tokens show that."""
    if newest is None:
        return 1
    if event.kind == "BANK_JOINED":
        known = newest["bank_tokens_meta"].get(event.bank)
        if known:
            same_run = known == token_meta[event.bank]
        else:
            same_run = newest["status"] == "joining" and not newest["has_n"]
        if not same_run:
            return newest["epoch"] + 1
    return newest["epoch"]


async def save(event: Event, body: str) -> tuple[str, bool]:
    """One short transaction. Returns the run_key and whether the event was new."""
    token_meta = {event.bank: hashlib.sha256(event.token.encode()).hexdigest()} if event.token else {}
    values = {
        **event.model_dump(exclude={"bank", "token"}),
        "source_id": settings.source_id,
        "city_url": settings.city_url,
        "token_meta": Jsonb(token_meta),
        "priority": PRIORITY.get(event.kind, 100),
        "body": body,
    }
    # Five banks join at the same moment and wait for one lock. The pipeline sends the statements in two
    # groups, so each bank holds it for one round trip. conn.transaction() would add three more here.
    # After an error the connection's own exit rolls back.
    async with pool.connection() as conn, conn.pipeline():
        await conn.execute("BEGIN")
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%(source_id)s || ':' || %(run_id)s))", values)
        newest = await (await conn.execute(NEWEST_RUN, values)).fetchone()
        values["epoch"] = pick_epoch(newest, event, token_meta)
        values["run_key"] = f"{settings.source_id}:{event.run_id}:e{values['epoch']}"
        await conn.execute(SAVE_RUN, values)
        saved = await conn.execute(SAVE_EVENT, values)
        await conn.execute("COMMIT")
    return values["run_key"], saved.rowcount == 1


@router.post("/events")
async def receive_event(request: Request) -> dict[str, bool]:
    started = time.perf_counter()
    if not hmac.compare_digest(request.headers.get("authorization", "").encode(), EXPECTED):
        raise HTTPException(401)
    body = await request.body()
    try:
        event = Event.model_validate_json(body)
    except ValidationError:
        raise HTTPException(400, "This is not a Byte City event.") from None
    if event.kind == "CONNECTION_CHECK":
        log("connection_check")
        return {"ok": True}
    # If saving fails, the answer is a 500 and the City sends the event again.
    run_key, new = await save(event, body.decode())
    log("event_saved", run=run_key, n=event.n, kind=event.kind, bank=event.bank or "-", duplicate=not new,
        ms=round((time.perf_counter() - started) * 1000))
    return {"ok": True}
