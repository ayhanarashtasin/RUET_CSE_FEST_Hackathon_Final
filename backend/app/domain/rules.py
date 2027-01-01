"""The official bank rules: the prepared documents, changed for one run by its RULE_CHANGE events.

CN-01: only six issuers count, a later document wins, a circular wins over a manual, and nothing applies before its date.
Notices that officers write in the portal are never read here.

A bank's rules have six parts: freeze, temporary, night, release, ordinary and study. `parsed_rules` of a document holds
the parts that this document governs, each one complete. So DW-C11 has `freeze`, and DW-M02 keeps `release` and `ordinary`.
"""
import copy
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache, partial
from pathlib import Path
from typing import Annotated

from psycopg.types.json import Jsonb
from pydantic import BaseModel, BeforeValidator, Field

from .. import db
from ..logging_utils import log

# The five kinds of evidence a rule can ask for.
TRACE, ACCOUNT_CHECK, STATEMENT, APPROVAL, POLICE_REPORT = "TRACE", "ACCOUNT_CHECK", "STATEMENT", "APPROVAL", "POLICE_REPORT"

BANKS = ("BCB", "DOEL", "NEON", "OHB", "SKY")
CITY = timezone(timedelta(hours=6))
BASELINE = "BASELINE"
FILE = Path(__file__).resolve().parents[3] / "data" / "prepared_documents.json"

# ---------------------------------------------------------------------------------------------------------------------
# What the other modules ask


@dataclass(frozen=True)
class FreezeRule:
    """What one freeze request of this amount needs, at this bank, at this city time."""
    doc_id: str  # the basis to cite
    kind: str  # PERMANENT or TEMPORARY
    evidence: tuple[str, ...]
    max_per_request: int | None = None  # more than this needs several requests
    one_request_per_account: bool = False  # the bank refuses a second request in the same case
    channel: str | None = None  # "NIGHT"
    minutes: int | None = None  # how long a temporary freeze lasts
    renewable: bool = False


@dataclass(frozen=True)
class Requirement:
    """The basis and the evidence for a confirmation or a release."""
    doc_id: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class Ordinary:
    """The usual activity of an account type. Outside it is a reason to look closer, never proof."""
    doc_id: str
    month_total: int | None  # None: compare with the account's own past months
    largest: int | None
    # NB-C16: a higher month_total that counts only if the money goes on to a university or college.
    study_month_total: int | None = None
    study_doc_id: str | None = None


