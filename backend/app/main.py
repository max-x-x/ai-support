import asyncio
import json
import logging
import secrets
import time
from contextlib import asynccontextmanager
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .agent_api import internal_auth
from .agent_api import router as agent_router
from .agent_state import available as agent_available
from .channels import InboundEvent, WebAdapter
from .config import settings
from .conversation_queue import router as queue_router
from .data_api import router as data_router
from .db import many, one, pool
from .deliveries import router as deliveries_router
from .documents import router as documents_router
from .domain import append_message, change_owner, snapshot
from .economics import router as economics_router
from .knowledge_review import router as review_router
from .observability import router as observability_router
from .router import ingest
from .security import (
    CLIENT_COOKIE,
    STAFF_COOKIE,
    client,
    csrf,
    digest,
    error,
    login,
    staff,
)
from .updates import router as updates_router
from .widget import cors_headers
from .widget import router as widget_router
from .workspace_api import router as workspace_router

log = logging.getLogger("support")
logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app):
    settings.validate()
    await pool.open(wait=True)
    try:
        yield
    finally:
        await pool.close()


app = FastAPI(
    title="Softline Support", version="0.7.1", lifespan=lifespan, docs_url=None, redoc_url=None
)
app.include_router(data_router)
app.include_router(agent_router)
app.include_router(widget_router)
app.include_router(workspace_router)
app.include_router(documents_router)
app.include_router(review_router)
app.include_router(updates_router)
app.include_router(observability_router)
app.include_router(economics_router)
app.include_router(queue_router)
app.include_router(deliveries_router)


@app.middleware("http")
async def boundary(request, call_next):
    started = time.monotonic()
    request_id = str(uuid4())
    internal = request.url.path.startswith("/internal/")
    bootstrap = request.url.path == "/api/widget/bootstrap"
    cors = {}
    if bootstrap:
        try:
            cors = await cors_headers(request)
        except HTTPException:
            return JSONResponse(
                {"detail": {"code": "origin", "message": "Сайт не подключён."}}, status_code=403
            )
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=cors)
    if internal:
        try:
            internal_auth(request)
        except HTTPException:
            return JSONResponse({"detail": {"code": "unauthorized"}}, status_code=401)
    if (
        not internal
        and not bootstrap
        and (
            request.headers.get("sec-fetch-site") == "cross-site"
            or (
                request.method not in ("GET", "HEAD", "OPTIONS")
                and request.headers.get("origin") not in settings.origins
            )
        )
    ):
        return JSONResponse(
            {"detail": {"code": "origin", "message": "Источник запроса не разрешён."}},
            status_code=403,
        )
    if request.method in ("POST", "PUT", "PATCH") and len(await request.body()) > 16384:
        return JSONResponse(
            {"detail": {"code": "too_large", "message": "Слишком большой запрос."}}, status_code=413
        )
    response = await call_next(request)
    response.headers.update(cors)
    response.headers["X-Request-ID"] = request_id
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not request.url.path.startswith("/api/health"):
        log.info(
            json.dumps(
                {
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.monotonic() - started) * 1000, 1),
                }
            )
        )
    return response


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class MessageInput(BaseModel):
    external_id: UUID
    text: str = Field(min_length=1, max_length=4000)
    expected_epoch: int | None = Field(default=None, ge=0)


class OwnerInput(BaseModel):
    expected_epoch: int = Field(ge=0)


def set_cookie(response, name, token, path, age):
    response.set_cookie(
        name,
        token,
        max_age=age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path=path,
    )


async def cursor(conn):
    return (await one(conn, "SELECT coalesce(max(id),0) AS cursor FROM stream_events"))["cursor"]


async def owned_conversation(conn, conversation_id, actor):
    row = await one(
        conn,
        "SELECT id FROM conversations WHERE id=%s AND customer_id=%s",
        (conversation_id, actor["id"]),
    )
    if not row:
        error(404, "not_found", "Диалог не найден.")


@app.get("/api/health/live")
async def live():
    return {"status": "ok", "mode": "support"}


@app.get("/api/health/ready")
async def ready():
    async with pool.connection() as conn:
        await one(conn, "SELECT 1")
    return {"status": "ok"}


