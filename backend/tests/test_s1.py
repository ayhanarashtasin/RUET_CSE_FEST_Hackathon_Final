"""Self-check for slice S1. From backend/:  uv run python tests/test_s1.py

It uses the real dev database under a random SOURCE_LABEL and deletes its own rows at the end.
The City is a stand-in here, so a pass is NOT a Runner pass.
"""

import asyncio
import io
import logging
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
KEY = f"selftest-{uuid.uuid4().hex}"
# Before the app is imported: with this laptop's own label the real worker would take these jobs.
os.environ |= {"SOURCE_LABEL": f"selftest-{uuid.uuid4().hex[:8]}", "CITY_URL": "http://city.invalid/", "CITY_KEY": KEY}
sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402

from app import db, worker  # noqa: E402
from app.city_client import CityClient  # noqa: E402
from app.config import Settings, settings  # noqa: E402
from app.logging_utils import log, scrub, setup_logging  # noqa: E402
from app.main import app  # noqa: E402

AT = "2027-01-01T23:10:00+06:00"
PHONES = ["01712345678", "01712-345678", "017 1234 5678", "+8801712345678", "+880 1712-345678", "8801712345678",
          "01XXX-220871", "০১৭১২-৩৪৫৬৭৮"]
TEXT = f"amar taka chole gese, call {PHONES[1]} or {PHONES[6]}"


class StandInCity:
    """Keeps every request. Answers 200, or first the (status, code) pairs in `answers`."""

    def __init__(self):
        self.requests, self.times, self.answers = [], [], []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.times.append(time.monotonic())
        if self.answers:
            status, code = self.answers.pop(0)
            return httpx.Response(status, json={"error": code, "message": TEXT})
        return httpx.Response(200, json={})


city = StandInCity()
worker.city = CityClient(transport=httpx.MockTransport(city))


async def saved_is_enough(_event: dict) -> None:
    """This file checks how events are received. What a message leads to is checked elsewhere."""


worker.HANDLERS["MESSAGE"] = saved_is_enough
http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://backend")


def event(n: int, kind: str, **fields) -> dict:
    return {"run_id": "R-1", "n": n, "kind": kind, "at": AT, **fields}


def joined(n: int, bank: str, token: str) -> dict:
    return event(n, "BANK_JOINED", bank=bank, name=bank, token=token)


async def send(body: dict) -> None:
    answer = await http.post("/events", json=body, headers={"Authorization": f"Bearer {KEY}"})
    assert answer.status_code == 200, answer.text


async def rows(sql: str, *values) -> list[dict]:
    async with db.pool.connection() as conn:
        return await (await conn.execute(sql, values)).fetchall()


async def saved() -> dict[int, list[int]]:
    """{epoch: [n, ...]} of everything stored for this source's R-1."""
    found = await rows(
        "SELECT epoch, array_agg(n ORDER BY n) AS n FROM runs JOIN inbox_events USING (run_key)"
        " WHERE source_id = %s GROUP BY epoch", settings.source_id)
    return {row["epoch"]: row["n"] for row in found}


async def newest_run() -> dict:
    return (await rows("SELECT * FROM runs WHERE source_id = %s ORDER BY epoch DESC LIMIT 1", settings.source_id))[0]


async def drain() -> None:
    while await worker.run_one_job():
        pass


async def check_door() -> None:
    check = event(0, "CONNECTION_CHECK") | {"run_id": "R-0"}
    good = {"Authorization": f"Bearer {KEY}"}
    assert (await http.post("/events", json=check)).status_code == 401
    assert (await http.post("/events", json=check, headers={"Authorization": f"Bearer {KEY}x"})).status_code == 401
    assert (await http.post("/events", content="not json")).status_code == 401, "the key is checked first"
    assert (await http.post("/events", json=check, headers=good)).status_code == 200
    assert (await http.post("/events", content="not json", headers=good)).status_code == 400
    assert (await http.post("/events/", json=check, headers=good)).status_code == 404, "never a redirect"
    assert await saved() == {}, "a connection check is not a run"
    health = await http.get("/health")
    assert (health.status_code, health.json()["database"]) == (200, "ok")
    broken = event(1, "MESSAGE") | {"at": "not a time"}  # the database refuses it after the run was inserted
    assert (await http.post("/events", json=broken, headers=good)).status_code == 500, "not saved, so no 200"
    assert not await rows("SELECT 1 FROM runs WHERE source_id = %s", settings.source_id), "nothing is half saved"


