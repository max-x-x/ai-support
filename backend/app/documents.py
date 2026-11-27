"""Private, immutable sales documents. Buyer data never enters conversation/model events."""

import asyncio
import json
import re
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .agent_tools import POLICY, calculate_amounts
from .content import sha
from .db import many, one, pool
from .domain import emit
from .pdf_documents import render_document
from .security import client, error, staff

router = APIRouter()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Buyer(Strict):
    name: str = Field(min_length=2, max_length=140)
    inn: str = Field(default="", pattern=r"^(?:[0-9]{10}|[0-9]{12})?$")
    kpp: str = Field(default="", pattern=r"^(?:[0-9]{9})?$")
    address: str = Field(default="", max_length=240)

    @field_validator("name", "address")
    @classmethod
    def text_only(cls, value):
        if re.search(r"[\x00-\x1f\x7f]", value):
            raise ValueError("Уберите управляющие символы")
        return value


class Line(Strict):
    offer_id: str = Field(min_length=1, max_length=200)
    quantity: int = Field(ge=1, le=10000, strict=True)


class Draft(Strict):
    lines: list[Line] = Field(min_length=1, max_length=5)
    buyer: Buyer
    discount: bool = False


class Create(Draft):
    kind: Literal["proposal", "invoice"]
    request_id: UUID
    preview_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    units_confirmed: Literal[True]
    selection_confirmed: Literal[True]
    proposal_id: UUID | None = None
    expected_epoch: int | None = None


async def actor_for(request, mutate=False):
    is_staff = request.url.path.startswith("/api/staff/")
    return await (staff(request, mutate) if is_staff else client(request, mutate)), is_staff


async def conversation_for(conn, cid, actor, is_staff, lock=False):
    c = await one(
        conn, "SELECT * FROM conversations WHERE id=%s" + (" FOR UPDATE" if lock else ""), (cid,)
    )
    if not c or (not is_staff and c["customer_id"] != actor["id"]):
        error(404, "not_found", "Диалог не найден.")
    return c


def fingerprint(snapshot, buyer):
    return sha(
        json.dumps({"snapshot": snapshot, "buyer": buyer}, sort_keys=True, ensure_ascii=False)
    )


async def preview(conn, c, data, is_staff):
    head = await one(conn, "SELECT import_id FROM data_heads WHERE kind='catalog' FOR SHARE")
    if not head:
        error(409, "catalog", "Каталог ещё не загружен.")
    if data.discount and not c["discount_requested"]:
        error(409, "discount", "Сначала клиент должен запросить скидку 5%.")
    if len({line.offer_id for line in data.lines}) != len(data.lines):
        error(422, "duplicate", "Предложение повторяется в списке.")
    lines, currencies = [], set()
    for item in data.lines:
        if not is_staff and not await one(
            conn,
            """SELECT id FROM messages WHERE conversation_id=%s AND author_role='assistant'
            AND presentation->'offers' @> %s
            UNION ALL SELECT id FROM sales_documents WHERE conversation_id=%s AND kind='proposal'
            AND snapshot->'lines' @> %s LIMIT 1""",
            (
                c["id"],
                Jsonb([{"offer_id": item.offer_id}]),
                c["id"],
                Jsonb([{"offer_id": item.offer_id}]),
            ),
        ):
            error(409, "not_offered", "Выберите предложение из карточки своего диалога.")
        row = await one(
            conn,
            "SELECT * FROM catalog_offers WHERE import_id=%s AND offer_id=%s",
            (head["import_id"], item.offer_id),
        )
        if (
            not row
            or row["price_state"] != "positive"
            or row["currency"] not in ("RUB", "USD", "EUR")
        ):
            error(
                409, "price", "У одной из позиций нет подтверждённой цены. Нужна помощь менеджера."
            )
        currencies.add(row["currency"])
        license_label = {
            "new": "Новая лицензия",
            "renewal": "Продление",
            "upgrade": "Обновление",
            "unknown": "Тип лицензии уточняется",
        }[row["license_kind"]]
        for key, label in (
            ("version", "Версия"),
            ("term", "Срок"),
            ("users", "Пользователи в лицензии"),
            ("platform", "Платформа"),
        ):
            values = row["license"].get(key, [])
            license_label += (
                "; " + label + ": " + (", ".join(str(v) for v in values if v) or "уточняется")
            )
        lines.append(
            {
                "offer_id": item.offer_id,
                "name": row["name"],
                "vendor_code": row["vendor_code"],
                "quantity": item.quantity,
                "unit": "шт." if row["product_type"] == "hardware" else "лиц./пакет",
                "license_label": license_label,
                "license": row["license"],
                "unit_price": str(row["price"]),
                "line_total": str(
                    calculate_amounts(
                        [{"unit_price": str(row["price"]), "quantity": item.quantity}], False
                    )[0]
                ),
                "url": row["url"],
                "source_hash": row["content_hash"],
                "needs_confirmation": row["needs_confirmation"],
            }
        )
    if len(currencies) != 1:
        error(409, "currency", "Разные валюты нельзя складывать. Оформите отдельные предложения.")
    subtotal, reduction, total = calculate_amounts(lines, data.discount)
    if subtotal >= Decimal("1e20"):
        error(422, "total", "Сумма превышает допустимый предел.")
    snapshot = {
        "catalog_version": str(head["import_id"]),
        "lines": lines,
        "currency": currencies.pop(),
        "subtotal": str(subtotal),
        "discount_percent": 5 if data.discount else 0,
        "discount_amount": str(reduction),
        "total": str(total),
        "policy_version": POLICY,
        "tax": "unknown",
        "template_version": "softline-demo-v1",
    }
    return snapshot, fingerprint(snapshot, data.buyer.model_dump())