@app.get("/api/client/session")
async def client_session(request: Request, response: Response):
    token = request.cookies.get(CLIENT_COOKIE, "")
    async with pool.connection() as conn:
        event_cursor = await cursor(conn)
        actor = await one(
            conn,
            "SELECT id FROM client_sessions WHERE token_hash=%s AND expires_at>now() AND auth_kind='cookie'",
            (digest(token),),
        )
        if not actor:
            token, customer_id, conversation_id = secrets.token_urlsafe(32), uuid4(), uuid4()
            await conn.execute(
                """INSERT INTO client_sessions(id,token_hash,site_id,display_name,expires_at)
                VALUES(%s,%s,%s,%s,now()+interval '7 days')""",
                (
                    customer_id,
                    digest(token),
                    settings.site_id,
                    "Посетитель " + str(customer_id)[:4].upper(),
                ),
            )
            await conn.execute(
                "INSERT INTO conversations(id,customer_id,status) VALUES(%s,%s,%s)",
                (
                    conversation_id,
                    customer_id,
                    "bot_active" if await agent_available(conn) else "waiting_for_manager",
                ),
            )
            await conn.execute(
                """INSERT INTO channel_bindings(id,conversation_id,channel,account_id,external_thread_id)
                VALUES(%s,%s,'web',%s,%s)""",
                (uuid4(), conversation_id, settings.site_id, str(customer_id)),
            )
            set_cookie(response, CLIENT_COOKIE, token, "/api/client", 7 * 86400)
        else:
            conversation_id = (
                await one(conn, "SELECT id FROM conversations WHERE customer_id=%s", (actor["id"],))
            )["id"]
        return {
            "csrf": csrf(token),
            "cursor": event_cursor,
            "conversation": await snapshot(conn, conversation_id),
        }


@app.get("/api/client/conversations/{conversation_id}")
async def client_conversation(conversation_id: UUID, request: Request):
    actor = await client(request)
    async with pool.connection() as conn:
        await owned_conversation(conn, conversation_id, actor)
        return await snapshot(conn, conversation_id)


@app.post("/api/client/conversations/{conversation_id}/messages")
async def client_message(conversation_id: UUID, data: MessageInput, request: Request):
    actor = await client(request, True)
    async with pool.connection() as conn:
        await owned_conversation(conn, conversation_id, actor)
    return await ingest(
        InboundEvent(
            "web",
            actor["site_id"],
            str(actor["id"]),
            str(data.external_id),
            data.text,
            "client:" + str(actor["id"]),
            actor["display_name"],
        )
    )


@app.post("/api/staff/login")
async def staff_login(data: LoginInput, request: Request, response: Response):
    token, user = await login(request, data.email, data.password)
    set_cookie(response, STAFF_COOKIE, token, "/api/staff", 12 * 3600)
    async with pool.connection() as conn:
        return {"csrf": csrf(token), "user": user, "cursor": await cursor(conn)}


@app.get("/api/staff/session")
async def staff_session(request: Request):
    actor = await staff(request)
    async with pool.connection() as conn:
        return {
            "csrf": csrf(request.cookies[STAFF_COOKIE]),
            "user": {k: actor[k] for k in ("id", "email", "display_name", "role")},
            "cursor": await cursor(conn),
        }


@app.post("/api/staff/logout")
async def logout(request: Request, response: Response):
    actor = await staff(request, True)
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE staff_sessions SET revoked=true WHERE id=%s", (actor["session_id"],)
        )
    response.delete_cookie(STAFF_COOKIE, path="/api/staff")
    return {"ok": True}


@app.get("/api/staff/conversations/{conversation_id}")
async def staff_conversation(conversation_id: UUID, request: Request):
    await staff(request)
    async with pool.connection() as conn:
        return await snapshot(conn, conversation_id)


@app.post("/api/staff/conversations/{conversation_id}/messages")
async def staff_message(conversation_id: UUID, data: MessageInput, request: Request):
    actor = await staff(request, True)
    event = WebAdapter().normalize(
        InboundEvent("web", "", "", str(data.external_id), data.text, "", "")
    )
    return await append_message(
        conversation_id,
        sender_key="staff:" + str(actor["id"]),
        author_role="manager",
        author_label=actor["display_name"],
        text=event.text,
        external_id=str(data.external_id),
        actor_id=actor["id"],
        expected_epoch=data.expected_epoch,
    )


@app.post("/api/staff/conversations/{conversation_id}/{action}")
async def owner_action(
    conversation_id: UUID,
    action: Literal["claim", "release", "close", "return_to_bot"],
    data: OwnerInput,
    request: Request,
):
    return await change_owner(
        conversation_id, await staff(request, True), action, data.expected_epoch
    )


