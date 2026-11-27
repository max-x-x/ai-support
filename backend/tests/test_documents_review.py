import asyncio
from io import BytesIO
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb
from pypdf import PdfReader

from app.agent_tools import validate_evidence
from app.content import sha
from app.db import one, pool
from app.pdf_documents import render_document
from tests.test_catalog_knowledge import knowledge, run_import, xml

BUYER = {
    "name": "ООО «Синтетический получатель»",
    "inn": "0000000000",
    "kpp": "000000000",
    "address": "Демо адрес, 1",
}


async def setup(browsers, stage, price="12345.67"):
    admin, _ = await browsers("admin")
    manager, ms = await browsers("one")
    customer, cs = await browsers()
    other, _ = await browsers()
    stage("catalog", xml(price))
    await run_import(admin, "catalog")
    cid = cs["conversation"]["id"]
    await customer.post(
        f"/api/client/conversations/{cid}/messages",
        json={"text": "Нужны две лицензии для команды", "external_id": str(uuid4())},
    )
    claimed = await manager.post(
        f"/api/staff/conversations/{cid}/claim", json={"expected_epoch": 0}
    )
    assert claimed.status_code == 200
    return admin, manager, customer, other, cid, claimed.json()["owner_epoch"], ms


async def draft(manager, cid, discount=False, offer="101", quantity=2):
    body = {
        "lines": [{"offer_id": offer, "quantity": quantity}],
        "buyer": BUYER,
        "discount": discount,
    }
    r = await manager.post(f"/api/staff/conversations/{cid}/documents/preview", json=body)
    assert r.status_code == 200, r.text
    return body, r.json()


def create_body(body, preview, epoch, **more):
    return {
        **body,
        "kind": "proposal",
        "request_id": str(uuid4()),
        "preview_hash": preview["preview_hash"],
        "units_confirmed": True,
        "selection_confirmed": True,
        "expected_epoch": epoch,
        **more,
    }


async def test_documents_pdf_consent_idempotency_privacy_and_permissions(browsers, stage):
    admin, m, c, other, cid, epoch, _ = await setup(browsers, stage)
    await c.post(f"/api/client/conversations/{cid}/discount", json={})
    body, p = await draft(m, cid, True)
    assert p["snapshot"]["total"] == "23456.77" and p["snapshot"]["discount_amount"] == "1234.57"
    assert p["snapshot"]["tax"] == "unknown"
    request = create_body(body, p, epoch)
    path = f"/api/staff/conversations/{cid}/documents"
    replies = await asyncio.gather(m.post(path, json=request), m.post(path, json=request))
    assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
    docid = replies[0].json()["id"]
    assert replies[1].json()["id"] == docid
    assert (
        await m.post(path, json={**request, "buyer": {**BUYER, "name": "Другой клиент"}})
    ).status_code == 409
    assert (await other.get(f"/api/client/documents/{docid}/pdf")).status_code == 404
    response = await c.get(f"/api/client/documents/{docid}/pdf")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert "no-store" in response.headers["cache-control"]
    text = "\n".join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages)
    for fragment in (
        "Коммерческое предложение",
        "23 456,77",
        "1 234,57",
        "Уточняется",
        "НЕ ДЛЯ ОПЛАТЫ",
        BUYER["name"],
    ):
        assert fragment in text
    invoice = create_body(body, p, epoch, kind="invoice", proposal_id=docid)
    assert (await m.post(path, json=invoice)).status_code == 409
    assert (
        await other.post(
            f"/api/client/documents/{docid}/confirm", json={"selection_confirmed": True}
        )
    ).status_code == 404
    assert (
        await c.post(f"/api/client/documents/{docid}/confirm", json={"selection_confirmed": True})
    ).status_code == 200
    # Customer can act on the exact staff-prepared proposal, without a model card.
    customer_preview = await c.post(f"/api/client/conversations/{cid}/documents/preview", json=body)
    assert customer_preview.status_code == 200
    response = await c.post(f"/api/client/conversations/{cid}/documents", json=invoice)
    assert response.status_code == 200, response.text
    second = (await c.get(f"/api/client/documents/{response.json()['id']}/pdf")).content
    assert "Демонстрационный счёт" in PdfReader(BytesIO(second)).pages[0].extract_text()
    async with pool.connection() as conn:
        assert (await one(conn, "SELECT count(*) n FROM sales_documents"))["n"] == 2
        for table, column in (
            ("messages", "body"),
            ("outbox", "payload"),
            ("audit_events", "metadata"),
        ):
            dump = await one(conn, f"SELECT string_agg({column}::text,' ') AS v FROM {table}")
            assert BUYER["name"] not in (dump["v"] or "") and BUYER["inn"] not in (dump["v"] or "")
        assert (await one(conn, "SELECT count(*) n FROM provider_requests"))["n"] == 0
    assert (await admin.get(path)).status_code == 200


