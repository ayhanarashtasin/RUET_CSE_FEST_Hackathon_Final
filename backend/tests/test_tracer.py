"""Self-check for the tracer and the judge. From backend/:  uv run python tests/test_tracer.py

All records are invented: no network, no database, no model. A pass is NOT a Runner pass.
"""

import asyncio
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domain.judge import judge_account, judge_claim, judge_release  # noqa: E402
from app.domain.rules import Ordinary  # noqa: E402
from app.domain.tracer import Lookup, find_debits, trace  # noqa: E402

BANKS = {"BC": "BCB", "NB": "NEON", "DW": "DOEL", "OH": "OHB", "SK": "SKY", "CA": "CASH"}
PAST = ["2026-08", "2026-07", "2026-06", "2026-05", "2026-04", "2026-03"]
STUDENT = Ordinary("NB-X1", 20_000, 7_500, 60_000, "NB-X2")
PERSONAL, AGENT, SHOP = Ordinary("DW-X1", 70_000, 45_000), Ordinary("DW-X1", 65_000, 9_000), Ordinary("BC-X1", None, None)


def at(text: str) -> datetime:
    """"21:05" is on the night of the test, "00:10" after its midnight, "06-04 10:00" some months earlier."""
    if " " in text:
        return datetime.fromisoformat(f"2026-{text.replace(' ', 'T')}:00+06:00")
    return datetime.fromisoformat(f"2026-09-{'16' if text < '12' else '15'}T{text}:00+06:00")


class NotFound(Exception):
    status = 404


class City:
    """Answers GET requests from invented records the way the City does, as they are at the moment `now`."""

    def __init__(self):
        self.accounts, self.payments, self.asked, self.now = {}, [], [], "23:59"

    def open(self, *names: str, kind="PERSONAL", usual=8_800, own=2_700, count=8, opened="2021-05-03", months=None, **more):
        for name in names:
            number = name.split("-")[1]
            months = months or [(m, usual, usual - 300, count) for m in PAST]
            self.accounts[name] = {"view": "FULL", "type": kind, "opened": opened, "months": months, "own": own, "customer_id": f"C-{number}",
                                   "owner": f"Owner {number}", "phone": f"01XXX-{number:0>6}", "sim_changed": None, "freezes": []} | more

    def pay(self, when: str, source: str, target: str, amount: int, memo: str = "") -> str:
        ref = f"TX-{len(self.payments) + 1}"
        self.payments.append({"ref": ref, "at": at(when).isoformat(), "amount": amount, "memo": memo, "from_account": source,
                              "from_bank": BANKS[source[:2]], "to_account": target, "to_bank": BANKS[target[:2]]})
        return ref

    async def request(self, method: str, path: str):
        self.asked.append(path)
        _, _, run, kind, name, *part = path.split("/")
        assert (method, run) == ("GET", "R-7")
        seen = [p for p in self.payments if datetime.fromisoformat(p["at"]) <= at(self.now)]
        if kind == "transfers":
            body = next((p for p in seen if p["ref"] == name), None)
        elif body := self.accounts.get(name):
            body = self._rows(name, seen) if part else self._account(name, seen)
        if body is None:
            raise NotFound(name)
        return type("Answer", (), {"json": lambda _: body})()

    def _rows(self, name: str, seen: list[dict]) -> dict:
        rows, full = [], self.accounts[name]["view"] == "FULL"
        for p in sorted(seen, key=lambda p: p["at"]):
            if name not in (p["from_account"], p["to_account"]):
                continue
            way, side = ("OUT", "to") if p["from_account"] == name else ("IN", "from")
            row = {"ref": p["ref"], "at": p["at"], "dir": way, "amount": p["amount"], "other_bank": p[f"{side}_bank"]}
            other = p[f"{side}_account"]
            if full:
                rows.append(row | {"other": other, "memo": p["memo"]})
            elif p["at"] >= "2026-09-15":  # a bank that isn't connected shows tonight only
                rows.append(row | {"dealt_before": any(q["at"] < "2026-09-15" and {q["from_account"], q["to_account"]} == {name, other} for q in seen)})
        return {"account_id": name, "transfers": rows[::-1]}

    def _account(self, name: str, seen: list[dict]) -> dict:
        a = self.accounts[name]
        ways = {way: sum(p["amount"] for p in seen if p[f"{side}_account"] == name and p["at"] >= "2026-09") for way, side in (("in", "to"), ("out", "from"))}
        months = [{"month": "2026-09", **ways, "count": 2}, *({"month": m, "in": i, "out": o, "count": n} for m, i, o, n in a["months"])]
        body = {"account_id": name, "bank": BANKS[name[:2]], "view": a["view"], "type": a["type"], "opened": a["opened"], "monthly": months}
        if a["view"] != "FULL":
            return body | {"own_freezes": []}
        private = {k: a[k] for k in ("customer_id", "owner", "phone", "sim_changed", "freezes")}
        return body | private | {"balance": a["own"] + ways["in"] - ways["out"]}


