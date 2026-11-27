"""Conversation transactions. Transport and model providers do not belong here."""

from uuid import uuid4

from psycopg.types.json import Jsonb

from . import agent_state
from .db import one, pool
from .security import error


async def snapshot(conn, conversation_id):
    conversation = await one(
        conn,
        """SELECT c.*, s.display_name AS customer_name,
        u.display_name AS owner_name, b.channel,s.site_id,s.embedding_origin,
        coalesce((SELECT name FROM widget_sites WHERE id=s.site_id),'Softline Store') AS site_name,
        coalesce((SELECT jsonb_agg(jsonb_build_object('id',m.id,'seq',m.seq,'author_role',m.author_role,
            'author_label',m.author_label,'body',m.body,'created_at',m.created_at,
            'evidence',m.evidence,'presentation',m.presentation) ORDER BY m.seq)
            FROM messages m WHERE m.conversation_id=c.id),'[]'::jsonb) AS messages
        FROM conversations c
        JOIN client_sessions s ON s.id=c.customer_id
        JOIN channel_bindings b ON b.conversation_id=c.id
        LEFT JOIN staff_users u ON u.id=c.owner_id WHERE c.id=%s""",
        (conversation_id,),
    )
    if not conversation:
        error(404, "not_found", "Диалог не найден.")
    control = await one(conn, "SELECT mode FROM agent_control WHERE id=true")
    conversation["agent_available"] = await agent_state.available(conn)
    conversation["agent_mode"] = control["mode"]
    conversation["agent_busy"] = bool(
        await one(
            conn,
            "SELECT id FROM agent_turns WHERE conversation_id=%s AND status IN ('queued','running') AND NOT cancel_requested LIMIT 1",
            (conversation_id,),
        )
    )
    conversation["outcome"] = await one(
        conn,
        """SELECT outcome,actor_kind,created_at FROM conversation_outcomes o
        WHERE conversation_id=%s AND customer_seq=(SELECT max(seq) FROM messages WHERE conversation_id=%s AND author_role='customer')
        ORDER BY CASE WHEN actor_kind='customer' THEN 0 ELSE 1 END,id DESC LIMIT 1""",
        (conversation_id, conversation_id),
    )
    return conversation


async def emit(conn, conversation, kind, actor_id=None, message_id=None):
    binding = await one(
        conn, "SELECT channel FROM channel_bindings WHERE conversation_id=%s", (conversation["id"],)
    )
    payload = {"conversation_id": str(conversation["id"]), "revision": conversation["revision"]}
    if message_id:
        payload["message_id"] = str(message_id)
    await conn.execute(
        "INSERT INTO outbox(conversation_id,channel,kind,payload) VALUES(%s,%s,%s,%s)",
        (conversation["id"], binding["channel"], kind, Jsonb(payload)),
    )
    await conn.execute(
        "INSERT INTO audit_events(conversation_id,actor_id,action,metadata) VALUES(%s,%s,%s,%s)",
        (conversation["id"], actor_id, kind, Jsonb(payload)),
    )


