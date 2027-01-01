"""Self-check for the case engine: uv run python tests/test_cases.py [theft] [rule_change] [restart] [split] [correction] [clock] [held]   (needs the dev database)

A small stand-in City plays the bank. It can do what the real Runner does only now and then: lose an answer (504), be down (503),
change a rule after a case is closed. No model is called. Everything it writes is deleted at the end.
"""

import asyncio
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["SOURCE_LABEL"] = f"test-{uuid.uuid4().hex[:8]}"

import httpx  # noqa: E402

from app import city_client, db, worker  # noqa: E402
from app.api.events import Event, save  # noqa: E402
from app.config import settings  # noqa: E402
from app.domain import cases, decisions  # noqa: E402
from app.domain.intake import AnswerFacts, Claims, FileFacts  # noqa: E402
from app.domain.texts import caller_message  # noqa: E402

BDT = timezone(timedelta(hours=6))
START = datetime(2027, 1, 1, 22, 50, tzinfo=BDT)
END = START + timedelta(minutes=75)
NIGHT = START + timedelta(minutes=40)  # 23:30: from then on OHB wants the channel NIGHT


def account(bank: str, kind: str, owner: str, **fields) -> dict:
    months = [{"month": f"2026-{m:02}", "in": 20000, "out": 19000, "count": 8} for m in range(12, 6, -1)]
    return {"bank": bank, "view": "FULL", "type": kind, "opened": "2021-03-01", "monthly": months, "customer_id": owner, "owner": owner,
            "phone": f"01XXX-{abs(hash(owner)) % 10**6:06}", "sim_changed": None, "balance": 100000, "freezes": [], **fields}


