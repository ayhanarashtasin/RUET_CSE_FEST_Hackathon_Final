"""The Postgres pool and the tables.

Every statement commits by itself. For several that belong together: `async with conn.transaction():`.
"""

from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .config import settings
from .domain import rules

pool = AsyncConnectionPool(
    settings.database_url.get_secret_value(),
    open=False,
    min_size=5,  # five banks join at the same moment
    max_size=10,
    timeout=4,  # fail before the City's 5 seconds are over, so that it sends the event again
    check=AsyncConnectionPool.check_connection,  # replaces a connection that Neon has dropped
    # prepare_threshold=None: Neon's pooler hands each transaction to any server connection.
    kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
)


async def execute(query: str, values=None) -> list[dict]:
    """One statement that commits by itself. Returns its rows, if it has any."""
    async with pool.connection() as conn:
        cursor = await conn.execute(query, values)
        return await cursor.fetchall() if cursor.description else []


async def start() -> None:
    await pool.open(wait=True, timeout=30)
    async with pool.connection() as conn, conn.transaction():
        # Two servers may start at once, and CREATE TABLE IF NOT EXISTS can then collide.
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('schema.sql'))")
        await conn.execute((Path(__file__).parent / "schema.sql").read_text("utf-8"))
        await rules.store_baseline(conn)
