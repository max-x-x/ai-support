"""Cookie-independent, origin-scoped widget sessions. site_id is public configuration."""

import secrets
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from .agent_state import available
from .db import one, pool
from .domain import snapshot
from .security import digest, error

router = APIRouter()


async def cors_headers(request):
    origin = request.headers.get("origin", "")
    async with pool.connection() as conn:
        found = await one(
            conn, "SELECT id FROM widget_sites WHERE enabled AND origins ? %s LIMIT 1", (origin,)
        )
    if not found or origin == "null":
        error(403, "origin", "Этот сайт не подключён к виджету.")
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, Authorization",
        "Vary": "Origin",
    }


async def widget_actor(request, mutate=False):
    authorization = request.headers.get("authorization", "")
    if not authorization.startswith("Bearer ") or not 40 <= len(authorization[7:]) <= 128:
        error(401, "widget_session", "Сессия виджета завершилась. Откройте новый чат.")
    token = authorization[7:]
    async with pool.connection() as conn:
        actor = await one(
            conn,
            """SELECT c.* FROM client_sessions c JOIN widget_sites s ON s.id=c.site_id
            WHERE c.token_hash=%s AND c.auth_kind='widget' AND c.expires_at>now()
            AND s.enabled AND s.origins ? c.embedding_origin
            AND c.site_id=%s AND c.embedding_origin=%s""",
            (
                digest(token),
                request.headers.get("x-widget-site", ""),
                request.headers.get("x-widget-origin", ""),
            ),
        )
    if not actor:
        error(401, "widget_session", "Сессия виджета завершилась или сайт отключён.")
    return actor


class BootstrapInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,63}$")


@router.post("/api/widget/bootstrap")
async def bootstrap(data: BootstrapInput, request: Request):
    origin = request.headers.get("origin", "")
    auth = request.headers.get("authorization", "")
    async with pool.connection() as conn:
        site = await one(
            conn,
            "SELECT * FROM widget_sites WHERE id=%s AND enabled AND origins ? %s",
            (data.site_id, origin),
        )
        if not site:
            error(403, "site_origin", "Сайт и адрес не соответствуют настройкам виджета.")
        limit = await one(
            conn,
            """INSERT INTO widget_limits(bucket,attempts) VALUES(%s,1)
            ON CONFLICT(bucket) DO UPDATE SET attempts=CASE WHEN widget_limits.started_at<now()-interval '1 minute' THEN 1 ELSE widget_limits.attempts+1 END,
            started_at=CASE WHEN widget_limits.started_at<now()-interval '1 minute' THEN now() ELSE widget_limits.started_at END RETURNING attempts""",
            (digest(origin + ":" + (request.client.host if request.client else "local")),),
        )
        if limit["attempts"] > 120:
            error(429, "rate_limit", "Слишком много подключений. Подождите минуту.")
        if auth:
            if not auth.startswith("Bearer ") or not 40 <= len(auth[7:]) <= 128:
                error(401, "widget_session", "Откройте новый чат.")
            token = auth[7:]
            actor = await one(
                conn,
                """SELECT id FROM client_sessions WHERE token_hash=%s AND auth_kind='widget'
                AND site_id=%s AND embedding_origin=%s AND expires_at>now()""",
                (digest(token), site["id"], origin),
            )
            if not actor:
                error(401, "widget_session", "Сессия завершилась. Начните новый чат.")
        else:
            token = secrets.token_urlsafe(32)
            cid, customer = uuid4(), uuid4()
            await conn.execute(
                """INSERT INTO client_sessions(id,token_hash,site_id,embedding_origin,auth_kind,display_name,expires_at)
                VALUES(%s,%s,%s,%s,'widget',%s,now()+interval '7 days')""",
                (
                    customer,
                    digest(token),
                    site["id"],
                    origin,
                    "Посетитель " + str(customer)[:4].upper(),
                ),
            )
            await conn.execute(
                "INSERT INTO conversations(id,customer_id,status) VALUES(%s,%s,%s)",
                (cid, customer, "bot_active" if await available(conn) else "waiting_for_manager"),
            )
            await conn.execute(
                "INSERT INTO channel_bindings(id,conversation_id,channel,account_id,external_thread_id) VALUES(%s,%s,'web',%s,%s)",
                (uuid4(), cid, site["id"], str(customer)),
            )
        return {"token": token, "site_id": site["id"], "origin": origin}


@router.get("/api/widget/session")
async def session(request: Request):
    actor = await widget_actor(request)
    async with pool.connection() as conn:
        cid = (
            await one(conn, "SELECT id FROM conversations WHERE customer_id=%s", (actor["id"],))
        )["id"]
        cursor = (await one(conn, "SELECT coalesce(max(id),0) AS cursor FROM stream_events"))[
            "cursor"
        ]
        profile = await one(
            conn,
            "SELECT p.settings FROM agent_profiles p JOIN agent_profile_head h ON h.revision=p.revision",
        )
        return {
            "csrf": "",
            "cursor": cursor,
            "conversation": await snapshot(conn, cid),
            "greeting": profile["settings"]["greeting"],
        }
