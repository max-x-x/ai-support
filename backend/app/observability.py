"""Measurements from committed events, explicit outcomes and content-free traces."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from .db import many, one, pool
from .documents import actor_for, conversation_for
from .domain import emit
from .security import error, staff

router = APIRouter()


def tokens(usage):
    usage = usage if isinstance(usage, dict) else {}
    result = {}
    for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = usage.get(name)
        result[name] = (
            value
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10**12
            else None
        )
    details = usage.get("prompt_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    result["cached_tokens"] = (
        cached
        if isinstance(cached, int) and not isinstance(cached, bool) and 0 <= cached <= 10**12
        else None
    )
    return result


class Outcome(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    outcome: Literal["resolved", "not_resolved"]
    expected_customer_seq: int = Field(ge=1)
    expected_epoch: int | None = None


@router.post("/api/client/conversations/{cid}/outcome")
@router.post("/api/widget/conversations/{cid}/outcome")
@router.post("/api/staff/conversations/{cid}/outcome")
async def record_outcome(cid: UUID, data: Outcome, request: Request):
    actor, is_staff = await actor_for(request, True)
    async with pool.connection() as conn:
        c = await conversation_for(conn, cid, actor, is_staff, True)
        previous = await one(
            conn,
            "SELECT * FROM conversation_outcomes WHERE conversation_id=%s AND request_id=%s",
            (cid, data.request_id),
        )
        if previous:
            if (
                previous["outcome"] != data.outcome
                or previous["customer_seq"] != data.expected_customer_seq
                or previous["actor_id"] != actor["id"]
            ):
                error(409, "idempotency", "Этот запрос уже использован для другой оценки.")
            return {"id": previous["id"], "duplicate": True}
        if is_staff and (
            c["owner_id"] != actor["id"]
            or c["owner_epoch"] != data.expected_epoch
            or c["status"] != "manager_active"
        ):
            error(409, "owner", "Оценка доступна текущему менеджеру диалога.")
        customer = await one(
            conn,
            "SELECT max(seq) AS seq FROM messages WHERE conversation_id=%s AND author_role='customer'",
            (cid,),
        )
        answer = await one(
            conn,
            "SELECT id FROM messages WHERE conversation_id=%s AND seq>%s AND author_role IN ('assistant','manager') ORDER BY seq DESC LIMIT 1",
            (cid, customer["seq"]),
        )
        if customer["seq"] != data.expected_customer_seq or not answer:
            error(409, "outcome_stale", "Дождитесь ответа на последнюю реплику и обновите диалог.")
        row = await one(
            conn,
            """INSERT INTO conversation_outcomes(conversation_id,customer_seq,answer_id,outcome,actor_kind,actor_id,request_id)
            VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (
                cid,
                customer["seq"],
                answer["id"],
                data.outcome,
                "staff" if is_staff else "customer",
                actor["id"],
                data.request_id,
            ),
        )
        c = await one(
            conn, "UPDATE conversations SET revision=revision+1 WHERE id=%s RETURNING *", (cid,)
        )
        await emit(conn, c, "conversation.outcome", actor["id"] if is_staff else None)
        return {**row, "duplicate": False}


