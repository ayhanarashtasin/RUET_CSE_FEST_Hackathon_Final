"""One case: what is saved about it, its timeline, and its actions at the City.

Everything is saved with its own key before it is sent. So a pass over a case that dies halfway can simply run again.
"""

import asyncio
import hashlib
import json
import logging
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx
from psycopg.types.json import Jsonb

from ..city_client import CityError, city
from ..db import execute, pool
from ..logging_utils import log
from . import rules
from .tracer import Lookup

CITY_ZONE = timezone(timedelta(hours=6))
CLOCK_CHECK = 15  # real seconds until we compare our clock with the City's again
_clock_checked: dict[str, float] = {}
_clock_lock: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
HOLDING = ("STARTING", "ACTIVE", "UNDER_REVIEW")
IN_PROGRESS = ("queued", "sent", "pending", "unknown")
NOT_ARRIVED = ("BANK_UNAVAILABLE", "SLOW_DOWN", "NOT_CONNECTED", "NOT_LISTED")  # sure that the bank doesn't have the request: send it again
RUN = """SELECT *, clock_city_at + (now() - clock_real_at) * 60.0 / seconds_per_minute AS city_now
         FROM runs WHERE run_key = %(run_key)s"""
LOAD = {
    "case": "SELECT * FROM cases WHERE id = %(id)s",
    "messages": """SELECT m.*, e.payload FROM case_messages m
                   JOIN inbox_events e ON e.run_key = m.run_key AND e.kind = 'MESSAGE' AND e.payload->>'id' = m.message_id
                   WHERE m.case_id = %(id)s ORDER BY m.id""",
    "actions": "SELECT * FROM actions WHERE case_id = %(id)s ORDER BY id",
    "evidence": "SELECT * FROM evidence WHERE case_id = %(id)s ORDER BY id",
    "freezes": "SELECT * FROM freezes WHERE case_id = %(id)s ORDER BY id",
    "steps": "SELECT step_key FROM case_steps WHERE case_id = %(id)s",
}
WAKE = """
INSERT INTO jobs (run_key, case_id, job_type, dedupe_key)
SELECT run_key, id, 'case', run_key || ':case:' || id FROM cases WHERE id = ANY(%(ids)s)
ON CONFLICT (dedupe_key) DO UPDATE SET status = 'queued', due_at = now(), lease_until = NULL
"""
ADD_STEP = """
INSERT INTO case_steps (run_key, case_id, seq, step_key, city_time, step_type, bank_id, title, reason, uncertainty, doc_refs,
                        evidence_refs, action_id, result_status, visible_banks)
SELECT %(run_key)s, %(case_id)s, (SELECT COALESCE(max(seq), 0) + 1 FROM case_steps WHERE case_id = %(case_id)s), %(key)s, %(at)s,
       %(kind)s, %(bank)s, %(title)s, %(reason)s, %(uncertainty)s, %(docs)s, %(evidence)s, %(action_id)s, %(result)s, %(banks)s
ON CONFLICT (case_id, step_key) DO NOTHING
"""
# What a bank's refusal means, for the timeline.
REFUSALS = {
    "BASIS_INVALID": "The cited document does not allow it or is no longer in force.",
    "EVIDENCE_MISSING": "The bank's rule needs other evidence.",
    "POLICE_REPORT_REQUIRED": "This amount needs a police report.",
    "OVER_LIMIT": "The amount is above the bank's limit for one request.",
    "WRONG_CHANNEL": "The bank wanted the other channel at this hour.",
    "DUPLICATE_REQUEST": "The bank takes only one request for this account in a case.",
    "INSUFFICIENT_BALANCE": "The account no longer holds that much unfrozen money.",
    "FREEZE_ENDED": "The freeze had already ended.",
}
QUESTIONS = {
    "HOW_IT_HAPPENED": "how it happened", "TRANSACTION_ID": "the transfer ID", "AMOUNT_AND_TIME": "the amount and the time",
    "RECIPIENT": "who received the money", "PAYMENT_PROOF": "proof of the payment", "ONE_TIME_CODE": "the one-time code",
    "RECENT_ACTIVITY": "the account's recent activity", "POLICE_REPORT": "a police report", "SOURCE_OF_MONEY": "where the money came from",
}


