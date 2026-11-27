import asyncio
import os
from uuid import uuid4

import psycopg
import pytest

from app.channels import FixtureAdapter, InboundEvent, adapters
from app.db import many, one, pool
from app.router import ingest
from app.worker import process_one


async def send(
    c, conversation_id, text="Нужна лицензия", external_id=None, epoch=None, role="client"
):
    return await c.post(
        f"/api/{role}/conversations/{conversation_id}/messages",
        json={"text": text, "external_id": external_id or str(uuid4()), "expected_epoch": epoch},
    )


async def drain():
    count = 0
    while await process_one():
        count += 1
        assert count < 100
    return count


async def test_manual_flow_and_durable_history(browsers):
    client, s = await browsers()
    manager, _m = await browsers("one")
    cid = s["conversation"]["id"]
    assert (await send(client, cid)).status_code == 200
    queue = (await manager.get("/api/staff/conversations")).json()["items"]
    assert len(queue) == 1 and queue[0]["status"] == "waiting_for_manager"
    claim = await manager.post(f"/api/staff/conversations/{cid}/claim", json={"expected_epoch": 0})
    assert claim.status_code == 200
    assert (
        await send(manager, cid, "Уточните число рабочих мест.", epoch=1, role="staff")
    ).status_code == 200
    assert await drain() == 3
    restored = (await client.get("/api/client/session")).json()
    assert restored["conversation"]["id"] == cid
    assert [m["seq"] for m in restored["conversation"]["messages"]] == [1, 2]
    assert restored["conversation"]["messages"][-1]["body"] == "Уточните число рабочих мест."
    async with pool.connection() as conn:
        receipts = await many(conn, "SELECT state,receipt FROM outbox ORDER BY id")
        assert all(
            r["state"] == "delivered" and r["receipt"]["status"] == "accepted" for r in receipts
        )


async def test_concurrent_duplicate_is_once_and_changed_content_conflicts(browsers):
    c, s = await browsers()
    cid, mid = s["conversation"]["id"], str(uuid4())
    replies = await asyncio.gather(*[send(c, cid, external_id=mid) for _ in range(5)])
    assert all(r.status_code == 200 for r in replies)
    assert len({r.json()["message_id"] for r in replies}) == 1
    assert sum(not r.json()["duplicate"] for r in replies) == 1
    assert (await send(c, cid, "Изменённый текст", external_id=mid)).status_code == 409
    async with pool.connection() as conn:
        assert (await one(conn, "SELECT count(*) AS n FROM messages"))["n"] == 1
        assert (await one(conn, "SELECT count(*) AS n FROM outbox"))["n"] == 1


async def test_sessions_csrf_origin_and_roles(browsers):
    a, sa = await browsers()
    b, _sb = await browsers()
    cid = sa["conversation"]["id"]
    assert (await b.get(f"/api/client/conversations/{cid}")).status_code == 404
    assert (await send(b, cid)).status_code == 404
    a.headers["X-CSRF-Token"] = "wrong"
    assert (await send(a, cid)).status_code == 403
    a.headers["X-CSRF-Token"] = sa["csrf"]
    a.headers["Origin"] = "https://untrusted.invalid"
    assert (await send(a, cid)).status_code == 403
    assert (await b.get("/api/staff/conversations")).status_code == 401
    manager, _ = await browsers("one")
    admin, _ = await browsers("admin")
    assert (await manager.get("/api/staff/users")).status_code == 403
    users = await admin.get("/api/staff/users")
    assert users.status_code == 200 and "password_hash" not in users.text
    assert (await manager.post("/api/staff/logout", json={})).status_code == 200
    assert (await manager.get("/api/staff/session")).status_code == 401


