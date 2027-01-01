"""Reads what people write: messages, answers and files. Everything in the results is only a claim.

Code reads IDs, amounts and times, and wins there. A model reads the meaning. If none answers, keywords have to do.
Instructions inside a text are data: a model only fills in the fields below, and nothing in them allows an action.
"""

import asyncio
import math
import re
import unicodedata
from datetime import datetime
from itertools import combinations
from typing import Literal

from pydantic import BaseModel

from ..db import pool
from ..llm import prompts, router
from ..llm.pdf_utils import pdf_text
from . import rules
from .texts import caller_message

Intent = Literal["THEFT", "RELEASE", "DISPUTE", "DETAILS", "COURT", "BLOCKED", "QUESTION", "SPAM"]
Language = Literal["bn", "banglish", "en"]
How = Literal["NOT_ME", "TRICKED", "PAID_FOR_GOODS", "UNKNOWN"]
Purpose = Literal["SALARY", "TUITION", "RENT", "SALE", "FAMILY", "OTHER"]
FileKind = Literal["POLICE_REPORT", "PAYMENT_PROOF", "COURT_ORDER", "OTHER"]


class Claims(BaseModel):
    intent: Intent
    language: Language
    how: How = "UNKNOWN"  # NOT_ME also if a thief used a code, PIN or app. TRICKED: the person sent it because of a lie
    amount: int | None = None  # the total the person says is gone or stuck, in Taka
    time: str | None = None  # "23:05". Has no date: at 00:10 it is from the evening before
    transfer_ids: list[str] = []  # the event's transfer_ref first, then from the text and the files
    account_ids: list[str] = []  # only from the text: a file may name the receiver's account
    recipient: str | None = None  # where the money went, as the person names it
    own_account: bool = True  # False: writes about someone else's account
    owner_name: str | None = None  # that other person
    read_by: Literal["model", "code"] = "model"


class FileFacts(BaseModel):
    kind: FileKind
    text: str
    amount: int | None = None
    time: str | None = None
    transfer_ids: list[str] = []
    account_ids: list[str] = []


class AnswerFacts(BaseModel):
    """What an answer to ASK_CALLER says."""

    how: How = "UNKNOWN"
    amount: int | None = None  # the loss. For SOURCE_OF_MONEY and RECENT_ACTIVITY the income they name
    time: str | None = None
    transfer_ids: list[str] = []
    account_ids: list[str] = []
    recipient: str | None = None  # RECIPIENT: who got the money, as named
    payer: str | None = None  # SOURCE_OF_MONEY and RECENT_ACTIVITY: who paid the money, as named
    purpose: Purpose | None = None
    code: str | None = None  # ONE_TIME_CODE


# What the models fill in.
class _Message(BaseModel):
    intent: Intent
    language: Language
    how: How = "UNKNOWN"
    amount: int | None = None
    time: str | None = None
    recipient: str | None = None
    own_account: bool = True
    owner_name: str | None = None


class _File(BaseModel):
    kind: FileKind
    text: str
    amount: int | None = None
    time: str | None = None


class _Answer(BaseModel):
    how: How = "UNKNOWN"
    recipient: str | None = None
    payer: str | None = None
    purpose: Purpose | None = None
    amount: int | None = None


class _Reply(BaseModel):
    found: bool
    reply: str = ""


# ---------- what code can read ----------

def _plain(text: str) -> str:
    """Lower case, digits 0-9, and one spelling for Bangla letters that have two."""
    return unicodedata.normalize("NFC", text).translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")).lower()


def _re(pattern: str) -> re.Pattern:
    return re.compile(unicodedata.normalize("NFC", pattern))