def look(city: City, now: str) -> Lookup:
    city.now = now
    return Lookup(city, "R-7")


async def follow(city: City, now: str, *refs: str, **options):
    """Traces these debits and checks that no money was lost or counted twice."""
    records = look(city, now)
    result = await trace(records, [await records.transfer(ref) for ref in refs], **options)
    left = sum(n.reached - n.moved_on for n in result.nodes.values())
    assert result.loss == left + result.cashed_out, (result.loss, left, result.cashed_out)
    assert len({e.ref for e in result.edges}) == len(result.edges)
    return result


def here(result) -> dict[str, int]:
    return {name: node.here for name, node in result.nodes.items()}


def mule_city(**mule) -> City:
    """A victim, BC-1, and an ordinary looking account that gets the money, NB-2."""
    city = City()
    city.open("BC-1", usual=90_000, own=200_000)
    city.open("NB-2", **mule)
    city.open("DW-3", "OH-4", "NB-5")
    return city


# Following the money ------------------------------------------------------------------------------------------------


async def check_split_and_commission():
    city = mule_city(own=1_900)
    stolen = city.pay("21:00", "BC-1", "NB-2", 42_000)
    city.pay("21:03", "DW-3", "NB-2", 300)  # a small payment to the mule must not hide the stolen money
    city.pay("21:04", "NB-2", "DW-3", 26_000)
    city.pay("21:06", "NB-2", "OH-4", 13_000)
    city.pay("21:07", "NB-2", "BC-1", 400)  # shopping: out of its own money
    last = city.pay("21:30", "DW-3", "CASH", 26_000)
    result = await follow(city, "21:05", stolen)
    assert here(result) == {"NB-2": 16_000, "DW-3": 26_000}, here(result)
    result = await follow(city, "21:40", stolen)
    assert here(result) == {"NB-2": 3_000, "DW-3": 0, "OH-4": 13_000}, here(result)  # NB-2 kept a commission
    assert (result.cashed_out, result.nodes["OH-4"].depth, result.nodes["OH-4"].refs) == (26_000, 2, ["TX-4"])
    assert result.edges[-1].ref == last and "cash 26 minutes" in result.edges[-1].reason


async def check_two_victims_in_one_mule():
    city = mule_city()
    city.open("OH-6", own=90_000)
    first = city.pay("20:00", "BC-1", "NB-2", 31_000)
    other = city.pay("20:20", "OH-6", "NB-2", 52_000)
    city.pay("20:25", "NB-2", "CASH", 49_000)  # the newest money: the other victim's
    assert here(await follow(city, "20:30", first)) == {"NB-2": 31_000}
    assert here(await follow(city, "20:30", other)) == {"NB-2": 3_000}
    city.pay("20:40", "NB-2", "DW-3", 19_000)  # the last 3,000 of the other victim, then 16,000 of the first
    assert here(await follow(city, "20:50", first)) == {"NB-2": 15_000, "DW-3": 16_000}
    assert here(await follow(city, "20:50", other)) == {"NB-2": 0, "DW-3": 3_000}