async def test_catalog_change_unknown_price_and_invalid_inputs_block_documents(browsers, stage):
    admin, m, c, other, cid, epoch, _ = await setup(browsers, stage)
    body, p = await draft(m, cid)
    path = f"/api/staff/conversations/{cid}/documents"
    assert (
        await m.post(path, json={**create_body(body, p, epoch), "units_confirmed": False})
    ).status_code == 422
    assert (
        await m.post(path, json={**create_body(body, p, epoch), "discount_percent": 50})
    ).status_code == 422
    assert (await admin.post(path, json=create_body(body, p, epoch))).status_code == 409
    assert (
        await c.post(f"/api/client/conversations/{cid}/documents/preview", json=body)
    ).status_code == 409
    for lines in (
        [{"offer_id": "103", "quantity": 1}],
        [{"offer_id": "101", "quantity": 0}],
        [{"offer_id": "101", "quantity": 2.5}],
        [{"offer_id": "101", "quantity": 1}] * 2,
    ):
        assert (await m.post(path + "/preview", json={**body, "lines": lines})).status_code in (
            409,
            422,
        )
    stage("catalog", xml("20000"))
    await run_import(admin, "catalog")
    assert (await m.post(path, json=create_body(body, p, epoch))).status_code == 409
    assert (await other.get(f"/api/client/conversations/{cid}/documents")).status_code == 404


async def test_invoice_rejects_changed_conditions_and_mixed_currency(browsers, stage):
    admin, m, c, _, cid, epoch, _ = await setup(browsers, stage)
    body, p = await draft(m, cid)
    request = create_body(body, p, epoch)
    docid = (await m.post(f"/api/staff/conversations/{cid}/documents", json=request)).json()["id"]
    await c.post(f"/api/client/documents/{docid}/confirm", json={"selection_confirmed": True})
    changed = {**body, "lines": [{"offer_id": "101", "quantity": 3}]}
    new = (await m.post(f"/api/staff/conversations/{cid}/documents/preview", json=changed)).json()
    assert (
        await m.post(
            f"/api/staff/conversations/{cid}/documents",
            json=create_body(changed, new, epoch, kind="invoice", proposal_id=docid),
        )
    ).status_code == 409
    stage(
        "catalog",
        xml().replace(b"<currencyId>RUB</currencyId>", b"<currencyId>USD</currencyId>", 1),
    )
    await run_import(admin, "catalog")
    assert (
        await c.post(f"/api/client/documents/{docid}/confirm", json={"selection_confirmed": True})
    ).status_code == 409
    assert (
        await m.post(
            f"/api/staff/conversations/{cid}/documents/preview",
            json={
                **body,
                "lines": [{"offer_id": "101", "quantity": 1}, {"offer_id": "102", "quantity": 1}],
            },
        )
    ).status_code == 409


async def test_pdf_failure_rolls_back_and_precise_unit_price(browsers, stage, monkeypatch):
    _, m, _, _, cid, epoch, _ = await setup(browsers, stage, "123.4567")
    body, p = await draft(m, cid, quantity=3)
    assert p["snapshot"]["subtotal"] == "370.37"
    request = create_body(body, p, epoch)
    import app.documents as docs

    def broken(*args):
        raise RuntimeError("synthetic rendering failure")

    monkeypatch.setattr(docs, "render_document", broken)
    with pytest.raises(RuntimeError):
        await m.post(f"/api/staff/conversations/{cid}/documents", json=request)
    async with pool.connection() as conn:
        assert (await one(conn, "SELECT count(*) n FROM sales_documents"))["n"] == 0
    monkeypatch.setattr(docs, "render_document", render_document)
    r = await m.post(f"/api/staff/conversations/{cid}/documents", json=request)
    assert r.status_code == 200, r.text
    pdf = (await m.get(f"/api/staff/documents/{r.json()['id']}/pdf")).content
    text = PdfReader(BytesIO(pdf)).pages[0].extract_text()
    assert "123,4567" in text and "370,37" in text


