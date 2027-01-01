"""Honest or stolen? FRAUD_DECISIONS.md section 4 as code. A reason never holds a name, phone number or balance.

An account that stolen money reached is frozen unless an honest explanation fits its records. The signs decide only
when one does: a single sign proves nothing, two or more outweigh any explanation and any long history.
"""

import asyncio
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median

from .rules import Ordinary
from .tracer import CASH, DAY, EVERYDAY, Lookup, Node, Trace, dealt_before, when

HOUR = timedelta(hours=1)  # "soon after it arrives"
WEEK = timedelta(days=7)  # for first-time payers and a new SIM: an account is sold shortly before it is used
SEVERAL = 3  # first-time payers. An honest tutor or landlord can get two in one week
SIMILAR = 1.5  # times what was usual before: a raise, a bonus or a good month stays below that
BUSY_SHOP = 20  # payments in a usual month. Private accounts have far fewer
# A reader of an owner's name or a payment note can tell a university by these words.
UNIVERSITY = re.compile(r"universit|college|বিশ্ববিদ্যালয়|বিশ্ববিদ্যালয়|কলেজ", re.I)
FEE = re.compile(r"semester|tuition|admission|সেমিস্টার|ভর্তি", re.I)

SIGNS = {
    "LEAVES_FAST": "most of a larger sum left within an hour",
    "UNUSUALLY_BUSY": "far more money came in than is usual for this account",
    "NEW_PAYERS": "several people paid it for the first time within a week",
    "SIM_CHANGED": "its phone number moved to a new SIM a few days ago",
    "SHARED_PHONE": "another account that got the stolen money uses the same phone number",
}


@dataclass
class Verdict:
    decision: str  # see each function
    reason: str  # for the timeline: plain English, no name, phone number, balance or message text
    signs: list[str] = field(default_factory=list)  # LEAVES_FAST, UNUSUALLY_BUSY, NEW_PAYERS, SIM_CHANGED, SHARED_PHONE
    explanation: str | None = None  # an honest one that fits: SHOP, AGENT, REGULAR_PAYER, SEMESTER_FEE, SIMILAR_PAYMENTS
    uncertainty: str | None = None
    evidence: list[str] = field(default_factory=list)  # TX- and account IDs behind it


async def judge_claim(look: Lookup, debits: list[dict], how: str, at: datetime) -> Verdict:
    """SUPPORTED, CONTRADICTED or UNCLEAR: does the report of a theft fit the records? `how` is Claims.how.

    A payment to an honest shop can still be theft. Whether that money may be frozen is up to judge_account.
    """
    if not debits:
        return Verdict("UNCLEAR", "No payment in the records fits the report.")
    against, open_ones, signs = [], [], []
    for debit in debits:
        if debit["to_account"] == CASH:
            open_ones.append(True)
            continue
        rows, sender, receiver, theirs = await asyncio.gather(
            look.transfers(debit["from_account"]), look.account(debit["from_account"]), look.account(debit["to_account"]), look.transfers(debit["to_account"]))
        shop = _is_shop(receiver, theirs, at)
        earlier = [r for r in rows if r["dir"] == "OUT" and r["other"] == debit["to_account"] and when(r) < when(debit) - DAY]
        known = bool(earlier) or any(r["ref"] == debit["ref"] and r.get("dealt_before") for r in rows)
        proof = [debit["ref"], *(r["ref"] for r in earlier[-3:])]
        if sender.get("customer_id") and sender.get("customer_id") == receiver.get("customer_id"):
            against.append(("The money went to another account of the same customer.", proof))
        elif known and shop:
            against.append(("The customer had paid this shop before, and the shop has steady trade. This looks like a purchase, not a theft.", proof))
        elif len(_similar_months(earlier, debit["amount"])) >= 2:
            against.append(("The customer paid this account similar amounts in earlier months.", proof))
        elif how == "PAID_FOR_GOODS" and shop:
            against.append(("The customer paid an established shop for goods. That is a dispute about a sale, not a theft.", proof))
        else:
            open_ones.append(not known)
            signs += _signs(receiver, theirs, None, at)
    signs = list(dict.fromkeys(signs))
    if not open_ones:
        return Verdict("CONTRADICTED", against[0][0], evidence=[ref for _, proof in against for ref in proof])
    evidence = [debit["ref"] for debit in debits]
    doubt = "One of the payments went to someone the customer had paid before." if against or not all(open_ones) else None
    stranger = any(open_ones)
    if how in ("NOT_ME", "TRICKED") and (stranger or signs):
        what = "a payment that the customer says they did not make" if how == "NOT_ME" else "a payment that the customer was tricked into"
        reason = f"The records show {what}" + (", to a receiver they had never paid before." if stranger else ", to an account with signs of misuse.")
        return Verdict("SUPPORTED", reason, signs, uncertainty=doubt, evidence=evidence)
    if stranger and signs:
        doubt = "The customer paid for goods, but the receiver is not an established shop." if how == "PAID_FOR_GOODS" else "The customer has not said yet how it happened."
        return Verdict("SUPPORTED", f"The payment went to a receiver the customer had never paid before. {_say(signs)}", signs, uncertainty=doubt, evidence=evidence)
    return Verdict("UNCLEAR", "The payment exists, but the records alone do not show whether it was a theft.", signs, uncertainty=doubt, evidence=evidence)