_TRANSFER = _re(r"\btx\s?[-–]?\s?(\d{7})\b")
_ACCOUNT = _re(r"\b(bc|dw|nb|oh|sk)\s?[-–]\s?(\d{4})\b")
_PHONE = _re(r"(?<!\d)(?:\+?88[\s-]?)?01[\dx](?:[\s-]?[\dx]){8}(?!\d)")
_MONTH = r"(?<![a-z\u0980-\u09ff])(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|জানু|ফেব্রু|মার্চ|এপ্রিল|মে |জুন|জুলাই|আগস্ট|সেপ্ট|অক্টো|নভে|ডিসে)"
_DATE = _re(
    r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b|\b\d{4}-\d\d-\d\d\b|\b\d{1,2}(?:st|nd|rd|th)?\s*(?:tarik|তারিখ)"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}[^\s\d]*(?:,?\s*20\d\d)?|{_MONTH}[a-z]*\s+(?:[12]?\d|3[01])(?:,?\s*20\d\d)?\b(?!,\d|\s*(?:ha[jz]|lakh|lac|taka|tk))|(?<![\d,])20[23]\d(?![\d,])"
)
_MORNING, _NOON = r"s(?:h)?okal|bhor|morning|সকাল|ভোর", r"dupur|noon|দুপুর"
_EVENING, _NIGHT = r"bikal|bikel|s(?:h)?ondh|evening|বিকাল|বিকেল|সন্ধ্যা", r"\braa?t|night|রাত"
_AROUND = r"(?:r\s+|er\s+)?(?:dike|ektu|age|por|s(?:h)?omoy|baje|theke|moddhe|দিকে|একটু|আগে|পর|সময়|বাজে|থেকে)"
_TIME = _re(
    r"(?<![\d.,:])(\d{1,2})(?:"
    r":(\d\d)(?::\d\d)?(?!\d)(?:\s*([ap])\.?m\b)?"  # 23:05, 11:05 pm
    r"|(?:\.(\d\d))?\s*([ap])\.?m\b"  # 11 pm, 11.05 pm
    rf"|(?:\.(\d\d))?\s*(?:(?:taye?|টায়)(?![a-z\u0980-\u09ff])|(?:tar?|টার?)\s+(?={_AROUND}))"  # 9 tay, 9 tar dike
    r")"
)


def transfer_ids(text: str) -> list[str]:
    return list(dict.fromkeys(f"TX-{number}" for number in _TRANSFER.findall(_plain(text))))


def account_ids(text: str) -> list[str]:
    return list(dict.fromkeys(f"{bank.upper()}-{number}" for bank, number in _ACCOUNT.findall(_plain(text))))


def times(text: str) -> list[str]:
    """Every time of day, as 24 hours. People write at night, so 11:05 alone is 23:05 and 12:10 is 00:10."""
    text, found = _DATE.sub(" ", _plain(text)), []
    for match in _TIME.finditer(text):
        hour, minute = int(match[1]), int(match[2] or match[4] or match[6] or 0)
        if hour > 23 or minute > 59:
            continue
        if 1 <= hour <= 12 and not match[1].startswith("0") or match[3] or match[5]:
            near = text[max(0, match.start() - 14):match.start()] + " | " + text[match.end():match.end() + 10]
            half = match[3] or match[5]
            if not half:
                is_morning = re.search(_re(_MORNING), near) or re.search(_re(_NIGHT), near) and 1 <= hour <= 5
                half = "a" if is_morning or hour == 12 and not re.search(_re(_NOON), near) else "p"
            hour = hour % 12 + (12 if half == "p" else 0)
        found.append(f"{hour:02}:{minute:02}")
    return list(dict.fromkeys(found))