async def check_events_and_epochs() -> None:
    first = [joined(1, "BCB", "token-a"), joined(2, "DOEL", "token-b"), joined(1, "BCB", "token-a")]
    await asyncio.gather(*map(send, first))  # banks join together, and one delivery is repeated
    assert await saved() == {1: [1, 2]}
    city.answers = [(429, "SLOW_DOWN")]
    await drain()
    sent = sorted((r.url.path, r.content) for r in city.requests[1:])  # [0] got the 429
    assert sent == [("/v1/runs/R-1/banks/BCB/connect", b'{"token":"token-a"}'),
                    ("/v1/runs/R-1/banks/DOEL/connect", b'{"token":"token-b"}')]
    run = await newest_run()
    assert (run["status"], sorted(run["connected_banks"])) == ("joining", ["BCB", "DOEL"])
    assert "token-a" not in str(run), "runs keeps only a hash of a token"

    await send(event(3, "RUN_STARTED", starts_at=AT, ends_at="2027-01-01T23:55:00+06:00", seconds_per_minute=9))
    await send(event(4, "MESSAGE", id="MSG-1", bank="BCB", text=TEXT, transfer_ref=None, attachments=[],
                     customer={"id": "C-118", "name": "Rahima Khatun", "accounts": ["BC-1029"]}))
    await drain()
    run = await newest_run()
    assert (run["status"], run["seconds_per_minute"], run["last_n"]) == ("running", 9, 4)
    assert run["clock_city_at"].isoformat() == "2027-01-01T17:10:00+00:00" and run["clock_real_at"]

    await send(first[0])  # the same event again, for example after a restart of this backend
    await drain()
    assert await saved() == {1: [1, 2, 3, 4]}
    assert len(city.requests) == 3, "a repeated event is handled once"
    done = await rows("SELECT status, attempts FROM jobs WHERE starts_with(run_key, %s)", settings.source_id)
    assert done == [{"status": "done", "attempts": 1}] * 4

    await send(joined(1, "BCB", "token-c"))  # a new container: R-1 and n=1 again, with another token
    await send(joined(1, "BCB", "token-c"))
    await send(joined(2, "SKY", "token-d"))  # not seen in that epoch yet, and it is still joining
    assert await saved() == {1: [1, 2, 3, 4], 2: [1, 2]}, "old records stay as they were"
    await send(joined(1, "NEON", "token-e"))  # replaced again before it started: only the used n shows it
    await send(event(2, "RUN_ENDED"))  # everything else belongs to the newest epoch
    await drain()
    assert (await newest_run())["status"] == "ended"
    await send(joined(3, "OHB", "token-f"))  # a bank not seen before, but that run is no longer joining
    assert await saved() == {1: [1, 2, 3, 4], 2: [1, 2], 3: [1, 2], 4: [3]}


async def check_worker() -> None:
    city.answers = [(503, "CITY_ERROR")]  # the OHB job from above
    await drain()
    [job] = await rows("SELECT *, due_at > now() AS waits FROM jobs WHERE starts_with(run_key, %s) AND status <> 'done'",
                       settings.source_id)
    assert (job["status"], job["waits"], job["last_error"]) == ("queued", True, "503 CITY_ERROR"), "tried again later"
    # As after a crash: the job is marked as running, but its lease is over.
    await rows("UPDATE jobs SET status='running', due_at=now(), lease_until=now()-interval '1 second'"
               " WHERE id=%s RETURNING id", job["id"])
    city.answers = [(403, "TOKEN_INVALID")]
    await drain()
    [job] = await rows("SELECT * FROM jobs WHERE id = %s", job["id"])
    assert (job["status"], job["attempts"]) == ("failed", 2), "a definite refusal is not repeated"

    other = f"selftest-other-{uuid.uuid4().hex}"
    await rows("INSERT INTO jobs (run_key, job_type, dedupe_key, priority) VALUES (%s, 'event', %s, 0) RETURNING id",
               f"{other}:R-1:e1", other)
    try:
        assert not await worker.run_one_job(), "a worker takes only its own server's jobs"
    finally:
        await rows("DELETE FROM jobs WHERE dedupe_key = %s RETURNING id", other)