def judge_account(node: Node, trace: Trace, ordinary: Ordinary | None, at: datetime) -> Verdict:
    """FREEZE or HONEST, for one account the stolen money reached."""
    if node.account_id in trace.victims:
        return Verdict("HONEST", "The money came back to the account it was taken from.", explanation="RETURNED")
    if node.reached < EVERYDAY:
        return Verdict("HONEST", "Only the amount of an everyday purchase reached this account.", explanation="EVERYDAY_PAYMENT")
    fees = _fees(node, trace)
    signs = _signs(node.record, node.transfers, ordinary, at, fees)
    if signs:  # these two mean nothing alone: people lose phones, and families share one
        sim = node.record.get("sim_changed")
        if sim and at - datetime.fromisoformat(sim) <= WEEK:
            signs.append("SIM_CHANGED")
        phone, customer = node.record.get("phone"), node.record.get("customer_id")
        twins = [n.account_id for n in trace.nodes.values() if phone and n.record.get("phone") == phone and n.record.get("customer_id") != customer]
        if twins:
            signs.append("SHARED_PHONE")
    found = _explanation(node, ordinary, at, fees)
    if found and len(signs) < 2:
        code, text, evidence = found
        doubt = f"One sign speaks against it, which proves nothing alone. {_say(signs)}" if signs else None
        return Verdict("HONEST", text, signs, code, doubt, evidence)
    evidence = [node.account_id, *node.refs]
    if found:
        return Verdict("FREEZE", f"It looks honest at first, but several signs together say otherwise. {_say(signs)}", signs, found[0],
                       "An honest explanation is still possible, so the account stays under review.", evidence)
    if signs:
        return Verdict("FREEZE", f"The stolen money came in, and no honest explanation fits the records. {_say(signs)}", signs, evidence=evidence)
    return Verdict("FREEZE", "The stolen money came in, and the records show no honest reason for it: the sender is no regular payer, and the account is no shop or agent.",
                   uncertainty="The account shows nothing unusual yet, so the owner may still explain it.", evidence=evidence)


async def judge_release(
    look: Lookup, account_id: str, freeze: dict, payer: str | None, purpose: str | None, at: datetime
) -> Verdict:
    """RELEASE or KEEP: does the owner's explanation fit the records? `payer` and `purpose` are what the owner said.

    The evidence starts with the frozen payment, which BCB and OHB want to see as the trace.
    """
    record, rows = await asyncio.gather(look.account(account_id), look.transfers(account_id))
    income = [r for r in rows if r["dir"] == "IN" and when(r) <= at]
    frozen = next((r for r in reversed(income) if r["amount"] == freeze["amount"]), None) or next(
        (r for r in reversed(income) if r["amount"] > freeze["amount"]), None)
    if record is None or frozen is None:
        return Verdict("KEEP", "No payment in the records matches the frozen amount, so the explanation can't be checked.", evidence=[account_id])
    if frozen["other"] == CASH:
        return Verdict("KEEP", "The frozen money was paid in as cash, so the records can't show who it came from.", evidence=[frozen["ref"]])
    earlier = [r for r in income if r["other"] == frozen["other"] and when(r) < when(frozen) - DAY]
    months = _similar_months(earlier, frozen["amount"])
    sender = await look.account(frozen["other"]) or {}
    named = _same_name(payer, sender.get("owner"))
    signs = _signs(record, rows, None, at)
    what = {"SALARY": "salary", "TUITION": "tuition", "RENT": "rent", "FAMILY": "family money", "SALE": "a sale"}.get(purpose or "", "income")
    evidence = [frozen["ref"], *(r["ref"] for r in earlier[-3:])]
    if not earlier:
        others = any(r["other"] not in (CASH, frozen["other"]) and r["amount"] >= EVERYDAY for r in income)
        return Verdict("KEEP", f"The customer calls it {what}, but the sender of the frozen payment never paid this account before"
                       + (", and the earlier income came from other accounts." if others else "."), signs, evidence=evidence)
    if not months:
        return Verdict("KEEP", "The sender paid this account before, but never an amount like the frozen one.", signs, evidence=evidence)
    if named is False and len(months) < 3:
        return Verdict("KEEP", "The sending account does not belong to the payer that the customer named.", signs, evidence=evidence)
    if len(months) < 2 and not named:
        return Verdict("KEEP", "The sender paid a similar amount only once before, which is too little to confirm the explanation.", signs, evidence=evidence)
    if len(signs) >= 2:
        return Verdict("KEEP", f"The sender paid this account before, but several signs together speak against a release. {_say(signs)}", signs, evidence=evidence)
    doubt = "The customer named the payer differently from the bank's record." if named is False else None
    return Verdict("RELEASE", f"The same sender paid this account similar amounts in {len(months)} earlier month{'' if len(months) == 1 else 's'}, which fits {what}"
                   + (", and the payer that the customer named owns the sending account." if named else "."), signs, "REGULAR_PAYER", doubt, evidence)