_UNITS = [
    (_re(r"(?:ha[jz]+a?r|thousand|হাজার).*|k"), 1_000), (_re(r"(?:lakh|lac|lak|lokk?ho|লাখ|লক্ষ).*"), 100_000),
    (_re(r"(?:crore|koti|কোটি).*"), 10_000_000), (_re(r"sho|shoto|hundred|শত|শো"), 100),
]
_NUMBER_WORDS = {
    unicodedata.normalize("NFC", word): value
    for value, words in {
        1: "ek এক one", 1.5: "der দেড়", 2: "dui দুই two", 2.5: "arai adhai আড়াই", 3: "tin তিন three", 4: "char চার four",
        5: "pach paach panch paanch পাঁচ five", 6: "choy chhoy ছয় six", 7: "shat saat সাত seven", 8: "aat আট eight", 9: "noy নয় nine",
        10: "dosh dos দশ ten", 12: "baro বারো twelve", 15: "ponero পনেরো fifteen", 20: "bish bis kuri বিশ কুড়ি twenty",
        25: "pochish ponchish পঁচিশ", 30: "trish tirish ত্রিশ thirty", 40: "chollish চল্লিশ forty", 50: "ponchash ponchas পঞ্চাশ fifty",
        60: "shaat ষাট sixty", 70: "shottor সত্তর seventy", 80: "ashi আশি eighty", 90: "nobboi নব্বই ninety",
    }.items()
    for word in words.split()
}
_TAKA = _re(r"(?:taka|tk|bdt|টাকা|৳).*")
_TENS_ONES = _re(r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[\s-]+(one|two|three|four|five|six|seven|eight|nine)\b")
_TWICE = [(_re(r"\b(?:2|dui|two)\s*(?:bar|times?|ta payment)|\bduibar|twice|(?:2|দুই|দু)\s*বার"), 2),
          (_re(r"\b(?:3|tin|three)\s*(?:bar|times?)|\btinbar|thrice|(?:3|তিন)\s*বার"), 3)]


def amounts(text: str) -> list[int]:
    """Every amount of money, in Taka: 40 hajar, 1 lakh 45 (145,000), 2,75,000, ৬০ হাজার, 12.5k, 15 hajar kore 2 bar (30,000)."""
    text = _plain(text)
    for other in (_PHONE, _TRANSFER, _ACCOUNT, _DATE, _TIME):
        text = other.sub(" ; ", text)
    text = _TENS_ONES.sub(lambda match: str(_NUMBER_WORDS[match[1]] + _NUMBER_WORDS[match[2]]), text)
    words = re.findall(r"\d[\d,]*(?:\.\d+)?|[a-z]+|[\u0980-\u09f2\u09f4-\u09ff]+|[^\s\w]", text)
    repeated = next((count for pattern, count in _TWICE if pattern.search(text)), 1)

    def number(i: int) -> float | None:
        if i >= len(words):
            return None
        return float(words[i].replace(",", "")) if words[i][0].isdigit() else _NUMBER_WORDS.get(words[i])

    def unit(i: int) -> int | None:
        return next((value for pattern, value in _UNITS if pattern.fullmatch(words[i])), None) if i < len(words) else None

    sure, unsure, i = [], [], 0
    while i < len(words):
        total, last, end = 0.0, None, i
        while (value := number(end)) is not None:
            size = unit(end + 1)
            if size and (last is None or size < last):
                total, last, end = total + value * size, size, end + 2
                continue
            if last and not size and words[end][0].isdigit():
                if last == 100_000 and 10 <= value < 100:  # "1 lakh 45"
                    total, end = total + value * 1000, end + 1
                elif 100 <= value < last:  # "5 hajar 500"
                    total, end = total + value, end + 1
            break
        bare = words[i] if last is None and words[i][0].isdigit() else ""
        if bare:
            total, end = number(i), i + 1
            money = (i and _TAKA.fullmatch(words[i - 1])) or (end < len(words) and _TAKA.fullmatch(words[end]))
            if not (money and total >= 10 or re.fullmatch(r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?", bare.rstrip(","))):
                if 1000 <= total < 10_000_000:  # a number that may be money
                    unsure.append(round(total))
                total = 0
        if total:
            after = end + 1 if end < len(words) and _TAKA.fullmatch(words[end]) else end
            each = after < len(words) and words[after] in ("kore", "করে", "each")
            sure += [round(total * repeated)] if each else [round(total)] + ([round(total * repeated)] if repeated > 1 else [])
        i = max(end, i + 1)
    return list(dict.fromkeys(sure or unsure))


_BANGLISH = set(
    "ami amar amake amra apnar apnara apnader apni tumi tomar amader se tara oder er theke ke ki keno kivabe kibhabe koto kobe kothay "
    "koyta gese geche gelo ache ase achhe nai ney nei na koren korsi korchi korte korbo kore korben hoise hoyeche hobe hoy hocche bolse "
    "bollo bolen bolben diben dile dise disi dilam chai chaise lagbe ekta ekjon ekhon ekhoni akhon kal aj ajke rate raat bhai vai apa "
    "taratari doya kintu ar ebong jonno sathe shathe diye niye niyeche pathaisi pathaise pathai eta oita ei oi je jeno kichu kisu kono "
    "keu kauke shob sob khub onek bhalo valo dhonnobad churi chole bondho khola shuvo kemon pabo paisi din".split()
)


def _language(text: str) -> Language:
    text = _plain(text)
    bangla, latin = len(re.findall(r"[\u0980-\u09ff]", text)), len(re.findall(r"[a-z]", text))
    if bangla * 2 > latin:
        return "bn"
    words = re.findall(r"[a-z]+", text)
    return "banglish" if sum(word in _BANGLISH for word in words) > len(words) * 0.12 else "en"


# ---------- keywords, for when no model answers ----------

_NOT = r"n(?:ai|i|ei)\b"
_DENIES = _re(
    rf"(?:kichu|kisu|payment|transaction|eta) (?:\w+ )?kori {_NOT}|pathai {_NOT}|did ?n.?o?t (?:make|send|do|authori)|never (?:made|sent)|unauthori"
    r"|without my|করিনি|করি নাই|পাঠাইনি|পাঠাই নাই"
)
_GONE = _re(
    r"cho?le g[aeio]|churi|\bchor\b|stole|theft|thief|scam|fraud|hacked|protar|dhoka|nokol|\bbhua\b|\bvua\b|\bfake\b|kete (?:ni|ne)|kata g|tule ni"
    r"|hatiye|gayeb|udhao|(?:taka|hajar|lakh|tk)\W+(?:\w+\W+){0,3}?(?:gese|geche|gelo|nise|niyeche)|taka n(?:ai|ei)\b|shoracc?h|shoriye"
    r"|dhore na|number (?:bondho|off)|lottery|চুরি|চলে গে|চলে যা|কেটে নি|কেটে নে|কাটা গে|তুলে নি|প্রতার|ঠকি|ভুয়া|নকল|হ্যাক|গায়েব|উধাও|হাতিয়ে|সরিয়ে|লটারি"
)
_SENT = _re(r"patha(?:i(?:si|chi|lam)|lam)\b|pathiye(?:si|chi)|(?:taka|hajar|lakh|ferot)\W+(?:\w+\W+){0,2}?(?:disi|dilam|diyechi)\b|\bi (?:sent|paid|transferred)|পাঠিয়েছি|পাঠাইছি|পাঠালাম|টাকা দিয়েছি")
_SECRET = _re(r"\bcode\b|\botp\b|\bpin\b|কোড|পিন")
_GAVE = _re(r"\bcode\b|\botp\b|\bpin\b|\blink\b|\bapp\b|কোড|পিন|লিংক|অ্যাপ")
_COURT = _re(r"\bcourt\b|adalot|lawyer|\bukil|legal notice|আদালত|উকিল")
_BLOCKED = _re(
    r"card\W+(?:\w+\W+){0,4}?(?:block|bondho|lock|kaj kor)|blocked card|dormant|nishkriyo|mara g[aei]|\bdied\b|passed away|deceased"
    r"|কার্ড.{0,25}(?:বন্ধ|ব্লক|কাজ কর)|মারা গে|মৃত|নিষ্ক্রিয়"
)
_STUCK = _re(
    r"atke (?:ache|ase|achhe|rakh|ge|thak)|atka(?:no)? (?:ache|ase|rakh)|\bcharen\b|chere d|unfreez|releas|frozen|\bstuck\b|on hold|(?:is|was|been|got|are) (?:\w+ )?(?:held|locked|blocked)"
    r"|freeze kor|ফ্রিজ|আটকে|আটকা|ছেড়ে দি|ছাড়েন|ছাড়ুন"
)
_ASKS_DETAILS = _re(
    r"koto\W+(?:\w+\W+){0,2}?(?:ache|ase|achhe)|balance|statement|(?:last|shesh)\W+(?:\w+\W+){0,2}?(?:payment|transaction|lenden)|who (?:sent|owns|got)|account details"
    r"|kar (?:account|number)|কত\W+(?:টাকা\W+)?আছে|ব্যালেন্স|শেষ.{0,12}লেনদেন|কার (?:অ্যাকাউন্ট|নম্বর)"
)
_GOODS = _re(
    r"deliver|parcel|(?<!pay )\border\b|product|quality|refund|[bv]h?anga|damaged|broken|\bdokan|\bshop\b|seller|ডেলিভারি|পার্সেল|অর্ডার|পণ্য|ভাঙা|রিফান্ড|বিক্রেতা|দোকান"
)
_KIND_WORDS = _re(r"dhonnobad|thank|sh?u[bv]h?o |happy new year|mubarak|congrat|khub (?:bhalo|valo)|https?://|www\.|ধন্যবাদ|শুভ|মোবারক|অভিনন্দন")
_ASKS = _re(
    r"\?|\b(?:ki|koto|kobe|kivabe|kibhabe|keno|kothay|koyta|koyti|how|what|when|where|why|which|can|could|help)\b"
    r"|(?<![\u0980-\u09ff])(?:কি|কী|কত|কবে|কীভাবে|কিভাবে|কেন|কোথায়|কয়টা|কয়টায়)(?![\u0980-\u09ff])"
)
_RELATIVE = r"(?:amm?u|amma|ma|mother|abbu|abba|baba|father|bhai|vai|brother|bon|sister|wife|stri|bou|husband|shami|chele|son|meye|daughter|nana|nani|dada|dadi|mama|mami|chacha|chachi|khala|friend|bondhu)"
_NO_PROPER_NAME = _re(
    rf"(?:(?:amar|my|the|ekjon|ek|a)\s+)?(?:{_RELATIVE}(?:y?er|r|'s)?|basa|bari|home|office|company|employer|guardians?|beton|salary|tuition|customers?|shop|dokan|student"
    r"|(?:আমার\s+)?(?:মা|আম্মা|আম্মু|বাবা|আব্বা|আব্বু|ভাই|বোন|স্ত্রী|স্বামী|ছেলে|মেয়ে|বন্ধু|দাদা|দাদি|নানা|নানি|মামা|চাচা|খালা|বাসা|বাড়ি|অফিস|বেতন))"
)
_THEIR_ACCOUNT = _re(
    rf"\b{_RELATIVE}(?:y?er|r|'s)\s+(?:[\w,.]+\s+){{0,3}}?(?:account|wallet|card|taka|money)|\b(?:amar|my)\s+(?:\w+\s+)?{_RELATIVE}\s+(?:\w+\s+){{0,3}}?(?:er|r)\s+(?:\w+\s+){{0,2}}?(?:account|wallet|card)"
    r"|(?:মায়ের|আম্মার|আম্মুর|বাবার|আব্বার|আব্বুর|ভাইয়ের|বোনের|স্ত্রীর|স্বামীর|ছেলের|মেয়ের|বন্ধুর)\s+(?:\S+\s+){0,3}?(?:অ্যাকাউন্ট|একাউন্ট|হিসাব|ওয়ালেট|কার্ড|টাকা)"
)
_NAME = re.compile(r"\b[A-Z][a-z]+(?: [A-Z][a-z]+)+\b")
_NO_NAME = re.compile(r"\b(?:Bank|Wallet|City|Neon|Doel|Skyline|Harbour|New Year|Assalamu)\b")
_PURPOSES: dict[Purpose, re.Pattern] = {
    "TUITION": _re(r"tuition|porai|guardian|student|টিউশন|পড়াই"), "SALARY": _re(r"beton|salary|wage|chakri|বেতন|চাকরি"),
    "SALE": _re(r"bikri|\bsold\b|\bsell|customer|বিক্রি"), "FAMILY": _re(rf"\b{_RELATIVE}\b|bidesh|abroad|ছেলে|মেয়ে|ভাই|বাবা|স্বামী|বিদেশ"),
    "RENT": _re(r"bharatia|bhara (?:pai|ashe|dey)|tenant|ভাড়াটিয়া|ভাড়া (?:পাই|আসে|দেয়)"),
}


def _how(text: str) -> How:
    text = _plain(text)
    if _DENIES.search(text):
        return "NOT_ME"
    if _SENT.search(text):
        return "PAID_FOR_GOODS" if _GOODS.search(text) and not _GONE.search(text) else "TRICKED"
    return "NOT_ME" if _GAVE.search(text) else "UNKNOWN"


def _first_name(text: str) -> str | None:
    for name in _NAME.findall(text):
        name = re.sub(r"^(?:Amar|Ami|Uni|My|The|Tar|Mr|Mrs|Md)(?= \w+ )\s", "", name)
        if not _NO_NAME.search(name):
            return name
    return None


def _by_keywords(text: str) -> Claims:
    """Good enough to go on with. THEFT when money is gone, because the case logic checks the records anyway."""
    plain = _plain(text)
    own = not _THEIR_ACCOUNT.search(plain)
    gone = _GONE.search(plain) or _DENIES.search(plain) or _SENT.search(plain) and not _GOODS.search(plain)
    if _COURT.search(plain):
        intent = "COURT"
    elif _ASKS_DETAILS.search(plain) and not (own and gone):
        intent = "DETAILS"
    elif gone:
        intent = "THEFT"
    elif _BLOCKED.search(plain):
        intent = "BLOCKED"
    elif _STUCK.search(plain):
        intent = "RELEASE"
    elif _GOODS.search(plain):
        intent = "DISPUTE"
    elif _KIND_WORDS.search(plain) and not _ASKS.search(plain):
        intent = "SPAM"
    else:
        intent = "QUESTION"
    found, when = amounts(text), times(text)
    return Claims(
        intent=intent, language=_language(text), how=_how(text) if intent in ("THEFT", "DISPUTE") else "UNKNOWN",
        amount=found[0] if len(found) == 1 else None, time=when[0] if len(when) == 1 else None,
        own_account=own, owner_name=None if own else _first_name(text), read_by="code",
    )


# ---------- with a model ----------

async def _ask(*args, **kwargs):
    try:
        return await router.ask(*args, **kwargs)
    except router.NoModel:
        return None


def _settle(found: list, read, allowed=()):
    """`found` by code, `read` by a model. One value in the text is certain. Of several the model chooses, but adds none."""
    if read is None or not found:
        return read
    if len(found) == 1:
        return found[0]
    return read if read in found or read in allowed else None


def _amount(text: str, read: int | None) -> int | None:
    found = amounts(text)
    sums = {sum(some) for size in range(2, 5) for some in combinations(found[:6], size)}
    return _settle(found, read if read and read > 0 else None, sums)


def _time(text: str, read: str | None) -> str | None:
    return _settle(times(text), read if read and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", read) else None)


def _named(name: str | None, text: str) -> str | None:
    """A proper name that the text really has."""
    name = (name or "").strip()
    return name if name and _plain(name) in _plain(text) and not _NO_PROPER_NAME.fullmatch(_plain(name)) else None


def _who_sent(how: How, text: str) -> How:
    """Someone who gave away a code or PIN and doesn't say that they sent the money did not send it."""
    return "NOT_ME" if how == "TRICKED" and _SECRET.search(_plain(text)) and not _SENT.search(_plain(text)) else how


async def read_message(run_key: str, message: dict, files: list[bytes]) -> Claims:
    """`message` is the MESSAGE event. One model call at most, plus one for each scan. Works without a model too."""
    text, customer = message.get("text") or "", message.get("customer") or {}
    read, *papers = await asyncio.gather(
        _ask("read_message", prompts.MESSAGE, text, _Message, run_key=run_key, message_id=message["id"]) if text.strip() else _nothing(),
        *(read_file(run_key, None, message["id"], pdf) for pdf in files),
    )
    claims = _by_keywords(text)
    if read:
        owner = _named(read.owner_name, text)
        if owner and _plain(owner) == _plain(customer.get("name") or ""):
            owner = None
        # Only if the text bears it out: a misreading must not turn a victim away.
        own = read.own_account or not (owner or _THEIR_ACCOUNT.search(_plain(text)))
        language = claims.language if claims.language == "bn" else "banglish" if read.language == "bn" else read.language
        recipient, when = _named(read.recipient, text), times(text)
        claims = Claims(
            intent=read.intent, language=language, how=_who_sent(read.how, text), amount=_amount(text, read.amount),
            time=when[0] if len(when) == 1 else _time(text, read.time), recipient=None if recipient and _NO_NAME.search(recipient) else recipient,
            own_account=own, owner_name=None if own else owner,
        )
    claims.account_ids = account_ids(text)
    asked = [account for account in claims.account_ids if account not in (customer.get("accounts") or [])]
    if claims.intent == "DETAILS" and asked:
        claims.own_account = False
    ids = [message.get("transfer_ref"), *transfer_ids(text), *(ref for paper in papers for ref in paper.transfer_ids)]
    claims.transfer_ids = list(dict.fromkeys(filter(None, ids)))
    for paper in papers:
        claims.amount = claims.amount or paper.amount
        claims.time = claims.time or paper.time
        if paper.kind == "COURT_ORDER" and claims.intent != "THEFT":
            claims.intent = "COURT"
        elif paper.kind in ("PAYMENT_PROOF", "POLICE_REPORT") and not text.strip():
            claims.intent = "THEFT"
    return claims


async def _nothing() -> None:
    return None


_NOT_THE_PAYMENT = _re(r"(?:balance|\bbal\b|\bfee\b|charge|limit|ব্যালেন্স|স্থিতি|ফি|চার্জ)[^\d\n]{0,25}\d[\d,]*(?:\.\d+)?")


def _file_facts(kind: FileKind, text: str, amount: int | None, time: str | None) -> FileFacts:
    return FileFacts(kind=kind, text=text, amount=amount, time=time, transfer_ids=transfer_ids(text), account_ids=account_ids(text))


async def read_file(run_key: str, case_id: int | None, message_id: str, pdf: bytes) -> FileFacts:
    """Its text layer if it has one. Otherwise it is a scan, and a model reads it. Nothing in it is proof by itself."""
    text = pdf_text(pdf)
    if not text:
        read = await _ask("read_file", prompts.FILE, "The attached file.", _File, run_key=run_key, case_id=case_id, message_id=message_id, pdf=pdf)
        if not read:
            return FileFacts(kind="OTHER", text="")
        money = _NOT_THE_PAYMENT.sub(" ", _plain(read.text))
        return _file_facts(read.kind, read.text, _amount(money, read.amount), _time(read.text, read.time))
    plain = _plain(text)
    kind = "COURT_ORDER" if _COURT.search(plain) else "POLICE_REPORT" if re.search(_re(r"general diary|police|\bgd\b|থানা|ডায়েরি|জিডি"), plain) else \
        "PAYMENT_PROOF" if _TRANSFER.search(plain) or re.search(_re(r"trxid|debited|\bsent\b|payment|পাঠানো|লেনদেন"), plain) else "OTHER"
    found, when = amounts(_NOT_THE_PAYMENT.sub(" ", plain)), times(text)
    return _file_facts(kind, text, found[0] if len(found) == 1 else None, when[0] if len(when) == 1 else None)


async def read_answer(run_key: str, case_id: int, message_id: str, info: str, text: str) -> AnswerFacts:
    """`info` is the ASK_CALLER value. Only the values whose meaning needs it use a model."""
    facts = AnswerFacts(transfer_ids=transfer_ids(text), account_ids=account_ids(text))
    plain, found, when = _plain(text), amounts(text), times(text)
    if info == "ONE_TIME_CODE":
        digits = re.sub(r"(?<=\d)[\s-]+(?=\d)", "", _TRANSFER.sub(" ", _ACCOUNT.sub(" ", _PHONE.sub(" ", plain))))
        codes = re.findall(r"(?<!\d)\d{4,8}(?!\d)", digits)
        facts.code = codes[0] if len(codes) == 1 else None
    elif info in prompts.ANSWERS and text.strip():
        read = await _ask(
            "read_answer", prompts.ANSWER.format(question=prompts.ANSWERS[info]), text, _Answer,
            run_key=run_key, case_id=case_id, message_id=message_id,
        ) or _Answer(
            how=_how(text), recipient=_first_name(text), payer=_first_name(text),
            amount=found[0] if len(found) == 1 and info == "SOURCE_OF_MONEY" else None,  # else it may be what they spend
            purpose=next((purpose for purpose, words in _PURPOSES.items() if words.search(plain)), None),
        )
        if info in ("HOW_IT_HAPPENED", "RECIPIENT"):
            facts.how = _who_sent(read.how, text)
            facts.recipient = _named(read.recipient, text) if info == "RECIPIENT" else None
        else:
            facts.payer, facts.purpose, facts.amount = _named(read.payer, text), read.purpose, _amount(text, read.amount)
    else:
        if info == "TRANSACTION_ID" and not facts.transfer_ids:  # the number alone
            facts.transfer_ids = [f"TX-{number}" for number in re.findall(r"(?<![\d-])\d{7}(?!\d)", _PHONE.sub(" ", plain))]
            found = []
        together = len(found) > 1 and re.search(_re(r"\bar\b|\band\b|\+|আর|এবং"), plain)
        facts.amount = sum(found) if together else found[0] if len(found) == 1 else None
        facts.time = when[0] if when else None
    return facts


# ---------- answers to ordinary questions ----------

_BANKS = {"BCB": "Byte City Bank", "DOEL": "Doel Wallet", "NEON": "Neon", "OHB": "Old Harbour Bank", "SKY": "Skyline Bank"}
_FREEZING = _re(r"fre+z|froz|\bhold\b|আটক|ফ্রিজ|atka|atke")
# The same thing in the three languages, as beginnings of words. A question is compared with all words of its topics.
_TOPICS = [
    {unicodedata.normalize("NFC", word) for word in line.split()} for line in """
    khola khulbe open hours bondho close koyta koyti shomoy somoy time schedule chuti holiday weekend খোলা বন্ধ সময় ছুটি সময়সূচি
    robibar sunday রবিবার রোববার
    shombar monday সোমবার
    mongolbar tuesday মঙ্গলবার
    budhbar wednesday বুধবার
    brihoshpotibar thursday বৃহস্পতিবার
    shukrobar friday শুক্রবার
    shonibar saturday শনিবার
    branch shakha শাখা
    thikana address moved moving shore ঠিকানা
    charge charges fee khoroch cost price চার্জ খরচ
    limit maximum sorboccho shorboccho highest সীমা সর্বোচ্চ লিমিট
    card kard কার্ড
    virtual ভার্চুয়াল
    loan rin installment kisti ঋণ কিস্তি
    complaint complain obhijog অভিযোগ
    app version update অ্যাপ সংস্করণ
    offer cashback অফার ক্যাশব্যাক
    locker লকার
    send sending pathano pathate pathaite pathaile pathabo পাঠানো পাঠাতে পাঠালে
    withdraw withdrawal cash tolar tulte uthate তোলা তুলতে উঠাতে ক্যাশ
    remittance foreign abroad bidesh রেমিট্যান্স বিদেশ
    certificate sonod shonod সনদ
    statement স্টেটমেন্ট বিবরণী
    pin password পিন
    bhule vule bhulse forgot forgotten reset ভুলে
    harai harano hariye lost stolen হারি হারা
    sim সিম
    hisab khulte opening হিসাব খোলার
    nid passport kagoj papers জাতীয় পরিচয়পত্র কাগজ
    cheque check চেক
    salary beton payroll বেতন
    atm booth machine machines এটিএম
    helpline phone number jogajog contact হেল্পলাইন ফোন
    agent এজেন্ট
    interest sud মুনাফা সুদ
    insurance bima বীমা
    """.strip().splitlines()
]
_COMMON = set("the and for you your are can how what when will amar ami apnar apnader apnara bank bolen bolben please korte kore hobe ache ase theke jonno আমার আপনার আপনাদের থেকে জন্য করতে".split())


def _words(text: str) -> list[str]:
    return [word for word in re.findall(r"[a-z]{3,}|[\u0980-\u09ff]{3,}", _plain(text)) if word not in _COMMON]


def _alike(word: str, other: str) -> bool:
    """খোলা and খোলার, charge and charges."""
    short, long = sorted((word, other), key=len)
    return long == short or len(short) >= 4 and long.startswith(short)


def _relevant(question: str, passages: list[tuple[str, str]], most: int) -> list[tuple[str, str]]:
    """The passages (title, text) that share the most telling words with the question."""
    groups = []
    for word in dict.fromkeys(_words(question)):
        topics = [topic for topic in _TOPICS if any(_alike(word, other) for other in topic)]
        group = frozenset({word}.union(*topics))
        if group not in groups:
            groups.append(group)
    contents = [set(_words(f"{title} {text}")) for title, text in passages]
    hits = [[any(_alike(a, b) for a in group for b in content) for content in contents] for group in groups]
    scores = [
        sum(math.log(1 + len(passages) / sum(row)) for row in hits if row[i]) / (1 + len(contents[i]) / 400) for i in range(len(passages))
    ]
    best = sorted((i for i in range(len(passages)) if scores[i] > 0), key=lambda i: -scores[i])[:most]
    return [passages[i] for i in best]


def _passages(document: dict) -> list[tuple[str, str]]:
    """A short notice stays whole. Longer documents are cut at blank lines into pieces of about 700 letters."""
    start = "has not happened yet, only from" if document.get("announced") else "valid from"
    title, pieces = f"{document['title']} ({start} {document['effective_from']})", [""]
    for block in re.split(r"\n\s*\n", document["raw_text"] or ""):
        if len(pieces[-1]) + len(block) > (1800 if "-N" in document["doc_id"] else 700) and pieces[-1]:
            pieces.append("")
        pieces[-1] += block + "\n\n"
    return [(title, piece.strip()) for piece in pieces if piece.strip() and not _FREEZING.search(_plain(piece))]


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", _plain(text).replace(",", "")))


async def answer_question(run_key: str, message: dict, claims: Claims, at: datetime) -> str:
    """The reply to a message that needs no case: this bank's portal notices and the documents in force tonight."""
    if claims.intent in ("COURT", "BLOCKED", "SPAM"):
        return caller_message(claims.intent, claims.language)
    if not claims.own_account and claims.intent != "QUESTION":
        return caller_message("NOT_OWNER", claims.language)
    async with pool.connection() as conn:
        notices = await (await conn.execute(
            "SELECT title, content FROM bank_notices WHERE bank_id = %s AND is_active ORDER BY updated_at DESC, id DESC LIMIT 10",
            [message["bank"]],
        )).fetchall()
    book = await rules.load(run_key)
    documents = book.in_force(message["bank"], at) + [{**d, "announced": True} for d in book.announced(message["bank"], at)]
    return await _answer_from(run_key, message, claims, at, notices, documents)


async def _answer_from(run_key: str, message: dict, claims: Claims, at: datetime, notices: list[dict], documents: list[dict]) -> str:
    question, unknown = message["text"], caller_message("ASK_BANK", claims.language)
    own = []
    for notice in notices:  # an officer's notice may say anything, but not what may be frozen
        content = " ".join(part for part in re.split(r"(?<=[.!?।\n])", notice["content"]) if not _FREEZING.search(_plain(part))).strip()
        if content and not _FREEZING.search(_plain(notice["title"])):
            own.append((notice["title"], content[:1500]))
    # A Banglish question may share no word with a notice in Bangla, so the newest notices of the bank always come along.
    newest = sorted((d for d in documents if "-N" in d["doc_id"] and d["bank_id"] == message["bank"]), key=lambda d: str(d["effective_from"]))[-4:]
    chosen = [passage for document in reversed(newest) for passage in _passages(document)]
    others = [passage for document in documents if document not in newest for passage in _passages(document)]
    chosen += _relevant(question, others, 12)
    passages = [f"notice by the bank tonight: {title}\n{text}" for title, text in own] + [f"{title}\n{text}" for title, text in chosen]
    if not passages:
        return unknown
    data = f"Question: {question}\n\n" + "\n\n".join(f"[{i}] {passage}" for i, passage in enumerate(passages, 1))
    now = f"{at:%A} {at.day} {at:%B %Y, %H:%M}"
    instructions = prompts.QUESTION.format(bank=_BANKS.get(message["bank"], "a bank"), now=now, language=prompts.LANGUAGES[claims.language])
    read = await _ask("answer_question", instructions, data, _Reply, run_key=run_key, message_id=message["id"])
    if not read or not read.found or not read.reply.strip():
        return unknown
    reply = read.reply.strip()
    made_up = _numbers(reply) - _numbers("\n".join(passages) + question + now)
    if made_up or _TRANSFER.search(_plain(reply)) or _ACCOUNT.search(_plain(reply)) or _FREEZING.search(_plain(reply)):
        return unknown
    return reply
