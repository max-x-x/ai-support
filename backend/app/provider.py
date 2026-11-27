"""Metered Polza transport in the same codebase; never runs an agent loop.

Only this service has provider egress/key. The app/Gateway hold no Polza key.
"""

import asyncio
import contextlib
import json
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from psycopg.types.json import Jsonb

from .agent_api import internal_auth
from .agent_state import MAX_MODEL_REQUESTS, current_turn
from .agent_tools import INPUTS
from .db import one, pool

MODEL = "openai/gpt-6-luna-pro"
MAX_BODY = 65536
RESERVE = Decimal("7.00000000")
MAX_CALLS_PER_TURN = MAX_MODEL_REQUESTS


def text_of(content):
    return (
        content
        if isinstance(content, str)
        else "\n".join(p.get("text", "") for p in (content or []) if p.get("type") == "text")
    )


def envelope_of(messages):
    for index in range(len(messages) - 1, -1, -1):
        item = messages[index]
        if item.get("role") != "user":
            continue
        text = text_of(item.get("content"))
        marker = '{"kind": "support-turn/v1"'
        start = text.find(marker)
        if start >= 0:
            with contextlib.suppress(ValueError):
                envelope, _ = json.JSONDecoder().raw_decode(text[start:])
                if envelope.get("kind") == "support-turn/v1":
                    return index, envelope
    raise ValueError("missing_server_turn_envelope")


def validate_request(body, size):
    if size > MAX_BODY or body.get("model") != MODEL or body.get("stream") is not True:
        raise ValueError("provider_contract")
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 100:
        raise ValueError("message_limit")
    for msg in messages:
        if msg.get("role") not in ("system", "developer", "user", "assistant", "tool"):
            raise ValueError("unsupported_role")
        content = msg.get("content")
        if (
            content is not None
            and not isinstance(content, str)
            and (
                not isinstance(content, list)
                or any(
                    p.get("type") != "text" or not isinstance(p.get("text"), str) for p in content
                )
            )
        ):
            raise ValueError("text_only")
    tools = body.get("tools", [])
    if any(
        t.get("type") != "function" or t.get("function", {}).get("name") not in INPUTS
        for t in tools
    ):
        raise ValueError("unexpected_tool")
    envelope_of(messages)
    output = {
        "model": MODEL,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": 4096,
        "provider": {
            "only": ["openai"],
            "allow_fallbacks": False,
            "max_price": {"prompt": 50, "completion": 250},
        },
    }
    if tools:
        output.update(tools=tools, tool_choice="auto", parallel_tool_calls=False)
    return output


def apply_call_budget(body, request_count):
    # Reserve the last model request for a final answer, not an unusable fifth tool result.
    if body.get("tools") and request_count >= MAX_CALLS_PER_TURN:
        body["tool_choice"] = "none"
    return body


async def reserve(envelope, size):
    async with pool.connection() as conn:
        turn, _ = await current_turn(conn, envelope["turn_id"], lock=True)
        if envelope.get("turn_nonce") != turn["nonce"]:
            raise ValueError("wrong_turn_nonce")
        control = await one(conn, "SELECT enabled,mode FROM agent_control WHERE id=true")
        if not control["enabled"] or turn["request_count"] >= MAX_CALLS_PER_TURN:
            raise ValueError("agent_or_turn_limit")
        permit = await one(
            conn,
            "SELECT * FROM agent_permits WHERE NOT closed AND expires_at>now() AND mode=%s FOR UPDATE",
            (control["mode"],),
        )
        if not permit:
            raise ValueError("permit_closed")
        spent = await one(
            conn,
            "SELECT count(*) AS requests,coalesce(sum(coalesce(cost_rub,reserve_rub)),0) AS accounted FROM provider_requests WHERE permit_id=%s",
            (permit["id"],),
        )
        reservation = RESERVE if control["mode"] == "polza" else Decimal(0)
        if (
            spent["requests"] >= permit["max_requests"]
            or spent["accounted"] + reservation > permit["cap_rub"]
        ):
            raise ValueError("budget_exhausted")
        rid = uuid4()
        await conn.execute(
            "INSERT INTO provider_requests(id,turn_id,permit_id,mode,reserve_rub,input_bytes) VALUES(%s,%s,%s,%s,%s,%s)",
            (rid, turn["id"], permit["id"], control["mode"], reservation, size),
        )
        await conn.execute(
            "UPDATE agent_turns SET request_count=request_count+1 WHERE id=%s", (turn["id"],)
        )
        return rid, control["mode"]