class StandInCity:
    """One run with a clock that the test moves. Answers like BYTE_CITY_API.md says."""

    def __init__(self):
        self.now, self.n = START, 0
        self.accounts, self.transfers, self.cases, self.actions, self.keys, self.freezes = {}, {}, {}, {}, {}, {}
        self.replies, self.answers, self.lose, self.down, self.says, self.kind = {}, {}, 0, 0, None, "PERMANENT"

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path, body = request.url.path.split("/R-1", 1)[-1], json.loads(request.content or b"{}")
        if found := re.fullmatch(r"/accounts/([^/]+)", path):
            known = self.accounts.get(found[1])
            return httpx.Response(200, json={"account_id": found[1], **known}) if known else httpx.Response(404, json={"error": "ACCOUNT_NOT_FOUND"})
        if found := re.fullmatch(r"/accounts/([^/]+)/transfers", path):
            return httpx.Response(200, json={"account_id": found[1], "transfers": self.history(found[1])})
        if found := re.fullmatch(r"/freezes/(.+)", path):
            return httpx.Response(200, json=self.freezes[found[1]])
        if found := re.fullmatch(r"/transfers/(.+)", path):
            known = self.transfers.get(found[1])
            return httpx.Response(200, json=known) if known else httpx.Response(404, json={"error": "TRANSFER_NOT_FOUND"})
        if path == "":
            return httpx.Response(200, json={"run_id": "R-1", "status": "RUNNING", "at": self.says or self.now.isoformat(), "ends_at": END.isoformat()})
        if path == "/cases":
            self.cases[case := f"K-{len(self.cases) + 1}"] = {"messages": body["message_ids"], "closed": None}
            return httpx.Response(201, json={"case_id": case})
        if found := re.fullmatch(r"/messages/(.+)/reply", path):
            self.replies[found[1]] = body["message"]
            return httpx.Response(200, json={"message_id": found[1]})
        if found := re.fullmatch(r"/cases/([^/]+)/(messages|close|actions)", path):
            case = self.cases[found[1]]
            if found[2] == "messages":
                case["messages"].append(body["message_id"])
                return httpx.Response(200, json={"case_id": found[1]})
            review = any(f["case"] == found[1] and f["status"] == "UNDER_REVIEW" for f in self.freezes.values())
            if case["closed"] and not (found[2] == "actions" and review):
                return httpx.Response(409, json={"error": "CASE_CLOSED"})
            if found[2] == "close":
                case["closed"] = body
                return httpx.Response(200, json={"case_id": found[1], "outcome": body["outcome"]})
            return self.start(found[1], body, request.headers["idempotency-key"])
        if found := re.fullmatch(r"/actions/(.+)", path):
            return httpx.Response(200, json=self.actions[found[1]])
        return httpx.Response(404, json={"error": "NOT_FOUND"})

    def history(self, name: str) -> list[dict]:
        rows = []
        for t in self.transfers.values():
            for side, other in (("from", "to"), ("to", "from")):
                if t[f"{side}_account"] == name:
                    rows.append({"ref": t["ref"], "at": t["at"], "dir": "OUT" if side == "from" else "IN", "amount": t["amount"],
                                 "other_bank": t[f"{other}_bank"], "other": t[f"{other}_account"], "memo": t["memo"]})
        return sorted(rows, key=lambda r: r["at"], reverse=True)

    def pay(self, ref: str, at: datetime, source: str, target: str, amount: int, memo: str = "") -> None:
        bank = lambda a: self.accounts[a]["bank"] if a in self.accounts else "CASH"  # noqa: E731
        self.transfers[ref] = {"ref": ref, "at": at.isoformat(), "amount": amount, "memo": memo, "from_account": source, "from_bank": bank(source),
                               "to_account": target, "to_bank": bank(target)}

    def start(self, case: str, body: dict, key: str) -> httpx.Response:
        if self.down:
            self.down -= 1
            return httpx.Response(503, json={"error": "BANK_UNAVAILABLE"})
        if key in self.keys and body["type"] != "REQUEST_FREEZE":  # like OHB: a repeated freeze request is a second freeze
            first = self.actions[self.keys[key]]
            assert first["body"] == body, "the same key must always carry the same body"
        else:
            minutes = {"ASK_CALLER": 5, "REQUEST_FREEZE": 6, "CONFIRM_FREEZE": 3, "RELEASE_FREEZE": 2, "ESCALATE": 8}.get(body["type"], 1)
            first = {"action_id": f"A-{len(self.actions) + 1}", "case_id": case, "type": body["type"], "body": body, "result": None,
                     "sent_at": self.now.isoformat(),
                     "ready_at": (self.now + timedelta(minutes=minutes)).isoformat()}
            self.actions[first["action_id"]] = first
            self.keys[key] = first["action_id"]
        if self.lose and body["type"] == "REQUEST_FREEZE":
            self.lose -= 1
            first["lost"] = True  # it works, but no result is ever sent
            return httpx.Response(504, json={"error": "BANK_TIMEOUT"})
        return httpx.Response(202, json={"action_id": first["action_id"], "ready_at": first["ready_at"]})

    def result(self, action: dict) -> dict:
        body = action["body"]
        if body["type"] == "ASK_CALLER":
            answer = self.answers.get(body["info"])
            return {"status": "AVAILABLE", "evidence_id": f"ST-{action['action_id'][2:]}", "text": answer, "attachments": []} if answer else {"status": "NONE"}
        if body["type"] == "LIST_REQUESTS":
            return {"requests": [{"sent_at": a["sent_at"], "account_id": a["body"]["account_id"], "amount": a["body"]["amount"], "basis": a["body"]["basis"],
                                  **(a["result"] or {"status": "PENDING"})} for a in self.actions.values() if a["type"] == "REQUEST_FREEZE"]}
        if body["type"] == "WATCH_ACCOUNT":
            return {"account_id": body["account_id"], "ends_at": (self.now + timedelta(minutes=body["minutes"])).isoformat()}
        if body["type"] == "REQUEST_FREEZE":
            holder = self.accounts[body["account_id"]]
            if holder["bank"] == "OHB" and (body.get("channel") == "NIGHT") != (datetime.fromisoformat(action["sent_at"]) >= NIGHT):
                return {"status": "REJECTED", "reason": "WRONG_CHANNEL"}
            if holder["balance"] - sum(f["amount"] for f in holder["freezes"]) < body["amount"]:
                return {"status": "REJECTED", "reason": "INSUFFICIENT_BALANCE"}
            freeze = {"freeze_id": f"FZ-{len(self.freezes) + 1}", "account_id": body["account_id"], "amount": body["amount"], "kind": self.kind,
                      "basis": body["basis"], "status": "ACTIVE"}
            self.freezes[freeze["freeze_id"]] = {**freeze, "case": action["case_id"]}
            holder["freezes"].append(freeze)
            return {"status": "ACCEPTED", "freeze_id": freeze["freeze_id"], "kind": self.kind}
        if body["type"] == "CONFIRM_FREEZE" and self.kind == "TEMPORARY":
            return {"status": "REJECTED", "reason": "EVIDENCE_MISSING"}
        if body["type"] == "CONFIRM_FREEZE":
            self.freezes[body["freeze_id"]]["status"] = "ACTIVE"
            return {"status": "ACCEPTED", "freeze_id": body["freeze_id"], "kind": "PERMANENT"}
        return {"status": "ACCEPTED"}

    async def send(self, kind: str, **fields) -> None:
        self.n += 1
        event = {"run_id": "R-1", "n": self.n, "kind": kind, "at": self.now.isoformat(), **fields}
        await save(Event.model_validate(event), json.dumps(event))

    async def later(self, minutes: int) -> None:
        """Lets city minutes pass, from one result to the next, and looks at every open case each time."""
        end = self.now + timedelta(minutes=minutes)
        while self.now < end:
            waiting = [a for a in self.actions.values() if not a["result"]]
            self.now = min([end, *(t for a in waiting if (t := datetime.fromisoformat(a["ready_at"])) > self.now)])
            await db.execute("UPDATE runs SET clock_city_at = %s, clock_real_at = now() WHERE source_id = %s", [self.now, settings.source_id])
            for action in waiting:
                if datetime.fromisoformat(action["ready_at"]) <= self.now:
                    action["result"] = self.result(action)
                    if not action.get("lost"):
                        await self.send("ACTION_RESULT", action_id=action["action_id"], result=action["result"])
            await db.execute("UPDATE jobs SET due_at = now() WHERE starts_with(run_key, %s) AND status = 'queued'", [settings.source_id])
            await work()

    def requests(self, kind: str) -> list[dict]:
        return [a["body"] for a in self.actions.values() if a["type"] == kind]