async def measurements(conn):
    volume = await one(
        conn,
        """SELECT count(*) FILTER(WHERE author_role='customer') AS customer_messages,
        count(*) FILTER(WHERE author_role='assistant') AS assistant_messages,
        count(*) FILTER(WHERE author_role='manager') AS manager_messages FROM messages""",
    )
    outcomes = await many(
        conn,
        """WITH current AS (
        SELECT DISTINCT ON(o.conversation_id,o.actor_kind) o.* FROM conversation_outcomes o
        WHERE o.customer_seq=(SELECT max(m.seq) FROM messages m WHERE m.conversation_id=o.conversation_id AND m.author_role='customer')
        ORDER BY o.conversation_id,o.actor_kind,o.id DESC)
        SELECT actor_kind,outcome,count(*) AS count FROM current GROUP BY actor_kind,outcome""",
    )
    first = await one(
        conn,
        """WITH starts AS (SELECT conversation_id,min(created_at) AS started FROM messages WHERE author_role='customer' GROUP BY conversation_id),
        replies AS (SELECT s.conversation_id,s.started,min(m.created_at) AS answered FROM starts s LEFT JOIN messages m
        ON m.conversation_id=s.conversation_id AND m.author_role IN ('assistant','manager') AND m.created_at>=s.started GROUP BY s.conversation_id,s.started)
        SELECT count(*) FILTER(WHERE answered IS NOT NULL) AS measured,count(*) FILTER(WHERE answered IS NULL) AS waiting,
        percentile_cont(0.5) WITHIN GROUP(ORDER BY extract(epoch FROM answered-started)) AS p50_seconds,
        percentile_cont(0.95) WITHIN GROUP(ORDER BY extract(epoch FROM answered-started)) AS p95_seconds FROM replies""",
    )
    latency = await many(
        conn,
        """SELECT coalesce(p.mode,'unmetered') AS mode,count(*) AS measured,
        percentile_cont(0.5) WITHIN GROUP(ORDER BY extract(epoch FROM o.created_at-i.created_at)) AS p50_seconds,
        percentile_cont(0.95) WITHIN GROUP(ORDER BY extract(epoch FROM o.created_at-i.created_at)) AS p95_seconds
        FROM agent_turns t JOIN messages i ON i.id=t.input_message_id JOIN messages o ON o.id=t.output_message_id
        LEFT JOIN LATERAL (SELECT mode FROM provider_requests WHERE turn_id=t.id ORDER BY started_at LIMIT 1) p ON true
        WHERE t.status='completed' GROUP BY p.mode""",
    )
    handoffs = await many(
        conn,
        "SELECT coalesce(handoff_reason,'manual') AS reason,count(*) AS conversations FROM conversations WHERE handoff_reason IS NOT NULL GROUP BY handoff_reason ORDER BY count(*) DESC",
    )
    errors = await many(
        conn,
        "SELECT coalesce(error_code,status) AS code,count(*) AS count FROM agent_turns WHERE status IN ('failed','cancelled') GROUP BY 1 ORDER BY count(*) DESC",
    )
    tools = await many(
        conn,
        "SELECT name,count(*) AS calls FROM agent_tool_calls GROUP BY name ORDER BY count(*) DESC",
    )
    sources = await many(
        conn,
        "SELECT kind,count(*) AS evidence_records,count(DISTINCT version) AS versions FROM agent_evidence GROUP BY kind",
    )
    health = await one(
        conn,
        """SELECT
        (SELECT max(last_seen) FROM worker_heartbeats WHERE name='outbox') AS worker_last_seen,
        (SELECT count(*) FROM outbox WHERE state='pending') AS pending_deliveries,
        (SELECT count(*) FROM outbox WHERE state='failed') AS failed_deliveries,
        (SELECT count(*) FROM agent_turns WHERE status IN ('queued','running')) AS pending_turns,
        (SELECT count(*) FROM update_jobs WHERE status IN ('queued','fetching','importing')) AS pending_updates""",
    )
    models = await many(
        conn,
        """SELECT mode,model,count(*) AS requests,
        count(*) FILTER(WHERE status<>'completed') AS non_completed,
        sum(cost_rub)::text AS confirmed_cost_rub,count(*) FILTER(WHERE cost_rub IS NULL) AS unknown_cost,
        percentile_cont(0.5) WITHIN GROUP(ORDER BY extract(epoch FROM finished_at-started_at)) AS p50_seconds,
        count(first_content_at) AS first_content_samples,
        percentile_cont(0.5) WITHIN GROUP(ORDER BY extract(epoch FROM first_content_at-started_at)) AS first_content_p50_seconds
        FROM provider_requests GROUP BY mode,model""",
    )
    usage_rows = await many(conn, "SELECT mode,model,usage FROM provider_requests")
    for m in models:
        same = [
            tokens(r["usage"])
            for r in usage_rows
            if r["mode"] == m["mode"] and r["model"] == m["model"]
        ]
        m["tokens"] = {
            k: {
                "known": sum(r[k] for r in same if r[k] is not None),
                "missing_requests": sum(r[k] is None for r in same),
            }
            for k in ("prompt_tokens", "completion_tokens", "total_tokens", "cached_tokens")
        }
    recent = await many(
        conn,
        "SELECT id,conversation_id,status,error_code,created_at FROM agent_turns ORDER BY created_at DESC LIMIT 15",
    )
    return {
        "volume": volume,
        "outcomes": outcomes,
        "first_reply": first,
        "complete_reply": latency,
        "handoffs": handoffs,
        "errors": errors,
        "tools": tools,
        "sources": sources,
        "health": health,
        "models": models,
        "recent_turns": recent,
        "as_of": datetime.now(UTC),
    }


@router.get("/api/staff/conversations/{cid}/trace")
async def trace(cid: UUID, request: Request):
    actor = await staff(request)
    async with pool.connection() as conn:
        await conversation_for(conn, cid, actor, True)
        turns = await many(
            conn,
            """SELECT id,input_seq,owner_epoch,status,error_code,created_at,started_at,finished_at,tool_count,request_count
            FROM agent_turns WHERE conversation_id=%s ORDER BY created_at DESC LIMIT 20""",
            (cid,),
        )
        for t in turns:
            t["tools"] = await many(
                conn,
                "SELECT name,call_id,created_at FROM agent_tool_calls WHERE turn_id=%s ORDER BY created_at",
                (t["id"],),
            )
            t["sources"] = await many(
                conn,
                "SELECT ref,kind,version,object_id,source_id FROM agent_evidence WHERE turn_id=%s",
                (t["id"],),
            )
            t["requests"] = await many(
                conn,
                "SELECT id,mode,model,status,cost_rub::text,started_at,first_content_at,finished_at,usage FROM provider_requests WHERE turn_id=%s ORDER BY started_at",
                (t["id"],),
            )
            for r in t["requests"]:
                r["usage"] = tokens(r["usage"])
        return {"conversation_id": cid, "turns": turns}