async def check_two_victims_in_one_payment():
    city = mule_city()
    city.open("OH-6", own=90_000)
    first, other = city.pay("20:00", "BC-1", "NB-2", 31_000), city.pay("20:20", "OH-6", "NB-2", 52_000)
    city.pay("20:25", "NB-2", "DW-3", 83_000)
    city.pay("20:30", "DW-3", "OH-4", 60_000)  # the 52,000 that reached NB-2 last, then 8,000 of the first victim
    assert here(await follow(city, "20:40", first)) == {"NB-2": 0, "DW-3": 23_000, "OH-4": 8_000}
    assert here(await follow(city, "20:40", other)) == {"NB-2": 0, "DW-3": 0, "OH-4": 52_000}


async def check_loop_and_same_minute():
    city = mule_city()
    stolen = city.pay("21:00", "BC-1", "NB-2", 21_000)
    city.pay("21:00", "NB-2", "DW-3", 21_000)
    city.pay("21:00", "DW-3", "NB-2", 21_000)
    city.pay("21:01", "NB-2", "OH-4", 21_000)
    city.pay("21:02", "OH-4", "BC-1", 5_000)  # back to the victim, whose own payments are not followed
    city.pay("21:03", "BC-1", "NB-5", 8_000)
    result = await follow(city, "21:30", stolen)
    assert here(result) == {"NB-2": 0, "DW-3": 0, "OH-4": 16_000, "BC-1": 5_000}, here(result)
    assert judge_account(result.nodes["BC-1"], result, PERSONAL, at("21:30")).explanation == "RETURNED"
    again = city.pay("21:10", "BC-1", "NB-8", 13_000)  # paid something back, the customer pays again
    city.open("NB-8")
    result = await follow(city, "21:30", stolen, again)
    assert here(result) == {"NB-2": 0, "DW-3": 0, "OH-4": 16_000, "BC-1": 5_000, "NB-8": 13_000} and result.nodes["NB-8"].depth == 1


async def check_order_within_a_minute():
    """OH-4 is known first, so the trace meets the last payment before it knows that DW-3 has stolen money."""
    city = mule_city()
    first, second = city.pay("20:55", "BC-1", "OH-4", 13_000), city.pay("21:00", "BC-1", "NB-2", 31_000)
    city.pay("21:05", "NB-2", "DW-3", 31_000)
    city.pay("21:05", "DW-3", "OH-4", 31_000)
    assert here(await follow(city, "21:10", first, second)) == {"OH-4": 44_000, "NB-2": 0, "DW-3": 0}
    # NB-5 is known first and lists the 20:10 payment, but DW-3 got the money before it paid NB-5.
    city = mule_city(own=0)
    city.open("DW-3", own=0)
    refs = [city.pay("20:00", "BC-1", "NB-5", 13_000), city.pay("20:05", "BC-1", "DW-3", 4_500), city.pay("20:06", "BC-1", "NB-2", 31_000)]
    city.pay("20:10", "NB-2", "DW-3", 31_000)
    city.pay("20:10", "DW-3", "NB-5", 35_500)
    assert here(await follow(city, "20:20", *refs)) == {"NB-5": 48_500, "DW-3": 0, "NB-2": 0}


async def check_freezes_and_own_money():
    """The account has plenty of its own money. After our freeze a cash-out must come out of that."""
    city = mule_city(own=71_000)
    stolen = city.pay("21:00", "BC-1", "NB-2", 52_000)
    city.pay("21:40", "NB-2", "CASH", 52_000)
    held = [("NB-2", 52_000, at("21:20"))]
    city.accounts["NB-2"]["freezes"] = [{"freeze_id": "FZ-1", "amount": 52_000, "status": "ACTIVE"}]
    result = await follow(city, "21:50", stolen, held=held)
    assert (result.cashed_out, result.nodes["NB-2"].moved_on, result.nodes["NB-2"].here) == (0, 0, 0)
    # Someone else's freeze leaves only what is not frozen. One that is still starting holds nothing yet.
    for status, left in (("STARTING", 52_000), ("ACTIVE", 23_000)):
        city.accounts["NB-2"]["freezes"] = [{"freeze_id": "FZ-2", "amount": 100_000, "status": status}]
        assert here(await follow(city, "21:30", stolen)) == {"NB-2": left}