# What the records show ------------------------------------------------------------------------------------------


def _signs(record: dict, rows: list[dict], ordinary: Ordinary | None, at: datetime, fees: list[str] = ()) -> list[str]:
    """The signs that count on their own. `fees` are payments to a university, which explain a fast and busy student account."""
    larger = [r for r in rows if r["dir"] == "IN" and r["amount"] >= EVERYDAY and when(r) > at - WEEK]
    spent = [r for r in rows if r["dir"] == "OUT" and r["amount"] >= EVERYDAY and r["ref"] not in fees]
    signs = []
    if record["type"] != "AGENT" and any(  # an agent pays out all day what others pay in
        sum(out["amount"] for out in spent if timedelta(0) <= when(out) - when(r) <= HOUR) >= r["amount"] / 2 for r in larger
    ):
        signs.append("LEAVES_FAST")
    if _is_busy(record, rows, ordinary, at, bool(fees)):
        signs.append("UNUSUALLY_BUSY")
    new = {r["other"] for r in larger if r["other"] != CASH and not dealt_before(rows, r)}
    if len(new) >= SEVERAL and record["type"] not in ("BUSINESS", "AGENT"):  # strangers are their customers
        signs.append("NEW_PAYERS")
    return signs


def _is_busy(record: dict, rows: list[dict], ordinary: Ordinary | None, at: datetime, fees: bool) -> bool:
    """Far more in one day than in a usual whole month, or outside the range for its type. Shows minutes after the money
    arrives. Payday alone brings nearly a whole month's income, so it has to be clearly more than that."""
    today = [r["amount"] for r in rows if r["dir"] == "IN" and when(r) > at - DAY]
    largest, total = max(today, default=0), max(sum(today), _month(record, at))
    if largest < EVERYDAY:
        return False
    if fees and ordinary and ordinary.study_month_total:
        return total > ordinary.study_month_total
    if sum(today) > SIMILAR * _usual_month(record, at):
        return True
    before = max((r["amount"] for r in rows if r["dir"] == "IN" and when(r) <= at - DAY), default=0)
    return bool(ordinary) and (total > (ordinary.month_total or total) or largest > max(ordinary.largest or largest, before))


def _month(record: dict, at: datetime) -> int:
    return next((m["in"] for m in record["monthly"] if m["month"] == f"{at:%Y-%m}"), 0)


def _past_months(record: dict, at: datetime) -> list[dict]:
    """The last six whole months since the account was opened. A month without any payment is missing in the record."""
    known = {m["month"]: m for m in record["monthly"]}
    names, year, month = [], at.year, at.month
    for _ in range(6):
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
        names.append(f"{year}-{month:02}")
    opened = record["opened"][:7]
    whole = [n for n in names if n > opened] or [n for n in names if n == opened]
    return [known.get(n, {"month": n, "in": 0, "out": 0, "count": 0}) for n in whole]


def _usual_month(record: dict, at: datetime) -> float:
    return median([m["in"] for m in _past_months(record, at)] or [0])


