import asyncio
import gzip
import json
import os
import socket
import time
from decimal import Decimal
from uuid import uuid4

import httpx
import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app import updates
from app.catalog_parser import CatalogError, read_catalog
from app.db import one, pool
from app.economics import forecast
from app.imports import process_import, sources
from app.observability import tokens
from tests.test_catalog_knowledge import run_import, xml
from tests.test_documents_review import setup


async def test_schedules_roles_cas_and_concurrent_enqueue(browsers):
    a, _ = await browsers("admin")
    m, _ = await browsers("one")
    c, _ = await browsers()
    assert (await c.get("/api/staff/updates")).status_code == 401
    assert (await m.post("/api/staff/updates/catalog/run", json={})).status_code == 403
    assert (await m.get("/api/staff/updates")).status_code == 200
    results = await asyncio.gather(
        *(a.post("/api/staff/updates/catalog/run", json={}) for _ in range(3))
    )
    assert len({r.json()["id"] for r in results}) == 1
    body = {"expected_revision": 1, "enabled": True}
    assert (await a.post("/api/staff/updates/catalog/schedule", json=body)).status_code == 200
    assert (await a.post("/api/staff/updates/catalog/schedule", json=body)).status_code == 409
    assert (
        await a.post(
            "/api/staff/updates/catalog/schedule",
            json={**body, "expected_revision": 2, "url": "http://localhost"},
        )
    ).status_code == 422


def test_daily_schedule_catches_up_once_and_does_not_overlap():
    with psycopg.connect(
        os.environ["MIGRATION_DATABASE_URL"], autocommit=True, row_factory=dict_row
    ) as conn:
        conn.execute("UPDATE update_schedules SET enabled=true,next_run_at=now()-interval '8 days'")
        updates.schedule_due(conn)
        updates.schedule_due(conn)
        assert conn.execute("SELECT count(*) AS n FROM update_jobs").fetchone()["n"] == 2
        assert conn.execute(
            "SELECT bool_and(next_run_at>now()) AS ok FROM update_schedules"
        ).fetchone()["ok"]
        conn.execute("UPDATE update_schedules SET next_run_at=now()-interval '1 day'")
        updates.schedule_due(conn)
        assert conn.execute("SELECT count(*) AS n FROM update_jobs").fetchone()["n"] == 2


async def test_refresh_import_diff_failure_and_active_snapshot(browsers, stage, monkeypatch):
    a, _ = await browsers("admin")
    stage("catalog", xml())
    first = await run_import(a, "catalog")
    stage("catalog", xml("20000").replace(b'id="102"', b'id="202"'))
    monkeypatch.setattr(updates, "fetch_snapshot", lambda kind: sources()[kind])
    await a.post("/api/staff/updates/catalog/run", json={})
    assert await asyncio.to_thread(updates.process_update)
    assert await asyncio.to_thread(process_import)
    await asyncio.to_thread(updates.process_update)
    data = (await a.get("/api/staff/updates")).json()
    job = data["jobs"][0]
    assert job["status"] == "succeeded" and job["checked_at"]
    active = data["active"][0]
    assert active["import_id"] != first["id"]
    assert active["stats"]["changes"] == {"added": 1, "removed": 1, "changed": 1, "unchanged": 1}
    assert active["stats"]["compared_to"] == first["id"]
    # Same source is checked again without creating a new import/version.
    await a.post("/api/staff/updates/catalog/run", json={})
    await asyncio.to_thread(updates.process_update)
    assert (await a.get("/api/staff/updates")).json()["jobs"][0]["status"] == "unchanged"
    # An incomplete downloaded XML cannot become the active catalogue.
    stage("catalog", b"<yml_catalog><shop>")
    await a.post("/api/staff/updates/catalog/run", json={})
    await asyncio.to_thread(updates.process_update)
    await asyncio.to_thread(process_import)
    await asyncio.to_thread(updates.process_update)
    data = (await a.get("/api/staff/updates")).json()
    assert data["jobs"][0]["status"] == "failed"
    assert data["active"][0]["import_id"] == active["import_id"]


async def test_fetch_timeout_and_crash_recovery_do_not_hide_old_data(browsers, monkeypatch):
    a, _ = await browsers("admin")

    def failure(kind):
        raise httpx.ReadTimeout("SECRET_RESPONSE_BODY must never be logged")

    monkeypatch.setattr(updates, "fetch_snapshot", failure)
    await a.post("/api/staff/updates/knowledge/run", json={})
    await asyncio.to_thread(updates.process_update)
    data = (await a.get("/api/staff/updates")).json()
    assert data["jobs"][0]["error_code"] == "ReadTimeout"
    assert "SECRET" not in json.dumps(data)
    r = await a.post("/api/staff/updates/knowledge/run", json={})
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE update_jobs SET status='fetching',attempts=3 WHERE id=%s", (r.json()["id"],)
        )
    await asyncio.to_thread(updates.process_update)
    assert (await a.get("/api/staff/updates")).json()["jobs"][0][
        "error_code"
    ] == "update_interrupted_too_often"


