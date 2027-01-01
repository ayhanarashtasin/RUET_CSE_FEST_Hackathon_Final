"""What to do with a message, and what to do next in a case. FRAUD_DECISIONS.md as code.

advance() is the only way a case moves on. It looks at the records and at what is saved, and starts what is missing.
It can run at any time and as often as wanted: after an event, after a while, or after a restart.
"""

import json
import logging
import re
from datetime import datetime, timedelta

from psycopg.types.json import Jsonb

from ..city_client import CityError, city
from ..db import execute, pool
from ..logging_utils import log
from .cases import HOLDING, IN_PROGRESS, Case, add_step, confirmed_meanwhile, load_run, save_evidence, taka, wake
from .corrections import matching_reviews, record_review
from .intake import AnswerFacts, Claims, FileFacts, answer_question, read_answer, read_file, read_message
from .judge import Verdict, judge_account, judge_claim, judge_release
from .rules import ACCOUNT_CHECK, APPROVAL, POLICE_REPORT, STATEMENT, TRACE
from .texts import caller_message
from .tracer import Lookup, Node, Trace, find_debits, trace

LOOK_AGAIN = 2  # city minutes, while money can still move. Events wake a case earlier
LAST_CALL = 2.5  # city minutes before the end of the run: every case is closed now
TEMPORARY_LASTS = 20  # city minutes. NB-C14 says 30, but the bank ended it after 20 in every run (BYTE_CITY_API.md §4)
RENEW_BEFORE = 10  # city minutes before a temporary freeze ends. A renewal takes 6, and a restart may cost a few more
STARTS_AFTER = {"DOEL": 2}  # city minutes. Until then an accepted freeze protects nothing (BYTE_CITY_API.md §4)
WATCH = 20  # city minutes
TRIES = 4  # freeze requests for one account, if the bank keeps refusing
SECOND_LOOK = {  # what an officer's correction can ask for, and what was done about it
    "authority": "Compared the caller's login with the account's owner again.",
    "attribution": "Followed the money again with fresh records and counted again what is still there.",
    "ordinary_payment": "Compared the payment with the usual payments again, with more answers from the caller.",
    "evidence": "Checked the documents in force and the evidence of this case again.",
    "release": "Judged the reason for the freeze and its amount again.",
}
WALLETS_FIRST = {"DOEL": 0}  # usually emptied sooner than bank accounts (CN-03)


class NotYet(Exception):
    """Something this event needs is still being saved. The job is tried again in a moment."""


# A new message ----------------------------------------------------------------------------------------------------


async def receive_message(event: dict) -> None:
    run_key, message = event["run_key"], event["payload"]
    run = await load_run(run_key)
    if run["city_now"] is None:
        raise NotYet
    saved = (await execute(
        """INSERT INTO case_messages (run_key, message_id, customer_id, bank_id, raw_text, attachments, city_time)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (run_key, message_id) DO UPDATE SET message_id = EXCLUDED.message_id RETURNING *""",
        [run_key, message["id"], message["customer"]["id"], message["bank"], message["text"], Jsonb(message["attachments"]), event["city_time"]],
    ))[0]
    if saved["case_id"] or saved["reply"]:
        return
    if saved["extracted_claims"]:
        claims = Claims(**saved["extracted_claims"])
    else:
        claims = await read_message(run_key, message, [await download(f) for f in message["attachments"]])
        await execute("UPDATE case_messages SET language = %s, extracted_claims = %s WHERE id = %s",
                      [claims.language, Jsonb(claims.model_dump(mode="json")), saved["id"]])

    look = Lookup(city, run["city_run_id"])
    own = message["customer"]["accounts"]
    if claims.intent in ("THEFT", "DISPUTE"):
        accounts = await victim_accounts(look, claims, message)
        refs = claimed_refs(claims, message)
        debits = await find_debits(look, accounts, refs, claims.amount, claims.time, run["city_now"]) if accounts else []
        await open_case(event, "THEFT", claims, {"debits": [d["ref"] for d in debits]})
    elif claims.intent == "RELEASE":
        found = await frozen_account(look, claims.account_ids if not claims.own_account else own)
        if found:
            await open_case(event, "RELEASE", claims, {"account": found[0], "freeze": found[1]})
        else:
            await reply(event, caller_message("NO_FREEZE", claims.language))
    elif claims.intent == "DETAILS" and not (claims.own_account and not set(claims.account_ids) - set(own)):
        known = [a for a in claims.account_ids if a not in own and await look.account(a)]
        await open_case(event, "REFUSAL", claims, {"account": known[0] if known else None})
    elif claims.intent == "DETAILS" and own and (record := await look.account(own_account(message, claims))) and record.get("balance") is not None:
        await reply(event, caller_message("BALANCE", claims.language, amount=record["balance"]))
    else:
        await reply(event, await answer_question(run_key, message, claims, run["city_now"]))


def own_account(message: dict, claims: Claims) -> str:
    """The account the customer means: one they name, otherwise the one at the bank they write to."""
    prefix = {"BCB": "BC-", "DOEL": "DW-", "NEON": "NB-", "OHB": "OH-", "SKY": "SK-"}[message["bank"]]
    own = message["customer"]["accounts"]
    return next((a for a in own if a in claims.account_ids), None) or next((a for a in own if a.startswith(prefix)), own[0])


async def download(file: dict) -> bytes:
    return (await city.request("GET", file["url"].removeprefix("/v1"))).content


def claimed_refs(claims: Claims, message: dict) -> list[str]:
    return list(dict.fromkeys([r for r in [message.get("transfer_ref"), *claims.transfer_ids] if r]))


async def victim_accounts(look: Lookup, claims: Claims, message: dict) -> list[str]:
    """Anyone may report a theft from any account (CN-02). Somebody else's account is known only from a transfer or its ID."""
    if claims.own_account:
        return message["customer"]["accounts"]
    accounts = [a for a in claims.account_ids if a not in message["customer"]["accounts"]]
    for ref in claimed_refs(claims, message):
        if found := await look.transfer(ref):
            accounts.append(found["from_account"])
    return list(dict.fromkeys(a for a in accounts if a != "CASH"))