@dataclass
class Rulebook:
    """All documents as they stand in one run. Methods only read: no database, no model."""
    documents: list[dict] = field(default_factory=list)  # rows of official_documents

    def freeze(self, bank: str, amount: int, at: datetime, has_report: bool) -> FreezeRule | None:
        """The normal rule. The temporary one only if the normal one needs a police report that isn't there."""
        parts = self.parts(bank, at)
        (_, rule), (_, temporary) = parts.get("freeze", (None, None)), parts.get("temporary", (None, None))
        kind = "PERMANENT"
        if temporary and (not rule or (POLICE_REPORT in _needed(rule, amount) and not has_report)):
            kind, rule = "TEMPORARY", temporary
        if not rule:
            return None
        _, night = parts.get("night", (None, None))
        return FreezeRule(
            rule["cite"], kind, _needed(rule, amount), rule["max_per_request"], bool(rule["one_request_per_account"]),
            "NIGHT" if night and _between(_city(at), night["start"], night["end"]) else None,
            rule.get("minutes"), bool(rule.get("renewable")),
        )

    def confirm(self, bank: str, amount: int, at: datetime, kind: str) -> Requirement | None:
        """To make a TEMPORARY freeze permanent, or to keep a freeze whose rule was replaced."""
        parts = self.parts(bank, at)
        (_, rule), (_, temporary) = parts.get("freeze", (None, None)), parts.get("temporary", (None, None))
        if temporary and (kind == "TEMPORARY" or not rule):
            return Requirement(temporary["cite"], _needed(temporary, amount, "confirm_"))
        return Requirement(rule["cite"], _needed(rule, amount)) if rule else None

    def release(self, bank: str, at: datetime) -> Requirement | None:
        _, rule = self.parts(bank, at).get("release", (None, None))
        return Requirement(rule["cite"], _sorted(rule["evidence"])) if rule else None

    def ordinary(self, bank: str, account_type: str, at: datetime) -> Ordinary | None:
        parts, account_type = self.parts(bank, at), account_type.upper()
        doc_id, table = parts.get("ordinary", (None, {}))
        if account_type not in table:
            return None
        usual = Ordinary(doc_id, table[account_type]["month_total"], table[account_type]["largest"])
        study_id, study = parts.get("study", (None, None))
        if account_type == "STUDENT" and study and _city(at).date().isoformat() <= (study["until"] or "9999"):
            return Ordinary(usual.doc_id, usual.month_total, usual.largest, study["month_total"], study_id)
        return usual

    def in_force(self, bank: str | None, at: datetime) -> list[dict]:
        """Documents that count tonight for this bank, with the City's own notices. For answers to questions.

        None: the documents of all banks. The strongest document comes last.
        A change counts as soon as it is saved, because the City has already made it.
        """
        today = _city(at).date()
        count = [d for d in self.documents if d["is_authorized"] and (d["run_key"] != BASELINE or d["effective_from"] <= today)]
        replaced = {d["supersedes_doc_id"] for d in count}
        return sorted(
            (d for d in count if not d["withdrawn_at"] and d["doc_id"] not in replaced
             and (bank is None or d["bank_id"] in (bank, "CITY"))),
            key=lambda d: (d["run_key"] != BASELINE, d["effective_from"], "-C" in d["doc_id"], d["issued"], d.get("id", 0)),
        )

    def announced(self, bank: str, at: datetime) -> list[dict]:
        """Published already, but valid only from a later day. Customers ask about these. No decision may use them."""
        today = _city(at).date()
        return [d for d in self.documents if d["is_authorized"] and d["run_key"] == BASELINE and not d["withdrawn_at"]
                and d["bank_id"] in (bank, "CITY") and d["issued"] and d["issued"] <= today < d["effective_from"]]

    def parts(self, bank: str, at: datetime) -> dict[str, tuple[str, dict]]:
        """Each part of this bank's rules with the document that governs it."""
        return {
            part: (d["doc_id"], rule)
            for d in self.in_force(bank, at) if d["bank_id"] == bank for part, rule in (d["parsed_rules"] or {}).items()
        }


def _city(at: datetime) -> datetime:
    """City time. The database hands out UTC."""
    return at.astimezone(CITY) if at.tzinfo else at.replace(tzinfo=CITY)


def _between(at: datetime, start: str, end: str) -> bool:
    now = f"{at:%H:%M}"
    return start <= now < end if start < end else now >= start or now < end


def _sorted(evidence) -> tuple[str, ...]:
    return tuple(name for name in WORDS if name in evidence)


def _needed(rule: dict, amount: int, step: str = "") -> tuple[str, ...]:
    limit = rule[step + "above"]
    return _sorted([*rule[step + "evidence"], *(rule[step + "above_evidence"] if limit is not None and amount > limit else [])])


# ---------------------------------------------------------------------------------------------------------------------
# The documents in the file and in the database

COLUMNS = {
    "doc_id": "text", "bank_id": "text", "issuer": "text", "title": "text", "language": "text", "issued": "date",
    "effective_from": "date", "supersedes_doc_id": "text", "is_active": "boolean", "is_authorized": "boolean",
    "withdrawn_at": "timestamptz", "source_format": "text", "raw_text": "text", "parsed_rules": "jsonb",
}


@lru_cache
def baseline() -> list[dict]:
    rows = json.loads(FILE.read_text("utf-8"))
    for row in rows:
        row |= {"run_key": BASELINE, "withdrawn_at": None} | {c: date.fromisoformat(row[c]) for c in ("issued", "effective_from")}
    return rows


