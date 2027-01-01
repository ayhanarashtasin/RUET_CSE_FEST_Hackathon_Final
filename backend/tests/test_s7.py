"""Local data only. Verify portal bonuses and the engine helper independently of a City."""
import asyncio
import sys

import psycopg
from psycopg.rows import dict_row

from test_s6 import fixtures, http, login, request, run, settings
from app.domain.corrections import matching_reviews, record_review
from app.logging_utils import scrub
from audit_logs import scan


async def simulate_decision(case_id, correction_id):
    async with await psycopg.AsyncConnection.connect(
        settings.database_url.get_secret_value(), row_factory=dict_row
    ) as conn:
        assert not await matching_reviews(conn, case_id, "NEON")
        [review] = await matching_reviews(conn, case_id, "BCB")
        assert review.correction_id == correction_id and review.category == "attribution"
        assert "officer prose" not in review.instruction
        assert not await record_review(conn, case_id, "NEON", review, "Wrong bank")
        assert not await record_review(conn, case_id, "BCB", review, "")
        # Simulated engine consumer. Recheck a concrete amount before recording use.
        amount = await (await conn.execute("""
            SELECT sum(attributed_amount) AS amount FROM case_transfers WHERE case_id=%s
        """, (case_id,))).fetchone()
        assert amount["amount"] == 2300
        explanation = "Rechecked the traced amount against the disputed amount."
        assert await record_review(conn, case_id, "BCB", review, explanation)
        assert not await record_review(conn, case_id, "BCB", review, explanation)


def check(conn):
    lines = ["kind=RUN_STARTED", "01XXX-220871", "০১৭১২-৩৪৫৬৭৮", "+8801712345678",
             "Bearer " + "illustration", "kind=RUN_ENDED"]
    assert scan(lines)["phones"] == 3 and scan(lines)["credentials"] == 1
    assert scan(map(scrub, lines))["phones"] == scan(map(scrub, lines))["credentials"] == 0
    print("Independent log scan recognized synthetic leaks and scrubbed output.")
    bcb, neon = login("bcb"), login("neon")
    private, shared = fixtures(conn)
    path = f"portal/cases/{shared}"
    current = request("GET", path, bcb)
    assert [link["id"] for link in current["linked"]] == [private]
    other = request("GET", path, neon)
    assert not other["linked"] and "private-bcb" not in str(other)
    assert len(other["transfers"]) == 2 and other["transfers"][1]["to_bank"] == "CASH"
    conn.execute("UPDATE case_transfers SET attributed_amount=0 WHERE case_id=%s AND run_key=%s", (private, run))
    assert not request("GET", path, bcb)["linked"]
    print("Shared destinations, attribution filter, cash flow and bank isolation passed.")

    body = dict(step_id=current["steps"][1]["id"], pattern="cross_bank",
                category="attribution", note="Private officer prose. Recheck attribution.")
    endpoint = path + "/corrections"
    request("POST", endpoint, bcb, 404, **body)
    conn.execute("UPDATE cases SET status='closed',closed_at=now() WHERE run_key=%s AND id=%s", (run, shared))
    request("POST", endpoint, neon, 404, **body)
    request("POST", endpoint, bcb, 422, **{**body, "pattern": "split"})
    request("POST", endpoint, bcb, 422, **{**body, "category": "override"})
    response = request("POST", endpoint, bcb, 201, **body)
    request("POST", endpoint, bcb, 409, **body)
    assert not request("GET", path, neon)["submitted"]
    assert request("GET", path, bcb)["submitted"][0]["id"] == response["id"]
    later = conn.execute("""
        INSERT INTO cases(run_key,city_case_id,primary_bank_id,involved_banks,disputed_amount)
        VALUES (%s,'K-103','BCB','["BCB","NEON"]',2300) RETURNING id
    """, (run,)).fetchone()[0]
    conn.execute("""
        INSERT INTO case_transfers(run_key,case_id,transfer_id,from_bank,to_bank,amount,attributed_amount)
        VALUES (%s,%s,'TX-4','BCB','NEON',2300,2300)
    """, (run, later))
    target = f"portal/cases/{later}"
    assert not request("GET", target, bcb)["applied"]
    asyncio.run(simulate_decision(later, response["id"]))
    assert request("GET", target, bcb)["applied"][0]["id"] == response["id"]
    assert not request("GET", target, neon)["applied"]
    print("Closed-step feedback and simulated engine use passed. Real engine integration still required.")


if __name__ == "__main__":
    if settings.db_label != "ep-spring-waterfall":
        raise SystemExit("Test requires Neon dev.")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    with psycopg.connect(settings.database_url.get_secret_value(), autocommit=True) as conn:
        try:
            check(conn)
        finally:
            with conn.transaction():
                conn.execute("DELETE FROM case_applied_corrections WHERE case_id IN "
                             "(SELECT id FROM cases WHERE run_key=%s)", (run,))
                conn.execute("DELETE FROM officer_corrections WHERE source_case_id IN "
                             "(SELECT id FROM cases WHERE run_key=%s)", (run,))
                for table in ("actions", "llm_calls", "official_documents", "evidence", "case_transfers",
                              "case_messages", "case_steps", "freezes", "cases", "runs"):
                    conn.execute(f"DELETE FROM {table} WHERE run_key=%s", (run,))
            http.close()