def taka(amount: int) -> str:
    return f"{amount:,} Tk"


async def load_run(run_key: str) -> dict:
    """The run, with the City's time as `city_now`."""
    async with _clock_lock[run_key]:  # nobody decides with a wrong clock while it is being corrected
        if time.time() - _clock_checked.get(run_key, 0) > CLOCK_CHECK:
            await check_clock(run_key)
            _clock_checked[run_key] = time.time()
    return (await execute(RUN, {"run_key": run_key}))[0]


async def check_clock(run_key: str) -> None:
    """The City's clock can stop while ours goes on, for example when its computer sleeps. Rules and the last call depend on the hour."""
    run = (await execute(RUN, {"run_key": run_key}))[0]
    if run["status"] != "running" or run["city_now"] is None:
        return
    try:
        there = datetime.fromisoformat((await city.request("GET", f"/runs/{run['city_run_id']}", timeout=3)).json()["at"])
        ahead = (run["city_now"] - there) / timedelta(minutes=1)
    except (CityError, httpx.HTTPError, KeyError, TypeError, ValueError):
        return  # no usable answer: our own clock is good enough, and the next look comes soon
    if abs(ahead) > 1:
        log("clock_corrected", level=logging.WARNING, run=run_key, count=round(ahead))
        await execute("UPDATE runs SET clock_city_at = %s, clock_real_at = now(), updated_at = now() WHERE run_key = %s", [there, run_key])


async def wake(*case_ids: int | None) -> None:
    """Look at these cases again now. Also works while one of them is being worked on: see FINISH in worker.py."""
    if ids := [i for i in case_ids if i]:
        await execute(WAKE, {"ids": ids})


async def add_step(run_key: str, case_id: int, key: str, kind: str, title: str, reason: str = "", *, at: datetime, banks,
                   bank: str | None = None, docs=(), evidence=(), action_id: int | None = None, result: str | None = None,
                   uncertainty: str | None = None) -> None:
    """Title and reason are read by every bank in `banks`: no name, phone number, balance or message text.

    The rest can hold account numbers of the acting `bank`. The other banks get a line of their own without it.
    """
    line = {"run_key": run_key, "case_id": case_id, "kind": kind, "title": title, "reason": reason, "at": at}
    others = sorted({b for b in banks if b and b != "CASH"} - {bank})
    if others:
        await execute(ADD_STEP, {**line, "key": f"{key}:others", "bank": None, "uncertainty": None, "docs": Jsonb([]), "evidence": Jsonb([]),
                                 "action_id": None, "result": None, "banks": Jsonb(others)})
    if bank:
        await execute(ADD_STEP, {**line, "key": key, "bank": bank, "uncertainty": uncertainty, "docs": Jsonb([d for d in docs if d]),
                                 "evidence": Jsonb(list(dict.fromkeys(evidence))), "action_id": action_id, "result": result, "banks": Jsonb([bank])})