def _is_shop(record: dict, rows: list[dict], at: datetime) -> bool:
    """A business with steady months and either many payments or a supplier it pays month after month."""
    months = _past_months(record, at)
    usual = _usual_month(record, at)
    if record["type"] != "BUSINESS" or not usual or not all(usual / 2 <= m["in"] <= usual * 2 for m in months):
        return False
    if median(m["count"] for m in months) >= BUSY_SHOP:
        return True
    if record["view"] != "FULL":  # its earlier payments are hidden: today has to fit its months
        return sum(r["amount"] for r in rows if r["dir"] == "IN" and when(r) > at - DAY) <= usual
    paid: dict[str, set[str]] = {}
    for r in rows:
        if r["dir"] == "OUT" and r["amount"] >= EVERYDAY and r["other"] != CASH and when(r) <= at - DAY:
            paid.setdefault(r["other"], set()).add(r["at"][:7])
    return any(len(m) >= 3 for m in paid.values())


def _explanation(node: Node, ordinary: Ordinary | None, at: datetime, fees: list[str]) -> tuple[str, str, list[str]] | None:
    """(code, text, evidence) of an honest explanation that the records confirm."""
    record, rows, kind = node.record, node.transfers, node.record["type"]
    came = [r for r in rows if r["ref"] in node.refs]
    before = [r for r in rows if when(r) < node.first_at - DAY]
    if _is_shop(record, rows, at):
        return "SHOP", "An established shop with steady months. It may keep money for goods it sold, even if the buyer's money was stolen.", [node.account_id]
    if kind == "AGENT":
        ins, outs = (sum(m[way] for m in _past_months(record, at)) for way in ("in", "out"))
        if outs and min(ins, outs) >= max(ins, outs) / 2 and median(m["count"] for m in _past_months(record, at)) >= BUSY_SHOP:
            return "AGENT", "An agent who takes in and pays out strangers' money all day, which is an agent's normal work.", [node.account_id]
    if kind == "STUDENT" and fees:
        return "SEMESTER_FEE", "A student account that passed the money on to a university or college, which is normal in the fee season.", fees
    regular: list[str] = []
    for r in came:
        past = [p for p in before if p["dir"] == "IN" and p["other"] == r["other"]]
        if len(_similar_months(past, r["amount"])) >= 2:
            regular += [p["ref"] for p in past[-2:]]
        elif not (r.get("dealt_before") and not _is_busy(record, rows, ordinary, at, False)):
            break
    else:
        if came:
            return "REGULAR_PAYER", "The same sender paid this account before, and this payment fits the earlier ones.", regular or [node.account_id]
    if kind == "PERSONAL" and came:
        largest = max(r["amount"] for r in came)
        alike = [p for p in before if p["dir"] == "IN" and p["other"] != CASH and largest / SIMILAR <= p["amount"] <= largest * SIMILAR]
        if len({p["other"] for p in alike}) >= 2 and len({p["at"][:7] for p in alike}) >= 3:
            return "SIMILAR_PAYMENTS", "Several people pay this account similar amounts every month, as with rent or tuition.", [p["ref"] for p in alike[-3:]]
    return None


def _fees(node: Node, trace: Trace) -> list[str]:
    """NB-C16: the student's payments to a university or college, if most of the money went there."""
    if node.record["type"] != "STUDENT":
        return []
    paid = []
    for r in node.transfers:
        if r["dir"] == "OUT" and r["amount"] >= EVERYDAY and when(r) >= node.first_at and r["other"] in trace.nodes:
            receiver = trace.nodes[r["other"]].record
            # A bank that isn't connected hides the owner. There a business and the payment note have to do.
            hidden = receiver.get("owner") is None and receiver["type"] == "BUSINESS" and FEE.search(r.get("memo") or "")
            if hidden or UNIVERSITY.search(receiver.get("owner") or ""):
                paid.append(r)
    return [r["ref"] for r in paid] if sum(r["amount"] for r in paid) >= node.reached / 2 else []


def _similar_months(earlier: list[dict], amount: int) -> set[str]:
    """The months in which an earlier payment was at least nearly as large."""
    return {r["at"][:7] for r in earlier if amount <= r["amount"] * SIMILAR}


def _same_name(said: str | None, owner: str | None) -> bool | None:
    """None if it can't be compared: a name is missing or written in the other script."""
    if not said or not owner or said.isascii() != owner.isascii():
        return None
    words = [{w for w in re.findall(r"\w+", unicodedata.normalize("NFC", name).casefold()) if len(w) > 2} for name in (said, owner)]
    return bool(words[0] & words[1])


def _say(signs: list[str]) -> str:
    return f"Sign{'' if len(signs) == 1 else 's'}: {'; '.join(SIGNS[sign] for sign in signs)}."
