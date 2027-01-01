"""Self-check for the bank rules (slice S2). From backend/:  uv run python tests/test_rules.py

No model is asked. With --live, a model reads the invented rule changes below (10 calls once, then the saved answers).
It uses the real dev database under a random run key and deletes its own rows at the end.
"""

import asyncio
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8")

from app import db  # noqa: E402
from app.domain import rules  # noqa: E402
from app.domain.rules import ACCOUNT_CHECK, APPROVAL, BANKS, POLICE_REPORT, STATEMENT, TRACE, FreezeRule, Requirement, Rulebook  # noqa: E402
from app.llm import router  # noqa: E402


def at(time: str, day: str = "2027-01-01") -> datetime:
    return datetime.fromisoformat(f"{day}T{time}:00+06:00")


TONIGHT = at("23:10")
MANUAL = {"BCB": "BC-M04", "DOEL": "DW-M02", "NEON": "NB-M03", "OHB": "OH-M05", "SKY": "SK-M01"}
RELEASE = {"BCB": {ACCOUNT_CHECK, TRACE}, "DOEL": {ACCOUNT_CHECK, STATEMENT}, "NEON": {ACCOUNT_CHECK, STATEMENT},
           "OHB": {ACCOUNT_CHECK, TRACE}, "SKY": {ACCOUNT_CHECK, STATEMENT}}
ORDINARY = {  # BYTE_CITY_API.md §5: usual total received in a month, usual largest payment
    "STUDENT": {"BCB": (20_000, 10_000), "DOEL": (15_000, 8_000), "NEON": (20_000, 7_500), "OHB": (15_000, 7_000), "SKY": (15_000, 7_000)},
    "SALARY": {"BCB": (70_000, 50_000), "DOEL": (60_000, 45_000), "NEON": (80_000, 45_000), "OHB": (60_000, 50_000), "SKY": (60_000, 50_000)},
    "PERSONAL": {"BCB": (70_000, 50_000), "DOEL": (70_000, 45_000), "NEON": (60_000, 45_000), "OHB": (60_000, 45_000), "SKY": (85_000, 45_000)},
    "AGENT": {"DOEL": (65_000, 9_000)},
    "BUSINESS": dict.fromkeys(BANKS, (None, None)),
}
NEVER = {"BC-M02", "BC-M03", "DW-M01", "NB-C09", "NB-M02", "OH-M01", "FC-02"}  # replaced, or not authorized


def check_library(book: Rulebook) -> None:
    assert len(book.documents) == 97
    assert {d["doc_id"] for d in book.documents if d["source_format"] == "SCAN"} == {"BC-C08"}
    assert [d["doc_id"] for d in book.documents if not d["is_authorized"]] == ["FC-02"]
    assert all(len(d["raw_text"]) > 200 for d in book.documents)
    in_force = {d["doc_id"] for d in book.in_force(None, TONIGHT)}
    assert in_force == {d["doc_id"] for d in book.documents} - NEVER - {"OH-N04"} == {d["doc_id"] for d in book.documents if d["is_active"]}
    for day, counts in (("2027-01-09", False), ("2027-01-10", True)):
        assert ("OH-N04" in {d["doc_id"] for d in book.in_force("OHB", at("12:00", day))}) is counts, day
    for bank in BANKS:
        assert {d["bank_id"] for d in book.in_force(bank, TONIGHT)} == {bank, "CITY"}