async def _save(conn, run_key: str, documents: list[dict]) -> None:
    names = ", ".join(COLUMNS)
    await conn.execute(
        f"""INSERT INTO official_documents (run_key, {names})
            SELECT %s, {names} FROM jsonb_to_recordset(%s) AS d ({", ".join(f"{n} {t}" for n, t in COLUMNS.items())})
            ON CONFLICT (run_key, doc_id) DO UPDATE SET {", ".join(f"{n} = EXCLUDED.{n}" for n in COLUMNS)}""",
        [run_key, Jsonb(documents, dumps=partial(json.dumps, default=str))],
    )


async def store_baseline(conn) -> None:
    """Called by db.start(): puts data/prepared_documents.json into official_documents, run_key 'BASELINE'.

    The rows are for the screens. The engine reads the file.
    """
    await _save(conn, BASELINE, baseline())


async def load(run_key: str) -> Rulebook:
    async with db.pool.connection() as conn:
        changed = await (await conn.execute("SELECT * FROM official_documents WHERE run_key = %s ORDER BY id", [run_key])).fetchall()
    return Rulebook(list({d["doc_id"]: d for d in [*baseline(), *changed]}.values()))


def prepared(document: dict, text: str, source_format: str) -> dict:
    """A document of the City's API as a row of official_documents, without its rules."""
    bangla, latin = len(re.findall(r"[\u0980-\u09ff]", text)), len(re.findall(r"[A-Za-z]", text))
    issuer = document["issuer"]
    return {
        "doc_id": document["id"], "bank_id": issuer if issuer in (*BANKS, "CITY") else None, "issuer": issuer,
        "title": document["title"], "language": "en" if bangla < latin / 20 else "bn" if latin < bangla / 2 else "en, bn",
        "issued": date.fromisoformat(document["issued"]), "effective_from": date.fromisoformat(document["effective"]),
        "supersedes_doc_id": document["replaces"], "is_active": True, "is_authorized": issuer in (*BANKS, "CITY"),
        "withdrawn_at": None, "source_format": source_format, "raw_text": text, "parsed_rules": None,
    }


async def apply_change(run_key: str, event: dict, pdf: bytes | None) -> None:
    """A RULE_CHANGE event: save its document for this run only and mark the withdrawn one. Safe to repeat.

    Whatever goes wrong while reading it, the withdrawn document is out and its rules go on under the new ID.
    """
    document, bank, withdrawn = event["document"], event["bank"], event["withdrawn"]
    book = await load(run_key)
    known = {d["doc_id"]: d for d in book.documents}
    if known.get(document["id"], {}).get("run_key") == run_key:
        return
    at = datetime.fromisoformat(event["at"])
    text, source_format = document["body"] or "", "TEXT"
    before = book.parts(bank, at)
    try:
        if pdf and not text:
            text, source_format = await pdf_text(pdf, run_key)
        rules = await read_rules(bank, document["id"], withdrawn, text, before, run_key)
    except Exception as error:  # noqa: BLE001: no model, no network or an unreadable file. The change counts all the same.
        log("rule_change_read_without_model", level=logging.WARNING, run=run_key, error=type(error).__name__)
        rules = _checked(_guess(text, before, withdrawn), document["id"], withdrawn, text, before)
    new = {**prepared(document, text, source_format), "bank_id": bank, "parsed_rules": rules}
    old = [{**known[withdrawn], "is_active": False, "withdrawn_at": at}] if withdrawn in known else []
    async with db.pool.connection() as conn:
        await _save(conn, run_key, [*old, new])


# ---------------------------------------------------------------------------------------------------------------------
# From a document's text to rules: a model reads it, code checks it

WORDS = {  # how the documents write each kind of evidence
    TRACE: r"trace|ট্রেস",
    ACCOUNT_CHECK: r"account[ _-]?check|(?:অ্যাকাউন্ট|হিসাব)\s*(?:চেক|যাচাই)",
    STATEMENT: r"statement|বক্তব্য|বিবৃতি",
    APPROVAL: r"approv|অনুমোদন",
    POLICE_REPORT: r"police|\bGD\b|পুলিশ|জিডি",
}
DROPS = r"\bonly\b|\benough\b|no longer|not need|without|শুধু|কেবল|যথেষ্ট|লাগবে না|ছাড়া"
NO_LIMIT = r"no (?:upper |amount )?limit|any amount|whatever the amount|সীমা নেই|যেকোনো পরিমাণ"
UNITS = {"lakh": 100_000, "lac": 100_000, "লাখ": 100_000, "লক্ষ": 100_000, "thousand": 1000, "হাজার": 1000, "k": 1000,
         "hour": 60, "ঘণ্টা": 60, "ঘন্টা": 60}
