"""Bank views. Select public fields explicitly, never forward raw engine records."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from psycopg.types.json import Jsonb

from .. import db
from ..domain import corrections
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
           coalesce((SELECT sum(cost_usd) FROM llm_calls WHERE case_id=c.id),
                    c.estimated_llm_cost_usd)::float8 AS cost_usd,{RUN},
           last_step.step_type AS last_step,last_step.city_time AS last_time,
           (SELECT count(*) FROM actions a WHERE a.case_id=c.id AND a.run_key=c.run_key
            AND a.bank_id=%(bank)s AND a.status IN ('pending','sent','queued','unknown')) AS pending
    FROM cases c JOIN runs r USING(run_key)
    LEFT JOIN LATERAL (
        SELECT step_type,city_time FROM case_steps s WHERE s.case_id=c.id
        AND s.run_key=c.run_key AND jsonb_typeof(s.visible_banks)='array' AND s.visible_banks ? %(bank)s
        ORDER BY seq DESC,s.id DESC LIMIT 1
    ) last_step ON true
    WHERE jsonb_typeof(c.involved_banks)='array' AND c.involved_banks ? %(bank)s
"""
HOLDS = f"""
    SELECT f.case_id,f.bank_id,f.amount,f.status,f.started_city_at,f.expires_city_at,
           CASE WHEN f.bank_id=%(bank)s THEN f.account_id END AS account_id,
           CASE WHEN f.bank_id=%(bank)s THEN f.freeze_id END AS freeze_id,
           CASE WHEN f.bank_id=%(bank)s THEN f.basis_doc_id END AS basis_doc_id,
           CASE WHEN f.bank_id=%(bank)s THEN f.kind END AS kind,{RUN}
    FROM freezes f JOIN runs r USING(run_key)
    LEFT JOIN cases c ON c.id=f.case_id AND c.run_key=f.run_key
    WHERE ((f.case_id IS NULL AND f.bank_id=%(bank)s) OR
           (jsonb_typeof(c.involved_banks)='array' AND c.involved_banks ? %(bank)s))
"""
STEPS = """
    SELECT s.id,s.seq,s.city_time,s.step_type,s.bank_id,s.result_status,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.title END AS title,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.reason END AS reason,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.uncertainty END AS uncertainty,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.doc_refs END AS doc_refs,
           CASE WHEN s.bank_id=%(bank)s OR s.bank_id IS NULL THEN s.evidence_refs END AS evidence_refs,
           a.amount
    FROM case_steps s LEFT JOIN actions a ON a.id=s.action_id
    AND a.run_key=s.run_key AND a.case_id=s.case_id
    WHERE s.case_id=%(id)s AND s.run_key=%(run)s AND jsonb_typeof(s.visible_banks)='array' AND s.visible_banks ? %(bank)s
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
        params["user"] = user["id"]

        # One network round trip for independent reads on the same snapshot.
        pending = {}
        async with conn.pipeline():
            pending["steps"] = await conn.execute(STEPS, params)
            pending["applied"] = await conn.execute("""
                SELECT o.id,a.how_applied FROM case_applied_corrections a
                JOIN officer_corrections o ON o.id=a.correction_id
                WHERE a.case_id=%(id)s AND o.bank_id=%(bank)s ORDER BY o.id
            """, params)
            pending["submitted"] = await conn.execute("""
                SELECT id,wrong_decision,pattern_tags,correction_note FROM officer_corrections
                WHERE source_case_id=%(id)s AND bank_id=%(bank)s AND officer_user_id=%(user)s ORDER BY id
            """, params)
            pending["holds"] = await conn.execute(HOLDS + " AND f.case_id=%(id)s ORDER BY f.id", params)
            pending["messages"] = await conn.execute("""
                SELECT message_id,city_time,language,raw_text,attachments FROM case_messages
                WHERE case_id=%(id)s AND run_key=%(run)s AND bank_id=%(bank)s ORDER BY city_time,id
            """, params)
            pending["evidence"] = await conn.execute("""
                SELECT e.message_id,e.kind,e.evidence_id,e.file_name,e.text,e.received_city_at
                FROM evidence e JOIN case_messages m USING (run_key,case_id,message_id)
                WHERE e.case_id=%(id)s AND e.run_key=%(run)s AND m.bank_id=%(bank)s ORDER BY e.id
            """, params)
            pending["transfers"] = await conn.execute("""
                SELECT from_bank,to_bank,amount,attributed_amount,city_time,
                       CASE WHEN from_bank=%(bank)s THEN from_account END AS from_account,
                       CASE WHEN to_bank=%(bank)s THEN to_account END AS to_account
                FROM case_transfers WHERE case_id=%(id)s AND run_key=%(run)s ORDER BY city_time,id
            """, params)
            # A shared destination is a lead, never authority to combine losses or freeze.
            pending["linked"] = await conn.execute("""
                SELECT DISTINCT other.id,other.city_case_id,other.status,t.to_bank
                FROM case_transfers t
                JOIN case_transfers peer ON peer.run_key=t.run_key AND peer.to_bank=t.to_bank
                    AND peer.to_account=t.to_account AND peer.case_id<>t.case_id
                    AND peer.transfer_id<>t.transfer_id
                JOIN cases other ON other.id=peer.case_id AND other.run_key=peer.run_key
                WHERE t.case_id=%(id)s AND t.run_key=%(run)s
                  AND t.attributed_amount>0 AND peer.attributed_amount>0
                  AND nullif(trim(t.to_account),'') IS NOT NULL
                  AND upper(trim(t.to_account)) NOT IN ('CASH','UNKNOWN')
                  AND upper(trim(t.to_bank)) NOT IN ('CASH','UNKNOWN','')
                  AND jsonb_typeof(other.involved_banks)='array' AND other.involved_banks ? %(bank)s
                ORDER BY other.id DESC,t.to_bank
            """, params)
            pending["actions"] = await conn.execute("""
                SELECT bank_id,amount,status,started_city_at,ready_city_at,
                       CASE WHEN bank_id=%(bank)s THEN action_type END AS action_type,
                       CASE WHEN bank_id=%(bank)s THEN account_id END AS account_id,
                       CASE WHEN bank_id=%(bank)s THEN city_action_id END AS city_action_id
                FROM actions WHERE case_id=%(id)s AND run_key=%(run)s ORDER BY id
            """, params)
        data = {name: await cursor.fetchall() for name, cursor in pending.items()}
        patterns = []
        if case["status"] == "closed":
            patterns = await corrections.signals(conn, case_id, user["bank_id"])
        # Engine references may be IDs or objects. Never pass nested file or
        # customer metadata through an otherwise visible step.
        for step in data["steps"]:
            for field, key in (("doc_refs", "doc_id"), ("evidence_refs", "evidence_id")):
                refs = step[field] or []
                ids = (ref.get(key, ref.get("id")) if isinstance(ref, dict) else ref for ref in refs)
                step[field] = [item for item in ids if isinstance(item, (int, str))]
        for m in data["messages"]:
            m["attachments"] = [
                {k: f.get(k) for k in ("id","name","content_type")}
                for f in (m["attachments"] or []) if isinstance(f, dict)
            ]
    return dict(case=case, **data, viewer_bank=user["bank_id"], patterns=patterns,
                checks=list(corrections.CHECKS))


@router.get("/documents")
async def documents(user=Depends(officer)):
    async with db.pool.connection() as conn:
        return await (await conn.execute("""
            SELECT d.id,d.doc_id,d.bank_id,d.title,d.language,d.effective_from,
                   d.supersedes_doc_id,d.is_active,d.is_authorized,d.withdrawn_at,
                   d.source_format,d.raw_text,d.run_key='BASELINE' AS baseline,
                   r.city_run_id,r.epoch
            FROM official_documents d LEFT JOIN runs r USING(run_key)
            WHERE d.bank_id IN (%s,'CITY')
            ORDER BY d.run_key='BASELINE',r.created_at DESC,d.bank_id,d.doc_id
        """, (user["bank_id"],))).fetchall()


class Notice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=140, pattern=r"^[^\x00]+$")
    content: str = Field(min_length=1, max_length=5000, pattern=r"^[^\x00]+$")


@router.get("/notices")
async def notices(user=Depends(officer)):
    async with db.pool.connection() as conn:
        return await (await conn.execute("""
            SELECT id,title,content,updated_at FROM bank_notices
            WHERE bank_id=%s AND is_active ORDER BY updated_at DESC,id DESC
        """, (user["bank_id"],))).fetchall()


@router.post("/notices", status_code=201)
async def add_notice(form: Notice, user=Depends(officer)):
    async with db.pool.connection() as conn:
        return await (await conn.execute("""
            INSERT INTO bank_notices(bank_id,title,content,updated_by)
            VALUES (%s,%s,%s,%s) RETURNING id,title,content,updated_at
        """, (user["bank_id"], form.title, form.content, user["id"]))).fetchone()


@router.put("/notices/{notice_id}")
async def replace_notice(notice_id: int, form: Notice, user=Depends(officer)):
    async with db.pool.connection() as conn:
        row = await (await conn.execute("""
            UPDATE bank_notices SET title=%s,content=%s,updated_by=%s,updated_at=now()
            WHERE id=%s AND bank_id=%s AND is_active RETURNING id,title,content,updated_at
        """, (form.title, form.content, user["id"], notice_id, user["bank_id"]))).fetchone()
    if not row:
        raise HTTPException(404, "Notice not found.")
    return row


@router.delete("/notices/{notice_id}")
async def remove_notice(notice_id: int, user=Depends(officer)):
    async with db.pool.connection() as conn:
        row = await (await conn.execute("""
            UPDATE bank_notices SET is_active=false,updated_by=%s,updated_at=now()
            WHERE id=%s AND bank_id=%s AND is_active RETURNING id
        """, (user["id"], notice_id, user["bank_id"]))).fetchone()
    if not row:
        raise HTTPException(404, "Notice not found.")
    return row


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    step_id: int = Field(gt=0)
    pattern: str
    category: str
    note: str = Field(min_length=5, max_length=1000, pattern=r"^[^\x00]+$")


@router.post("/cases/{case_id}/corrections", status_code=201)
async def correct(case_id: int, form: Correction, user=Depends(officer)):
    bank = user["bank_id"]
    async with db.pool.connection() as conn, conn.transaction():
        step = await (await conn.execute("""
            SELECT s.id,s.step_type FROM cases c JOIN case_steps s ON s.case_id=c.id AND s.run_key=c.run_key
            WHERE c.id=%(id)s AND s.id=%(step)s AND c.status='closed' AND s.bank_id=%(bank)s
              AND jsonb_typeof(c.involved_banks)='array' AND c.involved_banks ? %(bank)s
              AND jsonb_typeof(s.visible_banks)='array' AND s.visible_banks ? %(bank)s
            FOR UPDATE OF s
        """, {"id": case_id, "step": form.step_id, "bank": bank})).fetchone()
        if not step:
            raise HTTPException(404, "Closed bank decision not found.")
        if form.category not in corrections.CHECKS or form.pattern not in await corrections.signals(conn, case_id, bank):
            raise HTTPException(422, "Select a review check and an observed case pattern.")
        decision = f"Step {step['id']} / {step['step_type']}"
        row = await (await conn.execute("""
            INSERT INTO officer_corrections(source_case_id,bank_id,officer_user_id,
                                            pattern_tags,wrong_decision,correction_note)
            SELECT %s,%s,%s,%s,%s,%s
            WHERE NOT EXISTS (SELECT FROM officer_corrections
              WHERE source_case_id=%s AND officer_user_id=%s AND wrong_decision=%s)
            RETURNING id
        """, (case_id, bank, user["id"], Jsonb([form.pattern, form.category]), decision, form.note,
              case_id, user["id"], decision))).fetchone()
        if not row:
            raise HTTPException(409, "You have already flagged this step.")
        return row