async def work() -> None:
    while await worker.run_one_job():
        pass


async def begin(city: StandInCity) -> None:
    city.accounts |= {"BC-1": account("BCB", "SALARY", "victim"), "BC-2": account("BCB", "SALARY", "mule", balance=61000)}
    city.pay("TX-1", START + timedelta(minutes=8), "BC-1", "BC-2", 60000)
    client = city_client.CityClient(transport=httpx.MockTransport(city))
    for module in (city_client, worker, cases, decisions):
        module.city = client
    await db.execute("DELETE FROM jobs WHERE starts_with(run_key, %s)", [settings.source_id])
    for table in ("runs", "inbox_events", "cases", "case_messages", "case_steps", "case_transfers", "actions", "evidence", "freezes", "llm_calls", "official_documents"):
        await db.execute(f"DELETE FROM {table} WHERE starts_with(run_key, %s)", [settings.source_id])
    await city.send("RUN_STARTED", starts_at=START.isoformat(), ends_at=END.isoformat(), seconds_per_minute=600)
    await work()
    await city.later(12)


async def report(city: StandInCity, message: str = "MSG-1", ref: str = "TX-1", customer: str = "victim", accounts=("BC-1",)) -> None:
    await city.send("MESSAGE", id=message, bank="BCB", customer={"id": customer, "name": customer, "accounts": list(accounts)}, text="60 hajar taka gese",
                    transfer_ref=ref, attachments=[])
    await work()


async def one(query: str) -> dict:
    return (await db.execute(query, {"source": settings.source_id}))[0]