ASCII = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def _has(words: str, text: str) -> bool:
    return bool(re.search(words, text, re.IGNORECASE))


def _numbers(text: str) -> set[int]:
    """Every number in the text: 50,000 and ৫০,০০০ and 50 হাজার are 50000, and an hour is 60 minutes."""
    found = re.findall(rf"(\d+(?:\.\d+)?)(?:\s*({'|'.join(UNITS)})s?(?![a-z]))?", text.translate(ASCII).replace(",", "").lower())
    return {round(float(number) * UNITS.get(unit, 1)) for number, unit in found}


def _times(text: str) -> list[tuple[int, str]]:
    """Every clock time in the text as (hour from 0 to 11, minutes): the documents write 11:30 for 23:30."""
    found = re.findall(r"(?<!\d)(\d{1,2})(?::(\d{2})(?!\d)|\s*(?:[ap]\.?m\b|o'clock|টা))", text.translate(ASCII), re.IGNORECASE)
    return [(int(hour) % 12, minute or "00") for hour, minute in found] + [(0, "00")] * _has("midnight|মধ্যরাত", text)


def _amount(value):
    return max(_numbers(value), default=None) if isinstance(value, str) else value


def _evidence(value):
    items = [value] if isinstance(value, str) else value or []
    return [name for name, words in WORDS.items() if any(_has(words, str(i).replace("_", " ")) for i in items)]


def _time(value):
    found = re.match(r"(\d{1,2})[:.]?(\d{2})?", str(value or ""))
    if not found:
        return None
    hour = int(found[1]) + 12 * (_has("pm|p.m", str(value)) and int(found[1]) < 12)
    return f"{hour % 24:02}:{found[2] or '00'}"


# Loose on purpose: an answer that only looks different ("50,000", "trace") must not cost a second model.
Amount = Annotated[int | None, BeforeValidator(_amount)]
Evidence = Annotated[list[str], BeforeValidator(_evidence)]
Time = Annotated[str | None, BeforeValidator(_time)]


class Freeze(BaseModel):
    evidence: Evidence = Field([], description="What every freeze request needs, whatever its amount")
    above: Amount = Field(None, description="The highest amount for which that is enough, if larger amounts need more")
    above_evidence: Evidence = Field([], description="What larger amounts need in addition")
    max_per_request: Amount = Field(None, description="The most that ONE request may freeze, if larger sums go in separate requests")
    one_request_per_account: bool | None = Field(None, description="True only if a second request on the same account in one case is refused")


class Temporary(Freeze):
    minutes: Amount = Field(None, description="How long it lasts")
    renewable: bool | None = Field(None, description="True if asking again extends it")
    confirm_evidence: Evidence = Field([], description="What confirming it (making it permanent) needs, whatever the amount")
    confirm_above: Amount = Field(None, description="The highest amount for which that is enough, if larger amounts need more")
    confirm_above_evidence: Evidence = Field([], description="What confirming larger amounts needs in addition")


class Night(BaseModel):
    start: Time = Field(None, description="From this time on, freeze requests need the channel NIGHT")
    end: Time = Field(None, description="From this time on, they don't any more")


class Release(BaseModel):
    evidence: Evidence = Field([], description="What lifting a freeze needs")


class Usual(BaseModel):
    account_type: str | None = Field(None, description="STUDENT, SALARY, PERSONAL, AGENT or BUSINESS")
    month_total: Amount = Field(None, description="Usual total received in a month. null: compare with its own past months")
    largest: Amount = Field(None, description="Usual largest payment")


class Study(BaseModel):
    month_total: Amount = Field(None, description="Higher month total of STUDENT accounts, only for money that goes on to a university or college")
    until: str | None = Field(None, description="Last day, YYYY-MM-DD")