class Case:
    """Everything known about one case at one moment."""

    @classmethod
    async def load(cls, case_id: int) -> "Case":
        case = cls()
        async with pool.connection() as conn, conn.pipeline():
            cursors = {name: await conn.execute(query, {"id": case_id}) for name, query in LOAD.items()}
            rows = {name: await cursor.fetchall() for name, cursor in cursors.items()}
        case.row = rows["case"][0]
        case.id, case.run_key, case.state = case_id, case.row["run_key"], case.row["state"]
        case.messages, case.actions, case.evidence, case.freezes = (rows[n] for n in ("messages", "actions", "evidence", "freezes"))
        case.said = {step["step_key"] for step in rows["steps"]}
        case.run = await load_run(case.run_key)
        case.now = case.run["city_now"].astimezone(CITY_ZONE)
        case.path = f"/runs/{case.run['city_run_id']}"
        case.rules = await rules.load(case.run_key)
        case.look = Lookup(city, case.run["city_run_id"])
        return case

    @property
    def bank(self) -> str:
        return self.row["primary_bank_id"]

    @property
    def minutes_left(self) -> float:
        return (self.run["ends_at"] - self.now) / timedelta(minutes=1)

    @property
    def caller(self) -> dict:
        """The message to ask questions about: the account owner's, if the owner has written."""
        return next((m for m in self.messages if (m["extracted_claims"] or {}).get("own_account", True)), self.messages[0])

    async def save(self, **values) -> None:
        """Columns of `cases`."""
        changed = {k: v for k, v in values.items() if self.row[k] != v}
        if changed:
            self.row.update(changed)
            sets = ", ".join(f"{name} = %({name})s" for name in changed)
            packed = {k: Jsonb(v) if isinstance(v, dict | list) else v for k, v in changed.items()}
            await execute(f"UPDATE cases SET {sets}, updated_at = now() WHERE id = %(id)s", {**packed, "id": self.id})

    async def note(self, **values) -> None:
        """The engine's own notes in cases.state."""
        await self.save(state={**self.state, **values})
        self.state = self.row["state"]

    async def involve(self, *banks: str | None) -> None:
        known = self.row["involved_banks"]
        await self.save(involved_banks=known + sorted({b for b in banks if b and b != "CASH"} - set(known)))

    async def step(self, key: str, kind: str, title: str, reason: str = "", *, banks, **more) -> None:
        """Adds a line to the timeline, once for each key."""
        if key not in self.said:
            self.said.add(key)
            await add_step(self.run_key, self.id, key, kind, title, reason, at=self.now, banks=banks, **more)

    # Actions ------------------------------------------------------------------------------------------------------

    def done(self, kind: str, **fields) -> list[dict]:
        """This case's earlier actions of one kind, oldest first."""
        return [a for a in self.actions if a["action_type"] == kind and all(a[k] == v for k, v in fields.items())]

    async def act(self, kind: str, fields: dict, title: str, reason: str, *, banks, purpose: str = "", part: int = 1,
                  bank: str | None = None, docs=(), again: bool = False, **saved) -> dict:
        """Starts an action and returns its row. The same action is started only once, except with `again`.

        `fields` go to the City. `saved` (amount, account_id, lasts_minutes) is only kept in our row.
        """
        target = {k: fields.get(k) for k in ("freeze_id", "account_id", "message_id")}
        name = next((v for v in target.values() if v), "")
        same = [a for a in self.done(kind, purpose=purpose, part=part) if (a["freeze_id"] or a["account_id"] or a["message_id"] or "") == name]
        if same and (same[-1]["status"] in IN_PROGRESS or not again):
            return same[-1]
        # The key's format is in ARCHITECTURE.md, "Retry keys".
        key = hashlib.sha256(f"{self.run_key}|{self.id}|{kind}|{name}|{purpose}|part{part}|gen{len(same)}".encode()).hexdigest()
        evidence = fields.get("evidence", [])
        row = (await execute(
            """INSERT INTO actions (run_key, case_id, intent_key, part, generation, action_type, bank_id, account_id, freeze_id, message_id,
                                    purpose, amount, doc_id, evidence_ids, request_body, started_city_at, lasts_minutes)
               VALUES (%(run_key)s, %(case_id)s, %(key)s, %(part)s, %(generation)s, %(kind)s, %(bank)s, %(account_id)s, %(freeze_id)s,
                       %(message_id)s, %(purpose)s, %(amount)s, %(basis)s, %(evidence)s, %(body)s, %(now)s, %(lasts_minutes)s)
               ON CONFLICT (intent_key) DO UPDATE SET updated_at = now() RETURNING *""",
            {**target, "run_key": self.run_key, "case_id": self.id, "key": key, "part": part, "generation": len(same), "kind": kind,
             "bank": bank, "purpose": purpose, "amount": fields.get("amount"), "basis": fields.get("basis"),
             "evidence": Jsonb(evidence), "body": json.dumps({"type": kind, **fields}), "now": self.now, "lasts_minutes": None, **saved},
        ))[0]
        self.actions.append(row)
        await self.step(f"action:{row['id']}", kind, title, reason, banks=banks, bank=bank, docs=docs, evidence=evidence,
                        action_id=row["id"], result="requested")
        await self.send(row)
        return row

    async def send(self, row: dict) -> None:
        """Also repeats an action whose answer never came: for the same key and body the City returns the first one."""
        for pause in (0.3, 1, None):
            answer, reason = {}, None
            try:
                answer = (await city.request("POST", f"{self.path}/cases/{self.row['city_case_id']}/actions",
                                             content=row["request_body"], idempotency_key=row["intent_key"])).json()
                status = "pending"
            except CityError as problem:
                # 503 and 429: it did not happen. Other 5xx: it may have happened. 4xx: it never will.
                status = "queued" if problem.status in (429, 503) else "unknown" if problem.status >= 500 else "rejected"
                reason = problem.code
            except (httpx.ConnectError, httpx.ConnectTimeout):
                status, reason = "queued", "NOT_CONNECTED"
            except httpx.HTTPError as problem:
                status, reason = "unknown", type(problem).__name__
            if status != "queued" or pause is None:
                break
            await asyncio.sleep(pause)  # usually the next try works
        row.update((await execute(
            """UPDATE actions SET status = CASE WHEN status IN ('succeeded', 'rejected') THEN status ELSE %(status)s END,
                   city_action_id = COALESCE(%(action)s, city_action_id), ready_city_at = COALESCE(%(ready)s, ready_city_at),
                   rejection_reason = %(reason)s, updated_at = now() WHERE id = %(id)s RETURNING *""",
            {"status": status, "action": answer.get("action_id"), "ready": answer.get("ready_at"), "reason": reason, "id": row["id"]},
        ))[0])
        if status != "pending":
            log("action_not_started", run=self.run_key, case=self.id, action=row["id"], kind=row["action_type"], status=status, error=reason)
            if status == "unknown":
                await self.step(f"unknown:{row['id']}", row["action_type"], "The bank did not answer",
                                "The request may have arrived all the same, so this is looked up before anything is sent again.",
                                banks=[row["bank_id"] or self.bank], bank=row["bank_id"], action_id=row["id"], result="unknown")

    async def ask(self, info: str, why: str) -> bool:
        """Asks the caller for one of the nine values, once. True while the answer is still to come."""
        row = await self.act("ASK_CALLER", {"info": info, "message_id": self.caller["message_id"]}, f"Question to the caller: {QUESTIONS[info]}",
                             why, banks=[self.bank], bank=self.bank, purpose=info)
        return row["status"] in IN_PROGRESS

    async def catch_up(self) -> None:
        """Sends again what did not arrive, looks up what may have arrived, and fetches results whose event is late."""
        news, lost = False, []
        for row in [a for a in self.actions if a["status"] in IN_PROGRESS]:
            if is_lost(row):
                lost += [row] if not row["ready_city_at"] or self.now >= row["ready_city_at"] else []
            elif row["status"] != "pending":
                await self.send(row)
            elif self.now > row["ready_city_at"] + timedelta(minutes=1):
                action = (await city.request("GET", f"{self.path}/actions/{row['city_action_id']}")).json()
                if action["result"]:
                    await take_result(self.run_key, row["city_action_id"], action["result"], self.now)
                    news = True
        if lost:
            bank = lost[0]["bank_id"]
            await self.act("LIST_REQUESTS", {}, "Looking up whether the freeze request arrived", "Sending it again blindly could freeze the money twice.",
                           banks=[bank, self.bank], bank=bank, again=True)
        if news:
            self.__dict__.update((await Case.load(self.id)).__dict__)
        for held in [f for f in self.freezes if f["status"] in HOLDING]:
            # The City's word counts: DOEL needs 2 minutes to start a freeze, and the event of an ended one can be late.
            try:
                there = (await city.request("GET", f"{self.path}/freezes/{held['freeze_id']}")).json()
            except CityError:
                continue
            if (there["status"], there["kind"]) != (held["status"], held["kind"]):
                held.update(status=there["status"], kind=there["kind"])
                await execute("UPDATE freezes SET status = %s, kind = %s, updated_at = now() WHERE id = %s", [there["status"], there["kind"], held["id"]])

    # The City's case ----------------------------------------------------------------------------------------------

    async def open_at_city(self) -> None:
        for number, message in enumerate(self.messages):
            try:
                if number == 0 and not self.row["city_case_id"]:
                    opened = await city.request("POST", f"{self.path}/cases", json={"message_ids": [message["message_id"]]})
                    await self.save(city_case_id=opened.json()["case_id"])
                elif number and message["message_id"] not in self.state.get("added", []):
                    await city.request("POST", f"{self.path}/cases/{self.row['city_case_id']}/messages",
                                       json={"message_id": message["message_id"]})
                    await self.note(added=[*self.state.get("added", []), message["message_id"]])
            except CityError as problem:
                if problem.code != "MESSAGE_IN_CASE":  # otherwise an earlier attempt got this far
                    raise
                if number == 0:
                    await self.save(city_case_id=problem.body["case_id"])
                else:
                    await self.note(added=[*self.state.get("added", []), message["message_id"]])

    async def close(self, outcome: str, to_caller: str, report: dict, evidence, reason: str, in_english: str = "") -> None:
        """`report` becomes the bank's report: its values in order, one line each. `in_english`: `to_caller` for the timeline."""
        text = "\n".join(f"{name}: {value}" for name, value in report.items() if value)
        await self.save(outcome=outcome, caller_reply=to_caller, bank_report=report, summary=reason)
        try:
            await city.request("POST", f"{self.path}/cases/{self.row['city_case_id']}/close", json={
                "outcome": outcome, "message_to_caller": to_caller, "report_to_bank": text, "evidence": list(dict.fromkeys(evidence))})
        except CityError as problem:
            if problem.code != "CASE_CLOSED":  # otherwise an earlier attempt closed it
                raise
        await self.step("closed", "CLOSE", f"Case closed: {outcome.replace('_', ' ').lower()}", reason, banks=self.row["involved_banks"])
        await self.step("told", "REPLY", "What the caller was told", in_english or to_caller, banks=[self.bank], bank=self.bank)
        # Why another bank's account looks honest is in that bank's own steps.
        lines = [f"{name}: {str(value).rstrip('.')}." for name, value in report.items() if value and name != "Not frozen"]
        await self.step("report", "BANK_REPORT", "Report to the bank", " ".join(lines), banks=[self.bank], bank=self.bank,
                        evidence=[*self.state.get("debits", []), *(e["evidence_id"] for e in self.evidence)])
        await self.save(status="closed", is_urgent=False, closed_city_at=self.now, closed_at=datetime.now().astimezone())
        log("case_closed", run=self.run_key, case=self.id, status=outcome)


