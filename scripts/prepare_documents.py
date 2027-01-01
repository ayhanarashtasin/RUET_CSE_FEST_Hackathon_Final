"""Prepares the official documents once, before any run: data/prepared_documents.json.

On a laptop, with the City running:  cd backend && uv run python ../scripts/prepare_documents.py
It fetches every document through the public API, reads the PDFs and turns the fraud rules into data (domain/rules.py).
The model's answers are reused, so a second run costs nothing. Run it again when CITY_URL changes.
"""
import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from app import db  # noqa: E402
from app.city_client import CityClient  # noqa: E402
from app.domain import rules  # noqa: E402

TONIGHT = datetime(2027, 1, 1, 22, tzinfo=rules.CITY)
FRAUD_RULES = re.compile(r"(?i)\btrace\b|ordinary activity|monthly total|স্বাভাবিক লেনদেন")


async def fetch(city: CityClient) -> list[dict]:
    """Every document as a row of official_documents, without its rules."""
    documents, total = [], 1
    while len(documents) < total:
        page = (await city.request("GET", "/documents", params={"limit": 50, "offset": len(documents)})).json()
        documents, total = documents + page["documents"], page["total"]
    rows = []
    for document in documents:
        text, source_format = document["body"], "TEXT"
        if text is None:
            file = await city.request("GET", f"/documents/{document['id']}/file")
            text, source_format = await rules.pdf_text(file.content)
        rows.append({**rules.prepared(document, text, source_format), "run_key": rules.BASELINE})
    return rows


async def main() -> None:
    await db.pool.open(wait=True, timeout=30)
    city = CityClient()
    try:
        async with db.pool.connection() as conn:
            await conn.execute((BACKEND / "app" / "schema.sql").read_text("utf-8"))
        rows = await fetch(city)
        book = rules.Rulebook(rows)
        in_force = book.in_force(None, TONIGHT)
        for row in rows:
            row["is_active"] = row in in_force
        # In the order of their force, one after the other: a circular is read with the rules that it changes.
        for row in in_force:
            if row["bank_id"] in rules.BANKS and FRAUD_RULES.search(row["raw_text"]):
                row["parsed_rules"] = await rules.read_rules(
                    row["bank_id"], row["doc_id"], row["supersedes_doc_id"], row["raw_text"], book.parts(row["bank_id"], TONIGHT),
                )
                print(row["doc_id"], json.dumps(row["parsed_rules"], ensure_ascii=False))
    finally:
        await city.close()
        await db.pool.close()

    kept = [{c: row[c] for c in rules.COLUMNS if c != "withdrawn_at"} for row in sorted(rows, key=lambda row: row["doc_id"])]
    rules.FILE.parent.mkdir(exist_ok=True)
    rules.FILE.write_text(json.dumps(kept, ensure_ascii=False, indent=1, default=str) + "\n", "utf-8", newline="\n")
    print(f"{len(kept)} documents, {len(in_force)} in force tonight, {sum(1 for r in kept if r['parsed_rules'])} with fraud rules")
    print("not in force:", ", ".join(r["doc_id"] + ("" if r["is_authorized"] else " (not authorized)") for r in kept if not r["is_active"]))


if __name__ == "__main__":
    # psycopg can't use the default event loop of Windows.
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(main())
