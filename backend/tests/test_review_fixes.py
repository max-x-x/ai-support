"""Regression coverage for the five final-review findings; all inputs are synthetic."""

import asyncio
import os
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest

from app import updates
from app.agent_runtime import process_agent
from app.agent_state import available
from app.channel_rendering import citation_url, render_text
from app.channels import Capabilities, FixtureAdapter, adapters
from app.config import Settings, settings
from app.db import many, one, pool
from app.imports import process_import, sources
from app.worker import process_one
from tests.test_agent import enabled, receipt, running  # noqa: F401 — shared fixture
from tests.test_catalog_knowledge import run_import, xml
from tests.test_documents_review import candidate
from tests.test_manual_chat import drain, send


def seed_closed(count=205):
    ids = []
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn:
        for _ in range(count):
            sid, cid = uuid4(), uuid4()
            ids.append(str(cid))
            conn.execute(
                "INSERT INTO client_sessions(id,token_hash,site_id,display_name,expires_at) VALUES(%s,%s,'softline-store','Review synthetic',now()+interval '1 day')",
                (sid, str(sid)),
            )
            conn.execute(
                "INSERT INTO conversations(id,customer_id,status,last_message_seq) VALUES(%s,%s,'closed',1)",
                (cid, sid),
            )
            conn.execute(
                "INSERT INTO messages(id,conversation_id,seq,author_role,sender_key,author_label,body,external_message_id) VALUES(%s,%s,1,'customer','synthetic','Synthetic','Closed synthetic',%s)",
                (uuid4(), cid, str(uuid4())),
            )
    return ids


@pytest.mark.parametrize("filter", ["waiting", "mine"])
async def test_old_open_conversation_reachable_after_200_closed(browsers, filter):
    customer, session = await browsers()
    target = session["conversation"]["id"]
    await send(customer, target, "OLDER_SENTINEL 100%")
    manager, _ = await browsers("one")
    if filter == "mine":
        assert (
            await manager.post(
                f"/api/staff/conversations/{target}/claim", json={"expected_epoch": 0}
            )
        ).status_code == 200
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE conversations SET updated_at=now()-interval '1 day' WHERE id=%s", (target,)
        )
    seed_closed()
    page = (await manager.get("/api/staff/conversations", params={"filter": filter})).json()
    assert [c["id"] for c in page["items"]] == [target] and page["next_cursor"] is None
    found = (await manager.get("/api/staff/conversations", params={"q": "sentinel 100%"})).json()
    assert [c["id"] for c in found["items"]] == [target]
    other, _ = await browsers("two")
    assert not (await other.get("/api/staff/conversations?filter=mine")).json()["items"]


async def test_queue_keyset_ties_new_arrival_and_validation(browsers):
    ids = seed_closed()
    manager, _ = await browsers("one")
    path = "/api/staff/conversations"
    page = (await manager.get(path, params={"limit": 17})).json()
    seen = [c["id"] for c in page["items"]]
    # A newer arrival must not shift later pages or duplicate an old item.
    customer, cs = await browsers()
    await send(customer, cs["conversation"]["id"], "New arrival")
    while page["next_cursor"]:
        page = (await manager.get(path, params={"limit": 17, "cursor": page["next_cursor"]})).json()
        seen.extend(c["id"] for c in page["items"])
    assert len(seen) == len(set(seen)) == 205
    assert set(seen) == set(ids)
    for params in (
        {"cursor": "bad"},
        {"cursor": f"2026-01-01|{uuid4()}"},
        {"limit": 0},
        {"limit": 101},
        {"filter": "other"},
        {"q": "x" * 201},
    ):
        assert (await manager.get(path, params=params)).status_code == 422


async def test_feed_return_to_prior_snapshot_and_unchanged(browsers, stage, monkeypatch):
    admin, _ = await browsers("admin")
    stage("catalog", xml("12345.67"))
    first = await run_import(admin, "catalog")
    stage("catalog", xml("20000"))
    await run_import(admin, "catalog")
    stage("catalog", xml("12345.67"))
    monkeypatch.setattr(updates, "fetch_snapshot", lambda kind: sources()[kind])
    for expected in ("succeeded", "unchanged"):
        assert (await admin.post("/api/staff/updates/catalog/run", json={})).status_code == 200
        await asyncio.to_thread(updates.process_update)
        state = (await admin.get("/api/staff/updates")).json()
        assert state["jobs"][0]["status"] == expected
        assert state["active"][0]["import_id"] == first["id"]
        product = (await admin.get("/api/staff/catalog/items/101")).json()
        assert Decimal(product["price"]) == Decimal("12345.67")
    async with pool.connection() as conn:
        assert (await one(conn, "SELECT count(*) AS n FROM import_runs"))["n"] == 2
        assert (
            await one(
                conn, "SELECT count(*) AS n FROM audit_events WHERE action='update.activated'"
            )
        )["n"] == 1