async def candidate(browsers):
    a, _ = await browsers("admin")
    m, _ = await browsers("one")
    c, cs = await browsers()
    cid = cs["conversation"]["id"]
    await c.post(
        f"/api/client/conversations/{cid}/messages",
        json={
            "text": "Как настроить синтетический маркер Модераторий?",
            "external_id": str(uuid4()),
        },
    )
    state = (
        await m.post(f"/api/staff/conversations/{cid}/claim", json={"expected_epoch": 0})
    ).json()
    request = {
        "text": "Откройте раздел Модераторий и проверьте параметры. Контакт test@example.invalid, телефон +7 999 123-45-67.",
        "external_id": str(uuid4()),
        "expected_epoch": state["owner_epoch"],
    }
    for _ in range(2):
        assert (
            await m.post(f"/api/staff/conversations/{cid}/messages", json=request)
        ).status_code == 200
    rows = (await a.get("/api/staff/knowledge/review")).json()
    assert len(rows) == 1
    return a, m, c, rows[0]


async def test_review_redaction_roles_publication_versions_and_revocation(browsers, stage):
    a, m, c, row = await candidate(browsers)
    base = "/api/staff/knowledge/review/" + row["id"]
    assert "test@example.invalid" not in row["answer"] and "123-45-67" not in row["answer"]
    search = "/api/staff/knowledge/search?q=Модераторий"
    assert not (await a.get(search)).json()["items"]
    assert (await c.get("/api/knowledge/articles/" + row["id"])).status_code == 404
    decision = {
        "expected_revision": row["revision"],
        "privacy_reviewed": True,
        "general_knowledge": True,
    }
    assert (await m.post(base + "/publish", json=decision)).status_code == 403
    assert (await a.post(base + "/publish", json=decision)).status_code == 422
    edit = {
        "expected_revision": row["revision"],
        "question": row["question"],
        "answer": "Откройте раздел Модераторий и проверьте настройки профиля. Доступные параметры зависят от роли пользователя.",
        "product": "store",
        "audience": "buyer",
    }
    row = (await m.post(base + "/edit", json=edit)).json()
    assert (await m.post(base + "/edit", json=edit)).status_code == 409
    decision["expected_revision"] = row["revision"]
    assert (
        await a.post(base + "/publish", json={**decision, "privacy_reviewed": False})
    ).status_code == 409
    response = await a.post(base + "/publish", json=decision)
    assert response.status_code == 200, response.text
    published = response.json()
    imports = (await a.get("/api/staff/imports")).json()
    assert all(not run["source_key"].startswith("curated:") for run in imports["runs"])
    results = (await a.get(search)).json()["items"]
    assert results and results[0]["version"] == published["publication_id"]
    assert (await c.get("/api/knowledge/articles/" + row["id"])).status_code == 200
    # External KB refresh and activation cannot erase approved Q&A.
    stage("knowledge", knowledge())
    await run_import(a, "knowledge")
    assert (await a.get(search)).json()["items"]
    assert (
        await a.post(f"/api/staff/imports/runs/{published['publication_id']}/activate", json={})
    ).status_code == 409
    assert (
        await a.post(
            f"/api/staff/knowledge/sources/{published['source_id']}/state",
            json={"state": "published"},
        )
    ).status_code == 409
    response = await a.post(base + "/revoke", json={"expected_revision": published["revision"]})
    assert response.status_code == 200
    assert not (await a.get(search)).json()["items"]
    assert (await c.get("/api/knowledge/articles/" + row["id"])).status_code == 404
    assert len((await a.get(base + "/history")).json()) == 4


