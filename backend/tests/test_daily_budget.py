"""Financial boundaries exercised on isolated PostgreSQL, without provider egress."""

import asyncio
import os
from decimal import Decimal

import psycopg
import pytest

from app.agent_state import available
from app.db import one, pool
from app.provider import reserve, settle
from tests.test_agent import enabled as agent_enabled  # noqa: F401
from tests.test_agent import running


def sql(query, args=()):
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn:
        conn.execute(query, args)


async def configure(admin, cap, revision=0):
    response = await admin.post(
        "/api/staff/agent/budget", json={"cap_rub": str(cap), "expected_revision": revision}
    )
    assert response.status_code == 200, response.text


def live_mode():
    sql("UPDATE agent_control SET mode='polza'")
    sql("UPDATE agent_permits SET mode='polza'")


def envelope(turn):
    return {"turn_id": str(turn["id"]), "turn_nonce": turn["nonce"]}


@pytest.mark.usefixtures("agent_enabled")
async def test_switch_includes_earlier_costs_and_does_not_reset_on_edit(browsers):
    _, _, turn = await running(browsers)
    live_mode()
    rid, _ = await reserve(envelope(turn), 100)
    await settle(rid, "completed", {"cost_rub": "1.25"})
    admin, _ = await browsers("admin")
    await configure(admin, 150)
    state = (await admin.get("/api/staff/agent")).json()
    assert state["permit"]["kind"] == "daily" and state["available"]
    assert Decimal(state["permit"]["confirmed_cost_rub"]) == Decimal("1.25")
    await configure(admin, 1, 1)
    state = (await admin.get("/api/staff/agent")).json()
    assert not state["available"] and state["control"]["enabled"]
    assert Decimal(state["permit"]["remaining_rub"]) == 0
    with pytest.raises(ValueError, match="budget_exhausted"):
        await reserve(envelope(turn), 100)
    await configure(admin, 150, 2)
    state = (await admin.get("/api/staff/agent")).json()
    assert state["available"]
    assert Decimal(state["permit"]["confirmed_cost_rub"]) == Decimal("1.25")
    async with pool.connection() as conn:
        assert (
            await one(conn, "SELECT count(*) AS n FROM audit_events WHERE action='agent.budget'")
        )["n"] == 3
        assert (await one(conn, "SELECT count(*) AS n FROM agent_permits WHERE NOT closed"))[
            "n"
        ] == 1


@pytest.mark.usefixtures("agent_enabled")
async def test_daily_reservations_are_atomic_under_parallel_requests(browsers):
    _, _, first = await running(browsers)
    live_mode()
    admin, _ = await browsers("admin")
    await configure(admin, 14)
    results = await asyncio.gather(
        *(reserve(envelope(first), 100) for _ in range(4)), return_exceptions=True
    )
    assert sum(isinstance(r, tuple) for r in results) == 2
    assert sum(isinstance(r, ValueError) for r in results) == 2
    state = (await admin.get("/api/staff/agent")).json()
    assert not state["available"]
    assert Decimal(state["permit"]["unknown_or_active_reserve_rub"]) == 14