@pytest.mark.parametrize("reused", [True, False])
async def test_feed_does_not_override_manual_aba_during_download(
    browsers, stage, monkeypatch, reused
):
    admin, _ = await browsers("admin")
    stage("catalog", xml("12345.67"))
    first = await run_import(admin, "catalog")
    stage("catalog", xml("20000"))
    second = await run_import(admin, "catalog")
    stage("catalog", xml("12345.67" if reused else "30000"))

    def fetch(kind):
        # Model two manual publications under the real lock, returning to the same UUID.
        with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(719101)")
            for target in (first["id"], second["id"]):
                conn.execute(
                    "UPDATE data_heads SET import_id=%s,activated_at=clock_timestamp() WHERE kind='catalog'",
                    (target,),
                )
        return sources()[kind]

    monkeypatch.setattr(updates, "fetch_snapshot", fetch)
    await admin.post("/api/staff/updates/catalog/run", json={})
    await asyncio.to_thread(updates.process_update)
    await asyncio.to_thread(process_import)
    await asyncio.to_thread(updates.process_update)
    state = (await admin.get("/api/staff/updates")).json()
    assert state["active"][0]["import_id"] == second["id"]
    assert state["jobs"][0]["status"] == "superseded"
    assert state["jobs"][0]["error_code"] == "active_version_changed"


@pytest.mark.parametrize("when", ["before_import", "after_import"])
async def test_manual_activation_wins_before_update_finalization(
    browsers, stage, monkeypatch, when
):
    admin, _ = await browsers("admin")
    stage("catalog", xml("12345.67"))
    first = await run_import(admin, "catalog")
    stage("catalog", xml("20000"))
    second = await run_import(admin, "catalog")
    stage("catalog", xml("30000"))
    monkeypatch.setattr(updates, "fetch_snapshot", lambda kind: sources()[kind])
    await admin.post("/api/staff/updates/catalog/run", json={})
    await asyncio.to_thread(updates.process_update)
    if when == "after_import":
        await asyncio.to_thread(process_import)
    active = (await admin.get("/api/staff/updates")).json()["active"][0]["import_id"]
    assert (
        await admin.post(
            f"/api/staff/imports/runs/{first['id']}/activate", json={"expected_active": active}
        )
    ).status_code == 200
    if when == "before_import":
        assert active == second["id"]
        await asyncio.to_thread(process_import)
    await asyncio.to_thread(updates.process_update)
    result = (await admin.get("/api/staff/updates")).json()
    assert result["active"][0]["import_id"] == first["id"]
    assert result["jobs"][0]["status"] == "superseded"


def saved_gateway(turn, *, before_history=None):
    class SavedGateway:
        async def open(self):
            pass

        async def close(self):
            pass

        async def abort(self, *args):
            pass

        async def history(self, key):
            if before_history:
                await before_history()
            return {
                "messages": [
                    {
                        "role": "assistant",
                        "content": '{"kind":"clarify","text":"Уточните платформу."}',
                        "__openclaw": {"runId": str(turn["id"])},
                    }
                ]
            }

        async def request(self, *args):
            raise AssertionError("Recovery must never submit another model request")

    return SavedGateway


