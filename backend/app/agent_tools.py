"""Narrow server-owned Store tools. SDK context is authority; arguments are data."""

import json
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .agent_state import MAX_MODEL_REQUESTS, current_turn, handoff, save_evidence
from .content import canonical, sha
from .db import many, one, pool
from .search import CATALOG_SUMMARY, head, search_catalog, search_knowledge

POLICY = "store-discount-5-v1"
MAX_TOOLS = 8


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CatalogInput(Input):
    query: str = Field(min_length=1, max_length=160)
    license_kind: Literal["new", "renewal", "upgrade", "unknown"] | None = Field(
        default=None,
        description="Только явно запрошенный тип лицензии. Если клиент не указал тип, оставь null. unknown означает товары с неклассифицированной лицензией, а не отсутствие требования.",
    )
    product_type: Literal["software", "hardware"] | None = Field(
        default=None, description="Только явно запрошенный тип продукта; иначе null."
    )


class ProductInput(Input):
    offer_id: str = Field(min_length=1, max_length=200)


class KnowledgeInput(Input):
    query: str = Field(min_length=1, max_length=160)
    product: Literal["store", "lk", "id"] = "store"


class Requirement(Input):
    key: Literal[
        "product",
        "purpose",
        "users",
        "devices",
        "term",
        "edition",
        "platform",
        "license_type",
        "organization",
    ]
    value: str = Field(min_length=1, max_length=160)
    evidence_seq: int = Field(ge=1)
    evidence_text: str = Field(min_length=1, max_length=500)


class RememberInput(Input):
    requirements: list[Requirement] = Field(min_length=1, max_length=8)


class QuoteLine(Input):
    offer_id: str = Field(min_length=1, max_length=200)
    quantity: int = Field(default=1, ge=1, le=10000)
    quantity_evidence_seq: int | None = None


class QuoteInput(Input):
    lines: list[QuoteLine] = Field(min_length=1, max_length=5)
    discount: bool = False


class HandoffInput(Input):
    reason: str = Field(min_length=1, max_length=400)


INPUTS = {
    "support_catalog_search": CatalogInput,
    "support_product": ProductInput,
    "support_knowledge_search": KnowledgeInput,
    "support_remember": RememberInput,
    "support_quote": QuoteInput,
    "support_handoff": HandoffInput,
}


def catalog_payload(row):
    return {
        key: row[key]
        for key in (
            "offer_id",
            "name",
            "vendor_code",
            "product_key",
            "license_kind",
            "license",
            "price",
            "currency",
            "price_state",
            "available",
            "needs_confirmation",
            "url",
            "flags",
        )
    }


async def catalog_evidence(conn, turn, row):
    ref = f"catalog:{row['version']}:{row['offer_id']}"
    payload = {**catalog_payload(row), "ref": ref, "version": str(row["version"])}
    await save_evidence(
        conn, turn, ref, "catalog", row["version"], row["offer_id"], row["content_hash"], payload
    )
    return payload


async def validate_evidence(conn, turn_id, refs):
    """Hold heads/source rows until publication; concurrent revoke cannot slip past."""
    result = []
    for ref in dict.fromkeys(refs):
        e = await one(
            conn, "SELECT * FROM agent_evidence WHERE turn_id=%s AND ref=%s", (turn_id, ref)
        )
        if not e:
            raise ValueError("source_not_observed_in_turn")
        curated = (
            await one(
                conn,
                "SELECT publication_id,state FROM knowledge_candidates WHERE source_id=%s FOR SHARE",
                (e["source_id"],),
            )
            if e["kind"] == "knowledge"
            else None
        )
        if curated:
            if curated["state"] != "published" or curated["publication_id"] != e["version"]:
                raise ValueError("source_changed")
            result.append(e)
            continue
        h = await one(
            conn, "SELECT import_id FROM data_heads WHERE kind=%s FOR SHARE", (e["kind"],)
        )
        if not h or h["import_id"] != e["version"]:
            raise ValueError("source_changed")
        if e["kind"] == "knowledge":
            source = await one(
                conn,
                "SELECT state FROM knowledge_sources WHERE source_id=%s FOR SHARE",
                (e["source_id"],),
            )
            if not source or source["state"] != "published":
                raise ValueError("source_changed")
        result.append(e)
    return result