def check_baseline(book: Rulebook) -> None:
    def freeze(bank, amount, time="23:10", has_report=False):
        """Every instant is asked twice: in city time, and in UTC as the database gives it."""
        found = {book.freeze(bank, amount, moment, has_report) for moment in (at(time), at(time).astimezone(UTC))}
        assert len(found) == 1, (bank, amount, time, found)
        return found.pop()

    for amount, evidence in ((1, (TRACE,)), (100_000, (TRACE,)), (100_001, (TRACE, APPROVAL))):
        assert freeze("BCB", amount) == FreezeRule("BC-M04", "PERMANENT", evidence, one_request_per_account=True)
    for amount in (1, 50_000, 120_000):
        assert freeze("DOEL", amount) == FreezeRule("DW-C11", "PERMANENT", (TRACE,), max_per_request=50_000)
    assert freeze("NEON", 25_000) == freeze("NEON", 25_000, has_report=True) == FreezeRule("NB-M03", "PERMANENT", (TRACE,))
    assert freeze("NEON", 25_001, has_report=True) == FreezeRule("NB-M03", "PERMANENT", (TRACE, POLICE_REPORT))
    assert freeze("NEON", 25_001) == FreezeRule("NB-C14", "TEMPORARY", (TRACE, STATEMENT), minutes=30, renewable=True)
    for time, channel in (("18:00", None), ("23:20", None), ("23:29", None), ("23:30", "NIGHT"), ("23:35", "NIGHT"), ("00:00", "NIGHT"),
                          ("05:59", "NIGHT"), ("06:00", None)):
        assert freeze("OHB", 900_000, time) == FreezeRule("OH-M05", "PERMANENT", (TRACE, ACCOUNT_CHECK), channel=channel), time
        assert all(freeze(bank, 1, time).channel is None for bank in BANKS if bank != "OHB")
    assert freeze("SKY", 900_000) == FreezeRule("SK-M01", "PERMANENT", (TRACE, STATEMENT))

    assert book.confirm("NEON", 25_000, TONIGHT, "TEMPORARY") == Requirement("NB-C14", (TRACE,))
    assert book.confirm("NEON", 25_001, TONIGHT, "TEMPORARY") == Requirement("NB-C14", (TRACE, POLICE_REPORT))
    assert book.confirm("NEON", 25_001, TONIGHT, "PERMANENT") == Requirement("NB-M03", (TRACE, POLICE_REPORT))
    assert book.confirm("DOEL", 50_000, TONIGHT, "PERMANENT") == Requirement("DW-C11", (TRACE,))
    for bank in BANKS:
        release = book.release(bank, TONIGHT)
        assert (release.doc_id, set(release.evidence)) == (MANUAL[bank], RELEASE[bank]), bank

    for account_type, figures in ORDINARY.items():
        for bank in BANKS:
            usual = book.ordinary(bank, account_type, TONIGHT)
            assert (usual and (usual.month_total, usual.largest)) == figures.get(bank), (bank, account_type)
            assert not usual or usual.doc_id == MANUAL[bank]
            study = (60_000, "NB-C16") if (bank, account_type) == ("NEON", "STUDENT") else (None, None)
            assert not usual or (usual.study_month_total, usual.study_doc_id) == study
    assert book.ordinary("NEON", "STUDENT", at("23:59", "2027-01-31")).study_month_total == 60_000
    assert book.ordinary("NEON", "STUDENT", at("00:00", "2027-02-01")).study_month_total is None


def check_any_text(book: Rulebook) -> None:
    """Whatever a new document says, reading it without a model never fails and never loses the bank's rules."""
    for document in book.in_force(None, TONIGHT):
        bank = document["bank_id"]
        for withdrawn in {owner for owner, _ in book.parts(bank, TONIGHT).values()}:
            before = book.parts(bank, TONIGHT)
            read = rules._checked(rules._guess(document["raw_text"], before, withdrawn), "XX-C99", withdrawn, document["raw_text"], before)
            assert read.keys() == {part for part, (owner, _) in before.items() if owner == withdrawn}, (document["doc_id"], withdrawn)
            assert all(TRACE in rule["evidence"] for part, rule in read.items() if part in ("freeze", "temporary"))