def confirmed_meanwhile(row: dict, freezes: list[dict]) -> bool:
    """A request to extend a freeze that the bank refused only because the freeze had already become permanent."""
    return row["action_type"] == "REQUEST_FREEZE" and any(
        (f["account_id"], f["amount"], f["kind"], f["status"]) == (row["account_id"], row["amount"], "PERMANENT", "ACTIVE")
        and f["started_city_at"] and f["started_city_at"] < row["started_city_at"] for f in freezes)


def is_lost(row: dict) -> bool:
    """A freeze request without an answer (504, or we stopped in the middle). OHB would freeze a second time if it came again."""
    return row["action_type"] == "REQUEST_FREEZE" and row["status"] in IN_PROGRESS and not row["city_action_id"] and row["rejection_reason"] not in NOT_ARRIVED


async def find_lost(case_id: int, requests: list[dict], at: datetime) -> None:
    """The bank's own list shows whether a request without an answer arrived, and later what became of it."""
    rows = await execute("SELECT * FROM actions WHERE case_id = %s AND action_type = 'REQUEST_FREEZE' ORDER BY id", [case_id])
    saved = {f["freeze_id"] for f in await execute("SELECT freeze_id FROM freezes WHERE case_id = %s", [case_id])}
    for row in filter(is_lost, rows):
        def alike(account, amount, basis, sent, mine=row) -> bool:
            return (account, amount, basis) == (mine["account_id"], mine["amount"], mine["doc_id"]) and sent >= mine["started_city_at"] - timedelta(minutes=1)
        listed = [r for r in requests if alike(r["account_id"], r["amount"], r["basis"], datetime.fromisoformat(r["sent_at"])) and r.get("freeze_id") not in saved]
        answered = [a for a in rows if a["city_action_id"] and a["status"] != "succeeded" and alike(a["account_id"], a["amount"], a["doc_id"], a["started_city_at"])]
        if len(listed) <= len(answered):
            await execute("UPDATE actions SET status = 'queued', rejection_reason = 'NOT_LISTED', updated_at = now() WHERE id = %s", [row["id"]])
            continue
        entry = listed[-1]
        decided = datetime.fromisoformat(entry["sent_at"]) + timedelta(minutes=6)
        if entry["status"] == "PENDING":
            await execute("UPDATE actions SET status = 'pending', ready_city_at = %s, updated_at = now() WHERE id = %s",
                          [max(decided, at + timedelta(minutes=1)), row["id"]])
        else:
            await save_result(row, entry, min(at, decided))
            saved.add(entry.get("freeze_id"))


