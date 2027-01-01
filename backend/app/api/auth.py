"""Signed sessions identify a person. Postgres decides access on every request."""
import asyncio
import hashlib
import hmac
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from .. import db
from ..config import settings


def no_store(response: Response):
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/auth", dependencies=[Depends(no_store)])
Bank = Literal["BCB", "DOEL", "NEON", "OHB", "SKY"]
# Bound memory use on Render and keep scrypt off the worker event loop.
slots = asyncio.Semaphore(2)


async def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    async with slots:
        digest = await asyncio.to_thread(
            hashlib.scrypt, password.encode(), salt=bytes.fromhex(salt),
            n=2**15, r=8, p=3, dklen=32, maxmem=64 << 20,
        )
    return "$".join(("scrypt-v1", salt, digest.hex()))


def accounts():
    for name in ("admin", "bcb", "neon"):
        email = getattr(settings, f"seed_{name}_email").strip().lower()
        password = getattr(settings, f"seed_{name}_password").get_secret_value()
        if email and password:
            yield email, password, None if name == "admin" else name.upper()


async def seed():
    # Never undo a suspension on restart.
    async with db.pool.connection() as conn, conn.transaction():
        await conn.execute("""
            INSERT INTO bank_portal_status (bank_id,status) VALUES
            ('BCB','approved'), ('NEON','approved'), ('DOEL','pending'),
            ('OHB','pending'), ('SKY','pending') ON CONFLICT DO NOTHING
        """)
        for email, password, bank in accounts():
            if await (await conn.execute("SELECT 1 FROM users WHERE email=%s", (email,))).fetchone():
                continue
            await conn.execute("""
                INSERT INTO users (email,password_hash,role,bank_id,status)
                VALUES (%s,%s,%s,%s,'approved') ON CONFLICT DO NOTHING
            """, (email, await password_hash(password), "officer" if bank else "admin", bank))


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254, pattern=r"^[^\s@\x00]+@[^\s@\x00]+$")
    password: SecretStr = Field(min_length=1, max_length=256)

    @field_validator("email", mode="before")
    @classmethod
    def normalize(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class Signup(Credentials):
    bank_id: Bank
    password: SecretStr = Field(min_length=8, max_length=256)


def signature(payload: str) -> str:
    secret = settings.jwt_secret.get_secret_value()
    if not secret:
        raise HTTPException(503, "Sign-in is not configured.")
    return hmac.digest(secret.encode(), f"portal-v1:{payload}".encode(), "sha256").hex()


def session_id(request: Request) -> int:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    try:
        uid, expiry, mac = token.split(".")
        if (scheme.lower() == "bearer" and mac.isascii()
                and hmac.compare_digest(mac, signature(f"{uid}.{expiry}"))
                and int(expiry) > time.time()):
            return int(uid)
    except ValueError:
        pass
    raise HTTPException(401, "Sign in again to continue.")


@router.get("/me")
async def person(uid: int = Depends(session_id)):
    async with db.pool.connection() as conn:
        user = await (await conn.execute("""
            SELECT u.id,u.email,u.role,u.bank_id,u.status,b.status AS bank_status
            FROM users u LEFT JOIN bank_portal_status b USING(bank_id) WHERE u.id=%s
        """, (uid,))).fetchone()
    if not user:
        raise HTTPException(401, "Sign in again to continue.")
    return user


def require(role: str):
    async def check(user=Depends(person), _=Depends(no_store)):
        if (user["role"] != role or user["status"] != "approved"
                or (role == "officer" and user["bank_status"] != "approved")):
            raise HTTPException(403, "Access requires approval.")
        return user
    return check


admin = require("admin")
officer = require("officer")


@router.post("/signup", status_code=201)
async def signup(form: Signup):
    if any(email == form.email for email, _, _ in accounts()):
        raise HTTPException(409, "This email is already registered.")
    hashed = await password_hash(form.password.get_secret_value())
    async with db.pool.connection() as conn:
        row = await (await conn.execute("""
            INSERT INTO users (email,password_hash,role,bank_id)
            VALUES (%s,%s,'officer',%s) ON CONFLICT DO NOTHING RETURNING id,status
        """, (form.email, hashed, form.bank_id))).fetchone()
    if not row:
        raise HTTPException(409, "This email is already registered.")
    return row


@router.post("/login")
async def login(form: Credentials):
    async with db.pool.connection() as conn:
        row = await (await conn.execute(
            "SELECT id,password_hash FROM users WHERE email=%s", (form.email,)
        )).fetchone()
    stored = row["password_hash"] if row else ""
    salt = stored.split("$")[1] if stored.startswith("scrypt-v1$") else None
    candidate = await password_hash(form.password.get_secret_value(), salt)
    if not row or not hmac.compare_digest(candidate, stored):
        raise HTTPException(401, "Incorrect email or password.")
    payload = f"{row['id']}.{int(time.time()) + 8 * 3600}"
    return {"token": f"{payload}.{signature(payload)}", "user": await person(row["id"])}
