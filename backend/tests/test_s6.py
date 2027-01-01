"""Run from backend with the S6 server listening on 8001 against Neon dev."""
import secrets
from datetime import datetime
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
    if res.is_success:
        assert res.headers.get("cache-control") == "no-store"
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
        UPDATE case_steps SET doc_refs='[{"doc_id":"D-1","other":"hidden-detail"}]',
            evidence_refs='["F-1"]' WHERE run_key=%s AND seq=2
    """, (run,))
    conn.execute("""
        INSERT INTO case_messages(run_key,case_id,message_id,bank_id,raw_text,attachments)
        VALUES (%s,%s,'MSG-1','BCB','private-bcb','[{"id":"F-1","name":"private-bcb.pdf"}]')
    """, (run, shared))
    conn.execute("""
        INSERT INTO evidence(run_key,case_id,evidence_id,kind,message_id,text)
        VALUES (%s,%s,'F-1','FILE','MSG-1','private-bcb')
    """, (run, shared))
    conn.execute("""
        INSERT INTO case_transfers(run_key,case_id,transfer_id,from_bank,to_bank,from_account,to_account,amount,attributed_amount,city_time)
        VALUES (%s,%s,'TX-1','BCB','NEON','private-bcb','private-neon',12000,12000,'2027-01-01 08:00+06'),
               (%s,%s,'TX-2','BCB','NEON','unrelated-source','private-neon',3200,3200,'2027-01-01 08:01+06'),
               (%s,%s,'TX-3','NEON','CASH','private-neon','CASH',5000,5000,'2027-01-01 08:04+06')
    """, (run, shared, run, private, run, shared))
    conn.execute("""
        INSERT INTO freezes(run_key,case_id,freeze_id,bank_id,account_id,amount,kind,status,expires_city_at)
        VALUES (%s,%s,'FZ-1','NEON','private-neon',7000,'TEMPORARY','UNDER_REVIEW','2027-01-01 08:30+06')
    """, (run, shared))
    conn.execute("""
        INSERT INTO official_documents(run_key,doc_id,bank_id,title,raw_text,is_authorized)
        VALUES (%s,'TEST-A','BCB','BCB update','private-bcb',true),
               (%s,'TEST-B','NEON','NEON update','private-neon',true),
               (%s,'TEST-C','CITY','Shared rule','public',true)
    """, (run, run, run))
    conn.execute("""
        INSERT INTO llm_calls(run_key,case_id,provider,model,cost_usd,status)
        VALUES (%s,%s,'test','test',0.002345,'ok'),(%s,NULL,'test','test',0.000111,'ok')
    """, (run, shared, run))
    conn.execute("""
        INSERT INTO actions(run_key,case_id,intent_key,bank_id,account_id,action_type,status,request_body)
        VALUES (%s,%s,%s,'BCB','private-bcb','FREEZE','rejected','private-bcb')
    """, (run, shared, run))
    return private, shared


def blocked(token, case):
    routes = [("GET", "cases"), ("GET", f"cases/{case}"), ("GET", "documents"),
              ("GET", "notices"), ("POST", "notices"), ("PUT", "notices/0"), ("DELETE", "notices/0")]
    request("POST", f"portal/cases/{case}/corrections", token, 403, step_id=1,
            pattern="uncertain", category="evidence", note="Check the file")
    for method, path in routes:
        body = {"title": "Test", "content": "Blocked"} if method in ("POST", "PUT") else {}
        request(method, "portal/" + path, token, 403, **body)


def check_views(admin, bcb, neon, shared):
    banks = request("GET", "admin/banks", admin)
    assert {b["bank_id"] for b in banks} == {"BCB", "NEON", "DOEL", "OHB", "SKY"}
    for suffix in ("", "?failures=true"):
        feed = request("GET", "admin/activity" + suffix, admin)
        assert any(row["case_id"] == shared and row["status"] == "rejected" for row in feed["items"])
        assert "private-bcb" not in str(feed)
    summary = request("GET", "admin/cost", admin)
    assert summary["shared"] >= 0.000111
    assert round(sum(c["usd"] for c in summary["cases"]) + summary["shared"], 6) == summary["total"]
    case = request("GET", f"admin/cases/{shared}", admin)
    assert "private-" not in str(case) and case["case"]["cost_usd"] == 0.002345
    assert next(c for c in summary["cases"] if c["id"] == shared)["usd"] == 0.002345
    for token, bank in [(bcb, "BCB"), (neon, "NEON")]:
        docs = request("GET", "portal/documents", token)
        assert all(d["bank_id"] in (bank,"CITY") for d in docs)
        assert {d["bank_id"] for d in docs if d["city_run_id"] == run} == {bank, "CITY"}
        request("POST", "portal/documents", token, 405)
        request("GET", "admin/cost", token, 403)
    print("Admin visibility, failure feed, cost reconciliation and read-only documents passed.")


def check_notices(token, neon):
    path = "portal/notices"
    body = {"title": run, "content": "Fictional test notice"}
    request("POST", path, token, 422, bank_id="NEON", **body)
    request("POST", path, token, 422, title=" ", content=" ")
    notice = request("POST", path, token, 201, **body)
    item = path + "/" + str(notice["id"])
    assert notice in request("GET", path, token)
    assert notice not in request("GET", path, neon)
    request("PUT", item, neon, 404, **body)
    request("DELETE", item, neon, 404)
    body["content"] = "Updated fictional test"
    updated = request("PUT", item, token, **body)
    assert updated in request("GET", path, token)
    request("DELETE", item, token)
    assert updated not in request("GET", path, token)
    request("PUT", item, token, 404, **body)
    print("Notice ownership, add, replace and removal passed. Customer replies require the engine.")


def check(conn):
    assert http.get("/health").json()["database"] == "ok"
    assert http.post("/events", json={}).status_code == 401
    assert http.post("/events/", json={}).status_code == 404
    admin, bcb, neon = (login(name) for name in ("admin", "bcb", "neon"))
    private, shared = fixtures(conn)
    path = f"portal/cases/{shared}"
    request("GET", path, neon + "x", 401)
    request("GET", path, expected=401)
    request("GET", "admin/people", expected=401)
    request("PATCH", "admin/banks/NEON", bcb, 403, status="approved")
    request("GET", f"admin/cases/{private}", neon, 403)
    request("GET", "admin/activity?failures=true", neon, 403)
    assert "password_hash" not in str(request("GET", "admin/people", admin))
    assert password not in str(request("POST", "auth/signup", expected=422, role="admin",
                                       email=email, password=password, bank_id="BCB"))
    request("GET", "portal/cases", admin, 403)
    request("GET", "admin/people", bcb, 403)
    request("GET", f"portal/cases/{private}", neon, 404)
    check_views(admin, bcb, neon, shared)
    ids = [c["id"] for c in request("GET", "portal/cases", neon)["cases"]]
    assert shared in ids and private not in ids
    n = request("GET", path, neon)
    b = request("GET", path, bcb)
    assert "private-bcb" not in str(n) and "private-neon" not in str(b)
    assert not n["linked"] and [link["id"] for link in b["linked"]] == [private]
    assert "unrelated-source" not in str(b)
    assert b["transfers"][1]["to_bank"] == "CASH"
    assert not n["messages"] and not n["evidence"] and b["messages"][0]["attachments"]
    assert b["steps"][1]["doc_refs"] == ["D-1"] and b["steps"][1]["evidence_refs"] == ["F-1"]
    assert "hidden-detail" not in str(b)
    assert [s["seq"] for s in b["steps"]] == [1, 2]
    assert [s["step_type"] for s in n["steps"]] == ["NEW_KIND"]
    assert n["holds"][0]["amount"] == 7000
    # Compare against this run's accelerated clock independently of the DB timezone.
    now = conn.execute("""
        SELECT clock_city_at + (now()-clock_real_at)*6 FROM runs WHERE run_key=%s
    """, (run,)).fetchone()[0]
    assert abs((now - datetime.fromisoformat(n["case"]["city_now"])).total_seconds()) < 90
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
    request("POST", "auth/signup", expected=409, email=email.upper(), password=password, bank_id="NEON")
    request("POST", "auth/login", expected=401, email=email, password=secrets.token_hex(16))
    encoded = conn.execute("SELECT password_hash FROM users WHERE id=%s", (who["id"],)).fetchone()[0]
    assert encoded.startswith("scrypt-v1$") and password not in encoded
    token = request("POST", "auth/login", email=email, password=password)["token"]
    blocked(token, private)
    person = f"admin/people/{who['id']}"
    request("PATCH", person, token, 403, status="approved")
    request("PATCH", person, admin, status="approved")
    request("GET", f"portal/cases/{private}", token)
    check_notices(token, neon)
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
                for table in ("actions", "llm_calls", "official_documents", "evidence", "case_transfers", "case_messages", "case_steps", "freezes", "cases", "runs"):
                    conn.execute(sql.SQL("DELETE FROM {} WHERE run_key=%s").format(sql.Identifier(table)), (run,))
                conn.execute("DELETE FROM bank_notices WHERE title=%s AND updated_by IN "
                             "(SELECT id FROM users WHERE email=%s)", (run, email))
                conn.execute("DELETE FROM users WHERE email=%s", (email,))
            http.close()
            print("Removed only this test's fixtures and user.")
