"""Portal access controls never write City connection or case state."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .. import db
from .auth import Bank, admin
from .portal import RUN

router = APIRouter(prefix="/api/admin", dependencies=[Depends(admin)])


class Change(BaseModel):
    status: Literal["approved", "suspended"]


@router.get("/people")
async def people():
    async with db.pool.connection() as conn:
        return await (await conn.execute("""
            SELECT u.id,u.email,u.bank_id,u.status,u.created_at,b.status AS bank_status
            FROM users u JOIN bank_portal_status b USING(bank_id)
            WHERE role='officer' ORDER BY u.status='pending' DESC,u.created_at DESC
        """)).fetchall()


@router.patch("/people/{uid}")
async def change_person(uid: int, change: Change):
    async with db.pool.connection() as conn:
        row = await (await conn.execute("""
            UPDATE users SET status=%s WHERE id=%s AND role='officer' RETURNING id,status
        """, (change.status, uid))).fetchone()
    if not row:
        raise HTTPException(404, "Officer not found.")
    return row


@router.patch("/banks/{bank}")
async def change_bank(bank: Bank, change: Change):
    async with db.pool.connection() as conn:
        return await (await conn.execute("""
            UPDATE bank_portal_status SET status=%s,updated_at=now()
            WHERE bank_id=%s RETURNING bank_id,status
        """, (change.status, bank))).fetchone()


@router.get("/banks")
async def banks():
    async with db.pool.connection() as conn:
        return await (await conn.execute("""
            SELECT b.bank_id,b.status,b.updated_at,
                   count(u.id) FILTER (WHERE u.status='pending') AS pending,
                   count(u.id) FILTER (WHERE u.status='approved') AS approved,
                   count(u.id) FILTER (WHERE u.status='suspended') AS suspended
            FROM bank_portal_status b LEFT JOIN users u USING(bank_id)
            GROUP BY b.bank_id ORDER BY b.bank_id
        """)).fetchall()


# Do not expose payloads, message bodies, traces, error text or model responses.
ACTIVITY = """
    WITH feed AS (
        SELECT 'Event' AS source,id,run_key,NULL::bigint AS case_id,received_at AS recorded,
               kind AS label,status,NULL::text AS bank_id,NULL::text AS code
        FROM inbox_events
        UNION ALL
        SELECT 'Job',id,run_key,case_id,updated_at,job_type,status,NULL,
               CASE WHEN last_error IS NOT NULL THEN 'Attempt ' || attempts || '/' || max_attempts END
        FROM jobs
        UNION ALL
        SELECT 'Action',id,run_key,case_id,updated_at,action_type,status,bank_id,
               CASE WHEN rejection_reason ~ '^[A-Z_]{2,64}$' THEN rejection_reason END
        FROM actions
        UNION ALL
        SELECT 'Step',id,run_key,case_id,wall_time,step_type,result_status,bank_id,NULL
        FROM case_steps
        UNION ALL
        SELECT 'Model',id,run_key,case_id,created_at,model,status,NULL,
               CASE WHEN error_code ~ '^[A-Z_]{2,64}$|^[0-9]{3}$' THEN error_code END
        FROM llm_calls
        UNION ALL
        SELECT 'Case',id,run_key,id,updated_at,coalesce(outcome,'Investigation'),status,primary_bank_id,NULL
        FROM cases
    )
    SELECT f.source,f.id,f.case_id,f.recorded,f.label,f.status,
           coalesce(f.bank_id,c.primary_bank_id) AS bank_id,f.code,c.city_case_id,r.city_run_id,r.epoch
    FROM feed f LEFT JOIN runs r ON r.run_key=f.run_key LEFT JOIN cases c ON c.id=f.case_id
    WHERE NOT %s OR lower(f.status) IN ('dead','failed','failure','error','rejected','unknown','timeout')
          OR f.code IS NOT NULL
    ORDER BY f.recorded DESC,f.source,f.id DESC LIMIT 51 OFFSET %s
"""


@router.get("/activity")
async def activity(failures: bool = False, page: int = Query(0, ge=0, le=1000000)):
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(ACTIVITY, (failures, 50 * page))).fetchall()
    return {"items": rows[:50], "more": len(rows) > 50}


@router.get("/cost")
async def cost():
    # One snapshot, including cases with zero calls and spend outside any case.
    async with db.pool.connection() as conn:
        rows = await (await conn.execute("""
            WITH spend AS (
                SELECT case_id,sum(cost_usd) AS usd,count(*) AS calls FROM llm_calls GROUP BY case_id
            )
            SELECT coalesce(c.id,s.case_id) AS id,c.city_case_id,c.primary_bank_id,c.status,
                   r.city_run_id,r.epoch,coalesce(s.usd,c.estimated_llm_cost_usd,0) AS usd,
                   coalesce(s.calls,0) AS calls
            FROM cases c FULL JOIN spend s ON c.id=s.case_id LEFT JOIN runs r ON r.run_key=c.run_key
            ORDER BY c.created_at DESC NULLS LAST,c.id DESC
        """)).fetchall()
    shared = sum(row["usd"] for row in rows if row["id"] is None)
    total = sum(row["usd"] for row in rows)
    return {"total": float(total), "shared": float(shared), "attributed": float(total - shared),
            "cases": [dict(row, usd=float(row["usd"])) for row in rows if row["id"] is not None]}


@router.get("/cases/{case_id}")
async def inspect_case(case_id: int):
    async with db.pool.connection() as conn:
        case = await (await conn.execute(f"""
            SELECT c.id,c.city_case_id,c.primary_bank_id,c.status,c.outcome,c.is_urgent,
                   c.has_uncertainty,c.disputed_amount,{RUN},
                   coalesce((SELECT sum(cost_usd) FROM llm_calls WHERE case_id=c.id),
                           c.estimated_llm_cost_usd)::float8 AS cost_usd
            FROM cases c JOIN runs r USING(run_key) WHERE c.id=%s
        """, (case_id,))).fetchone()
        if not case:
            raise HTTPException(404, "Case not found.")

        async def rows(sql):
            return await (await conn.execute(sql, (case_id,))).fetchall()

        steps = await rows("""
            SELECT seq,city_time,step_type,bank_id,result_status FROM case_steps
            WHERE case_id=%s ORDER BY seq,id
        """)
        holds = await rows(f"""
            SELECT f.case_id,f.bank_id,f.kind,f.amount,f.status,f.expires_city_at,{RUN}
            FROM freezes f JOIN runs r USING(run_key) WHERE f.case_id=%s ORDER BY f.id
        """)
        actions = await rows("""
            SELECT action_type,bank_id,amount,status,started_city_at,ready_city_at
            FROM actions WHERE case_id=%s ORDER BY id
        """)
        transfers = await rows("""
            SELECT from_bank,to_bank,amount,attributed_amount,city_time
            FROM case_transfers WHERE case_id=%s ORDER BY city_time,id
        """)
    return dict(case=case, steps=steps, holds=holds, actions=actions, transfers=transfers,
                messages=[], evidence=[])