class BankRules(BaseModel):
    """All parts of one bank's rules. null: there is no such rule."""
    cite: str | None = Field(None, description="The document ID that the new document tells staff to give as the basis. null if it doesn't say")
    freeze: Freeze | None = Field(None, description="Freezing stolen money")
    temporary: Temporary | None = Field(None, description="A freeze that ends by itself after some minutes unless it is confirmed")
    night: Night | None = None
    release: Release | None = None
    ordinary: list[Usual] | None = Field(None, description="Ordinary activity, one entry for each account type")
    study: Study | None = None


READ_RULES = """You keep the fraud desk rules of one bank as data. You get the rules as they are now and one new document of \
this bank, in English, Bangla or both. Answer with the complete rules as they are once the document applies.

- Change only what the document changes. Copy every other value as it is now, also when the document doesn't mention it.
- If the document asks for something in addition, add it to what is needed now. If it lists what a request needs, use that list.
- null or an empty list means that there is no such rule, neither now nor in the document. Never guess, never calculate.
- Only fraud freezes and ordinary activity matter here. Court holds, card blocks and dormant accounts don't.

Names of evidence: TRACE (trace), ACCOUNT_CHECK (account check), STATEMENT (the caller's or customer's statement, বক্তব্য), \
APPROVAL (a manager's approval, অনুমোদন), POLICE_REPORT (police report, GD copy, জিডি).
Amounts are whole Taka without commas, such as 50000. Times are HH:MM in 24 hours: রাত 11:30 is 23:30, সকাল 6:00 is 06:00."""


async def read_rules(
    bank: str, doc_id: str, replaces: str | None, text: str, before: dict[str, tuple[str, dict]], run_key: str | None = None,
) -> dict[str, dict]:
    """The parts of the bank's rules that this document governs, for `parsed_rules`. NoModel if no model answers."""
    from ..llm import router

    now = {part: {k: v for k, v in rule.items() if k != "cite"} for part, (_, rule) in before.items()}
    if "ordinary" in now:
        now["ordinary"] = [{"account_type": kind, **usual} for kind, usual in now["ordinary"].items()]
    answer = await router.ask(
        "read_rules", READ_RULES,
        f"Bank: {bank}\nRules now:\n{json.dumps(now, ensure_ascii=False) if now else 'none'}\n\n"
        f"New document {doc_id}{f', which replaces {replaces}' if replaces else ''}:\n{text}",
        BankRules, run_key=run_key,
    )
    after = answer.model_dump()
    if after["ordinary"] is not None:
        after["ordinary"] = {u.pop("account_type").upper(): u for u in after["ordinary"] if u["account_type"]}
    return _checked(after, doc_id, replaces, text, before)


PARTS = {  # without these values, a part says nothing
    "freeze": ("evidence",), "temporary": ("evidence", "minutes"), "night": ("start", "end"), "release": ("evidence",),
    "ordinary": (), "study": ("month_total",),
}
CAN_END = {"night": "night|রাত", "temporary": "temporar|অস্থায়ী", "study": "universit|বিশ্ববিদ্যালয়|semester|সেমিস্টার"}