@router.post("/api/staff/conversations/{cid}/documents/preview")
@router.post("/api/client/conversations/{cid}/documents/preview")
@router.post("/api/widget/conversations/{cid}/documents/preview")
async def preview_document(cid: UUID, data: Draft, request: Request):
    actor, is_staff = await actor_for(request, True)
    async with pool.connection() as conn:
        c = await conversation_for(conn, cid, actor, is_staff)
        snapshot, digest = await preview(conn, c, data, is_staff)
        return {"snapshot": snapshot, "preview_hash": digest}


FIELDS = "d.id,d.conversation_id,d.kind,d.proposal_id,d.catalog_version,d.snapshot_hash,d.snapshot,d.buyer,d.pdf_sha256,d.created_at,EXISTS(SELECT 1 FROM document_confirmations a WHERE a.document_id=d.id) AS confirmed"


@router.get("/api/staff/conversations/{cid}/documents")
@router.get("/api/client/conversations/{cid}/documents")
@router.get("/api/widget/conversations/{cid}/documents")
async def list_documents(cid: UUID, request: Request):
    actor, is_staff = await actor_for(request)
    async with pool.connection() as conn:
        await conversation_for(conn, cid, actor, is_staff)
        return await many(
            conn,
            "SELECT "
            + FIELDS
            + " FROM sales_documents d WHERE conversation_id=%s ORDER BY created_at DESC LIMIT 50",
            (cid,),
        )