async def check_unconnected_bank():
    city = mule_city(view="LIMITED")
    city.open("SK-7", view="LIMITED", usual=5_000)
    stolen = city.pay("21:00", "BC-1", "NB-2", 40_000)
    city.pay("21:05", "NB-2", "SK-7", 37_000)
    result = await follow(city, "21:10", stolen)
    assert here(result) == {"NB-2": 3_000, "SK-7": 37_000}
    assert judge_account(result.nodes["SK-7"], result, None, at("21:10")).decision == "FREEZE"
    assert len(city.asked) == len(set(city.asked)), "a record was fetched twice in one pass"


async def check_lookup():
    city = mule_city()
    records = look(city, "20:00")
    city.pay("21:00", "BC-1", "NB-2", 5_000)
    assert await records.transfer("TX-1") is None and await records.account("NB-99") is None  # not yet, and never
    assert await records.transfer("TX-1/../../accounts/NB-2") is None and await records.account("../R-8") is None
    assert len(city.asked) == 2, "text from a caller ended up in a URL"


# What the report is about ---------------------------------------------------------------------------------------------


async def check_debits():
    city = mule_city()
    city.open("DW-8", own=33_000)  # the victim's wallet
    city.pay("06-04 10:00", "BC-1", "OH-9", 7_200, "rent")
    city.open("OH-9")
    rent = city.pay("19:30", "BC-1", "OH-9", 7_200, "rent")
    first = city.pay("21:00", "BC-1", "NB-2", 31_000)
    city.pay("21:01", "BC-1", "NB-5", 450)
    second = city.pay("21:02", "BC-1", "DW-3", 15_000)
    city.pay("21:03", "BC-1", "DW-8", 4_000)  # to their own wallet
    city.pay("21:04", "BC-1", "OH-9", 3_000)  # to someone they had paid before
    wallet = city.pay("22:10", "DW-8", "OH-4", 13_000)

    async def found(refs=(), amount=None, clock=None, now="22:30", accounts=("BC-1", "DW-8")):
        return [d["ref"] for d in await find_debits(look(city, now), list(accounts), list(refs), amount, clock, at(now))]

    assert await found([first]) == [first, second]  # minutes later, to another stranger
    assert await found([first], 59_000) == [first, second, wallet]  # up to the claimed total
    assert await found([first], 51_000) == [first, second]
    assert await found([], 31_000) == [first, second]
    assert await found([], 46_000) == [first, second]  # no single payment has that amount
    assert await found([], 14_000, "22:15") == [wallet]  # a wrong amount
    assert await found([], None, "22:05") == [wallet]
    assert await found([], 7_200) == [rent]  # the records contain it, so the claim can be judged
    assert await found(["TX-77", "nonsense"], 31_000) == [first, second]  # an ID that does not exist
    assert await found([first], accounts=["DW-8"]) == []  # somebody else's payment
    assert await found() == [] and await found([], 400_000) == []
    late = city.pay("23:50", "BC-1", "NB-5", 8_000)
    assert await found([], None, "23:55", now="00:20") == [late]  # the evening before