@app.get("/api/staff/overview")
async def overview(request: Request):
    await staff(request)
    async with pool.connection() as conn:
        counts = await one(
            conn,
            """SELECT count(*) FILTER(WHERE status='waiting_for_manager') AS waiting,
            count(*) FILTER(WHERE status='manager_active') AS active,count(*) FILTER(WHERE status='closed') AS closed
            FROM conversations WHERE last_message_seq>0""",
        )
        delivery = await one(
            conn,
            """SELECT count(*) FILTER(WHERE state='pending') AS pending,
            count(*) FILTER(WHERE state='failed') AS failed FROM outbox""",
        )
        heartbeat = await one(
            conn,
            "SELECT last_seen>now()-interval '10 seconds' AS healthy FROM worker_heartbeats WHERE name='outbox'",
        )
        operations = await one(
            conn,
            """SELECT
            (SELECT count(*) FROM provider_requests WHERE mode='polza' AND cost_rub IS NULL) AS unknown_costs,
            (SELECT count(*) FROM (SELECT DISTINCT ON(kind) status FROM update_jobs ORDER BY kind,created_at DESC) j WHERE status='failed') AS failed_updates,
            (SELECT count(*) FROM (
                SELECT DISTINCT ON(o.conversation_id) o.outcome FROM conversation_outcomes o
                WHERE o.actor_kind='customer' AND o.customer_seq=(SELECT max(m.seq) FROM messages m WHERE m.conversation_id=o.conversation_id AND m.author_role='customer')
                ORDER BY o.conversation_id,o.id DESC
            ) r WHERE outcome='resolved') AS customer_resolved""",
        )
        return {
            **counts,
            **delivery,
            **operations,
            "worker_healthy": bool(heartbeat and heartbeat["healthy"]),
            "mode": "support",
        }


@app.get("/api/staff/users")
async def users(request: Request):
    actor = await staff(request)
    if actor["role"] != "admin":
        error(403, "role", "Доступно администратору.")
    async with pool.connection() as conn:
        return await many(
            conn, "SELECT id,email,display_name,role,enabled FROM staff_users ORDER BY role,email"
        )


async def stream(request, audience, after):
    auth = client if audience == "client" else staff
    actor = await auth(request)
    try:
        last_id = max(0, int(request.headers.get("last-event-id", after)))
    except ValueError:
        error(422, "invalid_cursor", "Некорректный курсор событий.")
    conversation_id = None
    if audience == "client":
        async with pool.connection() as conn:
            conversation_id = (
                await one(conn, "SELECT id FROM conversations WHERE customer_id=%s", (actor["id"],))
            )["id"]

    async def events():
        nonlocal last_id
        heartbeat_at = 0.0
        while not await request.is_disconnected():
            try:
                await auth(request)
            except HTTPException:
                yield "event: expired\ndata: {}\n\n"
                return
            async with pool.connection() as conn:
                if conversation_id:
                    rows = await many(
                        conn,
                        "SELECT id,kind,payload FROM stream_events WHERE id>%s AND conversation_id=%s ORDER BY id LIMIT 100",
                        (last_id, conversation_id),
                    )
                else:
                    rows = await many(
                        conn,
                        "SELECT id,kind,payload FROM stream_events WHERE id>%s ORDER BY id LIMIT 100",
                        (last_id,),
                    )
            for row in rows:
                last_id = row["id"]
                yield f"id: {last_id}\nevent: update\ndata: {json.dumps(row, ensure_ascii=False)}\n\n"
            if time.monotonic() - heartbeat_at >= 10:
                yield ": heartbeat\n\n"
                heartbeat_at = time.monotonic()
            await asyncio.sleep(0.3)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@app.get("/api/client/events")
async def client_events(request: Request, after: int = Query(0, ge=0)):
    return await stream(request, "client", after)


@app.get("/api/staff/events")
async def staff_events(request: Request, after: int = Query(0, ge=0)):
    return await stream(request, "staff", after)


# Same domain handlers and web adapter: no parallel widget business logic.
app.add_api_route(
    "/api/widget/conversations/{conversation_id}", client_conversation, methods=["GET"]
)
app.add_api_route(
    "/api/widget/conversations/{conversation_id}/messages", client_message, methods=["POST"]
)
app.add_api_route("/api/widget/events", client_events, methods=["GET"])