async def settle(request_id, status, usage=None, provider_request_id=None, mode="polza"):
    usage = usage or {}
    cost = Decimal(0) if mode == "fixture" else None
    if mode == "polza" and status == "completed" and "cost_rub" in usage:
        with contextlib.suppress(InvalidOperation, ValueError, TypeError):
            candidate = Decimal(str(usage["cost_rub"]))
            if candidate.is_finite() and candidate >= 0:
                cost = candidate
    async with pool.connection() as conn:
        await conn.execute(
            """UPDATE provider_requests SET status=%s,cost_rub=%s,usage=%s,provider_request_id=%s,finished_at=now()
            WHERE id=%s""",
            (status, cost, Jsonb(usage), provider_request_id, request_id),
        )
        if cost is not None and cost > RESERVE:
            await conn.execute(
                "UPDATE agent_permits SET closed=true WHERE id=(SELECT permit_id FROM provider_requests WHERE id=%s)",
                (request_id,),
            )
            await conn.execute(
                "UPDATE agent_control SET enabled=false,revision=revision+1 WHERE id=true"
            )


def frame(data):
    return (
        "data: "
        + (data if isinstance(data, str) else json.dumps(data, ensure_ascii=False))
        + "\n\n"
    )


def fixture_result(body):
    """Explicit offline test fixture, labelled as such in the application."""
    index, envelope = envelope_of(body["messages"])
    user = next(
        (m["body"] for m in reversed(envelope["history_delta"]) if m["author_role"] == "customer"),
        "",
    )
    results = []
    for msg in body["messages"][index + 1 :]:
        if msg.get("role") == "tool":
            with contextlib.suppress(ValueError):
                results.append(json.loads(text_of(msg.get("content"))))
    answer = {
        "kind": "clarify",
        "text": "Это проверочный сценарий без модели. Уточните продукт.",
        "source_refs": [],
        "offer_ids": [],
        "quote_id": None,
    }
    tool = None
    if "PHASE3_QUOTE" in user:
        if not results:
            tool = ("support_product", {"offer_id": "19574"})
        elif len(results) == 1:
            tool = (
                "support_quote",
                {"lines": [{"offer_id": "19574", "quantity": 1}], "discount": True},
            )
        else:
            answer.update(
                kind="answer",
                text="Подготовлен предварительный расчёт по выбранной лицензии.",
                source_refs=[results[0]["ref"]],
                offer_ids=["19574"],
                quote_id=results[-1].get("quote_id"),
            )
    elif "PHASE3_SEARCH" in user:
        if not results:
            tool = ("support_catalog_search", {"query": "MDaemon Standard"})
        else:
            answer.update(
                kind="answer",
                text="В снимке эта редакция не найдена. Уточните точное название или артикул.",
                source_refs=[results[-1]["ref"]],
            )
    elif "PHASE3_KB" in user:
        if not results:
            tool = ("support_knowledge_search", {"query": "скидка", "product": "store"})
        else:
            answer.update(
                kind="answer",
                text="В Store есть несколько вариантов получения скидки; условия приведены в источнике.",
                source_refs=[results[-1]["chunks"][0]["ref"]],
            )
    elif "PHASE3_LIMIT" in user:
        if body.get("tool_choice") == "none":
            answer["text"] = "Лимит поиска достигнут. Уточните название продукта."
        else:
            tool = ("support_catalog_search", {"query": "synthetic-absent-product"})
    elif "PHASE3_HANDOFF" in user:
        tool = (
            "support_handoff",
            {"reason": "Клиенту нужна проверка реального заказа менеджером."},
        )
    elif "PHASE3_RECALL" in user:
        markers = [
            m["body"]
            for m in envelope["history_delta"]
            if m["author_role"] == "manager" and "MARKER_HUMAN" in m["body"]
        ]
        answer["text"] = "Учтено сообщение менеджера: " + (
            markers[-1] if markers else "история уже синхронизирована"
        )
    if tool:
        return (
            {
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_" + uuid4().hex,
                        "type": "function",
                        "function": {
                            "name": tool[0],
                            "arguments": json.dumps(tool[1], ensure_ascii=False),
                        },
                    }
                ]
            },
            "tool_calls",
            user,
        )
    return {"content": json.dumps(answer, ensure_ascii=False)}, "stop", user


async def fixture_stream(body, request_id):
    delta, reason, user = fixture_result(body)
    if "PHASE3_SLOW" in user:
        await asyncio.sleep(10)
    usage = {
        "prompt_tokens": 100,
        "completion_tokens": 25,
        "total_tokens": 125,
        "cost_rub": "0",
        "fixture": True,
    }
    if delta.get("content"):
        await first_content(request_id)
    yield frame(
        {
            "id": str(request_id),
            "model": MODEL,
            "choices": [
                {"index": 0, "delta": {"role": "assistant", **delta}, "finish_reason": None}
            ],
        }
    )
    yield frame(
        {
            "id": str(request_id),
            "model": MODEL,
            "choices": [{"index": 0, "delta": {}, "finish_reason": reason}],
        }
    )
    yield frame({"id": str(request_id), "model": MODEL, "choices": [], "usage": usage})
    await settle(request_id, "completed", usage, str(request_id), "fixture")
    yield frame("[DONE]")