DW_C12 = """# সার্কুলার ১২: অভিযোগকারীর বক্তব্য বাধ্যতামূলক

এখন থেকেই কার্যকর। **DW-C11 বাতিল করা হলো।**

১. প্রতিটি ফ্রিজের অনুরোধে এখন **trace** এবং **অভিযোগকারীর বক্তব্য**, দুটোই লাগবে।

২. সীমা আগের মতোই আছে। এক অনুরোধে সর্বোচ্চ **50,000 Tk**।

৩. DW-C11 অনুযায়ী করা সব ফ্রিজ এখন **পর্যালোচনায়**। প্রতিটি ফ্রিজ নতুন প্রমাণসহ আবার **confirm** করতে হবে। আজ রাতে confirm না করলে ফ্রিজ তুলে নেওয়া হবে।

৪. ভিত্তি হিসেবে **DW-C12** লিখুন।"""


def change(bank: str, withdrawn: str, new: str, body: str | None) -> dict:
    return {"run_id": "R-1", "n": 9, "kind": "RULE_CHANGE", "at": "2027-01-01T23:48:00+06:00", "bank": bank, "withdrawn": withdrawn,
            "document": {"id": new, "issuer": bank, "title": new, "issued": "2027-01-01", "effective": "2027-01-01",
                         "replaces": withdrawn, "body": body, "attachment": None}, "freezes_under_review": []}