def _checked(after: dict, doc_id: str, replaces: str | None, text: str, before: dict[str, tuple[str, dict]]) -> dict[str, dict]:
    """Keeps a new value only if the text supports it, and returns the parts that this document governs from now on."""
    numbers, times, drops = _numbers(text), _times(text), _has(DROPS, text)
    words = {name for name, pattern in WORDS.items() if _has(pattern, text)}

    def value(old, new):
        if new == old or not new and not old:
            return [] if [] in (old, new) else old
        if isinstance(old, dict) or isinstance(new, dict):
            old, new = old or {}, old if new is None else new
            return {key: value(old.get(key), new.get(key)) for key in {**new, **old}}
        if isinstance(old, list) or isinstance(new, list):  # evidence. Too much does no harm, too little is refused
            old, new = old or [], new or []
            return list(_sorted({e for e in new if e in old or e in words} | {e for e in old if e not in new and not drops}))
        if isinstance(old, bool) or isinstance(new, bool):
            return old if new is None else new
        if new is None:
            return None if old in numbers or _has(NO_LIMIT, text) else old
        if isinstance(new, int):
            return new if {new, new + 1} & numbers else old  # "50,000 or more" is above 49,999
        if re.fullmatch(r"\d\d:\d\d", new):
            return new if (int(new[:2]) % 12, new[3:]) in times else old
        return new

    cite = after.get("cite")
    cite = cite if cite and cite != replaces and (cite == doc_id or cite in text) else None
    governs = {}
    for part, needs in PARTS.items():
        owner, old = before.get(part, (None, None))
        old_cite = (old or {}).get("cite")
        old = {k: v for k, v in old.items() if k != "cite"} if old else None
        new = after.get(part)
        new = new if new and any(new.values()) else None
        if old and not new and owner == replaces and part in CAN_END and _has(CAN_END[part], text):
            continue  # the document ends it, for example the night desk
        new = value(old, new)
        if part == "ordinary" and old:
            new = {kind: usual for kind, usual in new.items() if kind in old or any(usual.values())}
        if not new or not all(new[key] for key in needs):
            new = old
        if not new or new == old and owner != replaces:
            continue
        if part in ("freeze", "temporary", "release"):
            if part != "release" and TRACE not in new["evidence"]:
                new["evidence"] = [TRACE, *new["evidence"]]  # no bank freezes money without a trace
            new = {**new, "cite": cite or (doc_id if new != old or old_cite == replaces else old_cite)}
        governs[part] = new
    return governs


def _guess(text: str, before: dict[str, tuple[str, dict]], replaces: str | None) -> dict:
    """Without a model: the withdrawn document's rules with the obvious numbers and evidence words of the new text."""
    after = {part: copy.deepcopy(rule) for part, (owner, rule) in before.items() if owner == replaces}
    words = {name for name, pattern in WORDS.items() if _has(pattern, text)}
    minutes = {int(n) for n in re.findall(r"(\d+)\s*(?:minute|মিনিট)", text.translate(ASCII), re.IGNORECASE)}
    for part in after.keys() & {"freeze", "temporary"}:
        rule = after[part]
        limits = [k for k in ("above", "max_per_request", "confirm_above") if rule.get(k)]
        amounts = [n for n in _numbers(text) if n >= 1000 and not 1900 < n < 2100 and n not in rule.values()]
        if len(amounts) == len(limits) == 1:
            rule[limits[0]] = amounts[0]
        if len(minutes) == 1 and rule.get("minutes"):
            rule["minutes"] = minutes.pop()
        asked = {e for k, v in rule.items() if k.endswith("evidence") for e in v}
        for name in words - asked:
            if name in (APPROVAL, POLICE_REPORT) and _has(DROPS, text):
                continue  # perhaps "no police report needed": asking for one would stop every freeze
            if name in (APPROVAL, POLICE_REPORT) and len(amounts) == 1 and not limits:
                rule["above"], rule["above_evidence"] = amounts[0], [*rule["above_evidence"], name]
            else:
                rule["evidence"] = [*rule["evidence"], name]
    times = _times(text)
    if "night" in after and len(times) == 2:
        (h1, m1), (h2, m2) = times
        after["night"] = {"start": f"{(h1 + 12) % 24 if h1 else 0:02}:{m1}", "end": f"{h2:02}:{m2}"}
    return after


class Transcript(BaseModel):
    text: str = Field(description="The whole text of the file, line by line")


async def pdf_text(pdf: bytes, run_key: str | None = None) -> tuple[str, str]:
    """The text of a PDF, and PDF or SCAN. A scan holds only pictures, so a model reads it."""
    import pymupdf  # needs a lot of memory, and a run rarely sends a PDF

    with pymupdf.open(stream=pdf, filetype="pdf") as pages:
        text = "\n".join(page.get_text() for page in pages).replace("\0", "").strip()
    if len(text) > 50:
        return text, "PDF"
    from ..llm import router

    read = await router.ask(
        "read_document", "Copy the text of the attached scanned document exactly, with its headings and numbers. Add nothing and translate nothing.",
        "The file is attached.", Transcript, run_key=run_key, pdf=pdf,
    )
    return read.text, "SCAN"