async def test_review_cannot_publish_contacts_or_individual_prices(browsers):
    a, m, _, row = await candidate(browsers)
    base = "/api/staff/knowledge/review/" + row["id"]
    for answer in (
        "Лицензия стоит 2000 руб. для всех клиентов магазина.",
        "Пишите на help@example.invalid для получения инструкции.",
        "Для вас согласованы индивидуальные условия поставки.",
    ):
        row = (
            await m.post(
                base + "/edit",
                json={
                    "expected_revision": row["revision"],
                    "question": row["question"],
                    "answer": answer,
                    "product": "store",
                    "audience": "buyer",
                },
            )
        ).json()
        assert (
            await a.post(
                base + "/publish",
                json={
                    "expected_revision": row["revision"],
                    "privacy_reviewed": True,
                    "general_knowledge": True,
                },
            )
        ).status_code == 422


async def test_curated_evidence_is_rechecked_before_agent_delivery(browsers):
    a, m, _c, row = await candidate(browsers)
    base = "/api/staff/knowledge/review/" + row["id"]
    row = (
        await m.post(
            base + "/edit",
            json={
                "expected_revision": row["revision"],
                "question": row["question"],
                "answer": "Модераторий доступен через меню управления профилем. Проверьте права в своей организации.",
                "product": "store",
                "audience": "buyer",
            },
        )
    ).json()
    row = (
        await a.post(
            base + "/publish",
            json={
                "expected_revision": row["revision"],
                "privacy_reviewed": True,
                "general_knowledge": True,
            },
        )
    ).json()
    async with pool.connection() as conn:
        mid = await one(
            conn,
            "SELECT * FROM messages WHERE conversation_id=%s AND author_role='customer' LIMIT 1",
            (row["conversation_id"],),
        )
        turn = uuid4()
        await conn.execute(
            "INSERT INTO agent_turns(id,conversation_id,input_message_id,input_seq,owner_epoch,session_key,nonce) VALUES(%s,%s,%s,1,1,'synthetic','synthetic')",
            (turn, row["conversation_id"], mid["id"]),
        )
        await conn.execute(
            "INSERT INTO agent_evidence(turn_id,ref,kind,version,object_id,source_id,content_hash,payload) VALUES(%s,'kb:synthetic','knowledge',%s,'chunk',%s,%s,%s)",
            (turn, row["publication_id"], row["source_id"], sha("synthetic"), Jsonb({})),
        )
        assert await validate_evidence(conn, turn, ["kb:synthetic"])
    await a.post(base + "/revoke", json={"expected_revision": row["revision"]})
    async with pool.connection() as conn:
        with pytest.raises(ValueError, match="source_changed"):
            await validate_evidence(conn, turn, ["kb:synthetic"])


def test_long_pdf_rows_paginate_without_losing_text():
    from datetime import datetime

    from app.agent_tools import calculate_amounts

    lines = [
        {
            "offer_id": str(i),
            "name": ("Длинное название программного продукта и комплекта лицензий " * 25)
            + f" КОНЕЦ ПОЗИЦИИ {i}",
            "vendor_code": "SYNTHETIC-SKU-" + str(i),
            "quantity": 1,
            "unit": "лиц./пакет",
            "unit_price": "123.4567",
            "line_total": "123.46",
            "license_label": "Новая лицензия; срок уточняется",
            "url": "https://example.invalid/synthetic",
        }
        for i in range(2)
    ]
    subtotal, discount, total = calculate_amounts(lines, True)
    snapshot = {
        "currency": "RUB",
        "catalog_version": str(uuid4()),
        "lines": lines,
        "subtotal": str(subtotal),
        "discount_percent": 5,
        "discount_amount": str(discount),
        "total": str(total),
    }
    pdf = render_document(uuid4(), "proposal", snapshot, BUYER, datetime.now())
    pages = PdfReader(BytesIO(pdf)).pages
    assert len(pages) >= 2
    text = "\n".join(p.extract_text() for p in pages)
    assert all(f"КОНЕЦ ПОЗИЦИИ {i}" in text for i in range(2))
    assert "246,92" in text and "234,57" in text
    assert all(
        "НЕ ДЛЯ ОПЛАТЫ" in p.extract_text() and "Страница" in p.extract_text() for p in pages
    )