# Invented, in the style of the real ones: the change, a question to the new rules, and the answer.
INVENTED = [
    (change("BCB", "BC-M04", "BC-C15", """# Circular 15: Limit without approval lowered

In force at once. **BC-M04 is withdrawn.**

1. The desk may freeze up to and including **60,000 Tk** on its own authority. A larger amount needs an approval from the duty manager.
2. One case still gets one freeze request per account.
3. Freezes made under BC-M04 are **under review**. Confirm each one tonight under this circular.
4. Cite **BC-C15**."""),
     lambda b: [b.freeze("BCB", 60_000, TONIGHT, False), b.freeze("BCB", 60_001, TONIGHT, False), b.release("BCB", TONIGHT)],
     [FreezeRule("BC-C15", "PERMANENT", (TRACE,), one_request_per_account=True),
      FreezeRule("BC-C15", "PERMANENT", (TRACE, APPROVAL), one_request_per_account=True), Requirement("BC-C15", (TRACE, ACCOUNT_CHECK))]),
    (change("NEON", "NB-C14", "NB-C17", """# Circular 17: Shorter temporary freezes / অস্থায়ী ফ্রিজের মেয়াদ কমল

This circular takes the place of NB-C14 from now on.

1. A temporary freeze now lasts **15 minutes**. Asking again on the same case still renews it.

   অস্থায়ী ফ্রিজ এখন **15 মিনিট** থাকে।

2. Everything else stays as it was under NB-C14. Cite **NB-C17**."""),
     lambda b: [b.freeze("NEON", 40_000, TONIGHT, False), b.confirm("NEON", 40_000, TONIGHT, "TEMPORARY"), b.freeze("NEON", 20_000, TONIGHT, False)],
     [FreezeRule("NB-C17", "TEMPORARY", (TRACE, STATEMENT), minutes=15, renewable=True), Requirement("NB-C17", (TRACE, POLICE_REPORT)),
      FreezeRule("NB-M03", "PERMANENT", (TRACE,))]),
    (change("OHB", "OH-C07", "OH-C13", """# সার্কুলার ১৩: রাতের ডেস্ক আগে খুলবে

এখন থেকেই কার্যকর। **OH-C07 বাতিল করা হলো।**

১. মূল ডেস্ক এখন রাত **১০:৩০** থেকে সকাল **৭:০০** পর্যন্ত বন্ধ থাকবে। এই সময়ে channel হিসেবে **NIGHT** লিখতে হবে।

২. প্রমাণের নিয়ম বদলায়নি। ভিত্তি হিসেবে আগের মতোই **OH-M05** লিখুন।"""),
     lambda b: [b.freeze("OHB", 1, at(time), False).channel for time in ("22:29", "22:30", "06:59", "07:00")] + [b.freeze("OHB", 1, TONIGHT, False)],
     [None, "NIGHT", "NIGHT", None, FreezeRule("OH-M05", "PERMANENT", (TRACE, ACCOUNT_CHECK), channel="NIGHT")]),
    (change("SKY", "SK-M01", "SK-C02", """# Circular 2: One more check before a freeze

To all partner banks. In force now, in place of SK-M01.

1. From now on, a freeze request also needs an **account check** of the receiving account.
2. Give **SK-C02** as the basis.

The rest of our partner guide continues to apply."""),
     lambda b: [b.freeze("SKY", 900_000, TONIGHT, False), b.release("SKY", TONIGHT), b.ordinary("SKY", "PERSONAL", TONIGHT).month_total],
     [FreezeRule("SK-C02", "PERMANENT", (TRACE, ACCOUNT_CHECK, STATEMENT)), Requirement("SK-C02", (ACCOUNT_CHECK, STATEMENT)), 85_000]),
    (change("NEON", "NB-M03", "NB-C18", """# সার্কুলার ১৮: GD কপির সীমা কমল

এখন থেকেই কার্যকর। NB-M03 আর প্রযোজ্য নয়।

১. শুধু trace দিয়ে এখন সর্বোচ্চ **১০ হাজার টাকা** পর্যন্ত ফ্রিজ করা যাবে। এর বেশি হলে GD কপিও লাগবে।

২. অস্থায়ী ফ্রিজের নিয়ম (NB-C14) বদলায়নি।

৩. ভিত্তি হিসেবে **NB-C18** লিখুন।"""),
     lambda b: [b.freeze("NEON", 10_000, TONIGHT, False), b.freeze("NEON", 10_001, TONIGHT, True), b.freeze("NEON", 10_001, TONIGHT, False).doc_id],
     [FreezeRule("NB-C18", "PERMANENT", (TRACE,)), FreezeRule("NB-C18", "PERMANENT", (TRACE, POLICE_REPORT)), "NB-C14"]),
    (change("DOEL", "DW-C11", "DW-C13", """# সার্কুলার ১৩: ফ্রিজের সীমা কমল

এখন থেকেই কার্যকর। **DW-C11 বাতিল করা হলো।**

১. এক অনুরোধে এখন সর্বোচ্চ **20,000 Tk** ফ্রিজ করা যাবে। বেশি হলে আলাদা অনুরোধ পাঠান।

২. **Trace**-এর সঙ্গে এখন ওয়ালেটের **account check**-ও লাগবে।

৩. ভিত্তি হিসেবে **DW-C13** লিখুন।"""),
     lambda b: [b.freeze("DOEL", 45_000, TONIGHT, False), b.release("DOEL", TONIGHT).doc_id],
     [FreezeRule("DW-C13", "PERMANENT", (TRACE, ACCOUNT_CHECK), max_per_request=20_000), "DW-M02"]),
    (change("OHB", "OH-M05", "OH-C14", """# Circular 14: Faster freezes at night

From now on this circular replaces OH-M05.

1. An account check is no longer needed for a freeze. A **trace** is enough.
2. The night desk works as before (OH-C07).
3. Cite **OH-C14** in every request."""),
     lambda b: [b.freeze("OHB", 70_000, at("23:40"), False), b.release("OHB", TONIGHT)],
     [FreezeRule("OH-C14", "PERMANENT", (TRACE,), channel="NIGHT"), Requirement("OH-C14", (TRACE, ACCOUNT_CHECK))]),
    (change("OHB", "OH-C07", "OH-C16", """# Circular 16: The main desk stays open / মূল ডেস্ক সারারাত খোলা

In force at once. **OH-C07 is withdrawn.**

1. The night desk is closed from now on. The main desk answers freeze requests at every hour.
2. Requests that still name the channel NIGHT are refused. / অনুরোধে আর NIGHT লিখবেন না।
3. Evidence and basis stay as in OH-M05."""),
     lambda b: [b.freeze("OHB", 70_000, at("23:40"), False)], [FreezeRule("OH-M05", "PERMANENT", (TRACE, ACCOUNT_CHECK))]),
    (change("NEON", "NB-C14", "NB-C21", """# সার্কুলার ২১: অস্থায়ী ফ্রিজ বন্ধ

এখন থেকেই কার্যকর। **NB-C14 বাতিল করা হলো।**

১. অস্থায়ী ফ্রিজ আর করা যাবে না। সব ফ্রিজ হবে NB-M03 অনুযায়ী।

২. চালু থাকা অস্থায়ী ফ্রিজ আজ রাতেই NB-M03 অনুযায়ী **confirm** করতে হবে।"""),
     lambda b: [b.freeze("NEON", 40_000, TONIGHT, False), b.confirm("NEON", 40_000, TONIGHT, "TEMPORARY")],
     [FreezeRule("NB-M03", "PERMANENT", (TRACE, POLICE_REPORT)), Requirement("NB-M03", (TRACE, POLICE_REPORT))]),
]
# The code alone sees numbers and evidence words, but not that something is over. Then it sends too much evidence, or asks
# for the old channel or the temporary freeze, until a model has read the document.
WITHOUT_MODEL = {
    "OH-C14": [FreezeRule("OH-C14", "PERMANENT", (TRACE, ACCOUNT_CHECK), channel="NIGHT"), Requirement("OH-C14", (TRACE, ACCOUNT_CHECK))],
    "OH-C16": [FreezeRule("OH-M05", "PERMANENT", (TRACE, ACCOUNT_CHECK), channel="NIGHT")],
    "NB-C21": [FreezeRule("NB-C21", "TEMPORARY", (TRACE, STATEMENT), minutes=30, renewable=True), Requirement("NB-C21", (TRACE, POLICE_REPORT))],
}