@pytest.mark.usefixtures("enabled")
@pytest.mark.parametrize("limit", ["requests", "money"])
async def test_process_recovery_publishes_without_new_budget_or_request(browsers, limit):
    _, _, turn = await running(browsers)
    await receipt(turn)
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn:
        if limit == "requests":
            conn.execute("UPDATE agent_permits SET max_requests=1")
        else:
            # A synthetic settled ledger entry; no provider call is made.
            conn.execute("UPDATE agent_control SET mode='polza'")
            conn.execute("UPDATE agent_permits SET mode='polza',cap_rub=7")
            conn.execute("UPDATE provider_requests SET mode='polza',cost_rub=1")
    async with pool.connection() as conn:
        assert not await available(conn)
    assert await process_agent(asyncio.Event(), saved_gateway(turn))
    assert not await process_agent(asyncio.Event(), saved_gateway(turn))
    async with pool.connection() as conn:
        assert (await one(conn, "SELECT status FROM agent_turns WHERE id=%s", (turn["id"],)))[
            "status"
        ] == "completed"
        assert (
            await one(conn, "SELECT count(*) AS n FROM messages WHERE author_role='assistant'")
        )["n"] == 1
        assert (await one(conn, "SELECT count(*) AS n FROM provider_requests"))["n"] == 1


@pytest.mark.usefixtures("enabled")
@pytest.mark.parametrize("action", ["disable", "handoff", "expired", "closed"])
async def test_recovery_respects_cancellation_and_permit(browsers, action):
    customer, cid, turn = await running(browsers)
    await receipt(turn)

    async def cancel():
        if action == "disable":
            admin, _ = await browsers("admin")
            assert (
                await admin.post(
                    "/api/staff/agent/control", json={"enabled": False, "expected_revision": 0}
                )
            ).status_code == 200
        else:
            assert (
                await customer.post(f"/api/client/conversations/{cid}/handoff", json={})
            ).status_code == 200

    if action in ("expired", "closed"):
        with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn:
            if action == "expired":
                conn.execute("UPDATE agent_permits SET expires_at=now()-interval '1 second'")
            else:
                conn.execute("UPDATE agent_permits SET closed=true")
        gateway = saved_gateway(turn)
    else:
        gateway = saved_gateway(turn, before_history=cancel)
    await process_agent(asyncio.Event(), gateway)
    async with pool.connection() as conn:
        assert (
            await one(conn, "SELECT count(*) AS n FROM messages WHERE author_role='assistant'")
        )["n"] == 0
        assert (await one(conn, "SELECT status FROM agent_turns WHERE id=%s", (turn["id"],)))[
            "status"
        ] in ("cancelled", "failed")


async def test_failed_delivery_admin_recovery_order_audit_and_concurrency(browsers, monkeypatch):
    customer, session = await browsers()
    cid = session["conversation"]["id"]
    await send(customer, cid, "First synthetic message")
    original = adapters["web"]

    class Broken(FixtureAdapter):
        async def deliver(self, event, publish):
            await publish(event)
            raise RuntimeError("synthetic failure after publishing; savepoint must roll it back")

    monkeypatch.setitem(adapters, "web", Broken())
    for _ in range(5):
        async with pool.connection() as conn:
            await conn.execute("UPDATE outbox SET available_at=now()")
        assert await process_one()
    monkeypatch.setitem(adapters, "web", original)
    await send(customer, cid, "Second synthetic message")
    assert not await process_one()
    admin, session = await browsers("admin")
    manager, _ = await browsers("one")
    assert (await customer.get("/api/staff/deliveries")).status_code == 401
    item = (await admin.get("/api/staff/deliveries")).json()["items"][0]
    assert item["attempts"] == 5 and item["retryable"]
    path, body = f"/api/staff/deliveries/{item['id']}/retry", {"expected_generation": 0}
    assert (await manager.post(path, json=body)).status_code == 403
    assert (await admin.post(path, json=body, headers={"X-CSRF-Token": "wrong"})).status_code == 403
    results = await asyncio.gather(admin.post(path, json=body), admin.post(path, json=body))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert await drain() == 2
    assert not (await admin.get("/api/staff/deliveries")).json()["items"]
    async with pool.connection() as conn:
        events = await many(conn, "SELECT outbox_id FROM stream_events ORDER BY id")
        outbox = await many(conn, "SELECT id FROM outbox ORDER BY id")
        assert [e["outbox_id"] for e in events] == [o["id"] for o in outbox]
        audit = await one(conn, "SELECT * FROM audit_events WHERE action='delivery.retry'")
        assert str(audit["actor_id"]) == session["user"]["id"]
        assert audit["metadata"]["attempts"] == 5 and audit["metadata"]["generation"] == 1
        # An old admin tab must not restart the next exhausted retry cycle.
        await conn.execute("UPDATE outbox SET state='failed',attempts=5 WHERE id=%s", (item["id"],))
    assert (await admin.post(path, json=body)).status_code == 409


