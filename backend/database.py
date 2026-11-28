"""Run metadata and the native LangGraph PostgreSQL checkpointer."""
import asyncio
from pathlib import Path

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

SCHEMA = Path(__file__).resolve().parents[1] / "migrations" / "001_local_runs.sql"


async def use_schema(connection):
    await connection.execute("SET search_path TO cofounder")


def database_pool(url):
    return AsyncConnectionPool(url, open=False, min_size=1, max_size=4, timeout=8,
                               configure=use_schema,
                               kwargs={"autocommit": True, "row_factory": dict_row,
                                       "prepare_threshold": None, "connect_timeout": 5})


class Runs:
    def __init__(self, pool):
        self.pool = pool

    async def create(self, run_id, founder):
        async with self.pool.connection() as conn:
            await conn.execute("INSERT INTO cofounder.runs (run_id, input) VALUES (%s, %s)",
                               (run_id, Jsonb(founder)))

    async def get(self, run_id):
        async with self.pool.connection() as conn:
            result = await conn.execute("SELECT * FROM cofounder.runs WHERE run_id = %s", (run_id,))
            return await result.fetchone()

    async def list(self, limit, offset):
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "SELECT run_id, created_at, input, archive IS NOT NULL AS archived FROM cofounder.runs "
                "ORDER BY created_at DESC, run_id DESC LIMIT %s OFFSET %s", (limit, offset))
            return await result.fetchall()

    async def delete(self, run_id):
        async with self.pool.connection() as conn, conn.transaction():
            await AsyncPostgresSaver(conn).adelete_thread(str(run_id))
            await conn.execute("DELETE FROM cofounder.runs WHERE run_id = %s", (run_id,))


async def migrate(url):
    async with await AsyncConnection.connect(url, autocommit=True, row_factory=dict_row, connect_timeout=10) as conn:
        await conn.execute(SCHEMA.read_text(encoding="utf-8"))
        await use_schema(conn)
        await AsyncPostgresSaver(conn).setup()


def main():
    from backend.config import settings

    url = settings.database_url.get_secret_value()
    if not url:
        raise SystemExit("Set DATABASE_URL in backend/.env.")
    try:
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(migrate(url))
    except Exception as exc:
        raise SystemExit(f"Database setup failed ({type(exc).__name__}). Check the connection and schema permissions.") from None
    print("Run and checkpoint tables are ready.")


if __name__ == "__main__":
    main()