@pytest.mark.usefixtures("agent_enabled")
async def test_next_moscow_day_restores_budget_but_carries_unknowns(browsers):
    _, _, turn = await running(browsers)
    live_mode()
    admin, _ = await browsers("admin")
    await configure(admin, 14)
    first, _ = await reserve(envelope(turn), 100)
    second, _ = await reserve(envelope(turn), 100)
    await settle(first, "completed", {"cost_rub": "5"})
    await settle(second, "interrupted_unknown_cost")
    async with pool.connection() as conn:
        assert not await available(conn)
    # A day rollover changes the accounting window, never the ledger/reservation.
    sql("UPDATE provider_requests SET budget_day=(now() AT TIME ZONE 'Europe/Moscow')::date-1")
    state = (await admin.get("/api/staff/agent")).json()
    assert state["available"]
    assert Decimal(state["permit"]["confirmed_cost_rub"]) == 0
    assert Decimal(state["permit"]["unknown_or_active_reserve_rub"]) == 7
    third, _ = await reserve(envelope(turn), 100)
    async with pool.connection() as conn:
        assert not await available(conn)
    # Late settlement belongs to the original day and releases only its reservation.
    await settle(second, "completed", {"cost_rub": "1"})
    await settle(third, "completed", {"cost_rub": "1"})
    state = (await admin.get("/api/staff/agent")).json()
    assert state["available"] and Decimal(state["permit"]["confirmed_cost_rub"]) == 1
    await admin.post("/api/staff/agent/control", json={"enabled": False, "expected_revision": 1})
    sql("UPDATE provider_requests SET budget_day=budget_day-1")
    assert not (await admin.get("/api/staff/agent")).json()["available"]


@pytest.mark.usefixtures("agent_enabled")
async def test_daily_has_no_two_hour_or_hundred_call_expiry(browsers):
    _, _, turn = await running(browsers)
    live_mode()
    admin, _ = await browsers("admin")
    await configure(admin, 150)
    sql("UPDATE agent_permits SET expires_at=now()-interval '3 hours' WHERE kind='daily'")
    sql(
        """INSERT INTO provider_requests(id,turn_id,permit_id,mode,reserve_rub,cost_rub,input_bytes,status)
        SELECT gen_random_uuid(),%s,p.id,'polza',7,0.01,10,'completed'
        FROM agent_permits p CROSS JOIN generate_series(1,110) WHERE p.kind='daily'""",
        (turn["id"],),
    )
    rid, _ = await reserve(envelope(turn), 100)
    await settle(rid, "completed", {"cost_rub": "0.1"})
    state = (await admin.get("/api/staff/agent")).json()
    assert state["available"] and state["permit"]["requests"] == 111
    assert Decimal(state["permit"]["confirmed_cost_rub"]) == Decimal("1.2")


async def test_budget_rbac_csrf_revision_and_decimal_validation(browsers):
    admin, _ = await browsers("admin")
    manager, _ = await browsers("one")
    visitor, _ = await browsers()
    data = {"cap_rub": "150", "expected_revision": 0}
    for actor, code in ((manager, 403), (visitor, 401)):
        assert (await actor.post("/api/staff/agent/budget", json=data)).status_code == code
    assert (
        await admin.post("/api/staff/agent/budget", json=data, headers={"X-CSRF-Token": "invalid"})
    ).status_code == 403
    for value in ("0", "-1", "NaN", "Infinity", "150.001", "10000.01"):
        assert (
            await admin.post("/api/staff/agent/budget", json={**data, "cap_rub": value})
        ).status_code == 422
    await configure(admin, 150)
    assert (await admin.post("/api/staff/agent/budget", json=data)).status_code == 409
    assert not (await admin.get("/api/staff/agent")).json()["control"]["enabled"]


@pytest.mark.usefixtures("agent_enabled")
async def test_daily_provider_overrun_stops_agent(browsers):
    _, _, turn = await running(browsers)
    live_mode()
    admin, _ = await browsers("admin")
    await configure(admin, 150)
    rid, _ = await reserve(envelope(turn), 100)
    await settle(rid, "completed", {"cost_rub": "7.01"})
    state = (await admin.get("/api/staff/agent")).json()
    assert state["permit"]["closed"] and not state["control"]["enabled"]


async def test_moscow_calendar_boundary_and_persisted_request_day():
    async with pool.connection() as conn:
        row = await one(
            conn,
            """SELECT
        ('2026-11-27 20:59:59+00'::timestamptz AT TIME ZONE 'Europe/Moscow')::date AS before,
        ('2026-11-27 21:00:00+00'::timestamptz AT TIME ZONE 'Europe/Moscow')::date AS after""",
        )
        assert str(row["before"]) == "2026-11-27" and str(row["after"]) == "2026-11-28"
