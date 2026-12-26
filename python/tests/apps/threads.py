"""A query in another thread, and one through aiosqlite, belong to the request that asked for them."""

import asyncio
import sqlite3
from concurrent.futures import ThreadPoolExecutor

from opentelemetry import trace


def query():
    sqlite3.connect(":memory:").cursor().execute("select 'pool'")


async def main():
    with trace.get_tracer("app").start_as_current_span("the request"):
        with ThreadPoolExecutor() as pool:
            pool.submit(query).result()
        try:
            import aiosqlite
        except ImportError:
            return
        async with aiosqlite.connect(":memory:") as db:
            cursor = await db.cursor()
            await cursor.execute("select 'async'")


asyncio.run(main())