@router.post("/api/staff/conversations/{cid}/documents")
@router.post("/api/client/conversations/{cid}/documents")
@router.post("/api/widget/conversations/{cid}/documents")
async def create_document(cid: UUID, data: Create, request: Request):
    actor, is_staff = await actor_for(request, True)
    body_hash = sha(
        json.dumps(
            data.model_dump(mode="json", exclude={"request_id", "expected_epoch"}), sort_keys=True
        )
    )
    async with pool.connection() as conn:
        c = await conversation_for(conn, cid, actor, is_staff, True)
        previous = await one(
            conn,
            "SELECT id,request_hash FROM sales_documents WHERE conversation_id=%s AND request_id=%s",
            (cid, data.request_id),
        )
        if previous:
            if previous["request_hash"] != body_hash:
                error(409, "idempotency", "Этот запрос уже использован для другого документа.")
            return {"id": previous["id"], "duplicate": True}
        if is_staff and (
            c["status"] != "manager_active"
            or c["owner_id"] != actor["id"]
            or c["owner_epoch"] != data.expected_epoch
        ):
            error(409, "owner", "Оформление доступно текущему менеджеру диалога.")
        snapshot, digest = await preview(conn, c, data, is_staff)
        if digest != data.preview_hash:
            error(
                409,
                "price_changed",
                "Каталог или условия изменились. Обновите предварительный расчёт и подтвердите его заново.",
            )
        if data.kind == "invoice":
            proposal = await one(
                conn,
                """SELECT d.snapshot_hash FROM sales_documents d JOIN document_confirmations a ON a.document_id=d.id
                WHERE d.id=%s AND d.conversation_id=%s AND d.kind='proposal'""",
                (data.proposal_id, cid),
            )
            if not proposal or proposal["snapshot_hash"] != digest:
                error(
                    409,
                    "confirmation",
                    "Демосчёт доступен только для этих же условий и реквизитов после подтверждения КП клиентом.",
                )
        elif data.proposal_id:
            error(422, "proposal", "Для КП не указывается родительский документ.")
        doc_id = uuid4()
        created = datetime.now(ZoneInfo("Europe/Moscow"))
        pdf = await asyncio.to_thread(
            render_document, doc_id, data.kind, snapshot, data.buyer.model_dump(), created
        )
        await conn.execute(
            """INSERT INTO sales_documents(id,conversation_id,request_id,request_hash,kind,proposal_id,catalog_version,
            snapshot_hash,snapshot,buyer,pdf,pdf_sha256,created_by,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                doc_id,
                cid,
                data.request_id,
                body_hash,
                data.kind,
                data.proposal_id,
                snapshot["catalog_version"],
                digest,
                Jsonb(snapshot),
                Jsonb(data.buyer.model_dump()),
                pdf,
                sha(pdf),
                actor["id"] if is_staff else None,
                created,
            ),
        )
        c = await one(
            conn, "UPDATE conversations SET revision=revision+1 WHERE id=%s RETURNING *", (cid,)
        )
        await emit(conn, c, "document.created", actor["id"] if is_staff else None)
        return {"id": doc_id, "duplicate": False}


async def document_for(conn, doc_id, actor, is_staff):
    row = await one(
        conn,
        "SELECT d.* FROM sales_documents d JOIN conversations c ON c.id=d.conversation_id WHERE d.id=%s AND (%s OR c.customer_id=%s)",
        (doc_id, is_staff, actor["id"]),
    )
    if not row:
        error(404, "document", "Документ не найден.")
    return row


@router.get("/api/staff/documents/{doc_id}/pdf")
@router.get("/api/client/documents/{doc_id}/pdf")
@router.get("/api/widget/documents/{doc_id}/pdf")
async def download(doc_id: UUID, request: Request):
    actor, is_staff = await actor_for(request)
    async with pool.connection() as conn:
        row = await document_for(conn, doc_id, actor, is_staff)
    return Response(
        bytes(row["pdf"]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="softline-{row["kind"]}-{doc_id}.pdf"',
            "Cache-Control": "private, no-store",
        },
    )


class Confirm(Strict):
    selection_confirmed: Literal[True]


@router.post("/api/client/documents/{doc_id}/confirm")
@router.post("/api/widget/documents/{doc_id}/confirm")
async def confirm(doc_id: UUID, data: Confirm, request: Request):
    actor = await client(request, True)
    async with pool.connection() as conn:
        row = await document_for(conn, doc_id, actor, False)
        c = await conversation_for(conn, row["conversation_id"], actor, False, True)
        if row["kind"] != "proposal":
            error(409, "kind", "Подтверждается только КП.")
        draft = Draft(
            lines=[
                Line(offer_id=x["offer_id"], quantity=x["quantity"])
                for x in row["snapshot"]["lines"]
            ],
            buyer=Buyer(**row["buyer"]),
            discount=row["snapshot"]["discount_percent"] == 5,
        )
        # Staff may have selected a SKU not previously shown in an assistant card.
        _snapshot, digest = await preview(conn, c, draft, True)
        if digest != row["snapshot_hash"]:
            error(409, "stale", "Условия изменились. Нужен новый расчёт и КП.")
        await conn.execute(
            "INSERT INTO document_confirmations(document_id,customer_id) VALUES(%s,%s) ON CONFLICT DO NOTHING",
            (doc_id, actor["id"]),
        )
        c = await one(
            conn, "UPDATE conversations SET revision=revision+1 WHERE id=%s RETURNING *", (c["id"],)
        )
        await emit(conn, c, "document.confirmed")
    return {"ok": True}
