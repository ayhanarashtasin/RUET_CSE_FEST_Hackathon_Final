"""The only way this app logs. Private data is kept out in three steps:

1. log() prints an event name and fields from a fixed list. A payload or a customer's text has no field.
2. Every line, also from uvicorn, httpx and psycopg, passes scrub(): keys, tokens, logins, phone numbers, the database host.
3. An exception shows its type and where it happened, not its message. A message can quote the data.
"""

import logging
import re
import sys
import traceback

from pydantic import SecretStr

from .config import settings

# A field that is not in this list is not printed. `run` is the run_key: scrub() hides names with "key".
FIELDS = {"action", "attempt", "bank", "case", "count", "db", "duplicate", "error", "job", "kind", "model", "ms", "n", "purpose",
          "run", "source", "status"}

_SECRETS = [s for v in vars(settings).values() if isinstance(v, SecretStr) and len(s := v.get_secret_value()) >= 6]
_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_GAP = r"[\s().-]{0,2}"

_LOGIN_URL = re.compile(r"(?i)\b[a-z][a-z0-9+.-]{1,20}://[^\s/@]+@\S+")
_DB_HOST = re.compile(r"(?i)\b(?:[\w-]+\.)+neon\.tech\b")  # psycopg names it when the database is away
_BEARER = re.compile(r"(?i)\bbearer\s+\S+")
_NAMED = re.compile(
    r"""(?ix) ( ["']? [\w-]{0,40} (?:phone|mobile|msisdn|contact|token|key|secret|password|auth) [\w-]{0,40} ["']? \s*[:=]\s* )
        ( "(?:[^"\\]|\\.)*" | '(?:[^'\\]|\\.)*' | [^\s,;&}\])]+ )"""
)
# Bangladeshi numbers with any usual spacing, the City's own 01XXX-220871 form, and other +country numbers.
_PHONE = re.compile(
    rf"(?:\+?88{_GAP}0?|0){_GAP}1{_GAP}[3-9Xx](?:{_GAP}[\dXx]){{8}}|\+\d(?:{_GAP}\d){{7,14}}"
)


def scrub(text: str) -> str:
    for secret in _SECRETS:
        text = text.replace(secret, "[secret]")
    text = _DB_HOST.sub("[db host]", _LOGIN_URL.sub("[url]", text))
    text = _BEARER.sub("Bearer [secret]", text)
    text = _NAMED.sub(r"\1[hidden]", text)
    return _PHONE.sub("[phone]", text.translate(_BANGLA_DIGITS))


class _PrivateFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return scrub(super().format(record))

    def formatException(self, exc_info) -> str:
        kind, _, trace = exc_info
        return "".join(traceback.format_tb(trace)) + kind.__name__


def setup_logging(stream=sys.stdout) -> None:
    handler = logging.StreamHandler(stream)
    handler.setFormatter(_PrivateFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.root.handlers = [handler]
    logging.root.setLevel(logging.INFO)
    logging.raiseExceptions = False  # otherwise a broken log call prints its raw arguments to stderr
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    for name in ("httpx", "httpcore"):  # their info lines contain account numbers from the address
        logging.getLogger(name).setLevel(logging.WARNING)


def log(event: str, *, level: int = logging.INFO, exc_info: bool = False, **fields) -> None:
    shown = (f"{k}={' '.join(str(v).split())[:200]}" if k in FIELDS else f"{k}=[not logged]" for k, v in fields.items())
    logging.getLogger("app").log(level, "%s", " ".join((event, *shown)), exc_info=exc_info)