async def take_result(run_key: str, city_action_id: str, result: dict, at: datetime) -> int | None:
    """Saves an action's result. Returns the case, or None if the action is unknown here."""
    found = await execute("SELECT * FROM actions WHERE run_key = %s AND city_action_id = %s", [run_key, city_action_id])
    if not found:
        return None
    await save_result(found[0], result, at)
    if found[0]["action_type"] == "LIST_REQUESTS":
        await find_lost(found[0]["case_id"], result["requests"], at)
    return found[0]["case_id"]


async def save_result(row: dict, result: dict, at: datetime) -> None:
    """Saves a result once, with what follows from it."""
    run_key, kind, case_id, bank, status = row["run_key"], row["action_type"], row["case_id"], row["bank_id"], result.get("status", "")
    refused = status in ("REJECTED", "REFUSED")
    evidence, title, reason, ids = [], "", "", []

    if kind == "ASK_CALLER":
        question = QUESTIONS[row["purpose"]]
        title = {"AVAILABLE": "The caller answered", "LATER": "The caller will answer later"}.get(status, "The caller could not answer")
        reason = f"The question was: {question}."
        evidence = statement(row["message_id"], row["purpose"], result)
    elif kind == "REQUEST_FREEZE":
        short = result.get("kind") == "TEMPORARY"
        title = f"{bank} refused the freeze" if refused else f"{bank} {'extended the temporary freeze on' if result.get('renewed') else 'froze'} {taka(row['amount'])}"
        reason = REFUSALS.get(result.get("reason"), "") if refused else "It is temporary and ends unless it is confirmed in time." if short else "The freeze is permanent."
        if refused and confirmed_meanwhile(row, await execute("SELECT * FROM freezes WHERE case_id = %s", [case_id])):
            title, reason = f"{bank} did not extend the temporary freeze", "It had already become permanent, so nothing is missing."
    elif kind == "CONFIRM_FREEZE":
        title = f"{bank} refused the confirmation" if refused else f"{bank} confirmed the freeze of {taka(row['amount'] or 0)}"
        reason = REFUSALS.get(result.get("reason"), "") if refused else "The freeze is permanent now."
    elif kind == "RELEASE_FREEZE":
        title = f"{bank} refused to lift the freeze" if refused else f"{bank} lifted the freeze of {taka(row['amount'] or 0)}"
        reason = REFUSALS.get(result.get("reason"), "") if refused else "The money can be used again."
    elif kind == "ESCALATE":
        title = f"{bank} {'refused' if refused else 'approved'} a freeze of {taka(row['amount'] or 0)}"
        reason = "The request did not convince the bank." if refused else "A freeze above the usual limit needs this approval."
        if not refused:
            evidence = [{"evidence_id": result["evidence_id"], "kind": "APPROVAL", "message_id": None, "info": None, "text": None, "file_name": None,
                         "extracted": {"account_id": result.get("account_id", row["account_id"]), "amount": result.get("amount", row["amount"])}}]
    elif kind == "SEND_CODE":
        title, reason = "A code was sent to the account's phone", "Only the account's owner can read it."
    elif kind == "WATCH_ACCOUNT":
        title, reason = "The watch is running", "Each new transfer on this account is reported at once."
    ids = [e["evidence_id"] for e in evidence] or [i for i in (result.get("freeze_id"),) if i]

    async with pool.connection() as conn, conn.transaction():
        changed = await conn.execute(
            """UPDATE actions SET status = %(status)s, rejection_reason = %(reason)s, response_json = %(result)s,
                   updated_at = now()
               WHERE id = %(id)s AND status NOT IN ('succeeded', 'rejected')""",
            {"status": "rejected" if refused else "succeeded", "reason": result.get("reason"), "result": Jsonb(result), "id": row["id"]},
        )
        if changed.rowcount:
            await save_evidence(conn, run_key, case_id, evidence, at)
            if kind == "REQUEST_FREEZE" and not refused:
                await conn.execute(
                    """INSERT INTO freezes (run_key, freeze_id, case_id, action_id, bank_id, account_id, amount, kind, status, basis_doc_id,
                                            started_city_at, expires_city_at)
                       VALUES (%(run_key)s, %(freeze)s, %(case_id)s, %(action)s, %(bank)s, %(account)s, %(amount)s, %(kind)s, 'ACTIVE', %(basis)s,
                               %(at)s, %(ends)s)
                       ON CONFLICT (run_key, freeze_id) DO UPDATE SET status = 'ACTIVE', kind = EXCLUDED.kind, action_id = EXCLUDED.action_id,
                           basis_doc_id = EXCLUDED.basis_doc_id, started_city_at = EXCLUDED.started_city_at,
                           expires_city_at = EXCLUDED.expires_city_at, updated_at = now()""",
                    {"run_key": run_key, "freeze": result["freeze_id"], "case_id": case_id, "action": row["id"], "bank": bank,
                     "account": row["account_id"], "amount": row["amount"], "kind": result.get("kind", "PERMANENT"), "basis": row["doc_id"], "at": at,
                     "ends": at + timedelta(minutes=row["lasts_minutes"] or 20) if result.get("kind") == "TEMPORARY" else None},
                )
            elif kind == "CONFIRM_FREEZE" and not refused:
                await conn.execute(
                    """UPDATE freezes SET status = 'ACTIVE', kind = 'PERMANENT', expires_city_at = NULL, basis_doc_id = %s, updated_at = now()
                       WHERE run_key = %s AND freeze_id = %s""", [row["doc_id"], run_key, row["freeze_id"]])
            elif kind == "RELEASE_FREEZE" and not refused:
                await conn.execute("UPDATE freezes SET status = 'RELEASED', updated_at = now() WHERE run_key = %s AND freeze_id = %s",
                                   [run_key, row["freeze_id"]])
            elif result.get("reason") == "FREEZE_ENDED":
                await conn.execute("UPDATE freezes SET status = 'LAPSED', updated_at = now() WHERE run_key = %s AND freeze_id = %s",
                                   [run_key, row["freeze_id"]])
    if title:
        asked = f"action:{row['id']}"
        seen = await execute("SELECT DISTINCT jsonb_array_elements_text(visible_banks) AS bank FROM case_steps WHERE case_id = %s AND step_key IN (%s, %s)",
                             [case_id, asked, f"{asked}:others"])
        await add_step(run_key, case_id, f"result:{row['id']}", kind, title, reason, at=at, banks=[s["bank"] for s in seen],
                       bank=bank, docs=[row["doc_id"]], evidence=ids, action_id=row["id"], result="rejected" if refused else (status or "done").lower())


