import asyncio
import gzip
import json
import os
import threading
from decimal import Decimal

import psycopg
import pytest
from defusedxml.common import DefusedXmlException

from app import imports
from app.catalog_parser import CatalogError, read_catalog
from app.content import sha
from app.imports import process_import
from app.knowledge_parser import extract_article


def xml(price="12345.67"):
    return f"""<?xml version="1.0"?><!DOCTYPE yml_catalog SYSTEM "shops.dtd">
    <yml_catalog date="2026-11-25 14:12"><shop><categories>
    <category id="1">Software</category><category id="2" parentId="1">Acme</category>
    </categories><offers>
    <offer id="101" available="true" group_id="7"><name>Acme Studio Pro 5</name>
    <vendor>Acme</vendor><vendorCode>PRO-5</vendorCode><categoryId>2</categoryId>
    <price>{price}</price><currencyId>RUR</currencyId><url>https://store.softline.ru/acme/pro/</url>
    <param name="Тип продукта">софт</param><param name="Тип лицензии">Полная версия</param>
    <param name="Язык интерфейса">Русский</param><param name="Язык интерфейса">Английский</param>
    <param name="Срок действия">другое или отсутствует</param>
    <description>Также существуют Standard и Enterprise.</description></offer>
    <offer id="102" available="false" group_id="7"><name>Acme Studio Pro 5 продление</name>
    <categoryId>2</categoryId><price>5000</price><currencyId>RUB</currencyId>
    <url>https://store.softline.ru/acme/renew/</url><param name="Тип лицензии">Продление</param></offer>
    <offer id="103" available="false"><name>Acme Studio Standard</name><categoryId>2</categoryId>
    <price>0</price><currencyId>RUB</currencyId><url>https://store.softline.ru/acme/standard/</url>
    </offer></offers></shop></yml_catalog>""".encode()


@pytest.fixture
def stage(tmp_path, monkeypatch):
    monkeypatch.setenv("IMPORT_ROOT", str(tmp_path))

    def write(kind, payload):
        content = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        checksum = sha(content)
        path = tmp_path / (checksum + ".data")
        path.write_bytes(content)
        metadata = {
            "filename": path.name,
            "sha256": checksum,
            "source_key": "synthetic",
            "bytes": len(content),
        }
        (tmp_path / "sources.json").write_text(json.dumps({kind: metadata}))
        return path

    return write


def knowledge(text="Скидка на покупку лицензии обсуждается с менеджером.", product="store"):
    url = {
        "store": "https://store.softline.ru/delivery_info/",
        "lk": "https://docs.softline.com/ru-ru/lk/fulfillment",
    }[product]
    article = {
        "source_id": sha(url),
        "url": url,
        "title": "Лицензии и скидки",
        "product": product,
        "audience": "buyer" if product == "store" else "customer",
        "fetched_at": "2026-11-27T10:00:00Z",
        "html_sha256": sha("synthetic"),
        "content_hash": sha(text),
        "links": [],
        "chunks": [{"heading": "Скидки", "url": url, "text": text, "content_hash": sha(text)}],
    }
    return {"schema_version": 1, "articles": [article], "collected_at": "2026-11-27T10:00:00Z"}


async def run_import(client, kind):
    response = await client.post("/api/staff/imports/" + kind)
    assert response.status_code == 200, response.text
    run_id = response.json()["run"]["id"]
    await asyncio.to_thread(process_import)
    rows = (await client.get("/api/staff/imports")).json()["runs"]
    return next(row for row in rows if row["id"] == run_id)


@pytest.mark.parametrize("compressed", [False, True])
def test_streaming_formats_and_preserved_license_facts(tmp_path, compressed):
    path = tmp_path / "misleading.xml"
    path.write_bytes(gzip.compress(xml()) if compressed else xml())
    records = list(read_catalog(path))
    offers = [v for kind, v in records if kind == "offer"]
    assert len(offers) == 3
    first, renewal, zero = offers
    assert first["price"] == Decimal("12345.67")
    assert first["currency"] == "RUB" and first["currency_raw"] == "RUR"
    assert first["license"]["language"] == ["Русский", "Английский"]
    assert first["license"]["term"] == [None]
    assert first["params"][-1]["value"] == "другое или отсутствует"
    assert first["license_kind"] == "new" and renewal["license_kind"] == "renewal"
    assert renewal["price"] == 5000 and renewal["needs_confirmation"]
    assert renewal["vendor_code"] == "" and zero["price_state"] == "zero"
    assert first["product_key"] == renewal["product_key"] != zero["product_key"]


