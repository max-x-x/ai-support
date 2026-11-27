import os

import httpx
import psycopg
import pytest
import pytest_asyncio
from psycopg.conninfo import conninfo_to_dict

from app.main import app
from tests.test_catalog_knowledge import stage  # noqa: F401 — shared synthetic import fixture


@pytest_asyncio.fixture(scope="session", autouse=True)
async def lifecycle():
    async with app.router.lifespan_context(app):
        yield


@pytest.fixture(autouse=True)
def clean_database():
    dsn = os.environ["MIGRATION_DATABASE_URL"]
    assert conninfo_to_dict(dsn)["dbname"] == "support_test"
    with psycopg.connect(dsn) as conn:
        conn.execute("""TRUNCATE staff_sessions,client_sessions,conversations,channel_bindings,
            messages,outbox,stream_events,audit_events,login_limits,worker_heartbeats,
            data_heads,import_runs,catalog_categories,catalog_offers,knowledge_chunks,knowledge_documents,knowledge_sources,
            agent_sessions,agent_turns,agent_evidence,agent_tool_calls,sales_quotes,provider_requests,agent_permits,widget_limits CASCADE""")
        conn.execute("UPDATE agent_control SET enabled=false,mode='polza',revision=0 WHERE id=true")
        conn.execute(
            "UPDATE update_schedules SET enabled=false,revision=1,next_run_at=now()+interval '24 hours'"
        )
        conn.execute(
            """UPDATE economic_settings SET revision=1,settings='{"conversations":500,"months":6,"hosting_monthly_rub":null,"maintenance_monthly_rub":null,"labor_hour_rub":null,"manual_minutes":20,"automation_share":"0.30"}'"""
        )
        conn.execute("UPDATE agent_profile_head SET revision=1 WHERE id=true")
        conn.execute("DELETE FROM agent_profiles WHERE revision<>1")
        conn.execute(
            "DELETE FROM widget_site_versions WHERE revision<>1 OR site_id NOT IN ('demo-store','demo-partner')"
        )
        conn.execute("DELETE FROM widget_sites WHERE id NOT IN ('demo-store','demo-partner')")
        conn.execute(
            "UPDATE widget_sites s SET revision=1,enabled=true,origins=v.configuration->'origins',name=v.configuration->>'name' FROM widget_site_versions v WHERE v.site_id=s.id AND v.revision=1"
        )


@pytest_asyncio.fixture
async def browsers():
    opened = []

    async def make(role=None):
        c = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://localhost",
            headers={"Origin": "http://127.0.0.1:21880"},
        )
        opened.append(c)
        response = (
            await c.post(
                "/api/staff/login",
                json={"email": f"{role}@test.invalid", "password": "synthetic-test-password"},
            )
            if role
            else await c.get("/api/client/session")
        )
        assert response.status_code == 200, response.text
        session = response.json()
        c.headers["X-CSRF-Token"] = session["csrf"]
        return c, session

    yield make
    for c in opened:
        await c.aclose()