def statement(message_id: str | None, info: str, answer: dict) -> list[dict]:
    """An answer of the caller as evidence: the statement itself and its files."""
    if not answer.get("evidence_id"):
        return []
    same = {"message_id": message_id, "info": info, "extracted": None}
    files = [{**same, "evidence_id": f["id"], "kind": "FILE", "text": None, "file_name": f["name"]} for f in answer.get("attachments") or []]
    return [{**same, "evidence_id": answer["evidence_id"], "kind": "STATEMENT", "text": answer.get("text"), "file_name": None}, *files]


async def save_evidence(conn, run_key: str, case_id: int, rows: list[dict], at: datetime) -> None:
    for row in rows:
        await conn.execute(
            """INSERT INTO evidence (run_key, case_id, evidence_id, kind, message_id, info, text, file_name, extracted_json, received_city_at)
               VALUES (%(run_key)s, %(case_id)s, %(evidence_id)s, %(kind)s, %(message_id)s, %(info)s, %(text)s, %(file_name)s, %(extracted)s, %(at)s)
               ON CONFLICT (run_key, case_id, evidence_id) DO NOTHING""",
            {**row, "extracted": Jsonb(row["extracted"]) if row["extracted"] else None, "run_key": run_key, "case_id": case_id, "at": at},
        )