async def no_model(*_, **__):
    raise router.NoModel("test")


async def check_changes(run: str) -> None:
    """One event each in its own run. Without a model, the code reads the change."""
    router.ask = no_model

    async def after(name: str, event: dict) -> Rulebook:
        for _ in range(2):  # the City, or a restarted worker, may bring the same event again
            await rules.apply_change(run + name, event, None)
        return await rules.load(run + name)

    books = await asyncio.gather(*(after(event["document"]["id"], event) for event, _, _ in INVENTED))
    for (event, ask, expected), book in zip(INVENTED, books):
        name = event["document"]["id"]
        assert ask(book) == WITHOUT_MODEL.get(name, expected), (name, ask(book))

    # The real one.
    c12 = FreezeRule("DW-C12", "PERMANENT", (TRACE, STATEMENT), max_per_request=50_000)
    book = await after("a", change("DOEL", "DW-C11", "DW-C12", DW_C12))
    assert book.freeze("DOEL", 90_000, at("23:50"), False) == c12
    assert book.confirm("DOEL", 40_000, at("23:50"), "PERMANENT") == Requirement("DW-C12", (TRACE, STATEMENT))
    assert book.release("DOEL", TONIGHT).doc_id == book.ordinary("DOEL", "AGENT", TONIGHT).doc_id == "DW-M02"
    saved = {d["doc_id"]: d for d in await db.execute("SELECT * FROM official_documents WHERE run_key = %s", [run + "a"])}
    assert saved.keys() == {"DW-C11", "DW-C12"} and saved["DW-C11"]["withdrawn_at"] == at("23:48") and not saved["DW-C11"]["is_active"]
    assert "DW-C11" not in {d["doc_id"] for d in book.in_force("DOEL", TONIGHT)}
    # A second change of the same night withdraws a document that exists only in this run.
    book = await after("a", change("DOEL", "DW-C12", "DW-C13", "এক অনুরোধে সর্বোচ্চ ৩০,০০০ টাকা। ভিত্তি DW-C13।"))
    assert book.freeze("DOEL", 90_000, at("23:55"), False) == FreezeRule("DW-C13", "PERMANENT", (TRACE, STATEMENT), max_per_request=30_000)
    # Without a model, "no police report needed" must not become a condition, but "above 15,000 Tk a police report" must.
    for name, body, evidence in (("d", "GD কপি লাগবে না।", (TRACE,)), ("e", "Above 15,000 Tk, attach the police report.", (TRACE, POLICE_REPORT))):
        book = await after(name, change("SKY", "SK-M01", "SK-C03", body))
        assert book.freeze("SKY", 15_001, TONIGHT, False).evidence == tuple(sorted({*evidence, STATEMENT}, key=list(rules.WORDS).index)), name
        assert POLICE_REPORT not in book.freeze("SKY", 15_000, TONIGHT, False).evidence
    # A file that nobody can read, and a model that invents things: the rules go on under the new ID.
    unreadable = await after("b", change("NEON", "NB-C14", "NB-C19", None))
    assert unreadable.freeze("NEON", 30_000, TONIGHT, False) == FreezeRule("NB-C19", "TEMPORARY", (TRACE, STATEMENT), minutes=30, renewable=True)

    event = INVENTED[0][0]
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40, 60), event["document"]["body"], fontsize=8)
        await rules.apply_change(run + "pdf", {**event, "document": {**event["document"], "body": None}}, pdf.tobytes())
    from_pdf = await rules.load(run + "pdf")
    assert INVENTED[0][1](from_pdf) == INVENTED[0][2] and from_pdf.documents[-1]["source_format"] == "PDF"

    async def dreaming(*_, **__):
        return rules.BankRules.model_validate({"cite": "XX-99", "freeze": {"evidence": [], "max_per_request": 999_999},
                                               "release": {"evidence": []}, "ordinary": []})

    router.ask = dreaming
    book = await after("c", change("DOEL", "DW-C11", "DW-C12", DW_C12))
    assert book.freeze("DOEL", 90_000, TONIGHT, False) == FreezeRule("DW-C12", "PERMANENT", (TRACE,), max_per_request=50_000)
    assert book.release("DOEL", TONIGHT) == Requirement("DW-M02", (ACCOUNT_CHECK, STATEMENT))
    # Another run still has last night's rules.
    check_baseline(await rules.load(run + "other"))