def test_parser_rejects_entities_and_bounded_resources(tmp_path):
    path = tmp_path / "test.xml"
    path.write_bytes(
        b'<!DOCTYPE yml_catalog [<!ENTITY x SYSTEM "file:///etc/passwd">]><yml_catalog>&x;</yml_catalog>'
    )
    with pytest.raises(DefusedXmlException):
        list(read_catalog(path))
    path.write_bytes(gzip.compress(xml()))
    with pytest.raises(CatalogError, match="size_limit"):
        list(read_catalog(path, max_bytes=len(xml()) - 1))
    with pytest.raises(CatalogError, match="time_limit"):
        list(read_catalog(path, max_seconds=-1))
    path.write_bytes(b"<yml_catalog>" + b"<n>" * 33 + b"</n>" * 33 + b"</yml_catalog>")
    with pytest.raises(CatalogError, match="depth_limit"):
        list(read_catalog(path))
    path.write_bytes(b"<yml_catalog>" + b"x" * (3 * 1024 * 1024) + b"</yml_catalog>")
    with pytest.raises(CatalogError, match="text_limit"):
        list(read_catalog(path))


@pytest.mark.parametrize(
    "price,state",
    [
        ("", "missing"),
        ("-1", "invalid"),
        ("NaN", "invalid"),
        ("Infinity", "invalid"),
        ("1.00001", "invalid"),
    ],
)
def test_invalid_prices_are_not_free_or_sellable(tmp_path, price, state):
    path = tmp_path / "test.xml"
    path.write_bytes(xml(price))
    first = next(v for kind, v in read_catalog(path) if kind == "offer")
    assert first["price"] is None and first["price_state"] == state
    assert first["needs_confirmation"]


async def test_catalog_exact_search_filters_and_idempotency(browsers, stage):
    admin, _ = await browsers("admin")
    stage("catalog", xml())
    run = await run_import(admin, "catalog")
    assert run["status"] == "succeeded", run
    assert run["stats"]["offers"] == 3 and run["stats"]["categories"] == 2
    exact = (await admin.get("/api/staff/catalog/search", params={"q": "pro-5"})).json()
    assert exact["total"] == 1 and exact["items"][0]["offer_id"] == "101"
    assert exact["items"][0]["price"] == "12345.6700"
    assert exact["items"][0]["url"] == "https://store.softline.ru/acme/pro/"
    renew = (
        await admin.get(
            "/api/staff/catalog/search", params={"category": "1", "license_kind": "renewal"}
        )
    ).json()
    assert [x["offer_id"] for x in renew["items"]] == ["102"]
    standard = (await admin.get("/api/staff/catalog/search", params={"q": "Acme Standard"})).json()
    assert [x["offer_id"] for x in standard["items"]] == ["103"]
    absent = (await admin.get("/api/staff/catalog/search", params={"q": "Acme Enterprise"})).json()
    assert absent["total"] == 0
    duplicate = (await admin.post("/api/staff/imports/catalog")).json()
    assert duplicate["duplicate"] and duplicate["run"]["id"] == run["id"]
    assert (await admin.get("/api/staff/catalog/search")).json()["total"] == 3


@pytest.mark.parametrize("failure", ["truncated", "duplicate", "category", "checksum"])
async def test_failed_catalog_keeps_active_version_without_partial_rows(browsers, stage, failure):
    admin, _ = await browsers("admin")
    stage("catalog", xml())
    good = await run_import(admin, "catalog")
    broken = {
        "truncated": xml()[:-30],
        "duplicate": xml().replace(b'id="102"', b'id="101"'),
        "category": xml().replace(b"<categoryId>2", b"<categoryId>999"),
        "checksum": xml("42"),
    }[failure]
    path = stage("catalog", broken)
    if failure == "checksum":
        path.write_bytes(b"changed after staging")
    bad = await run_import(admin, "catalog")
    assert bad["status"] == "failed", bad
    active = (await admin.get("/api/staff/catalog/search")).json()
    assert active["version"]["id"] == good["id"] and active["total"] == 3
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM catalog_offers WHERE import_id=%s", (bad["id"],)
            ).fetchone()[0]
            == 0
        )


async def test_import_roles_recovery_and_version_switch(browsers, stage):
    admin, _ = await browsers("admin")
    manager, _ = await browsers("one")
    stage("catalog", xml())
    assert (await manager.post("/api/staff/imports/catalog")).status_code == 403
    queued = (await admin.post("/api/staff/imports/catalog")).json()["run"]
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn:
        conn.execute(
            "UPDATE import_runs SET status='running',attempts=1 WHERE id=%s", (queued["id"],)
        )
    first = await run_import(admin, "catalog")
    assert first["status"] == "succeeded" and first["attempts"] == 2
    stage("catalog", xml("999.99"))
    second = await run_import(admin, "catalog")
    endpoint = f"/api/staff/imports/runs/{first['id']}/activate"
    assert (await admin.post(endpoint, json={"expected_active": first["id"]})).status_code == 409
    assert (await admin.post(endpoint, json={"expected_active": second["id"]})).status_code == 200
    item = (await manager.get("/api/staff/catalog/items/101")).json()
    assert item["price"] == "12345.6700" and item["current"]


