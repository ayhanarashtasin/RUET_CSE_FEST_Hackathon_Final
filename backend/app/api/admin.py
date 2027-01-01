"""Portal access controls never write City connection or case state."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import db
from .auth import Bank, admin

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
