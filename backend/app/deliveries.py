"""Audited recovery of ordered outbox delivery, never blind external retransmission."""

from fastapi import APIRouter, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .channels import adapters
from .db import many, one, pool
from .security import error, staff

router = APIRouter(prefix="/api/staff/deliveries")


def retryable(channel):
    adapter = adapters.get(channel)
    return bool(adapter and adapter.capabilities.idempotent_delivery)


@router.get("")
async def failures(request: Request, before: int | None = Query(None, ge=1)):
    await staff(request)
    async with pool.connection() as conn:
        rows = await many(
            conn,
            """SELECT id,conversation_id,channel,kind,attempts,retry_generation,last_error,created_at
            FROM outbox WHERE state='failed' AND (%s::bigint IS NULL OR id<%s)
            ORDER BY id DESC LIMIT 51""",
            (before, before),
        )
    return {
        "items": [{**r, "retryable": retryable(r["channel"])} for r in rows[:50]],
        "next_before": rows[49]["id"] if len(rows) > 50 else None,
    }


class Retry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_generation: int = Field(ge=0)


@router.post("/{event_id}/retry")
async def retry(event_id: int, data: Retry, request: Request):
    actor = await staff(request, True)
    if actor["role"] != "admin":
        error(403, "role", "Повтор доставки доступен администратору.")
    async with pool.connection() as conn:
        row = await one(conn, "SELECT * FROM outbox WHERE id=%s FOR UPDATE", (event_id,))
        if not row:
            error(404, "delivery_missing", "Событие доставки не найдено.")
        if row["state"] != "failed" or row["retry_generation"] != data.expected_generation:
            error(409, "delivery_changed", "Состояние доставки изменилось. Обновите список.")
        if not retryable(row["channel"]):
            error(
                409,
                "reconciliation_required",
                "Канал требует сверки результата отправки. Автоматический повтор запрещён.",
            )
        await conn.execute(
            """UPDATE outbox SET state='pending',attempts=0,available_at=now(),last_error=NULL,
            retry_generation=retry_generation+1 WHERE id=%s""",
            (event_id,),
        )
        await conn.execute(
            """INSERT INTO audit_events(actor_id,conversation_id,action,metadata)
            VALUES(%s,%s,'delivery.retry',%s)""",
            (
                actor["id"],
                row["conversation_id"],
                Jsonb(
                    {
                        "outbox_id": event_id,
                        "attempts": row["attempts"],
                        "generation": row["retry_generation"] + 1,
                        "channel": row["channel"],
                        "last_error": row["last_error"],
                    }
                ),
            ),
        )
    return {"ok": True}
