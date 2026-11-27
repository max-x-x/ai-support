"""PostgreSQL outbox, imports and bounded agent jobs in one local worker."""

import asyncio
import contextlib
import json
import signal

import psycopg
from psycopg.types.json import Jsonb

from .agent_runtime import agent_loop
from .config import settings
from .db import one, pool
from .imports import process_import
from .router import deliver
from .updates import process_update


async def import_loop(stop):
    while not stop.is_set():
        try:
            busy = await asyncio.to_thread(process_import)
        except psycopg.Error as exc:
            print(
                json.dumps({"event": "import.database_unavailable", "type": type(exc).__name__}),
                flush=True,
            )
            busy = False
        if not busy:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=1)


async def update_loop(stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(process_update)
        except Exception as exc:  # noqa: BLE001 — keep independent outbox/agent loops alive
            print(
                json.dumps({"event": "updates.unavailable", "type": type(exc).__name__}), flush=True
            )
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=2)


async def process_one():
    async with pool.connection() as conn:
        job = await one(
            conn,
            """SELECT o.* FROM outbox o WHERE o.state='pending' AND o.available_at<=now()
            AND NOT EXISTS(SELECT 1 FROM outbox prior WHERE prior.conversation_id=o.conversation_id
                AND prior.id<o.id AND prior.state<>'delivered') ORDER BY o.id LIMIT 1 FOR UPDATE SKIP LOCKED""",
        )
        if not job:
            return False
        try:
            # Savepoint prevents partially published events surviving a failed delivery.
            async with conn.transaction():

                async def publish(event):
                    # Serialize allocation and commit: a global SSE cursor must never skip
                    # a smaller sequence id that commits after a concurrent transaction.
                    await conn.execute("SELECT pg_advisory_xact_lock(719002)")
                    row = await one(
                        conn,
                        """INSERT INTO stream_events(outbox_id,conversation_id,kind,payload)
                        VALUES(%s,%s,%s,%s) ON CONFLICT(outbox_id) DO NOTHING RETURNING id""",
                        (
                            event["id"],
                            event["conversation_id"],
                            event["kind"],
                            Jsonb(event["payload"]),
                        ),
                    )
                    if not row:
                        row = await one(
                            conn, "SELECT id FROM stream_events WHERE outbox_id=%s", (event["id"],)
                        )
                    return row["id"]

                receipt = await deliver(job, publish)
                await conn.execute(
                    "UPDATE outbox SET state='delivered',attempts=attempts+1,delivered_at=now(),receipt=%s WHERE id=%s",
                    (Jsonb(receipt), job["id"]),
                )
        except Exception as exc:  # noqa: BLE001 — bounded transport retry boundary; no exception text logged
            attempts = job["attempts"] + 1
            await conn.execute(
                """UPDATE outbox SET attempts=%s,state=%s,last_error=%s,
                available_at=now()+(%s * interval '1 second') WHERE id=%s""",
                (
                    attempts,
                    "failed" if attempts >= 5 else "pending",
                    type(exc).__name__,
                    min(2**attempts, 30),
                    job["id"],
                ),
            )
            print(
                json.dumps(
                    {
                        "event": "delivery_retry",
                        "job_id": job["id"],
                        "error_type": type(exc).__name__,
                    }
                ),
                flush=True,
            )
        return True


async def run():
    settings.validate()
    await pool.open(wait=True)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    import_task = asyncio.create_task(import_loop(stop))
    update_task = asyncio.create_task(update_loop(stop))
    agent_task = asyncio.create_task(agent_loop(stop))
    try:
        last_heartbeat = 0.0
        while not stop.is_set():
            if loop.time() - last_heartbeat > 1:
                async with pool.connection() as conn:
                    await conn.execute("""INSERT INTO worker_heartbeats(name) VALUES('outbox')
                        ON CONFLICT(name) DO UPDATE SET last_seen=now()""")
                last_heartbeat = loop.time()
            if not await process_one():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=0.2)
    finally:
        stop.set()
        await import_task
        await update_task
        await agent_task
        await pool.close()


if __name__ == "__main__":
    asyncio.run(run())
