"""Durable turn scheduling and ownership. No model calls inside transactions."""

import os
import re
import secrets
from uuid import uuid4

from psycopg.types.json import Jsonb

from .db import one

MAX_MODEL_REQUESTS = 5

FAILURE_MESSAGES = {
    "requested": "Подключаем менеджера. Он увидит историю вашего диалога.",
    "agent_handoff": "Передаю вопрос менеджеру. История диалога сохранена.",
    "agent_unavailable": "ИИ сейчас недоступен. Передаю вопрос менеджеру вместе с историей.",
    "source_changed": "Данные обновились во время ответа. Передаю вопрос менеджеру для проверки.",
    "agent_disabled": "ИИ отключён. Ваш вопрос передан менеджеру.",
}


async def available(conn, *, check_budget=True):
    if os.environ.get("AGENT_ENABLED", "false") != "true":
        return False
    row = await one(
        conn,
        """SELECT c.enabled AND EXISTS(SELECT 1 FROM agent_permits p
        WHERE NOT p.closed AND p.expires_at>now() AND p.mode=c.mode
        AND (NOT %s OR ((SELECT count(*) FROM provider_requests r WHERE r.permit_id=p.id)<p.max_requests
        AND (SELECT coalesce(sum(coalesce(r.cost_rub,r.reserve_rub)),0) FROM provider_requests r WHERE r.permit_id=p.id)
            + CASE WHEN p.mode='polza' THEN 7 ELSE 0 END <=p.cap_rub))) AS available
        FROM agent_control c WHERE id=true""",
        (check_budget,),
    )
    return bool(row and row["available"])


def discount_intent(text):
    """Conservative text consent; the explicit UI action is also available.

    Ambiguous/negative wording does not grant consent. The tool cannot set this flag.
    """
    if re.search(
        r"(?:без|не\s+(?:нужна?|надо|хочу|применя\w*))[^.!?\n]{0,35}скид|скид\w*[^.!?\n]{0,15}не\s+(?:нужна?|надо)",
        text,
        re.I,
    ):
        return False
    return True if re.search(r"скид\w*|discount|5\s*%", text, re.I) else None


async def enqueue(conn, conversation, message_id, seq):
    cid, epoch = conversation["id"], conversation["owner_epoch"]
    key = f"agent:store:{cid.hex}:e{epoch}"
    await conn.execute(
        """INSERT INTO agent_sessions(conversation_id,owner_epoch,session_key)
        VALUES(%s,%s,%s) ON CONFLICT DO NOTHING""",
        (cid, epoch, key),
    )
    await conn.execute(
        """INSERT INTO agent_turns(id,conversation_id,input_message_id,input_seq,owner_epoch,session_key,nonce)
        VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(input_message_id,owner_epoch) DO NOTHING""",
        (uuid4(), cid, message_id, seq, epoch, key, secrets.token_hex(24)),
    )
    await conn.execute(
        "UPDATE agent_turns SET profile_revision=(SELECT revision FROM agent_profile_head WHERE id=true) WHERE input_message_id=%s AND owner_epoch=%s AND profile_revision IS NULL",
        (message_id, epoch),
    )


async def system_message(conn, conversation, body, key):
    from .domain import emit

    previous = await one(
        conn,
        "SELECT id FROM messages WHERE conversation_id=%s AND sender_key='system' AND external_message_id=%s",
        (conversation["id"], key),
    )
    if previous:
        return
    c = await one(
        conn,
        """UPDATE conversations SET last_message_seq=last_message_seq+1,
        revision=revision+1,updated_at=now() WHERE id=%s RETURNING *""",
        (conversation["id"],),
    )
    mid = uuid4()
    await conn.execute(
        """INSERT INTO messages(id,conversation_id,seq,author_role,sender_key,author_label,body,external_message_id)
        VALUES(%s,%s,%s,'system','system','Поддержка Softline',%s,%s)""",
        (mid, c["id"], c["last_message_seq"], body, key),
    )
    await emit(conn, c, "message.created", message_id=mid)


async def handoff(conn, conversation, reason="requested", summary=""):
    from .domain import emit

    if conversation["status"] != "bot_active":
        return conversation
    c = await one(
        conn,
        """UPDATE conversations SET status='waiting_for_manager',owner_id=NULL,
        owner_epoch=owner_epoch+1,revision=revision+1,updated_at=now(),handoff_reason=%s
        WHERE id=%s RETURNING *""",
        ((reason + (": " + summary if summary else ""))[:700], conversation["id"]),
    )
    await conn.execute(
        """UPDATE agent_turns SET cancel_requested=true,
        status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END
        WHERE conversation_id=%s AND status IN ('queued','running')""",
        (c["id"],),
    )
    await emit(conn, c, "conversation.handoff")
    await system_message(
        conn,
        c,
        FAILURE_MESSAGES.get(reason, FAILURE_MESSAGES["agent_handoff"]),
        f"handoff:{c['owner_epoch']}",
    )
    return c


async def current_turn(conn, turn_id, *, lock=False):
    """Always lock conversation before turn, matching ownership mutations."""
    row = await one(conn, "SELECT conversation_id FROM agent_turns WHERE id=%s", (turn_id,))
    if not row:
        raise ValueError("unknown_turn")
    c = await one(
        conn,
        "SELECT * FROM conversations WHERE id=%s" + (" FOR UPDATE" if lock else ""),
        (row["conversation_id"],),
    )
    t = await one(
        conn,
        "SELECT *,deadline>now() AS within_deadline FROM agent_turns WHERE id=%s"
        + (" FOR UPDATE" if lock else ""),
        (turn_id,),
    )
    if (
        not t
        or t["status"] != "running"
        or t["cancel_requested"]
        or not t["within_deadline"]
        or c["status"] != "bot_active"
        or c["owner_epoch"] != t["owner_epoch"]
    ):
        raise ValueError("stale_turn")
    return t, c


async def save_evidence(
    conn, turn, ref, kind, version, object_id, content_hash, payload, source_id=None
):
    await conn.execute(
        """INSERT INTO agent_evidence(turn_id,ref,kind,version,object_id,source_id,content_hash,payload)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (turn["id"], ref, kind, version, object_id, source_id, content_hash, Jsonb(payload)),
    )