async def first_content(request_id):
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE provider_requests SET first_content_at=now() WHERE id=%s AND first_content_at IS NULL",
            (request_id,),
        )


def public_usage(raw):
    """Keep billing counters, never arbitrary nested provider text/reasoning."""
    if not isinstance(raw, dict):
        return {}

    def counter(value):
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10**12

    result = {
        k: raw[k]
        for k in ("prompt_tokens", "completion_tokens", "total_tokens")
        if counter(raw.get(k))
    }
    for name, keys in (
        ("prompt_tokens_details", ("cached_tokens",)),
        (
            "completion_tokens_details",
            ("reasoning_tokens", "accepted_prediction_tokens", "rejected_prediction_tokens"),
        ),
    ):
        details = raw.get(name)
        if isinstance(details, dict):
            result[name] = {k: details[k] for k in keys if counter(details.get(k))}
    if "cost_rub" in raw:
        with contextlib.suppress(InvalidOperation, ValueError, TypeError):
            cost = Decimal(str(raw["cost_rub"]))
            if cost.is_finite() and 0 <= cost <= 10**8:
                result["cost_rub"] = str(cost)
    return result


def public_frame(data):
    """Only chat text/tool protocol reaches Gateway; hidden reasoning is discarded."""
    result = {k: data[k] for k in ("id", "object", "created", "model") if k in data}
    result["choices"] = []
    for choice in data.get("choices", []):
        item = {k: choice[k] for k in ("index", "finish_reason") if k in choice}
        item["delta"] = {
            k: v
            for k, v in choice.get("delta", {}).items()
            if k in ("role", "content", "tool_calls", "refusal")
        }
        result["choices"].append(item)
    if "usage" in data:
        result["usage"] = public_usage(data["usage"])
    return result


async def live_stream(body, request_id):
    status, usage, remote_id = "interrupted_unknown_cost", {}, None
    done, invalid = False, False
    saw_content = False
    try:
        key = Path("/run/secrets/polza_key").read_text().strip()
        if not key:
            raise ValueError("provider_key_missing")
        async with (
            httpx.AsyncClient(
                timeout=httpx.Timeout(90, connect=10), follow_redirects=False
            ) as client,
            client.stream(
                "POST",
                "https://polza.ai/api/v1/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json=body,
            ) as response,
        ):
            if response.status_code != 200:
                raise ValueError("provider_http_" + str(response.status_code))
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                value = line[5:].strip()
                if value == "[DONE]":
                    done = True
                    continue
                if len(value) > MAX_BODY:
                    raise ValueError("provider_frame_too_large")
                data = json.loads(value)
                if not saw_content and any(
                    choice.get("delta", {}).get("content") for choice in data.get("choices", [])
                ):
                    await first_content(request_id)
                    saw_content = True
                if data.get("id"):
                    remote_id = str(data["id"])[:200]
                if data.get("model") and data["model"] != MODEL:
                    invalid = True
                if data.get("error"):
                    raise ValueError("provider_stream_error")
                if data.get("usage"):
                    usage = public_usage(data["usage"])
                yield frame(public_frame(data))
        if not done or invalid:
            raise ValueError("provider_incomplete_or_wrong_model")
        status = "completed"
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 — don't forward provider bodies/headers/secrets
        yield frame(
            {"error": {"message": "Provider request could not complete; manager fallback required"}}
        )
    finally:
        await asyncio.shield(settle(request_id, status, usage, remote_id))
    if status == "completed":
        yield frame("[DONE]")


@asynccontextmanager
async def lifespan(app):
    await pool.open(wait=True)
    try:
        yield
    finally:
        await pool.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
async def health():
    return {"ok": True}


@app.post("/v1/chat/completions")
async def completions(request: Request):
    internal_auth(request, "SUPPORT_PROVIDER_TOKEN")
    raw = bytearray()
    async for piece in request.stream():
        raw.extend(piece)
        if len(raw) > MAX_BODY:
            raise HTTPException(413, "Provider request exceeds bounded context")
    try:
        body = validate_request(json.loads(raw), len(raw))
        _, envelope = envelope_of(body["messages"])
        request_id, mode = await reserve(envelope, len(raw))
        async with pool.connection() as conn:
            turn = await one(
                conn, "SELECT request_count FROM agent_turns WHERE id=%s", (envelope["turn_id"],)
            )
        body = apply_call_budget(body, turn["request_count"])
    except (ValueError, KeyError):
        return JSONResponse(
            {"error": {"message": "Store turn, budget or request contract rejected"}},
            status_code=403,
        )
    stream = (
        fixture_stream(body, request_id) if mode == "fixture" else live_stream(body, request_id)
    )
    return StreamingResponse(
        stream, media_type="text/event-stream", headers={"Cache-Control": "no-store"}
    )