def test_knowledge_html_preserves_structure_and_records_invalid_links():
    html = """<html><title>Инструкция — Softline</title><article class="article">
    <nav>Не включать меню</nav><script>bad()</script><ul><li><a href="#one">Оглавление</a></li></ul>
    <h2 id="one">Получение лицензии</h2><p>После оплаты получите ключ и дистрибутив в личном кабинете.</p>
    <ol><li>Войти</li><li>Скачать</li></ol><table><tr><th>Версия</th><th>Срок</th></tr><tr><td>Pro</td><td>Год</td></tr></table>
    <p><a href="/undefined">Ошибка</a> <a href="mailto:hello@example.test">Почта</a></p></article></html>""".encode()
    article = extract_article(
        html,
        "https://docs.softline.com/ru-ru/lk/fulfillment",
        "lk",
        "customer",
        "2026-11-27T00:00:00Z",
    )
    text = "\n".join(c["text"] for c in article["chunks"])
    assert "1. Войти" in text and "Pro | Год" in text
    assert "Не включать" not in text and "bad()" not in text and "Оглавление" not in text
    assert article["chunks"][0]["url"].endswith("#one")
    assert {x["status"] for x in article["links"]} >= {"invalid", "contact"}


async def test_knowledge_scope_revocation_and_reimport(browsers, stage):
    admin, _ = await browsers("admin")
    manager, _ = await browsers("one")
    snapshot = knowledge()
    snapshot["articles"].extend(knowledge(product="lk")["articles"])
    stage("knowledge", snapshot)
    run = await run_import(admin, "knowledge")
    assert run["status"] == "succeeded", run
    response = (await manager.get("/api/staff/knowledge/search", params={"q": "скидка"})).json()
    assert response["total"] == 1 and response["items"][0]["product"] == "store"
    assert (
        await manager.get("/api/staff/knowledge/search", params={"q": "скидка", "product": "all"})
    ).json()["total"] == 2
    source_id = snapshot["articles"][0]["source_id"]
    endpoint = f"/api/staff/knowledge/sources/{source_id}/state"
    assert (await manager.post(endpoint, json={"state": "revoked"})).status_code == 403
    assert (
        await admin.post(endpoint, json={"state": "revoked", "reason": "synthetic outdated policy"})
    ).status_code == 200
    assert (await admin.get("/api/staff/knowledge/search")).json()["total"] == 0
    snapshot["collected_at"] = "2026-11-27T11:00:00Z"
    stage("knowledge", snapshot)
    assert (await run_import(admin, "knowledge"))["status"] == "succeeded"
    assert (await admin.get("/api/staff/knowledge/search")).json()["total"] == 0
    assert (await admin.post(endpoint, json={"state": "published"})).status_code == 200
    assert (await admin.get("/api/staff/knowledge/search")).json()["total"] == 1


async def test_corrupt_knowledge_keeps_active_version(browsers, stage):
    admin, _ = await browsers("admin")
    stage("knowledge", knowledge())
    good = await run_import(admin, "knowledge")
    broken = knowledge()
    broken["articles"][0]["chunks"][0]["text"] += " tampered"
    stage("knowledge", broken)
    assert (await run_import(admin, "knowledge"))["status"] == "failed"
    result = (await admin.get("/api/staff/knowledge/search")).json()
    assert result["version"]["id"] == good["id"] and result["total"] == 1


async def test_staged_import_is_invisible_and_cannot_override_manual_activation(
    browsers, stage, monkeypatch
):
    admin, _ = await browsers("admin")
    stage("catalog", xml("10"))
    first = await run_import(admin, "catalog")
    stage("catalog", xml("20"))
    second = await run_import(admin, "catalog")
    stage("catalog", xml("30"))
    queued = (await admin.post("/api/staff/imports/catalog")).json()["run"]
    staged, release = threading.Event(), threading.Event()
    original = imports.load_catalog

    def pause_after_staging(*args):
        stats = original(*args)
        staged.set()
        if not release.wait(10):
            raise RuntimeError("test gate timeout")
        return stats

    monkeypatch.setattr(imports, "load_catalog", pause_after_staging)
    pending = asyncio.create_task(asyncio.to_thread(process_import))
    try:
        assert await asyncio.to_thread(staged.wait, 5)
        assert not await asyncio.to_thread(process_import)
        visible = (await admin.get("/api/staff/catalog/items/101")).json()
        assert visible["price"] == "20.0000"
        hidden = await admin.get("/api/staff/catalog/items/101", params={"version": queued["id"]})
        assert hidden.status_code == 404
        response = await admin.post(
            f"/api/staff/imports/runs/{first['id']}/activate",
            json={"expected_active": second["id"]},
        )
        assert response.status_code == 200
    finally:
        release.set()
        await pending
    visible = (await admin.get("/api/staff/catalog/items/101")).json()
    assert visible["price"] == "10.0000"
    rows = (await admin.get("/api/staff/imports")).json()["runs"]
    third = next(row for row in rows if row["id"] == queued["id"])
    assert third["status"] == "succeeded" and not third["stats"]["auto_activated"]


def test_runtime_cannot_modify_published_snapshot_rows():
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        for table in (
            "catalog_offers",
            "catalog_categories",
            "knowledge_documents",
            "knowledge_chunks",
        ):
            assert conn.execute(
                "SELECT has_table_privilege(current_user,%s,'INSERT')", (table,)
            ).fetchone()[0]
            assert not conn.execute(
                "SELECT has_table_privilege(current_user,%s,'UPDATE,DELETE')", (table,)
            ).fetchone()[0]