async def check_theft() -> None:
    """A lost answer, a bank that is down and a result that never arrives: still exactly one freeze, and the case closes."""
    city = StandInCity()
    city.answers = {"HOW_IT_HAPPENED": "keu phone kore code nilo"}
    await begin(city)
    city.lose, city.down = 1, 2
    await report(city)
    request = "SELECT * FROM actions WHERE starts_with(run_key, %(source)s) AND action_type = 'REQUEST_FREEZE'"
    assert (await one(request))["status"] == "unknown"
    await city.later(3)
    assert (await one(request))["status"] == "pending"  # the bank's list shows it
    await city.later(8)
    assert len(city.freezes) == 1 and city.freezes["FZ-1"]["amount"] == 60000, city.freezes
    closed = city.cases["K-1"]["closed"]
    assert closed and closed["outcome"] == "RECOVERED", closed
    case = await one("SELECT * FROM cases WHERE starts_with(run_key, %(source)s)")
    assert case["status"] == "closed" and case["involved_banks"] == ["BCB"] and case["disputed_amount"] == 60000
    steps = await db.execute("SELECT title, reason FROM case_steps WHERE starts_with(run_key, %s)", [settings.source_id])
    assert steps and not any(word in f"{s['title']} {s['reason']}" for s in steps for word in ("victim", "mule", "hajar", "01XXX"))

    # The same theft again, by a second message: no second freeze.
    await report(city, "MSG-2")
    await city.later(1)
    assert city.cases["K-2"]["closed"]["outcome"] == "DUPLICATE" and len(city.requests("REQUEST_FREEZE")) == 1


async def check_rule_change() -> None:
    """A rule changes after the case is closed: its freeze is confirmed under the new document, in this run only."""
    city = StandInCity()
    city.answers = {"HOW_IT_HAPPENED": "keu phone kore code nilo"}
    await begin(city)
    await report(city)
    await city.later(8)
    assert city.cases["K-1"]["closed"]["outcome"] == "RECOVERED"
    city.freezes["FZ-1"]["status"] = city.accounts["BC-2"]["freezes"][0]["status"] = "UNDER_REVIEW"
    body = "# Circular 20\n\nEffective at once. **BC-M04 is withdrawn.** Every freeze request needs the trace and the caller's statement. Cite **BC-C20**."
    await city.send("RULE_CHANGE", bank="BCB", withdrawn="BC-M04", freezes_under_review=["FZ-1"], document={
        "id": "BC-C20", "issuer": "BCB", "title": "Circular 20", "issued": "2027-01-01", "effective": "2027-01-01", "replaces": ["BC-M04"], "body": body, "attachment": None})
    await work()
    await city.later(5)
    confirmed = city.requests("CONFIRM_FREEZE")
    assert len(confirmed) == 1 and confirmed[0]["basis"] == "BC-C20" and city.freezes["FZ-1"]["status"] == "ACTIVE", confirmed


async def check_restart() -> None:
    """The process dies after the bank got the freeze request and before we saved the answer. The next one finds it and doesn't send it twice."""
    city = StandInCity()
    city.answers = {"HOW_IT_HAPPENED": "keu phone kore code nilo"}
    await begin(city)
    send = cases.Case.send

    async def die(case, row) -> None:
        if row["action_type"] != "REQUEST_FREEZE":
            return await send(case, row)
        await cases.city.request("POST", f"{case.path}/cases/{case.row['city_case_id']}/actions", content=row["request_body"], idempotency_key=row["intent_key"])
        raise asyncio.CancelledError

    cases.Case.send = die
    try:
        await report(city)
        raise AssertionError("it should have died")
    except asyncio.CancelledError:
        pass
    finally:
        cases.Case.send = send
    await cases.wake(*(c["id"] for c in await db.execute("SELECT id FROM cases WHERE starts_with(run_key, %s)", [settings.source_id])))
    await work()
    await city.later(10)
    assert len(city.requests("REQUEST_FREEZE")) == 1 and len(city.freezes) == 1, city.actions
    assert city.cases["K-1"]["closed"]["outcome"] == "RECOVERED"


