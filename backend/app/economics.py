"""Explicit measurement sample and editable forecasts; unknown values stay unknown."""

from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import APIRouter, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .data_api import admin
from .db import many, one, pool
from .observability import tokens
from .security import error, staff

router = APIRouter(prefix="/api/staff/economics")


class Assumptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversations: int = Field(default=500, ge=1, le=10000000, strict=True)
    months: int = Field(default=6, ge=1, le=60, strict=True)
    hosting_monthly_rub: Decimal | None = Field(default=None, ge=0, le=10000000, decimal_places=2)
    maintenance_monthly_rub: Decimal | None = Field(
        default=None, ge=0, le=10000000, decimal_places=2
    )
    labor_hour_rub: Decimal | None = Field(default=None, ge=0, le=1000000, decimal_places=2)
    manual_minutes: int = Field(default=20, ge=1, le=1440, strict=True)
    automation_share: Decimal = Field(default=Decimal("0.30"), ge=0, le=1, decimal_places=4)


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    settings: Assumptions


def money(value):
    return (
        str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if value is not None else None
    )


def forecast(assumptions, sample):
    a = Assumptions.model_validate(assumptions)
    eligible = [s for s in sample if s["eligible"]]
    cost = sum((Decimal(s["cost_rub"]) for s in eligible), Decimal(0))
    unit = cost / len(eligible) if eligible else None
    variable = unit * a.conversations if unit is not None else None
    fixed = (
        (a.hosting_monthly_rub + a.maintenance_monthly_rub) * a.months
        if a.hosting_monthly_rub is not None and a.maintenance_monthly_rub is not None
        else None
    )
    total = variable + fixed if variable is not None and fixed is not None else None
    hours = Decimal(a.conversations * a.manual_minutes) / 60
    saved = Decimal(a.conversations * a.manual_minutes) * a.automation_share / 60
    labor = saved * a.labor_hour_rub if a.labor_hour_rub is not None else None
    return {
        "sample_conversations": len(eligible),
        "sample_cost_rub": str(cost) if eligible else None,
        "cost_per_conversation_rub": str(unit) if unit is not None else None,
        "model_forecast_rub": money(variable),
        "fixed_forecast_rub": money(fixed),
        "total_forecast_rub": money(total),
        "manual_hours": str(hours),
        "assumed_freed_hours": str(saved),
        "assumed_labor_value_rub": money(labor),
        "net_value_rub": money(labor - total) if labor is not None and total is not None else None,
        "embedding_calls": 0,
        "embedding_cost_rub": "0",
        "basis": "customer_rated_synthetic_pilot; automation_share_is_assumption",
    }


async def report(conn):
    config = await one(conn, "SELECT * FROM economic_settings WHERE id=true")
    samples = await many(
        conn,
        """SELECT s.conversation_id,s.label,s.created_at,
        (SELECT count(*) FROM messages m WHERE m.conversation_id=s.conversation_id AND m.author_role='customer') AS customer_messages,
        (SELECT max(seq) FROM messages m WHERE m.conversation_id=s.conversation_id AND m.author_role='customer') AS customer_seq,
        (SELECT count(*) FROM agent_turns t WHERE t.conversation_id=s.conversation_id AND t.status IN ('queued','running')) AS pending_turns
        FROM measurement_samples s ORDER BY s.created_at""",
    )
    records = await many(
        conn,
        """SELECT s.conversation_id,t.input_message_id,t.id AS turn_id,r.id,r.model,r.mode,r.status,r.cost_rub::text,
        r.started_at,r.finished_at,r.usage FROM measurement_samples s JOIN agent_turns t ON t.conversation_id=s.conversation_id
        JOIN provider_requests r ON r.turn_id=t.id ORDER BY r.started_at""",
    )
    for row in records:
        row["usage"] = tokens(row["usage"])
    for s in samples:
        requests = [r for r in records if r["conversation_id"] == s["conversation_id"]]
        outcome = await one(
            conn,
            "SELECT outcome FROM conversation_outcomes WHERE conversation_id=%s AND customer_seq=%s AND actor_kind='customer' ORDER BY id DESC LIMIT 1",
            (s["conversation_id"], s["customer_seq"]),
        )
        s["requests"] = len(requests)
        s["missing_cost"] = sum(r["cost_rub"] is None for r in requests)
        s["missing_usage"] = sum(
            any(
                r["usage"][k] is None
                for k in ("prompt_tokens", "completion_tokens", "total_tokens")
            )
            for r in requests
        )
        s["cost_rub"] = (
            str(
                sum(
                    (Decimal(r["cost_rub"]) for r in requests if r["cost_rub"] is not None),
                    Decimal(0),
                )
            )
            if requests
            else None
        )
        s["outcome"] = outcome["outcome"] if outcome else None
        s["eligible"] = bool(
            requests
            and not s["pending_turns"]
            and not s["missing_cost"]
            and s["outcome"] is not None
            and all(r["mode"] == "polza" for r in requests)
        )
    return {
        "configuration": config,
        "samples": samples,
        "requests": records,
        "forecast": forecast(config["settings"], samples),
        "currency": "RUB",
        "units": {
            "message": "one customer message",
            "request": "one provider HTTP attempt, including tool continuations",
            "conversation": "complete pilot dialogue rated resolved or not_resolved by its synthetic customer",
        },
    }


@router.get("")
async def get_report(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        return await report(conn)


@router.post("/settings")
async def save_settings(data: SettingsInput, request: Request):
    actor = await admin(request)
    async with pool.connection() as conn:
        row = await one(
            conn,
            """UPDATE economic_settings SET settings=%s,revision=revision+1,changed_by=%s,changed_at=now()
            WHERE id=true AND revision=%s RETURNING *""",
            (Jsonb(data.settings.model_dump(mode="json")), actor["id"], data.expected_revision),
        )
        if not row:
            error(409, "revision", "Допущения уже изменились. Обновите страницу.")
        await conn.execute(
            "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,'economics.settings',%s)",
            (actor["id"], Jsonb({"revision": row["revision"], "settings": row["settings"]})),
        )
        return row


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    conversation_id: UUID
    label: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9 _.-]+$")


@router.post("/samples")
async def add_sample(data: Sample, request: Request):
    actor = await admin(request)
    async with pool.connection() as conn:
        if not await one(conn, "SELECT id FROM conversations WHERE id=%s", (data.conversation_id,)):
            error(404, "conversation", "Диалог не найден.")
        row = await one(
            conn,
            "INSERT INTO measurement_samples(conversation_id,label,actor_id) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING conversation_id",
            (data.conversation_id, data.label, actor["id"]),
        )
        return {"duplicate": row is None}
