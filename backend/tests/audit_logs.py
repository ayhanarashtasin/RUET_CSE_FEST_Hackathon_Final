"""Read combined application logs from stdin. Report counts only, never matched content."""
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402
from pydantic import SecretStr  # noqa: E402

# Independent of the application scrubber, so a defect there need not hide a leak here.
PHONE = re.compile(r"(?:\+?88)?01[3-9Xx][0-9Xx]{8}|\+[1-9][0-9]{9,14}")
DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
BEARER = re.compile(r"\bbearer\s+(?!\[)[a-z0-9_.~-]+", re.I)
SESSION = re.compile(r"\b[0-9]+\.[0-9]{10}\.[0-9a-f]{64}\b")
SECRETS = tuple(v.get_secret_value() for v in vars(settings).values()
                if isinstance(v, SecretStr) and len(v.get_secret_value()) >= 6)


def scan(lines):
    counts = Counter()
    for line in lines:
        if not line.strip():
            continue
        counts["lines"] += 1
        compact = re.sub(r"[\s().-]", "", line.translate(DIGITS))
        if PHONE.search(compact):
            counts["phones"] += 1
        if BEARER.search(line) or SESSION.search(line) or any(secret in line for secret in SECRETS):
            counts["credentials"] += 1
        if "kind=RUN_STARTED" in line:
            counts["starts"] += 1
        if "kind=RUN_ENDED" in line:
            counts["ends"] += 1
    return counts


if __name__ == "__main__":
    if sys.stdin.isatty():
        raise SystemExit("Pipe a complete log stream into this command.")
    sys.stdin.reconfigure(encoding="utf-8-sig", errors="strict")
    try:
        result = scan(sys.stdin)
    except UnicodeError:
        raise SystemExit("Log input must be UTF-8.") from None
    for field in ("lines", "starts", "ends", "phones", "credentials"):
        print(field, result[field])
    if result["phones"] or result["credentials"]:
        raise SystemExit(1)
    if not result["starts"] or not result["ends"]:
        raise SystemExit("Incomplete log evidence. Include both run boundaries.")