async def check_split() -> None:
    """More than DOEL takes in one request: two equal requests, each with its own key, and together exactly the stolen amount."""
    city = StandInCity()
    city.answers = {"HOW_IT_HAPPENED": "keu phone kore code nilo"}
    await begin(city)
    del city.transfers["TX-1"]
    city.accounts["DW-3"] = account("DOEL", "PERSONAL", "collector", balance=100500)
    city.pay("TX-3", START + timedelta(minutes=9), "BC-1", "DW-3", 100000)
    await report(city, ref="TX-3")
    await city.later(10)
    sent = {key: city.actions[action]["body"]["amount"] for key, action in city.keys.items() if city.actions[action]["type"] == "REQUEST_FREEZE"}
    assert list(sent.values()) == [50000, 50000] and len(city.freezes) == 2, (sent, city.freezes)
    assert city.cases["K-1"]["closed"]["outcome"] == "RECOVERED", city.cases
    # Both banks read what happened. Account numbers, freezes and rules stay with their own bank.
    steps = await db.execute("SELECT title, visible_banks, doc_refs || evidence_refs AS refs FROM case_steps WHERE starts_with(run_key, %s)", [settings.source_id])
    bcb, doel = ([s for s in steps if bank in s["visible_banks"]] for bank in ("BCB", "DOEL"))
    assert {"Asked DOEL to freeze 50,000 Tk", "DOEL froze 50,000 Tk", "Case closed: recovered"} <= {s["title"] for s in bcb} & {s["title"] for s in doel}, steps
    assert any(ref == "DW-3" for s in doel for ref in s["refs"]), doel
    assert not any(ref.startswith(("DW-", "FZ-")) for s in bcb for ref in s["refs"]) and not any(ref.startswith("BC-") for s in doel for ref in s["refs"]), steps


async def check_correction() -> None:
    """An officer corrected an earlier case. A similar one is looked at twice, with two more answers from the caller. Its freeze doesn't wait for that."""
    city = StandInCity()
    city.answers = {"HOW_IT_HAPPENED": "keu phone kore code nilo", "RECIPIENT": "chini na", "RECENT_ACTIVITY": "shudhu beton"}
    await begin(city)
    await report(city)
    await city.later(8)
    earlier = await one("SELECT id FROM cases WHERE starts_with(run_key, %(source)s) AND status = 'closed'")
    correction = (await db.execute(
        """INSERT INTO officer_corrections (source_case_id, bank_id, officer_user_id, pattern_tags, wrong_decision, correction_note)
           VALUES (%s, 'BCB', 0, '["local_transfer", "ordinary_payment"]', 'Step 1', 'Ask more') RETURNING id""", [earlier["id"]]))[0]["id"]
    try:
        city.accounts |= {"BC-5": account("BCB", "SALARY", "victim2"), "BC-6": account("BCB", "SALARY", "mule2", balance=61000)}
        city.pay("TX-5", city.now - timedelta(minutes=2), "BC-5", "BC-6", 60000)
        await report(city, "MSG-5", "TX-5", "victim2", ("BC-5",))
        await city.later(7)
        assert len(city.freezes) == 2 and not city.cases["K-2"]["closed"], (city.freezes, city.cases)
        await city.later(8)
        assert city.cases["K-2"]["closed"]["outcome"] == "RECOVERED", city.cases
        asked = [(a["case_id"], a["body"]["info"]) for a in city.actions.values() if a["type"] == "ASK_CALLER"]
        assert sorted(asked) == [("K-1", "HOW_IT_HAPPENED"), ("K-2", "HOW_IT_HAPPENED"), ("K-2", "RECENT_ACTIVITY"), ("K-2", "RECIPIENT")], asked
        applied = await db.execute("SELECT * FROM case_applied_corrections WHERE correction_id = %s", [correction])
        assert len(applied) == 1 and applied[0]["case_id"] != earlier["id"] and "stayed the same" in applied[0]["how_applied"], applied
    finally:
        await db.execute("DELETE FROM case_applied_corrections WHERE correction_id = %s", [correction])
        await db.execute("DELETE FROM officer_corrections WHERE id = %s", [correction])