def test_fetch_fixed_allowlist_redirects_limits_and_private_dns(tmp_path, monkeypatch):
    with pytest.raises(CatalogError, match="not_allowed"):
        updates.validate_target("https://example.invalid/")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(CatalogError, match="address_rejected"):
        updates.validate_target(updates.FEED)
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))]
    )
    real = httpx.Client
    monkeypatch.setattr(
        updates.httpx,
        "Client",
        lambda **kw: real(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(302, headers={"Location": "http://127.0.0.1"})
            ),
            **kw,
        ),
    )
    with pytest.raises(CatalogError, match="http_302"):
        updates.download(updates.FEED, tmp_path / "data", 100, time.monotonic() + 10)
    monkeypatch.setattr(
        updates.httpx,
        "Client",
        lambda **kw: real(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"x" * 101)), **kw
        ),
    )
    with pytest.raises(CatalogError, match="download_limit"):
        updates.download(updates.FEED, tmp_path / "data", 100, time.monotonic() + 10)


def test_gzip_wire_body_is_preserved_before_bounded_import(tmp_path, monkeypatch):
    payload = gzip.compress(xml())
    real = httpx.Client
    monkeypatch.setattr(updates, "validate_target", lambda url: None)
    monkeypatch.setattr(
        updates.httpx,
        "Client",
        lambda **kw: real(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(payload)
                )
            ),
            **kw,
        ),
    )
    path = tmp_path / "catalog.xml.gz"
    assert updates.download(
        updates.FEED, path, len(payload), time.monotonic() + 10, raw=True
    ) == len(payload)
    assert path.read_bytes() == payload
    assert list(read_catalog(path))
    with pytest.raises(CatalogError, match="download_limit"):
        updates.download(updates.FEED, path, len(payload) - 1, time.monotonic() + 10, raw=True)


async def test_outcome_explicit_private_idempotent_and_invalidated_by_new_question(browsers, stage):
    a, m, c, other, cid, epoch, _ = await setup(browsers, stage)
    path = f"/api/client/conversations/{cid}/outcome"
    body = {"outcome": "resolved", "expected_customer_seq": 1, "request_id": str(uuid4())}
    assert (await c.post(path, json=body)).status_code == 409
    await m.post(
        f"/api/staff/conversations/{cid}/messages",
        json={
            "text": "Общий содержательный ответ клиенту.",
            "external_id": str(uuid4()),
            "expected_epoch": epoch,
        },
    )
    assert (await other.post(path, json=body)).status_code == 404
    assert (await c.post(path, json=body)).status_code == 200
    assert (await c.post(path, json=body)).json()["duplicate"]
    assert (await c.post(path, json={**body, "outcome": "not_resolved"})).status_code == 409
    metrics = (await a.get("/api/staff/metrics")).json()["measurements"]
    assert metrics["outcomes"] == [{"actor_kind": "customer", "outcome": "resolved", "count": 1}]
    assert metrics["first_reply"]["measured"] == 1 and metrics["first_reply"]["p50_seconds"] >= 0
    await c.post(
        f"/api/client/conversations/{cid}/messages",
        json={"text": "Есть ещё один вопрос", "external_id": str(uuid4())},
    )
    assert (await c.get(f"/api/client/conversations/{cid}")).json()["outcome"] is None
    assert not (await a.get("/api/staff/metrics")).json()["measurements"]["outcomes"]
    assert (await c.post(path, json={**body, "request_id": str(uuid4())})).status_code == 409


async def test_economics_permissions_missing_vs_zero_and_revision(browsers):
    a, _ = await browsers("admin")
    m, _ = await browsers("one")
    c, _ = await browsers()
    assert (await c.get("/api/staff/economics")).status_code == 401
    d = (await a.get("/api/staff/economics")).json()
    assert (
        d["forecast"]["total_forecast_rub"] is None and d["forecast"]["model_forecast_rub"] is None
    )
    s = d["configuration"]["settings"]
    s.update(hosting_monthly_rub="0", maintenance_monthly_rub="0", labor_hour_rub="500")
    body = {"expected_revision": 1, "settings": s}
    assert (await m.post("/api/staff/economics/settings", json=body)).status_code == 403
    assert (await a.post("/api/staff/economics/settings", json=body)).status_code == 200
    assert (await a.post("/api/staff/economics/settings", json=body)).status_code == 409
    assert (await a.get("/api/staff/economics")).json()["forecast"]["fixed_forecast_rub"] == "0.00"
    assert (
        await a.post(
            "/api/staff/economics/settings",
            json={"expected_revision": 2, "settings": {**s, "automation_share": "1.1"}},
        )
    ).status_code == 422