async def test_external_delivery_requires_explicit_idempotency(browsers, monkeypatch):
    customer, cs = await browsers()
    await send(customer, cs["conversation"]["id"])
    async with pool.connection() as conn:
        event = await one(
            conn, "UPDATE outbox SET state='failed',channel='unknown_external' RETURNING id"
        )
    admin, _ = await browsers("admin")
    path = f"/api/staff/deliveries/{event['id']}/retry"
    assert (await admin.post(path, json={"expected_generation": 0})).status_code == 409

    class UnsafeTransport(FixtureAdapter):
        capabilities = Capabilities()

    monkeypatch.setitem(adapters, "unknown_external", UnsafeTransport())
    assert not (await admin.get("/api/staff/deliveries")).json()["items"][0]["retryable"]
    assert (await admin.post(path, json={"expected_generation": 0})).json()["detail"][
        "code"
    ] == "reconciliation_required"


async def test_delivery_failures_pagination(browsers):
    customer, cs = await browsers()
    await send(customer, cs["conversation"]["id"])
    async with pool.connection() as conn:
        await conn.execute(
            """INSERT INTO outbox(conversation_id,channel,kind,payload,state)
            SELECT %s,'web','synthetic','{}','failed' FROM generate_series(1,55)""",
            (cs["conversation"]["id"],),
        )
    admin, _ = await browsers("admin")
    first = (await admin.get("/api/staff/deliveries")).json()
    second = (
        await admin.get("/api/staff/deliveries", params={"before": first["next_before"]})
    ).json()
    assert len(first["items"]) == 50 and len(second["items"]) == 5
    assert second["next_before"] is None
    assert len({row["id"] for row in first["items"] + second["items"]}) == 55


async def test_published_qa_text_citation_is_absolute_and_reachable(browsers):
    admin, manager, customer, row = await candidate(browsers)
    base = "/api/staff/knowledge/review/" + row["id"]
    row = (
        await manager.post(
            base + "/edit",
            json={
                "expected_revision": row["revision"],
                "question": row["question"],
                "answer": "Откройте раздел Модераторий и проверьте настройки профиля. Доступные параметры зависят от роли пользователя.",
                "product": "store",
                "audience": "buyer",
            },
        )
    ).json()
    assert (
        await admin.post(
            base + "/publish",
            json={
                "expected_revision": row["revision"],
                "privacy_reviewed": True,
                "general_knowledge": True,
            },
        )
    ).status_code == 200
    evidence = (await admin.get("/api/staff/knowledge/search?q=Модераторий")).json()["items"][0]
    text = render_text({"body": "Одобренная инструкция.", "evidence": [evidence, evidence]})
    expected = settings.public_base_url + "/api/knowledge/articles/" + row["id"]
    assert text.count(expected) == 1
    assert (await customer.get("/api/knowledge/articles/" + row["id"])).status_code == 200


@pytest.mark.parametrize(
    "url",
    [
        "//evil.invalid",
        "/api/knowledge/articles/../secret",
        "/api/knowledge/articles/" + str(uuid4()) + "?next=https://evil.invalid",
        "/api/knowledge/articles/%2e%2e",
        "javascript:alert(1)",
        "http://external.invalid",
        "https://user:pass@external.invalid",
    ],
)
def test_text_citation_rejects_untrusted_routes(url):
    assert citation_url(url) is None


def test_text_citation_external_and_configured_origin(monkeypatch):
    import app.channel_rendering as rendering

    config = Settings(public_base_url="https://support.example.invalid")
    monkeypatch.setattr(rendering, "settings", config)
    path = "/api/knowledge/articles/" + str(uuid4())
    assert citation_url(path) == config.public_base_url + path
    assert citation_url("https://docs.softline.com/help") == "https://docs.softline.com/help"
    for invalid in (
        "http://external.invalid",
        "https://user@external.invalid",
        "https://host.invalid/path",
        "https://host.invalid?x=1",
        "https://host.invalid#fragment",
        "https://host.invalid\\evil",
        "https://host.invalid:bad",
    ):
        with pytest.raises(RuntimeError):
            Settings(public_base_url=invalid).validate_public_base_url()
