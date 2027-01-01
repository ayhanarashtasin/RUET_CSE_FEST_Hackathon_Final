"""Bank views. Select public fields explicitly, never forward raw engine records."""
from fastapi import APIRouter, Depends, HTTPException

from .. import db
from .auth import officer

router = APIRouter(prefix="/api/portal", dependencies=[Depends(officer)])

# Keep each run's clock independent. An ended run cannot have a ticking deadline.
RUN = """
    r.city_run_id,r.epoch,r.status AS run_status,r.seconds_per_minute,r.ends_at,
    CASE WHEN r.status='running' AND r.seconds_per_minute>0 THEN
        r.clock_city_at + (now()-r.clock_real_at)*(60.0/r.seconds_per_minute)
    END AS city_now
"""
CASE = f"""
    SELECT c.run_key,c.id,c.city_case_id,c.primary_bank_id,c.outcome,c.status,c.is_urgent,
           c.has_uncertainty,c.disputed_amount,c.created_at,c.updated_at,
           c.estimated_llm_cost_usd::float8 AS cost_usd,{RUN},
           last_step.step_type AS last_step,last_step.city_time AS last_time,
           (SELECT count(*) FROM actions a WHERE a.case_id=c.id AND a.run_key=c.run_key
            AND a.bank_id=%(bank)s AND a.status IN ('pending','sent','queued','unknown')) AS pending
    FROM cases c JOIN runs r USING(run_key)
    LEFT JOIN LATERAL (
        SELECT step_type,city_time FROM case_steps s WHERE s.case_id=c.id
        AND s.run_key=c.run_key AND s.visible_banks ? %(bank)s
        ORDER BY seq DESC,s.id DESC LIMIT 1
    ) last_step ON true
    WHERE c.involved_banks ? %(bank)s
"""
HOLDS = f"""
    SELECT f.case_id,f.bank_id,f.amount,f.status,f.started_city_at,f.expires_city_at,
           CASE WHEN f.bank_id=%(bank)s THEN f.account_id END AS account_id,
           CASE WHEN f.bank_id=%(bank)s THEN f.freeze_id END AS freeze_id,
           CASE WHEN f.bank_id=%(bank)s THEN f.basis_doc_id END AS basis_doc_id,
           f.kind,{RUN}
    FROM freezes f JOIN runs r USING(run_key)
    LEFT JOIN cases c ON c.id=f.case_id AND c.run_key=f.run_key
    WHERE ((f.case_id IS NULL AND f.bank_id=%(bank)s) OR c.involved_banks ? %(bank)s)
"""
STEPS = """
    SELECT s.seq,s.city_time,s.step_type,s.bank_id,s.result_status,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.title END AS title,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.reason END AS reason,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.uncertainty END AS uncertainty,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.doc_refs END AS doc_refs,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.evidence_refs END AS evidence_refs,
           a.amount
    FROM case_steps s LEFT JOIN actions a ON a.id=s.action_id
    AND a.run_key=s.run_key AND a.case_id=s.case_id
    WHERE s.case_id=%(id)s AND s.run_key=%(run)s AND s.visible_banks ? %(bank)s
    ORDER BY s.seq,s.id
"""


@router.get("/cases")
async def worklist(user=Depends(officer)):
    params = {"bank": user["bank_id"]}
    async with db.pool.connection() as conn:
        cases = await (await conn.execute(CASE + " ORDER BY c.created_at DESC,c.id DESC", params)).fetchall()
        holds = await (await conn.execute(HOLDS + " ORDER BY f.updated_at DESC", params)).fetchall()
    for case in cases:
        del case["run_key"]
    return {"cases": cases, "holds": holds}


@router.get("/cases/{case_id}")
async def detail(case_id: int, user=Depends(officer)):
    params = {"bank": user["bank_id"], "id": case_id}
    async with db.pool.connection() as conn, conn.transaction():
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        case = await (await conn.execute(
            CASE + " AND c.id=%(id)s", params
        )).fetchone()
        if not case:
            raise HTTPException(404, "Case not found.")
        params["run"] = case.pop("run_key")

        async def rows(sql):
            return await (await conn.execute(sql, params)).fetchall()

        steps = await rows(STEPS)
        holds = await rows(HOLDS + " AND f.case_id=%(id)s ORDER BY f.id")
        messages = await rows("""
            SELECT message_id,city_time,language,raw_text,attachments FROM case_messages
            WHERE case_id=%(id)s AND run_key=%(run)s AND bank_id=%(bank)s ORDER BY city_time,id
        """)
        for m in messages:
            m["attachments"] = [
                {k: f.get(k) for k in ("id","name","content_type")}
                for f in m["attachments"] if isinstance(f, dict)
            ]
        evidence = await rows("""
            SELECT e.message_id,e.kind,e.evidence_id,e.file_name,e.text,e.received_city_at
            FROM evidence e JOIN case_messages m USING (run_key,case_id,message_id)
            WHERE e.case_id=%(id)s AND e.run_key=%(run)s AND m.bank_id=%(bank)s ORDER BY e.id
        """)
        transfers = await rows("""
            SELECT from_bank,to_bank,amount,attributed_amount,city_time,
                   CASE WHEN from_bank=%(bank)s THEN from_account END AS from_account,
                   CASE WHEN to_bank=%(bank)s THEN to_account END AS to_account
            FROM case_transfers WHERE case_id=%(id)s AND run_key=%(run)s ORDER BY city_time,id
        """)
        actions = await rows("""
            SELECT bank_id,amount,status,started_city_at,ready_city_at,
                   CASE WHEN bank_id=%(bank)s THEN action_type END AS action_type,
                   CASE WHEN bank_id=%(bank)s THEN account_id END AS account_id,
                   CASE WHEN bank_id=%(bank)s THEN city_action_id END AS city_action_id
            FROM actions WHERE case_id=%(id)s AND run_key=%(run)s ORDER BY id
        """)
    return dict(case=case, steps=steps, holds=holds, messages=messages,
                evidence=evidence, transfers=transfers, actions=actions)