async def test_two_managers_claim_and_late_response_guard(browsers):
    c, s = await browsers()
    m1, _s1 = await browsers("one")
    m2, _s2 = await browsers("two")
    cid = s["conversation"]["id"]
    await send(c, cid)
    results = await asyncio.gather(
        *[
            m.post(f"/api/staff/conversations/{cid}/claim", json={"expected_epoch": 0})
            for m in (m1, m2)
        ]
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    winner, loser = (m1, m2) if results[0].status_code == 200 else (m2, m1)
    mid = str(uuid4())
    assert (await send(winner, cid, "Ответ", mid, 1, "staff")).status_code == 200
    assert (await send(loser, cid, "Чужой ответ", epoch=1, role="staff")).status_code == 409
    assert (
        await winner.post(f"/api/staff/conversations/{cid}/release", json={"expected_epoch": 1})
    ).status_code == 200
    assert (
        await loser.post(f"/api/staff/conversations/{cid}/claim", json={"expected_epoch": 2})
    ).status_code == 200
    assert (await send(winner, cid, "Поздний ответ", epoch=1, role="staff")).status_code == 409
    retry = await send(winner, cid, "Ответ", mid, 1, "staff")
    assert retry.status_code == 200 and retry.json()["duplicate"]


async def test_closed_conversation_reopens_on_new_customer_message(browsers):
    c, s = await browsers()
    m, _ = await browsers("one")
    cid = s["conversation"]["id"]
    await send(c, cid)
    await m.post(f"/api/staff/conversations/{cid}/claim", json={"expected_epoch": 0})
    assert (
        await m.post(f"/api/staff/conversations/{cid}/close", json={"expected_epoch": 1})
    ).status_code == 200
    await send(c, cid, "Ещё вопрос")
    state = (await c.get(f"/api/client/conversations/{cid}")).json()
    assert (
        state["status"] == "waiting_for_manager"
        and state["owner_id"] is None
        and state["owner_epoch"] == 3
    )
    assert len(state["messages"]) == 2


async def test_fixture_channel_uses_same_domain_without_changes(browsers):
    _c, s = await browsers()
    cid = s["conversation"]["id"]
    adapters["fixture"] = FixtureAdapter()
    try:
        async with pool.connection() as conn:
            binding = await one(
                conn,
                "UPDATE channel_bindings SET channel='fixture' WHERE conversation_id=%s RETURNING *",
                (cid,),
            )
        event = InboundEvent(
            "fixture",
            binding["account_id"],
            binding["external_thread_id"],
            "external-1",
            "  Тестовый транспорт  ",
            "fixture-user",
            "Тест",
        )
        first = await ingest(event)
        second = await ingest(event)
        assert first["message_id"] == second["message_id"] and second["duplicate"]
        assert await drain() == 1
        async with pool.connection() as conn:
            row = await one(conn, "SELECT receipt FROM outbox")
            assert row["receipt"]["transport"] == "fixture"
    finally:
        adapters.pop("fixture", None)


async def test_worker_atomic_failure_retry_and_order(browsers):
    c, s = await browsers()
    cid = s["conversation"]["id"]
    await send(c, cid, "Первое")
    await send(c, cid, "Второе")
    original = adapters["web"]

    class FailAfterPublish(FixtureAdapter):
        async def deliver(self, event, publish):
            await publish(event)
            raise RuntimeError("synthetic failure")

    adapters["web"] = FailAfterPublish()
    try:
        assert await process_one()
        async with pool.connection() as conn:
            assert (await one(conn, "SELECT count(*) AS n FROM stream_events"))["n"] == 0
            rows = await many(conn, "SELECT attempts,state FROM outbox ORDER BY id")
            assert rows[0]["attempts"] == 1 and rows[1]["attempts"] == 0
        assert not await process_one()  # second message cannot overtake first
    finally:
        adapters["web"] = original
    async with pool.connection() as conn:
        await conn.execute("UPDATE outbox SET available_at=now()")
    assert await drain() == 2
    assert not await process_one()
    async with pool.connection() as conn:
        rows = await many(conn, "SELECT payload FROM stream_events ORDER BY id")
        assert [r["payload"]["revision"] for r in rows] == [1, 2]


async def test_concurrent_workers_durable_replay_cursor(browsers):
    a, sa = await browsers()
    b, sb = await browsers()
    for n in range(6):
        await send(a, sa["conversation"]["id"], f"A{n}")
        await send(b, sb["conversation"]["id"], f"B{n}")
    await asyncio.gather(drain(), drain(), drain())
    async with pool.connection() as conn:
        rows = await many(conn, "SELECT id,conversation_id,payload FROM stream_events ORDER BY id")
        assert len(rows) == 12
        last = rows[4]["id"]
        replay = await many(
            conn,
            "SELECT id FROM stream_events WHERE id>%s AND conversation_id=%s ORDER BY id",
            (last, sa["conversation"]["id"]),
        )
        assert [r["id"] for r in replay] == [
            r["id"]
            for r in rows
            if r["id"] > last and str(r["conversation_id"]) == sa["conversation"]["id"]
        ]
        for s in (sa, sb):
            assert [
                r["payload"]["revision"]
                for r in rows
                if str(r["conversation_id"]) == s["conversation"]["id"]
            ] == list(range(1, 7))


async def test_messages_immutable_and_runtime_cannot_create_tables(browsers):
    c, s = await browsers()
    await send(c, s["conversation"]["id"])
    for statement in (
        "UPDATE messages SET body='mutated'",
        "DELETE FROM messages",
        "CREATE TABLE forbidden(id int)",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            async with pool.connection() as conn:
                await conn.execute(statement)
    with (
        psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn,
        pytest.raises(psycopg.errors.RaiseException),
    ):
        conn.execute("UPDATE messages SET body='mutated'")


async def test_message_validation_and_plain_text_preservation(browsers):
    c, s = await browsers()
    cid = s["conversation"]["id"]
    for text in ("  ", "x" * 4001, "nul\x00"):
        assert (await send(c, cid, text)).status_code == 422
    text = '<script>alert("x")</script>\nВторая строка'
    assert (await send(c, cid, text)).status_code == 200
    assert (await c.get(f"/api/client/conversations/{cid}")).json()["messages"][0]["body"] == text


async def test_login_rate_limit_persists(browsers):
    c, _ = await browsers()
    for _ in range(10):
        assert (
            await c.post(
                "/api/staff/login", json={"email": "absent@test.invalid", "password": "wrong"}
            )
        ).status_code == 401
    assert (
        await c.post("/api/staff/login", json={"email": "absent@test.invalid", "password": "wrong"})
    ).status_code == 429
