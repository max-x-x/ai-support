import hmac
import os
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .agent_budget import RESERVE, accounting, active_permit
from .agent_state import available, handoff
from .agent_tools import invoke_tool
from .db import many, one, pool
from .domain import emit, snapshot
from .security import client, error, staff

router = APIRouter()


def internal_auth(request, name="SUPPORT_INTERNAL_TOKEN"):
    token = os.environ.get(name, "")
    if len(token) < 32 or not hmac.compare_digest(
        request.headers.get("authorization", ""), "Bearer " + token
    ):
        error(401, "unauthorized", "Internal authentication required")


class ToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: UUID
    session_key: str = Field(min_length=1, max_length=200)
    session_id: str = Field(min_length=1, max_length=200)
    agent_id: Literal["store"]
    call_id: str = Field(min_length=1, max_length=200)
    name: str = Field(max_length=60)
    arguments: dict[str, Any]


@router.post("/internal/agent/tools")
async def tool(data: ToolRequest, request: Request):
    internal_auth(request)
    try:
        return await invoke_tool(
            data.run_id,
            data.session_key,
            data.session_id,
            data.agent_id,
            data.call_id,
            data.name,
            data.arguments,
        )
    except ValueError as exc:
        error(409, "tool_rejected", str(exc))


@router.get("/api/staff/agent")
async def status(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        control = await one(conn, "SELECT * FROM agent_control WHERE id=true")
        permit = await one(conn, "SELECT * FROM agent_permits ORDER BY created_at DESC LIMIT 1")
        if permit:
            permit.update(await accounting(conn, permit))
            for key, value in permit.items():
                if isinstance(value, Decimal):
                    permit[key] = str(value)
        turns = await many(
            conn,
            """SELECT id,conversation_id,input_seq,status,tool_count,request_count,error_code,started_at,finished_at
            FROM agent_turns ORDER BY created_at DESC LIMIT 30""",
        )
        return {
            "control": control,
            "permit": permit,
            "available": await available(conn),
            "turns": turns,
            "model": "openai/gpt-6-luna-pro",
            "provider": "Polza → OpenAI",
            "discount_percent": 5,
            "reservation_rub": str(RESERVE),
            "budget_timezone": "Europe/Moscow",
        }


class ControlInput(BaseModel):
    enabled: bool
    expected_revision: int = Field(ge=0)


@router.post("/api/staff/agent/control")
async def control(data: ControlInput, request: Request):
    actor = await staff(request, True)
    if actor["role"] != "admin":
        error(403, "role", "Управление ИИ доступно администратору.")
    async with pool.connection() as conn:
        row = await one(conn, "SELECT * FROM agent_control WHERE id=true FOR UPDATE")
        if row["revision"] != data.expected_revision:
            error(409, "state_changed", "Настройки изменились. Обновите страницу.")
        if data.enabled:
            permit = await active_permit(conn, row["mode"])
            if not permit:
                error(
                    409,
                    "permit_required",
                    "Разрешение расходов закрыто. Задайте суточный бюджет в этом разделе.",
                )
        await conn.execute(
            "UPDATE agent_control SET enabled=%s,revision=revision+1,changed_at=now() WHERE id=true",
            (data.enabled,),
        )
        if not data.enabled:
            for c in await many(
                conn, "SELECT * FROM conversations WHERE status='bot_active' ORDER BY id FOR UPDATE"
            ):
                await handoff(conn, c, "agent_disabled")
        await conn.execute(
            "INSERT INTO audit_events(actor_id,action) VALUES(%s,%s)",
            (actor["id"], "agent.enabled" if data.enabled else "agent.disabled"),
        )
    return {"ok": True}


class BudgetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cap_rub: Decimal = Field(gt=0, le=10000, max_digits=7, decimal_places=2)
    expected_revision: int = Field(ge=0)


@router.post("/api/staff/agent/budget")
async def budget(data: BudgetInput, request: Request):
    actor = await staff(request, True)
    if actor["role"] != "admin":
        error(403, "role", "Изменение бюджета доступно администратору.")
    async with pool.connection() as conn:
        control = await one(conn, "SELECT * FROM agent_control WHERE id=true FOR UPDATE")
        if control["revision"] != data.expected_revision:
            error(409, "state_changed", "Настройки изменились. Обновите страницу.")
        if control["mode"] != "polza":
            error(409, "mode", "Сначала завершите проверочный режим через операторскую команду.")
        permit = await one(conn, "SELECT * FROM agent_permits WHERE NOT closed FOR UPDATE")
        old_cap = str(permit["cap_rub"]) if permit else None
        if permit and permit["kind"] == "daily":
            await conn.execute(
                "UPDATE agent_permits SET cap_rub=%s WHERE id=%s", (data.cap_rub, permit["id"])
            )
        else:
            await conn.execute("UPDATE agent_permits SET closed=true WHERE NOT closed")
            await conn.execute(
                """INSERT INTO agent_permits(id,mode,kind,cap_rub,max_requests,expires_at)
                VALUES(%s,'polza','daily',%s,100,now())""",
                (uuid4(), data.cap_rub),
            )
        await conn.execute(
            "UPDATE agent_control SET revision=revision+1,changed_at=now() WHERE id=true"
        )
        await conn.execute(
            "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,'agent.budget',%s)",
            (
                actor["id"],
                Jsonb(
                    {
                        "previous_cap_rub": old_cap,
                        "cap_rub": str(data.cap_rub),
                        "timezone": "Europe/Moscow",
                    }
                ),
            ),
        )
    return {"ok": True}


@router.post("/api/client/conversations/{conversation_id}/handoff")
@router.post("/api/widget/conversations/{conversation_id}/handoff")
async def request_handoff(conversation_id: UUID, request: Request):
    actor = await client(request, True)
    async with pool.connection() as conn:
        c = await one(
            conn,
            "SELECT * FROM conversations WHERE id=%s AND customer_id=%s FOR UPDATE",
            (conversation_id, actor["id"]),
        )
        if not c:
            error(404, "not_found", "Диалог не найден.")
        await handoff(conn, c)
        return await snapshot(conn, conversation_id)


@router.post("/api/client/conversations/{conversation_id}/discount")
@router.post("/api/widget/conversations/{conversation_id}/discount")
async def request_discount(conversation_id: UUID, request: Request):
    actor = await client(request, True)
    async with pool.connection() as conn:
        c = await one(
            conn,
            "SELECT * FROM conversations WHERE id=%s AND customer_id=%s FOR UPDATE",
            (conversation_id, actor["id"]),
        )
        if not c:
            error(404, "not_found", "Диалог не найден.")
        await conn.execute(
            "UPDATE conversations SET discount_requested=true,revision=revision+1 WHERE id=%s",
            (conversation_id,),
        )
        await emit(conn, {**c, "revision": c["revision"] + 1}, "discount.requested")
    return {"ok": True}