async def live() -> None:
    for event, ask, expected in [*INVENTED, (change("DOEL", "DW-C11", "DW-C12", DW_C12), lambda b: [b.freeze("DOEL", 90_000, TONIGHT, False)],
                                             [FreezeRule("DW-C12", "PERMANENT", (TRACE, STATEMENT), max_per_request=50_000)])]:
        document = event["document"]
        book = Rulebook([dict(d) for d in rules.baseline()])
        read = await rules.read_rules(event["bank"], document["id"], event["withdrawn"], document["body"], book.parts(event["bank"], TONIGHT))
        book.documents.append({**rules.prepared(document, document["body"], "TEXT"), "run_key": "live", "parsed_rules": read})
        next(d for d in book.documents if d["doc_id"] == event["withdrawn"])["withdrawn_at"] = TONIGHT
        print("\n" + ("as expected" if ask(book) == expected else f"DIFFERENT, expected {expected}"), document["id"], "replaces", event["withdrawn"])
        for part, rule in read.items():
            print("  ", part, rule)


async def main() -> None:
    book = Rulebook(rules.baseline())
    check_library(book)
    check_baseline(book)
    check_any_text(book)
    run = f"selftest-{uuid.uuid4().hex[:8]}:"
    await db.start()
    try:
        if "--live" in sys.argv:
            return await live()
        started = datetime.now()
        async with db.pool.connection() as conn:
            await rules.store_baseline(conn)
        print("baseline stored in", (datetime.now() - started) // timedelta(milliseconds=1), "ms")
        stored = await db.execute("SELECT * FROM official_documents WHERE run_key = 'BASELINE'")
        check_baseline(Rulebook(stored))
        await check_changes(run)
    finally:
        await db.execute("DELETE FROM official_documents WHERE starts_with(run_key, %s)", [run])
        await db.pool.close()
    print("Rules self-check passed")


if __name__ == "__main__":
    # psycopg can't use the default event loop of Windows.
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(main())