async def check_clock() -> None:
    """The City's clock stood still while ours went on: corrected, and a freeze refused because of it is asked for again."""
    city = StandInCity()
    city.answers = {"HOW_IT_HAPPENED": "keu phone kore code nilo"}
    await begin(city)
    city.accounts["OH-2"] = account("OHB", "SALARY", "mule", balance=61000)
    city.transfers.clear()
    city.pay("TX-2", city.now - timedelta(minutes=3), "BC-1", "OH-2", 60000)
    run_key = (await one("SELECT run_key FROM runs WHERE source_id = %(source)s"))["run_key"]
    await db.execute("UPDATE runs SET clock_city_at = clock_city_at + interval '35 minutes' WHERE run_key = %s", [run_key])
    cases._clock_checked[run_key] = time.time()  # the last look was a moment ago, so this message is still handled with the wrong clock
    await report(city, ref="TX-2")
    assert [r.get("channel") for r in city.requests("REQUEST_FREEZE")] == ["NIGHT"], "the wrong clock should have led to the wrong channel"
    for city.says in ("soon", "23:25", None):  # a useless answer must not stop the cases
        cases._clock_checked.clear()
        await cases.load_run(run_key)
    assert abs((await cases.load_run(run_key))["city_now"] - city.now) < timedelta(minutes=1), "the clock was not corrected"
    city.now = NIGHT + timedelta(minutes=1)
    await city.later(1)  # the refusal arrives
    await city.later(15)
    assert [r.get("channel") for r in city.requests("REQUEST_FREEZE")] == ["NIGHT", "NIGHT"], "now the same request is right"
    closed = [c["closed"]["outcome"] for c in city.cases.values() if c["closed"]]
    assert closed == ["RECOVERED"], closed


async def check_held() -> None:
    """The bank never makes its freeze lasting. The case still closes in time, and the customer isn't told that the money was taken out."""
    city = StandInCity()
    city.answers, city.kind = {"HOW_IT_HAPPENED": "keu phone kore code nilo"}, "TEMPORARY"
    await begin(city)
    await report(city)
    await city.later(61)
    closed = [c["closed"] for c in city.cases.values()]
    assert [c and c["outcome"] for c in closed] == ["LOST"], closed
    assert closed[0]["message_to_caller"] == caller_message("UNFINISHED", "banglish"), closed[0]["message_to_caller"]
    assert "held only for a while" in closed[0]["report_to_bank"], closed[0]["report_to_bank"]


async def no_model_message(_run, message, _files) -> Claims:
    return Claims(intent="THEFT", language="banglish", how="NOT_ME", amount=60000, transfer_ids=[message["transfer_ref"]])


async def no_model_answer(*_args) -> AnswerFacts:
    return AnswerFacts(how="TRICKED")


async def no_model_file(*_args) -> FileFacts:
    return FileFacts(kind="OTHER", text="")


async def main() -> None:
    decisions.read_message, decisions.read_answer, decisions.read_file = no_model_message, no_model_answer, no_model_file
    worker._recovery_started = True
    await db.start()
    try:
        for check in [c for c in (check_theft, check_rule_change, check_restart, check_split, check_correction, check_clock, check_held) if not sys.argv[1:] or c.__name__.removeprefix("check_") in sys.argv[1:]]:
            started = time.perf_counter()
            await check()
            print(f"ok  {check.__name__} ({time.perf_counter() - started:.0f} s): {check.__doc__}", flush=True)
    finally:
        await begin(StandInCity())  # clears the tables
        for table in ("jobs", "runs", "inbox_events"):
            await db.execute(f"DELETE FROM {table} WHERE starts_with(run_key, %s)", [settings.source_id])
        await db.pool.close()
    print("Case self-check passed")


if __name__ == "__main__":
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(main())