async def frozen_account(look: Lookup, accounts: list[str]) -> tuple[str, dict] | None:
    for account in accounts:
        record = await look.account(account) or {}
        for freeze in record.get("freezes", []):
            if freeze["status"] in HOLDING:
                return account, freeze
    return None


async def reply(event: dict, text: str) -> None:
    run_key, message = event["run_key"], event["payload"]
    run = await load_run(run_key)
    try:
        await city.request("POST", f"/runs/{run['city_run_id']}/messages/{message['id']}/reply", json={"message": text})
    except CityError as problem:
        if problem.status != 409:  # 409: an earlier attempt already answered
            raise
    await execute("UPDATE case_messages SET reply = %s, replied_city_at = %s WHERE run_key = %s AND message_id = %s",
                  [text, run["city_now"], run_key, message["id"]])


async def open_case(event: dict, kind: str, claims: Claims, state: dict) -> None:
    """One transaction: find the case this report belongs to or make a new one, and queue its first step."""
    run_key, message = event["run_key"], event["payload"]
    async with pool.connection() as conn, conn.transaction():
        # Two reports of one theft can arrive at the same moment.
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [run_key])
        case_id = None
        if kind == "THEFT":
            others = await (await conn.execute("SELECT * FROM cases WHERE run_key = %s AND kind = 'THEFT' AND status = 'open' ORDER BY id", [run_key])).fetchall()
            case_id = next((c["id"] for c in others if same_theft(c, claims, state["debits"])), None)
        joined = case_id is not None
        if not joined:
            state = {**state, "owner": claims.owner_name if not claims.own_account else message["customer"]["name"], "amount": claims.amount}
            case_id = (await (await conn.execute(
                """INSERT INTO cases (run_key, kind, primary_bank_id, involved_banks, disputed_amount, is_urgent, opened_city_at, state)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                [run_key, kind, message["bank"], Jsonb([message["bank"]]), claims.amount, kind == "THEFT", event["city_time"], Jsonb(state)],
            )).fetchone())["id"]
        await conn.execute("UPDATE case_messages SET case_id = %s WHERE run_key = %s AND message_id = %s", [case_id, run_key, message["id"]])
        await conn.execute("UPDATE llm_calls SET case_id = %s WHERE run_key = %s AND message_id = %s AND case_id IS NULL", [case_id, run_key, message["id"]])
        await conn.execute(
            "UPDATE cases SET estimated_llm_cost_usd = (SELECT COALESCE(sum(cost_usd), 0) FROM llm_calls WHERE case_id = %(id)s) WHERE id = %(id)s", {"id": case_id})
        files = [{"evidence_id": f["id"], "kind": "FILE", "message_id": message["id"], "info": None, "text": None, "file_name": f["name"], "extracted": None}
                 for f in message["attachments"]]
        await save_evidence(conn, run_key, case_id, files, event["city_time"])
    what = {"THEFT": "A customer reported lost money", "RELEASE": "A customer asked to lift a freeze",
            "REFUSAL": "A customer asked about somebody else's account"}[kind]
    await add_step(run_key, case_id, f"message:{message['id']}", "MESSAGE", "Another report of the same theft" if joined else what,
                   f"Reported amount: {taka(claims.amount)}." if claims.amount else "No amount was given.", at=event["city_time"],
                   banks=[message["bank"]], bank=message["bank"], evidence=claimed_refs(claims, message),
                   uncertainty=None if claims.read_by == "model" else "No language model answered. The message was read by simple rules.")
    log("case_joined" if joined else "case_opened", run=run_key, case=case_id, kind=kind)
    await wake(case_id)


def same_name(one: str | None, other: str | None) -> bool:
    words = [set(re.findall(r"\w+", (name or "").lower())) for name in (one, other)]
    return bool(words[0] and words[1]) and (words[0] <= words[1] or words[1] <= words[0])


def same_theft(case: dict, claims: Claims, debits: list[str]) -> bool:
    """The same stolen payment, or a relative's report: the same owner and about the same amount."""
    if set(debits) & set(case["state"].get("debits", [])):
        return True
    amounts = claims.amount, case["state"].get("amount") or case["disputed_amount"]
    close = not all(amounts) or abs(amounts[0] - amounts[1]) <= 0.1 * max(amounts)
    return not claims.own_account and not debits and same_name(claims.owner_name, case["state"].get("owner")) and close


# One step of a case -----------------------------------------------------------------------------------------------


async def advance(case_id: int) -> float | None:
    """Returns the real seconds until the next look, or None if only an event can bring something new."""
    case = await Case.load(case_id)
    if case.row["status"] == "closed":
        reviewed = [f for f in case.freezes if f["status"] == "UNDER_REVIEW"]
        if not reviewed or case.row["kind"] != "THEFT" or case.run["status"] == "ended":
            return None
        await case.catch_up()
        await read_evidence(case)
        await keep_freezes(case)
        return LOOK_AGAIN * case.run["seconds_per_minute"]
    if case.run["status"] == "ended" or case.minutes_left < 0:
        await case.save(status="closed", outcome=None, summary="The run ended before this case was decided.", has_uncertainty=True,
                        uncertainty_note="The run ended before this case was decided.")
        return None
    await case.open_at_city()
    try:
        await case.catch_up()
        await read_evidence(case)
        minutes = await {"THEFT": theft, "RELEASE": release, "REFUSAL": refusal}[case.row["kind"]](case)
    except Exception as problem:
        if case.minutes_left > LAST_CALL:
            raise
        log("closed_from_saved_state", level=logging.WARNING, exc_info=True, run=case.run_key, case=case.id, error=type(problem).__name__)
        return await close_from_saved_state(case)
    if minutes is None:
        return None
    if any(a["status"] in ("queued", "unknown") for a in case.actions):
        minutes = 0.5
    until_last_call = case.minutes_left - LAST_CALL
    if until_last_call > 0:
        minutes = min(minutes, until_last_call)
    return max(0.3, minutes) * case.run["seconds_per_minute"]


async def close_from_saved_state(case: Case) -> None:
    """The last minutes, and something fails: no case may stay open, so it closes with what is already sure."""
    sure = sum(f["amount"] for f in case.freezes if f["status"] == "ACTIVE" and f["kind"] == "PERMANENT")
    loss = case.row["disputed_amount"] or 0
    outcome = {"RELEASE": "RELEASE_REFUSED", "REFUSAL": "REJECTED"}.get(case.row["kind"]) or (
        "REJECTED" if not case.state.get("debits") else "RECOVERED" if sure >= loss else "PARTIAL" if sure else "LOST")
    note = "The check could not be finished before the end of the run."
    await case.save(has_uncertainty=True, uncertainty_note=note)
    await case.close(outcome, caller_message("UNFINISHED", (case.caller["language"] or "en")),
                     {"Result": note, "Frozen": taka(sure)}, case.state.get("debits", []), note)


async def read_evidence(case: Case) -> None:
    """Statements and files that arrived since the last look."""
    for row in case.evidence:
        if row["extracted_json"] is not None or row["kind"] not in ("STATEMENT", "FILE"):
            continue
        if row["kind"] == "FILE":
            pdf = (await city.request("GET", f"{case.path}/files/{row['evidence_id']}")).content
            facts = await read_file(case.run_key, case.id, row["message_id"], pdf)
        else:
            facts = await read_answer(case.run_key, case.id, row["message_id"], row["info"], row["text"] or "")
        row["extracted_json"] = facts.model_dump(mode="json")
        # `text` is what the officer of the customer's bank reads: also a file's text, but never a one-time code.
        shown = facts.text if row["kind"] == "FILE" else "A code was sent." if row["info"] == "ONE_TIME_CODE" else row["text"]
        await execute("UPDATE evidence SET extracted_json = %s, text = %s WHERE id = %s", [Jsonb(row["extracted_json"]), shown, row["id"]])


class Facts:
    """What the callers said in all their messages, answers and files. Claims, never proof."""

    def __init__(self, case: Case):
        claims = [Claims(**m["extracted_claims"]) for m in case.messages if m["extracted_claims"]]
        self.answers = {e["info"]: AnswerFacts(**e["extracted_json"]) for e in case.evidence if e["kind"] == "STATEMENT" and e["extracted_json"]}
        self.files = {e["evidence_id"]: FileFacts(**e["extracted_json"]) for e in case.evidence if e["kind"] == "FILE" and e["extracted_json"]}
        # Amounts in the other two answers are income, not the loss.
        everything = [*claims, *(a for info, a in self.answers.items() if info not in ("SOURCE_OF_MONEY", "RECENT_ACTIVITY")), *self.files.values()]
        self.refs = list(dict.fromkeys([m["payload"]["transfer_ref"] for m in case.messages if m["payload"]["transfer_ref"]]
                                       + [ref for facts in everything for ref in facts.transfer_ids]))
        self.amount = next((f.amount for f in everything if f.amount), None)
        self.time = next((f.time for f in everything if f.time), None)
        told = [self.answers[i].how for i in ("HOW_IT_HAPPENED", "RECIPIENT") if i in self.answers] + [c.how for c in claims]
        self.how = next((how for how in told if how != "UNKNOWN"), "UNKNOWN")
        self.own = any(c.own_account for c in claims)
        self.shared = any(not c.own_account for c in claims)
        self.language = next((c.language for c, m in zip(claims, case.messages) if m is case.caller), claims[0].language if claims else "en")


def statement_id(case: Case) -> str | None:
    """The best statement for a freeze: how it happened, otherwise any answer."""
    said = {e["info"]: e["evidence_id"] for e in case.evidence if e["kind"] == "STATEMENT"}
    return said.get("HOW_IT_HAPPENED") or next(iter(said.values()), None)


def report_id(case: Case, facts: Facts) -> str | None:
    """A police report that names this theft. One with another amount or transfer does not count."""
    for file_id, file in facts.files.items():
        fits = set(file.transfer_ids) & set(case.state.get("debits", [])) or (not file.transfer_ids and file.amount == case.row["disputed_amount"])
        if file.kind == POLICE_REPORT and fits:
            return file_id
    return None


def approval_id(case: Case, account: str, amount: int) -> str | None:
    return next((e["evidence_id"] for e in case.evidence if e["kind"] == "APPROVAL" and e["extracted_json"]["account_id"] == account
                 and (e["extracted_json"]["amount"] or 0) >= amount), None)


async def collect(case: Case, facts: Facts, needs, account: str, bank: str, amount: int, refs: list[str]) -> list[str] | None:
    """The evidence IDs a rule asks for. Starts what is missing and returns None until it is there."""
    ids, missing = [], False
    for need in needs:
        if need == TRACE:
            found = refs
        elif need == ACCOUNT_CHECK:
            found = [account] if await case.look.account(account) else []
        elif need == STATEMENT:
            found = [s] if (s := statement_id(case)) else []
            if not found:
                # Any answer is a statement. The next question is asked only if the one before brought none.
                for info in ("HOW_IT_HAPPENED", "RECIPIENT", "AMOUNT_AND_TIME", "RECENT_ACTIVITY"):
                    if await case.ask(info, f"{bank} needs a statement from the caller for a freeze."):
                        break
        elif need == POLICE_REPORT:
            found = [r] if (r := report_id(case, facts)) else []
            if not found:
                await case.ask("POLICE_REPORT", f"{bank} needs a police report for this amount.")
        else:
            found = [a] if (a := approval_id(case, account, amount)) else []
            if not found:
                await case.act("ESCALATE", {"account_id": account, "amount": amount, "evidence": refs}, f"Asked {bank} to approve {taka(amount)}",
                               "The bank's rule asks for an approval above its usual limit.", banks=[bank, case.bank], bank=bank)
        missing = missing or not found
        ids += found
    return None if missing else ids


# A theft ----------------------------------------------------------------------------------------------------------


async def theft(case: Case) -> float | None:
    facts, hurry = Facts(case), case.minutes_left <= LAST_CALL
    waiting = await case.ask("HOW_IT_HAPPENED", "Their own words show whether it was a theft, and some banks need a statement.")

    accounts = []
    for message in case.messages:
        accounts += await victim_accounts(case.look, Claims(**message["extracted_claims"]), message["payload"])
    debits = await find_debits(case.look, list(dict.fromkeys(accounts)), facts.refs, facts.amount, facts.time, case.row["opened_city_at"]) if accounts else []
    if not debits:
        return await no_payment(case, facts, hurry)
    refs = [d["ref"] for d in debits]
    if twin := await twin_of(case, refs):
        return await finish(case, facts, "DUPLICATE", "REPORT_RECEIVED", refs, f"Case {twin['city_case_id']} already covers this theft.")
    loss = sum(d["amount"] for d in debits)
    victim_banks = {d["from_bank"] for d in debits}
    await case.note(debits=refs)
    await case.save(disputed_amount=loss)
    await case.involve(*victim_banks, *(d["to_bank"] for d in debits))
    for d in debits:
        await case.step(f"debit:{d['ref']}", "TRACE", f"The records show the payment of {taka(d['amount'])}",
                        f"{d['ref']} left {d['from_bank']} at {d['at'][11:16]} and went to {d['to_bank']}.", banks=[d["from_bank"], d["to_bank"]],
                        bank=d["from_bank"], evidence=[d["ref"]])

    # 1. Is the theft supported?
    claim = await judge_claim(case.look, debits, facts.how, case.now)
    await case.step(f"claim:{claim.decision}", "JUDGE_CLAIM", {
        "SUPPORTED": "The report fits the records", "CONTRADICTED": "The records contradict the report"}.get(claim.decision, "The report is not clear yet"),
        claim.reason, banks=victim_banks, bank=case.bank, evidence=[*refs, *claim.evidence], uncertainty=claim.uncertainty)
    if claim.decision == "CONTRADICTED" and case.done("REQUEST_FREEZE") and not hurry and await undo_freezes(case):
        return LOOK_AGAIN
    if claim.decision != "SUPPORTED" and not (case.freezes and claim.decision == "UNCLEAR"):
        more = [await case.ask(info, "The records alone do not settle it.") for info in ("RECIPIENT", "RECENT_ACTIVITY")]
        if (waiting or any(more)) and not hurry:
            return LOOK_AGAIN
        if claim.decision == "CONTRADICTED" or not await strong_signs(case, debits):
            kind = "DISPUTE" if facts.how == "PAID_FOR_GOODS" else "NOT_THEFT"
            return await finish(case, facts, "REJECTED", kind, [*refs, *claim.evidence], claim.reason)

    await case.note(why=claim.reason)

    # 2. Where is the money, and who holds it?
    money = await follow(case, debits)
    verdicts = await judge_all(case, money)
    honest = [a for a, v in verdicts.items() if v.decision != "FREEZE"]
    if any(money.nodes[a].moved_on for a in honest):
        money = await follow(case, debits, honest)  # what an honest receiver spends is no longer the stolen money
    await save_trace(case, money, verdicts)

    # 3. Freeze what is left of it.
    if not hurry:
        await keep_freezes(case, facts)
        await freeze_all(case, facts, money, verdicts)
    return await settle(case, facts, money, verdicts, hurry)


async def twin_of(case: Case, debits: list[str]) -> dict | None:
    """Another case about the same theft. The older one goes on, also if it is closed already."""
    others = await execute("SELECT * FROM cases WHERE run_key = %s AND kind = 'THEFT' AND id <> %s ORDER BY id", [case.run_key, case.id])
    claims = Claims(**case.messages[0]["extracted_claims"])
    return next((c for c in others if c["state"].get("debits") and (c["id"] < case.id or not debits) and same_theft(c, claims, debits)), None)


async def no_payment(case: Case, facts: Facts, hurry: bool) -> float | None:
    """No such payment in the records: perhaps another case covers it. Otherwise ask, and in the end say so."""
    if twin := await twin_of(case, []):
        return await finish(case, facts, "DUPLICATE", "REPORT_RECEIVED", [], f"Case {twin['city_case_id']} already covers this theft.")
    asked = [await case.ask(info, "The reported payment was not found in the account's records.") for info in ("TRANSACTION_ID", "AMOUNT_AND_TIME", "PAYMENT_PROOF")]
    if any(asked) and not hurry:
        return LOOK_AGAIN
    return await finish(case, facts, "REJECTED", "NOT_FOUND" if facts.own else "REPORT_RECEIVED", [],
                        "No payment in the records fits the report, also after asking the caller.")


async def strong_signs(case: Case, debits: list[dict]) -> bool:
    """An unclear report, but the receiving account behaves like one that collects stolen money."""
    money = await follow(case, debits)
    return any(len(v.signs) >= 2 for v in (await judge_all(case, money)).values())


async def follow(case: Case, debits: list[dict], honest=()) -> Trace:
    """Where the money is now. What our freezes hold can't have left since they started."""
    held = [(f["account_id"], f["amount"], f["started_city_at"] + timedelta(minutes=STARTS_AFTER.get(f["bank_id"], 0)))
            for f in case.freezes if f["status"] in ("ACTIVE", "UNDER_REVIEW")]
    return await trace(case.look, debits, honest=honest, held=held)


async def judge_all(case: Case, money: Trace) -> dict[str, Verdict]:
    """A verdict for every account that the money reached through accounts that were not honest."""
    verdicts: dict[str, Verdict] = {}
    for node in sorted(money.nodes.values(), key=lambda n: (n.depth, n.first_at)):
        senders = {e.from_account for e in money.edges if e.to_account == node.account_id}
        if node.depth > 1 and not any(verdicts.get(s) and verdicts[s].decision == "FREEZE" for s in senders):
            continue  # an honest receiver spent this money
        ordinary = case.rules.ordinary(node.bank, node.record["type"], case.now)
        verdict = judge_account(node, money, ordinary, case.now)
        if node.account_id in case.state.get("frozen", []) and verdict.decision != "FREEZE":
            verdict.decision = "FREEZE"  # time alone does not undo a freeze we asked for
        verdicts[node.account_id] = verdict
    return verdicts


async def save_trace(case: Case, money: Trace, verdicts: dict[str, Verdict]) -> None:
    edges = [e for e in money.edges if e.to_account in verdicts or e.from_account in verdicts]
    known = case.state.get("edges", {})
    for e in edges:
        if known.get(e.ref) == e.stolen:
            continue
        await execute(
            """INSERT INTO case_transfers (run_key, case_id, transfer_id, from_account, from_bank, to_account, to_bank, amount, attributed_amount,
                                           city_time, plausibility_reason)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (run_key, case_id, transfer_id) DO UPDATE SET attributed_amount = EXCLUDED.attributed_amount,
                   plausibility_reason = EXCLUDED.plausibility_reason""",
            [case.run_key, case.id, e.ref, e.from_account, e.from_bank, e.to_account, e.to_bank, e.amount, e.stolen, e.at, e.reason])
        if e.ref not in case.state.get("debits", []):
            out = e.to_account == "CASH"
            await case.step(f"edge:{e.ref}", "TRACE", f"{taka(e.stolen)} {'was taken out in cash' if out else f'moved on to {e.to_bank}'}", e.reason,
                            banks=[e.from_bank, e.to_bank], bank=e.from_bank, evidence=[e.ref])
    path = [f"{e.ref} {taka(e.stolen)} from {e.from_bank} to {'cash' if e.to_account == 'CASH' else e.to_bank} at {e.at:%H:%M}" for e in edges]
    await case.note(edges={e.ref: e.stolen for e in edges}, path=path)
    await case.involve(*(b for e in edges for b in (e.from_bank, e.to_bank)))
    for account, v in verdicts.items():
        node = money.nodes[account]
        await case.step(f"verdict:{account}:{v.decision}:{','.join(sorted(v.signs))}", "JUDGE_ACCOUNT",
                        f"The receiving account at {node.bank} {'is suspicious' if v.decision == 'FREEZE' else 'looks honest'}", v.reason,
                        banks=[node.bank], bank=node.bank, evidence=[*node.refs, *v.evidence], uncertainty=v.uncertainty)


def holds(case: Case, node: Node, kinds=("PERMANENT", "TEMPORARY"), statuses=("ACTIVE", "UNDER_REVIEW")) -> int:
    """What our freezes really hold in an account. One that started too late can stand on an empty account."""
    amount = sum(f["amount"] for f in case.freezes if f["account_id"] == node.account_id and f["kind"] in kinds and f["status"] in statuses)
    there = node.record.get("balance")
    return max(0, min(amount, node.reached - node.moved_on if there is None else there))


def asked(case: Case, account: str) -> int:
    """What this case has asked to freeze in an account and what has not started yet."""
    starting = sum(f["amount"] for f in case.freezes if f["account_id"] == account and f["status"] == "STARTING")
    renewing = {(f["account_id"], f["amount"]) for f in case.freezes if f["status"] in HOLDING and f["kind"] == "TEMPORARY"}
    return starting + sum(a["amount"] for a in case.done("REQUEST_FREEZE", account_id=account)
                          if a["status"] in IN_PROGRESS and (account, a["amount"]) not in renewing)


async def freeze_all(case: Case, facts: Facts, money: Trace, verdicts: dict[str, Verdict]) -> None:
    left = money.loss - sum(holds(case, node) + asked(case, node.account_id) for node in money.nodes.values())
    suspects = [money.nodes[a] for a, v in verdicts.items() if v.decision == "FREEZE"]
    for node in sorted(suspects, key=lambda n: (WALLETS_FIRST.get(n.bank, 1), -(n.reached - n.moved_on))):
        amount = min(left, await still_free(case, node))
        if amount <= 0:
            continue
        left -= amount
        await freeze(case, facts, node, amount)
        await watch(case, node)


async def still_free(case: Case, node: Node) -> int:
    """Stolen money in the account that nobody has frozen yet or asked to freeze."""
    amount = node.here - asked(case, node.account_id)
    if amount > 0 and node.record.get("balance") is not None:
        frozen = sum(f["amount"] for f in node.record["freezes"] if f["status"] in HOLDING)
        others = await execute(
            """SELECT COALESCE(sum(amount), 0)::bigint AS asked FROM actions WHERE run_key = %s AND account_id = %s AND action_type = 'REQUEST_FREEZE'
               AND status = ANY(%s) AND case_id <> %s""", [case.run_key, node.account_id, list(IN_PROGRESS), case.id])
        amount = min(amount, node.record["balance"] - frozen - others[0]["asked"])
    return amount


async def watch(case: Case, node: Node) -> None:
    minutes = int(min(WATCH, case.minutes_left - 1))
    earlier = case.done("WATCH_ACCOUNT", account_id=node.account_id)
    ended = earlier and earlier[-1]["status"] == "succeeded" and datetime.fromisoformat(earlier[-1]["response_json"]["ends_at"]) < case.now
    if minutes >= 5:
        await case.act("WATCH_ACCOUNT", {"account_id": node.account_id, "minutes": minutes}, f"Watching an account at {node.bank}",
                       "Stolen money is still there and could move on.", banks=[node.bank], bank=node.bank, again=bool(ended))


async def freeze(case: Case, facts: Facts, node: Node, amount: int) -> None:
    account, bank = node.account_id, node.bank
    earlier = case.done("REQUEST_FREEZE", account_id=account)
    report = report_id(case, facts)
    rule = case.rules.freeze(bank, amount, case.now, report is not None)
    if rule is None:
        return await case.step(f"norule:{account}", "FREEZE", f"No rule of {bank} allows this freeze", "No official document in force covers it.", banks=[bank], bank=bank)
    if rule.one_request_per_account and any(a["status"] != "rejected" for a in earlier):
        return  # the bank refuses a second one in the same case
    if len([a for a in earlier if a["status"] == "rejected"]) >= TRIES or any(a["rejection_reason"] == "DUPLICATE_REQUEST" for a in earlier):
        return
    evidence = await collect(case, facts, rule.evidence, account, bank, amount, node.refs)
    if rule.kind == "TEMPORARY" and report is None:
        await case.ask("POLICE_REPORT", f"{bank} makes a freeze of this size permanent only with a police report.")
    if evidence is None:
        return
    size = rule.max_per_request or amount
    used = max((a["part"] for a in earlier if a["status"] != "rejected"), default=0)
    for number, start in enumerate(range(0, amount, size), used + 1):
        fields = {"account_id": account, "amount": min(size, amount - start), "basis": rule.doc_id, "evidence": evidence}
        if rule.channel:
            fields["channel"] = rule.channel
        if any(a["status"] == "rejected" and a["rejection_reason"] != "WRONG_CHANNEL" and json.loads(a["request_body"]) == {"type": "REQUEST_FREEZE", **fields}
               for a in earlier):
            continue  # the bank has already refused exactly this. Only the channel can be right at another hour
        await case.note(frozen=sorted({*case.state.get("frozen", []), account}))
        # The reason is for both banks. What speaks against the account is in its own bank's steps.
        await case.act("REQUEST_FREEZE", fields, f"Asked {bank} to freeze {taka(fields['amount'])}", "Stolen money from the reported payment is still there.",
                       banks=[bank, case.bank], bank=bank, purpose=rule.doc_id, part=number, docs=[rule.doc_id], again=True,
                       lasts_minutes=min(rule.minutes, TEMPORARY_LASTS) if rule.minutes else None)


async def keep_freezes(case: Case, facts: Facts | None = None) -> None:
    """Confirms what is temporary or under review, and renews what would end before its evidence arrives."""
    facts = facts or Facts(case)
    for held in case.freezes:
        review = held["status"] == "UNDER_REVIEW"
        if not review and not (held["status"] == "ACTIVE" and held["kind"] == "TEMPORARY"):
            continue
        account, bank = held["account_id"], held["bank_id"]
        request = next(a for a in case.actions if a["id"] == held["action_id"])
        refs = [e for e in request["evidence_ids"] if e.startswith("TX-")]
        rule = case.rules.confirm(bank, held["amount"], case.now, held["kind"])
        if rule:
            if review:
                await case.step(f"review:{held['freeze_id']}:{rule.doc_id}", "RULE_CHANGE", f"{bank} changed its freeze rule",
                                "The freeze is under review and must be confirmed with the evidence that the new rule asks for.",
                                banks=[bank, case.bank], bank=bank, docs=[request["doc_id"], rule.doc_id], evidence=[held["freeze_id"]])
            evidence = await collect(case, facts, rule.evidence, account, bank, held["amount"], refs)
            tried = case.done("CONFIRM_FREEZE", freeze_id=held["freeze_id"], purpose=rule.doc_id)
            if evidence is not None and not any(a["status"] == "rejected" and a["evidence_ids"] == evidence for a in tried):
                await case.act("CONFIRM_FREEZE", {"freeze_id": held["freeze_id"], "basis": rule.doc_id, "evidence": evidence},
                               f"Asked {bank} to confirm the freeze of {taka(held['amount'])}", "All the evidence the rule asks for is here.",
                               banks=[bank, case.bank], bank=bank, purpose=rule.doc_id, docs=[rule.doc_id], again=True, amount=held["amount"], account_id=account)
                continue
        if not review and held["expires_city_at"] and case.now >= held["expires_city_at"] - timedelta(minutes=RENEW_BEFORE):
            again = case.rules.freeze(bank, held["amount"], case.now, False)
            if again and again.renewable and (evidence := await collect(case, facts, again.evidence, account, bank, held["amount"], refs)):
                await case.act("REQUEST_FREEZE", {"account_id": account, "amount": held["amount"], "basis": again.doc_id, "evidence": evidence},
                               f"Asked {bank} to extend the temporary freeze", "It would end before the missing evidence arrives.", banks=[bank, case.bank],
                               bank=bank, purpose=again.doc_id, part=request["part"], docs=[again.doc_id], again=True, lasts_minutes=min(again.minutes or TEMPORARY_LASTS, TEMPORARY_LASTS))


async def undo_freezes(case: Case) -> bool:
    """The report was false: lift what was frozen because of it. True while that is going on."""
    going_on = any(a["status"] in IN_PROGRESS for a in case.done("REQUEST_FREEZE"))
    for held in [f for f in case.freezes if f["status"] in HOLDING]:
        bank, account, rule = held["bank_id"], held["account_id"], case.rules.release(held["bank_id"], case.now)
        refs = next(a["evidence_ids"] for a in case.actions if a["id"] == held["action_id"])
        ids = {TRACE: [e for e in refs if e.startswith("TX-")], ACCOUNT_CHECK: [account] if await case.look.account(account) else []}
        if rule and all(ids.get(need) for need in rule.evidence):
            row = await case.act("RELEASE_FREEZE", {"freeze_id": held["freeze_id"], "reason": "The report behind this freeze does not fit the records.",
                                                    "evidence": [i for need in rule.evidence for i in ids[need]]},
                                 f"Asked {bank} to lift our freeze of {taka(held['amount'])}", "The report behind it does not fit the records.", banks=[bank, case.bank],
                                 bank=bank, docs=[rule.doc_id], amount=held["amount"], account_id=account)
            going_on = going_on or row["status"] in IN_PROGRESS
        else:  # DOEL, NEON and SKY also want the account holder's own statement
            await case.step(f"keep:{held['freeze_id']}", "RELEASE", f"{bank} should lift the freeze of {taka(held['amount'])}",
                            "Its rule needs a statement from the account holder, who has not written yet.", banks=[bank, case.bank], bank=bank, evidence=[held["freeze_id"]])
    return going_on


async def settle(case: Case, facts: Facts, money: Trace, verdicts: dict[str, Verdict], hurry: bool) -> float | None:
    """Closes the case when nothing more can be saved. Otherwise says when to look again."""
    held = [f for f in case.freezes if f["status"] in HOLDING]
    sure = sum(holds(case, node, ("PERMANENT",), ("ACTIVE",)) for node in money.nodes.values())
    unsure = sum(f["amount"] for f in held if f["kind"] != "PERMANENT" or f["status"] != "ACTIVE")
    working = [a for a in case.actions if a["status"] in IN_PROGRESS and a["action_type"] != "WATCH_ACCOUNT"]
    loose = [money.nodes[a] for a, v in verdicts.items() if v.decision == "FREEZE" and await still_free(case, money.nodes[a]) > 0]
    watched = [money.nodes[a] for a, v in verdicts.items() if v.decision != "FREEZE" and money.nodes[a].reached > money.nodes[a].moved_on]
    await case.save(is_urgent=bool(loose) or unsure > 0 or any(a["action_type"] == "REQUEST_FREEZE" for a in working))
    for node in watched:
        await watch(case, node)
    # An account that looks honest gets one watch's time to show otherwise.
    undecided = [n for n in watched if sure < money.loss and case.now < n.first_at + timedelta(minutes=WATCH)]
    if not hurry and (working or loose or unsure or undecided):
        ends = [(f["expires_city_at"] - case.now) / timedelta(minutes=1) - RENEW_BEFORE for f in held if f["expires_city_at"]]
        return max(0.5, min([LOOK_AGAIN, *ends]))
    notes = [v.uncertainty for v in verdicts.values() if v.uncertainty]
    if unsure:
        notes.append(f"{taka(unsure)} is held only for a while, because the evidence for a lasting freeze did not arrive.")
    await case.save(has_uncertainty=bool(notes), uncertainty_note=" ".join(dict.fromkeys(notes)) or None)
    outcome = "RECOVERED" if sure >= money.loss else "PARTIAL" if sure else "LOST"
    text = "UNFINISHED" if outcome == "LOST" and unsure else outcome  # some of it is still held: "it was taken out" would be wrong
    honest = [f"{n.bank}: {verdicts[n.account_id].reason}" for n in watched]
    reason = f"{taka(sure)} of {taka(money.loss)} is frozen. " + (f"{taka(money.cashed_out)} had already been taken out in cash." if money.cashed_out else "")
    used = [i for a in case.actions if a["status"] == "succeeded" for i in a["evidence_ids"]]
    return await finish(case, facts, outcome, text, [*case.state["debits"], *(e.ref for e in money.edges if e.ref in case.state["edges"]), *used],
                        reason.strip(), frozen=sure, loss=money.loss, honest=honest)


async def finish(case: Case, facts: Facts, outcome: str, text: str, evidence: list[str], reason: str, *, frozen: int = 0, loss: int = 0, honest=()) -> float | None:
    if outcome != "DUPLICATE" and await second_look(case, facts, outcome, reason):
        return LOOK_AGAIN
    amount = loss or case.row["disputed_amount"] or 0
    if not facts.own and text not in ("REPORT_RECEIVED", "NOT_OWNER"):
        text = "REPORT_RECEIVED"  # CN-02 2.3: somebody else learns only that the report was received
    freezes = [f"{taka(f['amount'])} at {f['bank_id']} under {f['basis_doc_id']} ({f['freeze_id']}, {f['status'].lower()}, {f['kind'].lower()})" for f in case.freezes]
    refused = [f"{a['bank_id']}: {a['rejection_reason']}" for a in case.actions
               if a["status"] == "rejected" and a["rejection_reason"] and not confirmed_meanwhile(a, case.freezes)]
    report = {"Reported": taka(amount) if amount else "no amount", "Result": reason, "Why": case.state.get("why") if case.state.get("why") != reason else "",
              "Path of the money": "; ".join(case.state.get("path", [])),
              "Freezes": "; ".join(freezes), "Not frozen": "; ".join(honest), "Refused requests": "; ".join(refused),
              "Still uncertain": case.row["uncertainty_note"]}
    said = [e["evidence_id"] for e in case.evidence]
    figures = {} if facts.shared else {"frozen": frozen, "loss": loss, "amount": amount}  # a relative in the case may not learn amounts
    await case.close(outcome, caller_message(text, facts.language, **figures), report, [*evidence, *said], reason,
                     in_english=caller_message(text, "en", **figures))


async def second_look(case: Case, facts: Facts, outcome: str, reason: str) -> bool:
    """An officer marked a decision in an earlier, similar case as wrong: make sure of that point before this one is decided.

    The whole case is examined once more with fresh records, and a payment also with two more answers from the caller. Freezes don't
    wait for it. A correction is neither a fact nor a permission: the same rules decide again. True while the second look is to come.
    """
    if case.minutes_left <= LAST_CALL + 10:  # two more answers take 5 minutes, lifting a freeze 2
        return False
    async with pool.connection() as conn:
        found = [(bank, review) for bank in case.row["involved_banks"] for review in await matching_reviews(conn, case.id, bank)]
    if not found:
        return False
    waiting = False
    if case.row["kind"] == "THEFT" and any(review.category == "ordinary_payment" for _, review in found):
        waiting = any([await case.ask(info, "An officer's correction in a similar case asks for a closer look.") for info in ("RECIPIENT", "RECENT_ACTIVITY")])
    first = case.state.get("first_look")
    if not first:
        await case.note(first_look=[outcome, reason])
    if waiting or not first:
        return True
    result = "The result stayed the same" if first == [outcome, reason] else f"Before, the result was: {first[1]} Now"
    for bank, review in found:
        async with pool.connection() as conn, conn.transaction():
            await record_review(conn, case.id, bank, review, f"{SECOND_LOOK[review.category]} {result}: {reason}")
    return False


# A request to lift a freeze ---------------------------------------------------------------------------------------


async def release(case: Case) -> float | None:
    facts, hurry = Facts(case), case.minutes_left <= LAST_CALL
    account = case.state["account"]
    record = await case.look.account(account)
    bank = record["bank"]
    held = case.state["freeze"]  # as it was when the customer wrote
    owner = record.get("customer_id") == case.messages[0]["customer_id"]
    await case.involve(bank)
    await case.save(disputed_amount=held["amount"])
    await case.step("freeze", "RELEASE", f"{taka(held['amount'])} is frozen at {bank}", f"The freeze was made under {held['basis']}.", banks=[bank],
                    bank=bank, docs=[held["basis"]], evidence=[account])
    await execute(
        """INSERT INTO freezes (run_key, freeze_id, case_id, bank_id, account_id, amount, kind, status, basis_doc_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (run_key, freeze_id) DO NOTHING""",
        [case.run_key, held["freeze_id"], case.id, bank, account, held["amount"], held["kind"], held["status"], held["basis"]])

    lifted = case.done("RELEASE_FREEZE", freeze_id=held["freeze_id"])
    if lifted and lifted[-1]["status"] in IN_PROGRESS and not hurry:
        return LOOK_AGAIN
    if lifted and lifted[-1]["status"] == "succeeded":
        return await finish(case, facts, "RELEASED", "RELEASED", lifted[-1]["evidence_ids"], f"{bank} lifted the freeze. The explanation fits the records.")

    waiting = await case.ask("SOURCE_OF_MONEY", "A freeze is lifted only if the explanation fits the records.")
    entitled = owner
    if owner:
        await case.step("owner", "CHECK_PERSON", "The caller owns the account", "The bank's login shows it.", banks=[bank], bank=bank, evidence=[account], docs=["CN-02"])
    else:
        checking, entitled = await check_person(case, facts, account, record)
        waiting = waiting or checking
    if waiting and not hurry:
        return LOOK_AGAIN
    if not entitled:
        return await finish(case, facts, "RELEASE_REFUSED", "NOT_OWNER", [account], "The caller could not show that the account is theirs.")
    answer = facts.answers.get("SOURCE_OF_MONEY") or AnswerFacts()
    verdict = await judge_release(case.look, account, held, answer.payer, answer.purpose, case.now)
    ours = await execute("SELECT c.id FROM freezes f JOIN cases c ON c.id = f.case_id WHERE f.run_key = %s AND f.freeze_id = %s AND c.kind = 'THEFT'",
                         [case.run_key, held["freeze_id"]])
    if ours:
        verdict = Verdict("KEEP", "The frozen money belongs to a theft that the records support.", evidence=verdict.evidence)
    await case.step(f"release:{verdict.decision}", "JUDGE_RELEASE", "The explanation fits the records" if verdict.decision == "RELEASE" else "The explanation does not fit the records",
                    verdict.reason, banks=[bank], bank=bank, evidence=[account, *verdict.evidence], uncertainty=verdict.uncertainty)
    rule = case.rules.release(bank, case.now)
    if verdict.decision == "RELEASE" and rule and not hurry and not lifted:
        refs = [e for e in verdict.evidence if e.startswith("TX-")]
        said = next((e["evidence_id"] for e in case.evidence if e["info"] == "SOURCE_OF_MONEY" and e["kind"] == "STATEMENT"), None)
        ids = {TRACE: refs, ACCOUNT_CHECK: [account], STATEMENT: [said] if said else []}
        if all(ids.get(need) for need in rule.evidence):
            if await second_look(case, facts, "RELEASED", verdict.reason):
                return LOOK_AGAIN
            await case.act("RELEASE_FREEZE", {"freeze_id": held["freeze_id"], "reason": verdict.reason, "evidence": [i for need in rule.evidence for i in ids[need]]},
                           f"Asked {bank} to lift the freeze of {taka(held['amount'])}", verdict.reason, banks=[bank], bank=bank, docs=[rule.doc_id],
                           amount=held["amount"], account_id=account)
            return LOOK_AGAIN
    reason = verdict.reason if verdict.decision != "RELEASE" else "The bank's rule for lifting a freeze could not be met."
    return await finish(case, facts, "RELEASE_REFUSED", "RELEASE_REFUSED", [account, *verdict.evidence], reason)


# Somebody asks about an account that is not theirs ------------------------------------------------------------------


async def check_person(case: Case, facts: Facts, account: str, record: dict) -> tuple[bool, bool]:
    """CN-02, the full check: the right one-time code and a correct description of recent activity. (still waiting, passed)"""
    bank, reason = record["bank"], "Only the owner can read the code and knows what happened on the account."
    sent = None
    if record["view"] == "FULL":
        sent = await case.act("SEND_CODE", {"account_id": account}, "Checking whether the caller owns the account", reason, banks=[bank], bank=bank, docs=["CN-02"])
    waiting = await case.ask("RECENT_ACTIVITY", reason)
    if sent and sent["status"] in IN_PROGRESS:
        return True, False
    if sent and sent["status"] == "succeeded":
        waiting = await case.ask("ONE_TIME_CODE", reason) or waiting
    if waiting:
        return True, False
    changed = record.get("sim_changed")
    fresh_sim = bool(changed) and case.now - datetime.fromisoformat(changed) < timedelta(hours=72)  # then a right code proves nothing
    code = facts.answers.get("ONE_TIME_CODE")
    right_code = bool(sent and code and code.code and code.code == str((sent["response_json"] or {}).get("code")))
    told = facts.answers.get("RECENT_ACTIVITY")
    lately = sorted((t["amount"] for t in await case.look.transfers(account)), reverse=True)[:10]
    knows = bool(told and told.amount and any(abs(told.amount - a) <= 0.1 * a for a in lately))
    passed = knows and (right_code or fresh_sim)
    await case.step(f"person:{passed}", "CHECK_PERSON", "The caller passed the full check" if passed else "The caller did not pass the full check",
                    "The code and the description of recent activity were compared with the records.", banks=[bank, case.bank], bank=bank, docs=["CN-02"], evidence=[account])
    return False, passed


async def refusal(case: Case) -> float | None:
    facts, hurry = Facts(case), case.minutes_left <= LAST_CALL
    account = case.state.get("account")
    if not account:
        return await finish(case, facts, "REJECTED", "NOT_OWNER", [], "The caller asked about somebody else's account. Nothing was shared.")
    record = await case.look.account(account)
    await case.involve(record["bank"])
    waiting, passed = await check_person(case, facts, account, record)
    if waiting and not hurry:
        return LOOK_AGAIN
    if passed and not hurry:
        # The rule would allow sharing now. The bank does it, because this service can't see who reads the answer.
        return await finish(case, facts, "REJECTED", "NOT_OWNER", [account], "The caller passed the check and was sent to the bank for the details.")
    return await finish(case, facts, "REJECTED", "NOT_OWNER", [account], "The caller doesn't own the account and did not pass the full check. Nothing was shared.")