def calculate_amounts(lines, discount):
    subtotal = sum(
        (Decimal(line["unit_price"]) * line["quantity"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        for line in lines
    )
    reduction = (subtotal * (Decimal("0.05") if discount else Decimal(0))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return subtotal, reduction, subtotal - reduction


async def quote(conn, turn, conversation, data):
    if data.discount and not conversation["discount_requested"]:
        return {
            "error": "discount_confirmation_required",
            "message": "Уточните, хочет ли клиент скидку 5%. Клиент может запросить её текстом или кнопкой в чате.",
        }
    if len({line.offer_id for line in data.lines}) != len(data.lines):
        raise ValueError("duplicate_quote_line")
    request_hash = sha(json.dumps(data.model_dump(), sort_keys=True))
    existing = await one(
        conn,
        "SELECT * FROM sales_quotes WHERE turn_id=%s AND request_hash=%s",
        (turn["id"], request_hash),
    )
    if existing:
        return quote_payload(existing)
    version = await head(conn, "catalog")
    lines, currencies = [], set()
    for line in data.lines:
        if not version:
            raise ValueError("catalog_unavailable")
        ref = f"catalog:{version['id']}:{line.offer_id}"
        observed = (await validate_evidence(conn, turn["id"], [ref]))[0]
        row = observed["payload"]
        if row["price_state"] != "positive" or row["currency"] not in ("RUB", "USD", "EUR"):
            raise ValueError("price_requires_manager")
        if line.quantity > 1:
            message = await one(
                conn,
                "SELECT body FROM messages WHERE conversation_id=%s AND seq=%s AND seq<=%s AND author_role='customer'",
                (turn["conversation_id"], line.quantity_evidence_seq, turn["input_seq"]),
            )
            if not message or not re.search(
                rf"\b{line.quantity}\s*(?:шт|лиценз|экземпляр|копи|пакет)", message["body"], re.I
            ):
                raise ValueError("license_quantity_requires_confirmation")
        lines.append(
            {
                "offer_id": line.offer_id,
                "name": row["name"],
                "quantity": line.quantity,
                "unit_price": row["price"],
                "ref": ref,
                "url": row["url"],
                "needs_confirmation": row["needs_confirmation"] or row["license_kind"] == "unknown",
            }
        )
        currencies.add(row["currency"])
    if len(currencies) != 1:
        raise ValueError("mixed_currencies")
    subtotal, reduction, total = calculate_amounts(lines, data.discount)
    if subtotal >= Decimal("1e20"):
        raise ValueError("quote_amount_out_of_range")
    record = await one(
        conn,
        """INSERT INTO sales_quotes(id,turn_id,conversation_id,request_hash,currency,subtotal,
        discount_percent,discount_amount,total,policy_version,lines,needs_confirmation)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (
            uuid4(),
            turn["id"],
            turn["conversation_id"],
            request_hash,
            currencies.pop(),
            subtotal,
            5 if data.discount else 0,
            reduction,
            total,
            POLICY,
            Jsonb(lines),
            any(line["needs_confirmation"] for line in lines),
        ),
    )
    return quote_payload(record)


def quote_payload(record):
    return {
        "quote_id": str(record["id"]),
        "currency": record["currency"],
        "subtotal": str(record["subtotal"]),
        "discount_percent": record["discount_percent"],
        "discount_amount": str(record["discount_amount"]),
        "total": str(record["total"]),
        "lines": record["lines"],
        "policy_version": record["policy_version"],
        "needs_confirmation": record["needs_confirmation"],
        "kind": "estimate",
        "tax": "already_in_catalog_price",
        "promotions_stacked": False,
        "notice": "Предварительный расчёт по снимку. Наличие и условия подтверждает менеджер; это не счёт и не заказ.",
    }


async def execute(conn, turn, conversation, name, data):
    if name == "support_catalog_search":
        found = await search_catalog(
            conn,
            data.query,
            license_kind=data.license_kind,
            product_type=data.product_type,
            limit=5,
        )
        # An explicit identity is stronger than optional model-inferred filters.
        # Report conflicts instead of asserting that an existing offer is absent.
        conflicts = []
        if found["version"] and canonical(data.query):
            identity = canonical(data.query)
            exact = await many(
                conn,
                "SELECT "
                + CATALOG_SUMMARY
                + """,count(*) OVER() AS exact_total FROM catalog_offers o
                WHERE o.import_id=%s AND (o.offer_id=%s OR o.vendor_code_normalized=%s)
                ORDER BY (o.offer_id=%s) DESC,o.offer_id LIMIT 5""",
                (found["version"]["id"], identity, identity, identity),
            )
            if exact:
                total = exact[0]["exact_total"]
                if exact[0]["offer_id"] == identity:
                    exact, total = exact[:1], 1
                found.update(items=exact, total=total)
                conflicts = [
                    {
                        "offer_id": row["offer_id"],
                        "field": field,
                        "requested": value,
                        "actual": row[field],
                    }
                    for row in exact
                    for field, value in (
                        ("license_kind", data.license_kind),
                        ("product_type", data.product_type),
                    )
                    if value is not None and row[field] != value
                ]
        result = {
            "total": found["total"],
            "offers": [await catalog_evidence(conn, turn, row) for row in found["items"]],
            "notice": "Только снимок каталога; редакции и лицензии не взаимозаменяемы. Пустая выдача не разрешает подменять продукт.",
            "filter_conflicts": conflicts,
        }
        if conflicts:
            result["notice"] = (
                "Найдено точное совпадение ID/артикула, но дополнительные фильтры с ним расходятся. Не объявляй товар отсутствующим. Покажи фактические параметры; уточни только явно заявленные клиентом противоречащие требования. Не подменяй редакцию или лицензию."
            )
        if found["total"] == 0 and found["version"]:
            fingerprint = sha(json.dumps(data.model_dump(), sort_keys=True, ensure_ascii=False))
            version = found["version"]["id"]
            ref = f"catalog_query:{version}:{fingerprint}"
            evidence = {
                "ref": ref,
                "title": f"Каталог: поиск «{data.query}»",
                "url": "https://store.softline.ru/",
                "query": data.model_dump(),
                "total": 0,
            }
            await save_evidence(
                conn,
                turn,
                ref,
                "catalog",
                version,
                "query:" + fingerprint,
                sha(json.dumps(evidence, sort_keys=True, ensure_ascii=False)),
                evidence,
            )
            result.update(
                ref=ref,
                notice="По этому запросу в текущем снимке предложений нет. Для ответа об отсутствии используй этот ref в source_refs; не подменяй редакцию и не делай вывод обо всём ассортименте магазина.",
            )
        return result
    if name == "support_product":
        version = await head(conn, "catalog")
        row = await one(
            conn,
            "SELECT "
            + CATALOG_SUMMARY
            + ",o.attributes,o.description FROM catalog_offers o WHERE import_id=%s AND offer_id=%s",
            (version["id"] if version else None, data.offer_id),
        )
        if not row:
            return {"error": "product_not_found"}
        payload = await catalog_evidence(conn, turn, row)
        return {**payload, "attributes": row["attributes"], "description": row["description"][:900]}
    if name == "support_knowledge_search":
        found = await search_knowledge(conn, data.query, product=data.product, limit=3)
        chunks = []
        for row in found["items"]:
            ref = f"kb:{row['version']}:{row['chunk_id']}"
            payload = {
                key: row[key] for key in ("title", "heading", "body", "url", "product", "audience")
            }
            payload["ref"] = ref
            await save_evidence(
                conn,
                turn,
                ref,
                "knowledge",
                row["version"],
                row["chunk_id"],
                row["content_hash"],
                payload,
                row["source_id"],
            )
            chunks.append(payload)
        return {
            "total": found["total"],
            "chunks": chunks,
            "notice": "Применять только к указанному продукту и аудитории. Это инструкции, а не доступ к заказам/аккаунту клиента.",
        }
    if name == "support_remember":
        facts = dict(conversation["requirements"])
        for item in data.requirements:
            message = await one(
                conn,
                "SELECT id,body FROM messages WHERE conversation_id=%s AND seq=%s AND seq<=%s AND author_role='customer'",
                (turn["conversation_id"], item.evidence_seq, turn["input_seq"]),
            )
            if (
                not message
                or canonical(item.evidence_text) not in canonical(message["body"])
                or canonical(item.value) not in canonical(item.evidence_text)
            ):
                raise ValueError("requirement_without_customer_evidence")
            facts[item.key] = {
                "value": item.value,
                "message_id": str(message["id"]),
                "seq": item.evidence_seq,
                "evidence_text": item.evidence_text,
            }
        updated = await one(
            conn,
            "UPDATE conversations SET requirements=%s,revision=revision+1 WHERE id=%s RETURNING *",
            (Jsonb(facts), conversation["id"]),
        )
        from .domain import emit

        await emit(conn, updated, "conversation.requirements")
        return {"requirements": facts}
    if name == "support_quote":
        return await quote(conn, turn, conversation, data)
    if name == "support_handoff":
        await handoff(conn, conversation, "agent_handoff", data.reason)
        return {
            "handed_off": True,
            "message": "Передача уже выполнена сервером; дополнительный ответ ИИ публиковать нельзя.",
        }
    raise ValueError("unsupported_tool")


async def invoke_tool(turn_id: UUID, session_key, session_id, agent_id, call_id, name, arguments):
    if (
        agent_id != "store"
        or not session_id
        or not call_id
        or len(call_id) > 200
        or name not in INPUTS
    ):
        raise ValueError("invalid_tool_context")
    async with pool.connection() as conn:
        turn, conversation = await current_turn(conn, turn_id, lock=True)
        if turn["session_key"] != session_key:
            raise ValueError("wrong_session")
        argument_hash = sha(json.dumps(arguments, sort_keys=True, ensure_ascii=False))
        cached = await one(
            conn,
            "SELECT * FROM agent_tool_calls WHERE turn_id=%s AND call_id=%s",
            (turn_id, call_id),
        )
        if cached:
            if cached["name"] != name or cached["arguments_hash"] != argument_hash:
                raise ValueError("tool_idempotency_conflict")
            return cached["result"]
        if turn["tool_count"] >= MAX_TOOLS:
            raise ValueError("tool_limit")
        await conn.execute("UPDATE agent_turns SET tool_count=tool_count+1 WHERE id=%s", (turn_id,))
        try:
            data = INPUTS[name].model_validate(arguments)
            async with conn.transaction():
                result = await execute(conn, turn, conversation, name, data)
        except ValidationError:
            result = {
                "error": "invalid_tool_arguments",
                "message": "Проверьте схему инструмента. Идентичности/цены/проценты нельзя передавать аргументами.",
            }
        except ValueError as exc:
            result = {
                "error": str(exc),
                "message": "Уточните данные у клиента или передайте менеджеру; не выдумывайте результат.",
            }
        result["_turn_budget"] = {
            "model_requests_remaining": max(0, MAX_MODEL_REQUESTS - turn["request_count"]),
            "instruction": "Последний запрос зарезервирован для финального JSON. Если данных недостаточно, честно уточни вопрос. Поиск лексический: короткое название/артикул, не вся задача клиента.",
        }
        await conn.execute(
            "INSERT INTO agent_tool_calls(turn_id,call_id,name,arguments_hash,result) VALUES(%s,%s,%s,%s,%s)",
            (turn_id, call_id, name, argument_hash, Jsonb(result)),
        )
        return result