def test_forecast_reconciles_units_and_propagates_unknown_cost():
    assumptions = {
        "hosting_monthly_rub": "2000",
        "maintenance_monthly_rub": "1000",
        "labor_hour_rub": "600",
    }
    samples = [
        {"eligible": True, "cost_rub": "0.10"},
        {"eligible": True, "cost_rub": "0.30"},
        {"eligible": False, "cost_rub": "500"},
    ]
    result = forecast(assumptions, samples)
    assert result["cost_per_conversation_rub"] == "0.20"
    assert result["model_forecast_rub"] == "100.00" and result["fixed_forecast_rub"] == "18000.00"
    assert (
        result["total_forecast_rub"] == "18100.00" and Decimal(result["assumed_freed_hours"]) == 50
    )
    assert result["net_value_rub"] == "11900.00"
    assert forecast({}, samples)["total_forecast_rub"] is None
    assert forecast(assumptions, [])["model_forecast_rub"] is None
    assert tokens({"total_tokens": 0})["total_tokens"] == 0
    assert tokens({"total_tokens": True})["total_tokens"] is None
    assert tokens({})["prompt_tokens"] is None


async def test_trace_and_pilot_cost_include_all_attempts_without_private_content(browsers, stage):
    a, m, c, _other, cid, epoch, _ = await setup(browsers, stage)
    await m.post(
        f"/api/staff/conversations/{cid}/messages",
        json={
            "text": "Развёрнутый ответ менеджера без личных данных",
            "external_id": str(uuid4()),
            "expected_epoch": epoch,
        },
    )
    await c.post(
        f"/api/client/conversations/{cid}/outcome",
        json={"request_id": str(uuid4()), "outcome": "not_resolved", "expected_customer_seq": 1},
    )
    async with pool.connection() as conn:
        mid = await one(
            conn,
            "SELECT id FROM messages WHERE conversation_id=%s AND author_role='customer'",
            (cid,),
        )
        turn, permit = uuid4(), uuid4()
        await conn.execute(
            "INSERT INTO agent_turns(id,conversation_id,input_message_id,input_seq,owner_epoch,session_key,nonce,status) VALUES(%s,%s,%s,1,0,'synthetic','private_nonce','completed')",
            (turn, cid, mid["id"]),
        )
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn:
        conn.execute(
            "INSERT INTO agent_permits(id,mode,cap_rub,max_requests,expires_at,closed) VALUES(%s,'polza',8,6,now(),true)",
            (permit,),
        )
        for cost, usage in [
            (
                "0.10",
                {
                    "prompt_tokens": 100,
                    "completion_tokens": 10,
                    "total_tokens": 110,
                    "reasoning": "NEVER_SHOW",
                },
            ),
            (None, {}),
        ]:
            conn.execute(
                "INSERT INTO provider_requests(id,turn_id,permit_id,mode,reserve_rub,cost_rub,status,input_bytes,usage) VALUES(%s,%s,%s,'polza',7,%s,'completed',300,%s)",
                (uuid4(), turn, permit, cost, Jsonb(usage)),
            )
    assert (await c.get(f"/api/staff/conversations/{cid}/trace")).status_code == 401
    trace = (await m.get(f"/api/staff/conversations/{cid}/trace")).json()
    assert "NEVER_SHOW" not in json.dumps(trace) and "private_nonce" not in json.dumps(trace)
    await a.post(
        "/api/staff/economics/samples", json={"conversation_id": cid, "label": "synthetic-pilot"}
    )
    report = (await a.get("/api/staff/economics")).json()
    assert report["samples"][0]["requests"] == 2 and not report["samples"][0]["eligible"]
    assert report["forecast"]["model_forecast_rub"] is None
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE provider_requests SET cost_rub=0.20 WHERE turn_id=%s AND cost_rub IS NULL",
            (turn,),
        )
    report = (await a.get("/api/staff/economics")).json()
    assert report["samples"][0]["eligible"] and report["samples"][0]["missing_usage"] == 1
    assert Decimal(report["forecast"]["cost_per_conversation_rub"]) == Decimal("0.30")
    data = (await a.get("/api/staff/metrics")).json()
    assert data["usage"][0]["missing_tokens"] == 1
    assert data["measurements"]["models"][0]["tokens"]["total_tokens"] == {
        "known": 110,
        "missing_requests": 1,
    }