async def check_claims():
    city = mule_city()
    city.open("BC-10", kind="BUSINESS", usual=80_000, own=300_000)
    city.open("OH-11", kind="BUSINESS", usual=150_000, count=60)
    for month in ("05", "06", "07", "08"):
        city.pay(f"{month}-20 12:00", "BC-10", "OH-11", 60_000, "goods")
        city.pay(f"{month}-02 09:00", "BC-1", "OH-4", 11_000)
    city.pay("08-11 17:00", "BC-1", "BC-10", 3_000)
    shop, stranger = city.pay("20:00", "BC-1", "BC-10", 17_500), city.pay("21:00", "BC-1", "NB-2", 31_000)
    rent, own, new = city.pay("20:10", "BC-1", "OH-4", 12_500), city.pay("20:20", "BC-1", "DW-12", 8_000), city.pay("20:30", "NB-5", "BC-10", 15_000)
    city.open("DW-12", customer_id="C-1")

    async def judge(how, *refs):
        records = look(city, "21:05")
        return await judge_claim(records, [await records.transfer(ref) for ref in refs], how, at("21:05"))

    for ref in (shop, rent, own):  # bought there before, pays it every month, their own wallet
        verdict = await judge("NOT_ME", ref)
        assert verdict.decision == "CONTRADICTED" and ref in verdict.evidence, (ref, verdict)
    for how in ("NOT_ME", "TRICKED", "UNKNOWN", "PAID_FOR_GOODS"):  # far too much money for that account
        assert (await judge(how, stranger)).decision == "SUPPORTED", how
    assert (await judge("PAID_FOR_GOODS", new)).decision == "CONTRADICTED"  # an ordinary goods dispute
    assert (await judge("TRICKED", new)).decision == "SUPPORTED"  # a real theft can end in an honest shop
    assert (await judge("UNKNOWN", new)).decision == "UNCLEAR" and (await judge("NOT_ME")).decision == "UNCLEAR"
    mixed = await judge("NOT_ME", stranger, rent)
    assert mixed.decision == "SUPPORTED" and mixed.uncertainty


# Honest or stolen? ------------------------------------------------------------------------------------------------------


async def verdict(city: City, now: str, ref: str, account: str, ordinary=PERSONAL):
    result = await follow(city, now, ref)
    found = judge_account(result.nodes[account], result, ordinary, at(now))
    record = city.accounts[account]
    for private in (record["owner"], record["phone"], str(record["own"])):
        assert private not in f"{found.reason} {found.uncertainty}"
    return found


async def check_mules():
    city = mule_city()
    for victim in ("OH-20", "OH-21", "OH-22"):
        city.open(victim, own=51_000)
    ref = city.pay("21:00", "BC-1", "NB-2", 31_000)
    early = await verdict(city, "21:01", ref, "NB-2")
    assert (early.decision, early.signs) == ("FREEZE", ["UNUSUALLY_BUSY"])  # nothing has left yet
    small = city.pay("21:10", "BC-1", "DW-3", 4_000)
    quiet = await verdict(city, "21:11", small, "DW-3")
    assert (quiet.decision, quiet.signs) == ("FREEZE", []) and quiet.uncertainty  # no reason for the money either
    # A sold account: years of regular salary, then a new SIM, four first payers in a week, and the money leaves at once.
    city.open("BC-30", kind="SALARY", usual=40_000, own=21_000, opened="2020-02-01", sim_changed=at("09-12 11:00").isoformat())
    city.open("BC-31", phone=city.accounts["BC-30"]["phone"])
    city.open("OH-32", kind="BUSINESS", usual=900_000, count=90)
    for month in PAST[::-1]:
        city.pay(f"{month[5:]}-03 10:00", "OH-32", "BC-30", 38_000, "wages")
    for day, victim in (("13", "OH-20"), ("14", "OH-21"), ("15", "OH-22")):
        city.pay(f"09-{day} 12:00", victim, "BC-30", 21_000)
        city.pay(f"09-{day} 12:20", "BC-30", "CASH", 19_000)
    sold = city.pay("21:20", "BC-1", "BC-30", 26_000)
    city.pay("21:25", "BC-30", "BC-31", 24_000)
    found = await verdict(city, "21:30", sold, "BC-30", Ordinary("BC-X1", 70_000, 50_000))
    assert found.decision == "FREEZE" and {"LEAVES_FAST", "NEW_PAYERS", "SIM_CHANGED", "SHARED_PHONE"} <= set(found.signs), found
    # Even the employer's own payment does not clear it now.
    salary = city.pay("21:40", "OH-32", "BC-30", 38_000, "wages")
    found = await verdict(city, "21:45", salary, "BC-30")
    assert (found.decision, found.explanation) == ("FREEZE", "REGULAR_PAYER"), found


