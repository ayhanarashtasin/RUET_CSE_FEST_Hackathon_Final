"""Read-only S8 checks. Run from backend. No City requests, payloads or credentials in output."""
import argparse
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402


def audit(conn, run, expected_cases):
    # Use database identifiers scoped to one run, even when City identifiers repeat.
    def count(table, condition):
        return conn.execute(
            f"SELECT count(*) AS n FROM {table} WHERE run_key=%s AND ({condition})",
            (run,),
        ).fetchone()["n"]

    failures = {}
    def check(label, n):
        if n:
            failures[label] = n

    meta = conn.execute("SELECT status,seconds_per_minute FROM runs WHERE run_key=%s", (run,)).fetchone()
    if not meta:
        return {"Run not found": 1}
    check("Run still in progress", int(meta["status"] != "ended"))
    check("Speed differs from 9 seconds per city minute", int(meta["seconds_per_minute"] != 9))
    for kind in ("RUN_STARTED", "RUN_ENDED"):
        check(f"Missing or repeated {kind}", abs(count("inbox_events", f"kind='{kind}'") - 1))
    check("Events unfinished or failed", count("inbox_events", "status <> 'done'"))
    check("Jobs unfinished or failed", count("jobs", "status <> 'done'"))
    check("Case count differs from dashboard", abs(count("cases", "true") - expected_cases))
    check("Open cases", count("cases", "status <> 'closed'"))
    check("Incomplete closures", count("cases", """
        status='closed' AND (nullif(trim(outcome),'') IS NULL OR nullif(trim(caller_reply),'') IS NULL
        OR bank_report IS NULL OR bank_report IN ('null','{}','[]','""'))
    """))
    check("Missing timeline", count("cases", """
        NOT EXISTS (SELECT FROM case_steps s WHERE s.case_id=cases.id AND s.run_key=cases.run_key)
    """))
    check("Missing bank participation", count("cases", "involved_banks='[]'"))
    check("Case spend differs from call ledger", count("cases", """
        estimated_llm_cost_usd <> coalesce((SELECT sum(cost_usd) FROM llm_calls l
        WHERE l.case_id=cases.id AND l.run_key=cases.run_key),0)
    """))
    check("Unresolved writes", count("actions", "status IN ('pending','unknown','queued','sent')"))
    check("Unconfirmed holds", count("freezes", """
        status IN ('STARTING','UNDER_REVIEW') OR (status='ACTIVE' AND kind='TEMPORARY')
    """))
    for table in ("actions", "case_steps", "case_transfers", "freezes", "case_messages", "evidence", "llm_calls"):
        check(f"Orphaned or cross-run {table}", count(table, f"""
            case_id IS NOT NULL AND NOT EXISTS (SELECT FROM cases c
            WHERE c.id={table}.case_id AND c.run_key={table}.run_key)
        """))
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", type=int, help="Local inbox ID from the run list")
    parser.add_argument("--cases", type=int, help="Number of cases shown in the team's dashboard")
    args = parser.parse_args()
    if settings.db_label != "ep-spring-waterfall":
        parser.error("Only the development database is supported.")
    with psycopg.connect(settings.database_url.get_secret_value(), row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if args.event is None:
            rows = conn.execute("""
                SELECT min(i.id) AS event,r.city_run_id,r.epoch,r.created_at,r.status,r.seconds_per_minute
                FROM runs r JOIN inbox_events i USING(run_key)
                WHERE NOT starts_with(r.run_key,'codex-test:')
                GROUP BY r.run_key ORDER BY r.created_at DESC LIMIT 20
            """).fetchall()
            for row in rows:
                print(row["event"], row["city_run_id"], row["epoch"], row["created_at"],
                      row["status"], row["seconds_per_minute"])
            print("Select the correct run with --event and supply --cases. No checks performed.")
            return
        if not args.cases or args.cases < 1:
            parser.error("Supply a positive --cases count for a full run.")
        row = conn.execute("SELECT run_key FROM inbox_events WHERE id=%s", (args.event,)).fetchone()
        if not row or row["run_key"].startswith("codex-test:"):
            parser.error("Select an existing non-fixture run.")
        failures = audit(conn, row["run_key"], args.cases)
        for label, n in failures.items():
            print(f"{label}: {n}")
        if failures:
            raise SystemExit(1)
        print("Database checks passed. Verify City outcomes, timing, privacy and restarts separately.")


if __name__ == "__main__":
    main()
