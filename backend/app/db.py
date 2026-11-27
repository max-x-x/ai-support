from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .config import settings

pool = AsyncConnectionPool(
    settings.database_url,
    min_size=1,
    max_size=8,
    open=False,
    kwargs={
        "row_factory": dict_row,
        "options": "-c statement_timeout=10000 -c idle_in_transaction_session_timeout=15000",
    },
)


async def one(conn, query, params=()):
    return await (await conn.execute(query, params)).fetchone()


async def many(conn, query, params=()):
    return await (await conn.execute(query, params)).fetchall()
