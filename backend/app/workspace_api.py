"""Versioned workspace configuration and factual operational summaries."""

from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .db import many, one, pool
from .domain import emit, snapshot
from .security import client, error, staff

router = APIRouter()


async def admin(request):
    actor = await staff(request, True)
    if actor["role"] != "admin":
        error(403, "role", "Изменения доступны администратору.")
    return actor


class SiteInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,63}$")
    name: str = Field(min_length=2, max_length=80)
    origins: list[str] = Field(min_length=1, max_length=5)
    enabled: bool = True
    expected_revision: int = Field(ge=0)

    @field_validator("origins")
    @classmethod
    def local_origins(cls, values):
        for value in values:
            u = urlsplit(value)
            if (
                u.scheme != "http"
                or u.hostname not in ("127.0.0.1", "localhost")
                or not u.port
                or u.username
                or u.password
                or u.path
                or u.query
                or u.fragment
                or value != f"http://{u.hostname}:{u.port}"
            ):
                raise ValueError(
                    "Для локальной фазы нужен origin http://localhost:порт или http://127.0.0.1:порт без пути."
                )
        return list(dict.fromkeys(values))


@router.get("/api/staff/integrations")
async def integrations(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        sites = await many(
            conn,
            "SELECT s.*,(SELECT count(*) FROM client_sessions c WHERE c.site_id=s.id AND c.auth_kind='widget') AS sessions FROM widget_sites s ORDER BY s.id",
        )
        versions = await many(
            conn,
            "SELECT v.site_id,v.revision,v.created_at,u.display_name AS author FROM widget_site_versions v LEFT JOIN staff_users u ON u.id=v.actor_id ORDER BY v.created_at DESC LIMIT 20",
        )
        return {
            "sites": sites,
            "versions": versions,
            "channels": [
                {"id": k, "connected": False} for k in ("email", "messenger", "webim", "bitrix")
            ],
        }


@router.post("/api/staff/integrations/sites")
async def save_site(data: SiteInput, request: Request):
    actor = await admin(request)
    async with pool.connection() as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(719401)")
        previous = await one(conn, "SELECT * FROM widget_sites WHERE id=%s FOR UPDATE", (data.id,))
        if (previous["revision"] if previous else 0) != data.expected_revision:
            error(409, "revision", "Настройки сайта изменились. Обновите страницу.")
        row = await one(
            conn,
            """INSERT INTO widget_sites(id,name,origins,enabled) VALUES(%s,%s,%s,%s)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,origins=excluded.origins,enabled=excluded.enabled,
            revision=widget_sites.revision+1,updated_at=now() RETURNING *""",
            (data.id, data.name.strip(), Jsonb(data.origins), data.enabled),
        )
        await conn.execute(
            "INSERT INTO widget_site_versions(site_id,revision,configuration,actor_id) VALUES(%s,%s,%s,%s)",
            (
                data.id,
                row["revision"],
                Jsonb(data.model_dump(exclude={"expected_revision", "id"})),
                actor["id"],
            ),
        )
        await conn.execute(
            "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,'widget.site_updated',%s)",
            (actor["id"], Jsonb({"site_id": data.id, "revision": row["revision"]})),
        )
        return row


class ProfileSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    tone: Literal["friendly", "formal"] = "friendly"
    detail: Literal["concise", "expanded"] = "concise"
    clarify_limit: int = Field(default=2, ge=1, le=2)
    greeting: str = Field(min_length=10, max_length=200)


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    settings: ProfileSettings


@router.get("/api/staff/agent/profile")
async def profile(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        active = await one(
            conn,
            "SELECT p.* FROM agent_profiles p JOIN agent_profile_head h ON h.revision=p.revision",
        )
        history = await many(
            conn,
            "SELECT p.*,u.display_name AS author FROM agent_profiles p LEFT JOIN staff_users u ON u.id=p.actor_id ORDER BY revision DESC LIMIT 20",
        )
        return {
            "active": active,
            "history": history,
            "protected": {
                "discount_percent": 5,
                "sources_required": True,
                "real_orders": False,
                "tools": "store-support/v1",
            },
        }


@router.post("/api/staff/agent/profile")
async def save_profile(data: ProfileInput, request: Request):
    actor = await admin(request)
    s = data.settings
    prompt = f"Тон: {'доброжелательный' if s.tone == 'friendly' else 'деловой'}. {'Отвечай кратко' if s.detail == 'concise' else 'Объясняй выбор подробнее, без повторов'}. Не более {s.clarify_limit} уточняющих вопросов за ход. Обязательная политика Store и серверные ограничения остаются в силе."
    async with pool.connection() as conn:
        head = await one(conn, "SELECT revision FROM agent_profile_head WHERE id=true FOR UPDATE")
        if head["revision"] != data.expected_revision:
            error(409, "revision", "Настройки уже изменены. Обновите страницу.")
        row = await one(
            conn,
            "INSERT INTO agent_profiles(settings,prompt,actor_id) VALUES(%s,%s,%s) RETURNING *",
            (Jsonb(s.model_dump()), prompt, actor["id"]),
        )
        await conn.execute(
            "UPDATE agent_profile_head SET revision=%s WHERE id=true", (row["revision"],)
        )
        await conn.execute(
            "INSERT INTO audit_events(actor_id,action,metadata) VALUES(%s,'agent.profile_updated',%s)",
            (actor["id"], Jsonb({"revision": row["revision"]})),
        )
        return row


class SelectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offer_id: str = Field(min_length=1, max_length=200)
    selected: bool


@router.post("/api/client/conversations/{conversation_id}/selection")
@router.post("/api/widget/conversations/{conversation_id}/selection")
async def select_offer(conversation_id: UUID, data: SelectionInput, request: Request):
    actor = await client(request, True)
    async with pool.connection() as conn:
        c = await one(
            conn,
            "SELECT * FROM conversations WHERE id=%s AND customer_id=%s FOR UPDATE",
            (conversation_id, actor["id"]),
        )
        if not c:
            error(404, "not_found", "Диалог не найден.")
        observed = await one(
            conn,
            """SELECT m.id,p.offer FROM messages m CROSS JOIN LATERAL jsonb_array_elements(coalesce(m.presentation->'offers','[]'::jsonb)) p(offer)
            WHERE m.conversation_id=%s AND m.author_role='assistant' AND p.offer->>'offer_id'=%s ORDER BY m.seq DESC LIMIT 1""",
            (conversation_id, data.offer_id),
        )
        if not observed:
            error(409, "not_offered", "Выберите товар из карточки этого диалога.")
        selected = [o for o in c["selected_offers"] if o["offer_id"] != data.offer_id]
        if data.selected:
            if len(selected) >= 5:
                error(409, "limit", "Можно выбрать до пяти предложений.")
            selected.append(
                {
                    "offer_id": data.offer_id,
                    "name": observed["offer"]["name"],
                    "message_id": str(observed["id"]),
                    "url": observed["offer"].get("url"),
                }
            )
        c = await one(
            conn,
            "UPDATE conversations SET selected_offers=%s,revision=revision+1 WHERE id=%s RETURNING *",
            (Jsonb(selected), conversation_id),
        )
        await emit(conn, c, "conversation.selection")
        return await snapshot(conn, conversation_id)


@router.get("/api/staff/metrics")
async def metrics(request: Request):
    await staff(request)
    from .observability import measurements

    async with pool.connection() as conn:
        counts = await one(
            conn,
            """SELECT count(*) AS conversations,count(*) FILTER(WHERE status='bot_active') AS bot,
            count(*) FILTER(WHERE status='manager_active') AS manager,count(*) FILTER(WHERE status='waiting_for_manager') AS waiting,
            count(*) FILTER(WHERE status='closed') AS closed FROM conversations WHERE last_message_seq>0""",
        )
        modes = await many(
            conn,
            """SELECT mode,count(*) AS requests,coalesce(sum(cost_rub),0)::text AS confirmed_cost_rub,
            count(*) FILTER(WHERE cost_rub IS NULL) AS unknown_requests,
            coalesce(sum(reserve_rub) FILTER(WHERE cost_rub IS NULL),0)::text AS reserved_rub,
            sum(CASE WHEN usage->>'total_tokens' ~ '^[0-9]{1,12}$' THEN (usage->>'total_tokens')::bigint END) AS tokens,
            count(*) FILTER(WHERE coalesce(usage->>'total_tokens','') !~ '^[0-9]{1,12}$') AS missing_tokens
            FROM provider_requests GROUP BY mode ORDER BY mode""",
        )
        channels = await many(
            conn,
            """SELECT s.site_id,coalesce(w.name,'Основной демосайт') AS name,count(*) AS conversations
            FROM conversations c JOIN client_sessions s ON s.id=c.customer_id LEFT JOIN widget_sites w ON w.id=s.site_id
            WHERE c.last_message_seq>0 GROUP BY s.site_id,w.name ORDER BY count(*) DESC""",
        )
        turns = await many(conn, "SELECT status,count(*) AS count FROM agent_turns GROUP BY status")
        return {
            "counts": counts,
            "usage": modes,
            "sites": channels,
            "turns": turns,
            "scope": "all_time",
            "measurements": await measurements(conn),
            "resolution_rate": None,
        }