async def check_honest_receivers():
    city = mule_city()
    city.open("OH-40", kind="BUSINESS", usual=70_000, own=150_000, count=55)  # many customers
    city.open("BC-41", kind="BUSINESS", usual=70_000, own=150_000)  # few customers, but it pays its supplier every month
    city.open("SK-42", kind="BUSINESS", usual=70_000, count=45, view="LIMITED")
    city.open("DW-43", kind="AGENT", usual=60_000, own=31_000, count=140)
    city.open("NB-44", kind="SALARY", usual=40_000, sim_changed=at("09-14 10:00").isoformat())
    city.open("NB-45", usual=24_000)
    for month in PAST[::-1]:
        city.pay(f"{month[5:]}-20 12:00", "BC-41", "OH-40", 51_000)
        city.pay(f"{month[5:]}-03 10:00", "OH-40", "NB-44", 38_000, "wages")
        for payer, amount in (("DW-3", 8_000), ("OH-4", 7_200), ("NB-5", 8_800)):
            city.pay(f"{month[5:]}-05 18:00", payer, "NB-45", amount)
    mule = city.pay("20:00", "BC-1", "NB-2", 90_000)
    for target, amount in (("OH-40", 31_000), ("BC-41", 21_000), ("SK-42", 15_000), ("DW-43", 6_000), ("NB-45", 8_500)):
        city.pay("20:05", "NB-2", target, amount)
    for target, kind, explanation in (("OH-40", SHOP, "SHOP"), ("BC-41", SHOP, "SHOP"), ("SK-42", SHOP, "SHOP"), ("DW-43", AGENT, "AGENT"),
                                      ("NB-45", PERSONAL, "SIMILAR_PAYMENTS")):
        found = await verdict(city, "20:30", mule, target, kind)
        assert (found.decision, found.explanation) == ("HONEST", explanation), (target, found)
    city.pay("20:31", "OH-40", "CASH", 29_000)  # the shop's own business is not followed
    assert (await follow(city, "20:40", mule, honest=["OH-40"])).cashed_out == 0
    # One sign proves nothing: a large sale, or a new SIM.
    sale = city.pay("21:00", "BC-1", "BC-41", 140_000)
    found = await verdict(city, "21:05", sale, "BC-41", SHOP)
    assert (found.decision, found.signs) == ("HONEST", ["UNUSUALLY_BUSY"]) and found.uncertainty
    salary = city.pay("21:10", "OH-40", "NB-44", 39_000, "wages")
    found = await verdict(city, "21:15", salary, "NB-44")
    assert (found.decision, found.signs) == ("HONEST", []), found
    # Two signs outweigh the trade of many years.
    city.pay("21:30", "BC-41", "CASH", 135_000)
    assert (await verdict(city, "21:35", sale, "BC-41", SHOP)).decision == "FREEZE"
    # Many payments, but the months are not steady: this business suddenly took in twenty times as much.
    city.open("SK-48", kind="BUSINESS", months=[("2026-08", 95_000, 94_000, 60), *((m, 4_500, 4_400, 25) for m in PAST[1:])])
    grown = city.pay("21:36", "BC-1", "SK-48", 31_000)
    assert (await verdict(city, "21:37", grown, "SK-48", SHOP)).decision == "FREEZE"
    # A business in name only: no steady trade, no supplier.
    city.open("BC-46", kind="BUSINESS", usual=2_700, opened="2026-07-20", months=[("2026-08", 2_700, 1_900, 3)])
    fake = city.pay("21:40", "BC-1", "BC-46", 31_000)
    assert (await verdict(city, "21:41", fake, "BC-46", SHOP)).decision == "FREEZE"
    city.open("DW-47", kind="AGENT", count=3)  # and an agent in name only
    fake = city.pay("21:50", "BC-1", "DW-47", 31_000)
    assert (await verdict(city, "21:51", fake, "DW-47", AGENT)).decision == "FREEZE"