async def append_message(
    conversation_id,
    *,
    sender_key,
    author_role,
    author_label,
    text,
    external_id,
    actor_id=None,
    expected_epoch=None,
):
    async with pool.connection() as conn:
        c = await one(
            conn, "SELECT * FROM conversations WHERE id=%s FOR UPDATE", (conversation_id,)
        )
        if not c:
            error(404, "not_found", "Диалог не найден.")
        previous = await one(
            conn,
            "SELECT id,body FROM messages WHERE conversation_id=%s AND sender_key=%s AND external_message_id=%s",
            (conversation_id, sender_key, external_id),
        )
        if previous:
            if previous["body"] != text:
                error(
                    409,
                    "idempotency_conflict",
                    "Этот идентификатор уже использован для другого сообщения.",
                )
            return {"message_id": previous["id"], "duplicate": True}
        if author_role == "manager" and (
            c["status"] != "manager_active"
            or c["owner_id"] != actor_id
            or c["owner_epoch"] != expected_epoch
        ):
            error(
                409,
                "ownership_changed",
                "Ответ не отправлен: владелец диалога изменился. Обновите диалог.",
            )
        if author_role == "customer" and c["status"] == "closed":
            await conn.execute(
                "UPDATE conversations SET status=%s,owner_id=NULL,owner_epoch=owner_epoch+1 WHERE id=%s",
                (
                    "bot_active" if await agent_state.available(conn) else "waiting_for_manager",
                    conversation_id,
                ),
            )
        c = await one(
            conn,
            """UPDATE conversations SET last_message_seq=last_message_seq+1,revision=revision+1,updated_at=now(),
            subject=CASE WHEN last_message_seq=0 THEN %s ELSE subject END WHERE id=%s RETURNING *""",
            (text[:80], conversation_id),
        )
        message_id = uuid4()
        await conn.execute(
            """INSERT INTO messages(id,conversation_id,seq,author_role,sender_key,author_label,body,external_message_id)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                message_id,
                conversation_id,
                c["last_message_seq"],
                author_role,
                sender_key,
                author_label,
                text,
                external_id,
            ),
        )
        await emit(conn, c, "message.created", actor_id, message_id)
        if author_role == "manager":
            from .knowledge_review import seed_candidate

            await seed_candidate(conn, c, message_id, actor_id, text)
        if author_role == "customer":
            consent = agent_state.discount_intent(text)
            if consent is not None:
                await conn.execute(
                    "UPDATE conversations SET discount_requested=%s WHERE id=%s",
                    (consent, conversation_id),
                )
            if c["status"] == "bot_active":
                if await agent_state.available(conn, check_budget=False):
                    await agent_state.enqueue(conn, c, message_id, c["last_message_seq"])
                else:
                    await agent_state.handoff(conn, c, "agent_unavailable")
        return {"message_id": message_id, "duplicate": False}


async def change_owner(conversation_id, actor, action, expected_epoch):
    async with pool.connection() as conn:
        c = await one(
            conn, "SELECT * FROM conversations WHERE id=%s FOR UPDATE", (conversation_id,)
        )
        if not c:
            error(404, "not_found", "Диалог не найден.")
        if action == "claim" and c["status"] == "manager_active" and c["owner_id"] == actor["id"]:
            return await snapshot(conn, conversation_id)
        if c["owner_epoch"] != expected_epoch:
            error(409, "ownership_changed", "Состояние диалога изменилось. Обновите диалог.")
        if action == "claim":
            if c["status"] not in ("waiting_for_manager", "bot_active"):
                error(409, "already_owned", "Диалог уже принят другим менеджером.")
            status, owner = "manager_active", actor["id"]
        else:
            if c["status"] != "manager_active" or c["owner_id"] != actor["id"]:
                error(409, "not_owner", "Действие доступно текущему менеджеру диалога.")
            if action == "return_to_bot":
                if not await agent_state.available(conn):
                    error(409, "agent_disabled", "ИИ сейчас выключен или лимит проверки закрыт.")
                status, owner = "bot_active", None
            else:
                status, owner = (
                    ("waiting_for_manager", None)
                    if action == "release"
                    else ("closed", actor["id"])
                )
        await conn.execute(
            """UPDATE agent_turns SET cancel_requested=true,
            status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END
            WHERE conversation_id=%s AND status IN ('queued','running')""",
            (conversation_id,),
        )
        c = await one(
            conn,
            """UPDATE conversations SET status=%s,owner_id=%s,owner_epoch=owner_epoch+1,
            revision=revision+1,updated_at=now() WHERE id=%s RETURNING *""",
            (status, owner, conversation_id),
        )
        await emit(conn, c, "conversation." + action, actor["id"])
        return await snapshot(conn, conversation_id)
