"""Run from backend with the S6 server listening on 8001 against Neon dev."""
import secrets
import sys
from pathlib import Path

import httpx
import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402

http = httpx.Client(base_url="http://127.0.0.1:8001", timeout=20, trust_env=False)
run = "codex-test:" + secrets.token_hex(10)
email = run.replace(":", "-") + "@example.invalid"
password = secrets.token_hex(16)


def request(method, path, token="", expected=200, **body):
    headers = {"Authorization": "Bearer " + token} if token else {}
    res = http.request(method, "/api/" + path, headers=headers, json=body or None)
    assert res.status_code == expected, (method, path, res.status_code, expected)
    return res.json()


def login(name):
    return request("POST", "auth/login", email=getattr(settings, f"seed_{name}_email"),
                   password=getattr(settings, f"seed_{name}_password").get_secret_value())["token"]


def fixtures(conn):
    conn.execute("""
        INSERT INTO runs(run_key,source_id,city_run_id,epoch,city_url,status,clock_city_at,
                         clock_real_at,seconds_per_minute)
        VALUES (%s,'codex-test',%s,1,'https://invalid.example','running',
                '2027-01-01 08:00+06',now()-interval '1 minute',10)
    """, (run, run))
    private, shared = [conn.execute("""
        INSERT INTO cases(run_key,city_case_id,primary_bank_id,involved_banks,disputed_amount,has_uncertainty)
        VALUES (%s,%s,'BCB',%s,12000,true) RETURNING id
    """, (run, ref, banks)).fetchone()[0] for ref, banks in
        [('K-101', '["BCB"]'), ('K-102', '["BCB","NEON"]')]]
    conn.execute("""
        INSERT INTO case_steps(run_key,case_id,seq,city_time,step_type,title,reason,bank_id,visible_banks)
        VALUES (%s,%s,2,'2027-01-01 08:03+06','NEW_KIND','Transfer verified','private-bcb','BCB','["NEON","BCB"]'),
               (%s,%s,1,'2027-01-01 08:00+06','RECEIVED','private-bcb',NULL,'BCB','["BCB"]')
    """, (run, shared, run, shared))
    conn.execute("""
        INSERT INTO case_messages(run_key,case_id,message_id,bank_id,raw_text,attachments)
        VALUES (%s,%s,'MSG-1','BCB','private-bcb','[{"id":"F-1","name":"private-bcb.pdf"}]')
    """, (run, shared))
    conn.execute("""
        INSERT INTO evidence(run_key,case_id,evidence_id,kind,message_id,text)
        VALUES (%s,%s,'F-1','FILE','MSG-1','private-bcb')
    """, (run, shared))
    conn.execute("""
        INSERT INTO case_transfers(run_key,case_id,transfer_id,from_bank,to_bank,from_account,to_account,amount)
        VALUES (%s,%s,'TX-1','BCB','NEON','private-bcb','private-neon',12000)
    """, (run, shared))
    conn.execute("""
        INSERT INTO freezes(run_key,case_id,freeze_id,bank_id,account_id,amount,kind,status,expires_city_at)
        VALUES (%s,%s,'FZ-1','NEON','private-neon',7000,'TEMPORARY','UNDER_REVIEW','2027-01-01 08:30+06')
    """, (run, shared))
    return private, shared


def blocked(token, case):
    for method, path in [("GET", "cases"), ("GET", f"cases/{case}")]:
        request(method, "portal/" + path, token, 403)


def check(conn):
    assert http.get("/health").json()["database"] == "ok"
    assert http.post("/events", json={}).status_code == 401
    assert http.post("/events/", json={}).status_code == 404
    admin, bcb, neon = (login(name) for name in ("admin", "bcb", "neon"))
    private, shared = fixtures(conn)
    path = f"portal/cases/{shared}"
    request("GET", path, neon + "x", 401)
    request("GET", "portal/cases", admin, 403)
    request("GET", "admin/people", bcb, 403)
    request("GET", f"portal/cases/{private}", neon, 404)
    ids = [c["id"] for c in request("GET", "portal/cases", neon)["cases"]]
    assert shared in ids and private not in ids
    n = request("GET", path, neon)
    b = request("GET", path, bcb)
    assert "private-bcb" not in str(n) and "private-neon" not in str(b)
    assert not n["messages"] and not n["evidence"] and b["messages"][0]["attachments"]
    assert [s["seq"] for s in b["steps"]] == [1, 2]
    assert [s["step_type"] for s in n["steps"]] == ["NEW_KIND"]
    assert n["holds"][0]["amount"] == 7000 and n["case"]["city_now"].startswith("2027-01-01T02:")
    assert conn.execute("SELECT status FROM bank_portal_status WHERE bank_id='NEON'").fetchone() == ("approved",)
    try:
        request("PATCH", "admin/banks/NEON", admin, status="suspended")
        blocked(neon, shared)
        request("GET", path, bcb)
    finally:
        request("PATCH", "admin/banks/NEON", admin, status="approved")
    request("GET", path, neon)
    print("Gate 1: scoped lists, details, steps and records, live suspension and restoration passed.")

    request("POST", "auth/signup", expected=422, email=email, password=password, bank_id="OTHER")
    who = request("POST", "auth/signup", expected=201, email=email, password=password, bank_id="BCB")
    assert who["status"] == "pending"
    token = request("POST", "auth/login", email=email, password=password)["token"]
    blocked(token, private)
    person = f"admin/people/{who['id']}"
    request("PATCH", person, token, 403, status="approved")
    request("PATCH", person, admin, status="approved")
    request("GET", f"portal/cases/{private}", token)
    request("PATCH", person, admin, status="suspended")
    blocked(token, private)
    print("Gate 2: pending, approved and suspended person on the same session passed.")


if __name__ == "__main__":
    if settings.db_label != "ep-spring-waterfall":
        raise SystemExit("Test requires Neon dev.")
    with psycopg.connect(settings.database_url.get_secret_value(), autocommit=True) as conn:
        try:
            check(conn)
        finally:
            with conn.transaction():
                for table in ("evidence", "case_transfers", "case_messages", "case_steps", "freezes", "cases", "runs"):
                    conn.execute(sql.SQL("DELETE FROM {} WHERE run_key=%s").format(sql.Identifier(table)), (run,))
                conn.execute("DELETE FROM users WHERE email=%s", (email,))
            http.close()
            print("Removed only this test's fixtures and user.")