async def check_semester_fee():
    for university, target, memo, decision in (("OH-50", "OH-50", "", "HONEST"), ("SK-50", "SK-50", "semester fee", "HONEST"),
                                               ("OH-50", "CASH", "", "FREEZE"), ("OH-50", "DW-3", "semester fee", "FREEZE")):
        city = mule_city(kind="STUDENT", usual=8_000)
        view = "FULL" if university == "OH-50" else "LIMITED"
        city.open(university, kind="BUSINESS", usual=3_000_000, count=150, owner="Harbour University College", view=view)
        fee = city.pay("20:00", "BC-1", "NB-2", 42_000)
        assert (await verdict(city, "20:01", fee, "NB-2", STUDENT)).decision == "FREEZE"  # not yet passed on: a freeze can be undone
        city.pay("20:10", "NB-2", target, 41_500, memo)
        found = await verdict(city, "20:20", fee, "NB-2", STUDENT)
        assert found.decision == decision, (target, memo, found)
        assert decision == "FREEZE" or found.explanation == "SEMESTER_FEE"


async def check_releases():
    city = City()
    city.open("NB-60", usual=24_000, own=21_000)
    city.open("BC-61", owner="Anwara Textile Mills", kind="BUSINESS")
    city.open("BC-62", "BC-63", "BC-64", "BC-65")
    for month in ("05", "06", "07", "08"):
        city.pay(f"{month}-28 10:00", "BC-61", "NB-60", 17_500, "wages")
    city.pay("08-02 10:00", "BC-63", "NB-60", 2_500)
    city.pay("08-03 10:00", "BC-64", "NB-60", 13_000)
    for month in ("07", "08"):
        city.pay(f"{month}-04 10:00", "BC-65", "NB-60", 11_500)
    pays = {name: city.pay(f"09-14 {hour}:00", name, "NB-60", amount) for name, hour, amount in
            (("BC-61", "18", 19_000), ("BC-62", "19", 31_000), ("BC-63", "20", 14_000), ("BC-64", "21", 13_500), ("BC-65", "22", 11_000))}

    async def release(amount, payer=None, purpose="SALARY"):
        return await judge_release(look(city, "21:00"), "NB-60", {"freeze_id": "FZ-1", "amount": amount, "status": "ACTIVE"}, payer, purpose, at("21:00"))

    for payer in ("Anwara Textile", None, "আনোয়ারা টেক্সটাইল"):
        good = await release(19_000, payer)
        assert good.decision == "RELEASE" and good.evidence[0] == pays["BC-61"], good
    # Each refusal names the record that disagrees.
    for amount, payer, reason in ((31_000, "Anwara Textile", "never paid this account before"), (14_000, "owner 63", "never an amount like"),
                                  (11_000, "Somebody Else", "does not belong to the payer"), (99_000, None, "No payment in the records")):
        bad = await release(amount, payer)
        assert bad.decision == "KEEP" and reason in bad.reason, bad
    for payer in (None, "অন্য কেউ"):  # no name, or one in the other script, which can't be compared
        assert (await release(11_000, payer)).decision == "RELEASE"
    assert (await release(13_500, "Somebody Else")).decision == "KEEP" and (await release(13_500)).decision == "KEEP"  # once is too little
    assert (await release(13_500, "owner 64")).decision == "RELEASE"  # once, and the named payer owns that account


async def main():
    for check in (check_split_and_commission, check_two_victims_in_one_mule, check_two_victims_in_one_payment, check_loop_and_same_minute, check_order_within_a_minute, check_freezes_and_own_money,
                  check_unconnected_bank, check_lookup, check_debits, check_claims, check_mules, check_honest_receivers, check_semester_fee, check_releases):
        await check()
        print(f"ok  {check.__name__}")


if __name__ == "__main__":
    started = time.monotonic()
    asyncio.run(main())
    print(f"Tracer and judge self-check passed in {time.monotonic() - started:.1f}s")