async def check_city_client() -> None:
    body = '{"type":  "LIST_REQUESTS"}'
    city.answers = [(429, "SLOW_DOWN")]
    await worker.city.request("POST", "/runs/R-9/cases/K-1/actions", content=body, idempotency_key="same-key")
    for request in city.requests[-2:]:  # the refused one and its retry
        assert request.content.decode() == body
        assert request.headers["Idempotency-Key"] == "same-key"
        assert request.headers["Content-Length"] == str(len(body))
        assert request.headers["Authorization"] == f"Bearer {KEY}"
    city.times.clear()
    await asyncio.gather(*(worker.city.request("GET", "/runs/R-8") for _ in range(17)))
    assert all(b - a > 0.95 for a, b in zip(city.times, city.times[8:])), "at most 8 in any second"


def check_private_logs(output: io.StringIO) -> None:
    for phone in PHONES:
        assert scrub(f"call {phone} now") == "call [phone] now", "a phone number got through"
    assert scrub('{"phone": "x1", "run": "R-1"}') == '{"phone": [hidden], "run": "R-1"}'
    assert scrub("failed to resolve host 'ep-a-b-pooler.c-7.aws.neon.tech'") == "failed to resolve host '[db host]'"
    log("check", text=TEXT, run="R-1")
    try:
        raise ValueError(TEXT)
    except ValueError:
        log("check", exc_info=True)
    logging.getLogger("psycopg.pool").warning("postgresql://me:pw1@host/db Bearer abc %s %s", PHONES[1], KEY)
    lines = output.getvalue()
    for private in (*PHONES, KEY, "amar taka", "Rahima", "BC-1029", "token-a", "me:pw1", "Bearer abc"):
        assert private not in lines, "private data in a log line"
    for useful in ("event_saved", "kind=MESSAGE", "duplicate=True", "403 TOKEN_INVALID", "ValueError", "text=[not logged]"):
        assert useful in lines, f"{useful} is missing in the log"


def check_settings() -> None:
    neon = {"DATABASE_URL": "postgresql://u:p@ep-calm-river-a1b2c3-pooler.c-3.ap-southeast-1.aws.neon.tech/db",
            "CITY_URL": "http://localhost:12027/", "CITY_KEY": "k", "SOURCE_LABEL": "laptop9"}
    assert Settings.model_validate(neon).db_label == "ep-calm-river"
    assert Settings.model_validate(neon).city_url == "http://localhost:12027"
    refused = subprocess.run([sys.executable, "-c", "import app.main"], cwd=BACKEND, capture_output=True, text=True,
                             env={**os.environ, "SOURCE_LABEL": " "})
    assert refused.returncode != 0 and "SOURCE_LABEL" in refused.stderr
    assert "postgres" not in refused.stdout + refused.stderr and KEY not in refused.stdout + refused.stderr


async def main() -> None:
    output = io.StringIO()
    setup_logging(output)
    check_settings()
    await db.start()
    try:
        for check in (check_door, check_events_and_epochs, check_worker, check_city_client):
            started = time.monotonic()
            await check()
            print(f"ok  {check.__name__}  {time.monotonic() - started:.1f}s")
        check_private_logs(output)
        print("ok  check_private_logs, check_settings")
    except BaseException:
        print(output.getvalue().encode("ascii", "replace").decode())
        raise
    finally:
        await rows("DELETE FROM jobs WHERE starts_with(run_key, %s) RETURNING id", settings.source_id)
        await rows("DELETE FROM inbox_events WHERE starts_with(run_key, %s) RETURNING id", settings.source_id)
        await rows("DELETE FROM runs WHERE source_id = %s RETURNING run_key", settings.source_id)
        await db.pool.close()
    print("S1 self-check passed")


if __name__ == "__main__":
    # psycopg can't use the default event loop of Windows.
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(main())
