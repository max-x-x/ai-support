import json
from uuid import uuid4

from psycopg.types.json import Jsonb

from app.agent_runtime import context_for
from app.db import many, one, pool
from app.domain import append_message

ORIGIN = "http://127.0.0.1:21882"
APP = "http://127.0.0.1:21880"


async def widget(c, site="demo-store", origin=ORIGIN, token=None):
    headers = {"Origin": origin, "Sec-Fetch-Site": "cross-site"}
    if token:
        headers["Authorization"] = "Bearer " + token
    response = await c.post("/api/widget/bootstrap", json={"site_id": site}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["access-control-allow-origin"] == origin
    assert (
        "set-cookie" not in response.headers
        and "access-control-allow-credentials" not in response.headers
    )
    credential = response.json()["token"]
    c.headers.update(
        {
            "Authorization": "Bearer " + credential,
            "X-Widget-Site": site,
            "X-Widget-Origin": origin,
            "Origin": APP,
        }
    )
    state = await c.get("/api/widget/session")
    assert state.status_code == 200, state.text
    return credential, state.json()


async def test_widget_session_is_cookie_independent_reusable_and_scoped(browsers):
    a, _ = await browsers()
    b, _ = await browsers()
    token, s = await widget(a)
    a.cookies.clear()
    cid = s["conversation"]["id"]
    msg = {"external_id": str(uuid4()), "text": "Обращение с сайта A"}
    first = await a.post(f"/api/widget/conversations/{cid}/messages", json=msg)
    assert first.status_code == 200
    assert (await a.post(f"/api/widget/conversations/{cid}/messages", json=msg)).json()["duplicate"]
    _token, other = await widget(b, "demo-partner", "http://localhost:21882")
    assert other["conversation"]["id"] != cid
    assert (await b.get(f"/api/widget/conversations/{cid}")).status_code == 404
    b.headers["Authorization"] = "Bearer " + token
    assert (await b.get("/api/widget/session")).status_code == 401
    _token, restored = await widget(a, token=token)
    assert restored["conversation"]["messages"][0]["body"] == msg["text"]
    assert restored["conversation"]["site_name"] == "Softline · демосайт"
    assert (await a.get("/api/staff/session")).status_code == 401


async def test_widget_origins_cors_and_token_urls_are_rejected(browsers):
    c, _ = await browsers()
    for origin in ("null", "https://evil.invalid", "http://127.0.0.1:21882.evil.invalid"):
        r = await c.post(
            "/api/widget/bootstrap", json={"site_id": "demo-store"}, headers={"Origin": origin}
        )
        assert r.status_code == 403 and "access-control-allow-origin" not in r.headers
    preflight = await c.options(
        "/api/widget/bootstrap",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert preflight.status_code == 204
    assert preflight.headers["access-control-allow-origin"] == ORIGIN
    r = await c.post(
        "/api/widget/bootstrap", json={"site_id": "demo-partner"}, headers={"Origin": ORIGIN}
    )
    assert r.status_code == 403
    token, s = await widget(c)
    c.headers.pop("Authorization")
    assert (await c.get("/api/widget/session?token=" + token)).status_code == 401
    assert (
        await c.post(f"/api/widget/conversations/{s['conversation']['id']}/handoff", json={})
    ).status_code == 401


async def test_site_version_roles_revocation_and_conflicts(browsers):
    manager, _ = await browsers("one")
    admin, _ = await browsers("admin")
    c, _ = await browsers()
    _token, s = await widget(c)
    update = {
        "id": "demo-store",
        "name": "Новая витрина",
        "origins": [ORIGIN],
        "enabled": False,
        "expected_revision": 1,
    }
    assert (await manager.post("/api/staff/integrations/sites", json=update)).status_code == 403
    assert (await admin.post("/api/staff/integrations/sites", json=update)).status_code == 200
    assert (await c.get("/api/widget/session")).status_code == 401
    assert (await admin.post("/api/staff/integrations/sites", json=update)).status_code == 409
    assert (
        await admin.post(
            "/api/staff/integrations/sites", json={**update, "name": "   ", "expected_revision": 2}
        )
    ).status_code == 422
    for origin in (
        "https://public.example",
        "http://localhost:123/path",
        "http://a@localhost:123",
        "http://localhost:123#fragment",
    ):
        assert (
            await admin.post(
                "/api/staff/integrations/sites",
                json={**update, "expected_revision": 2, "origins": [origin]},
            )
        ).status_code == 422
    history = (await admin.get("/api/staff/integrations")).json()["versions"]
    assert sum(v["site_id"] == "demo-store" for v in history) == 2
    assert (
        await manager.get(f"/api/staff/conversations/{s['conversation']['id']}")
    ).status_code == 200


async def test_profile_versions_and_protected_rules(browsers):
    admin, _ = await browsers("admin")
    manager, _ = await browsers("one")
    current = (await admin.get("/api/staff/agent/profile")).json()["active"]
    settings = {**current["settings"], "tone": "formal", "clarify_limit": 1}
    data = {"expected_revision": current["revision"], "settings": settings}
    assert (
        await admin.post(
            "/api/staff/agent/profile",
            json={**data, "settings": {**settings, "greeting": " " * 20}},
        )
    ).status_code == 422
    assert (await manager.post("/api/staff/agent/profile", json=data)).status_code == 403
    assert (
        await admin.post(
            "/api/staff/agent/profile",
            json={**data, "settings": {**settings, "discount_percent": 50}},
        )
    ).status_code == 422
    assert (await admin.post("/api/staff/agent/profile", json=data)).status_code == 200
    assert (await admin.post("/api/staff/agent/profile", json=data)).status_code == 409
    history = (await manager.get("/api/staff/agent/profile")).json()
    assert len(history["history"]) == 2 and history["protected"]["discount_percent"] == 5
    _c, s = await browsers()
    cid = s["conversation"]["id"]
    async with pool.connection() as conn:
        await conn.execute("UPDATE conversations SET status='bot_active' WHERE id=%s", (cid,))
        from app.agent_state import enqueue

        mid = uuid4()
        await conn.execute(
            "INSERT INTO messages(id,conversation_id,seq,author_role,sender_key,author_label,body,external_message_id) VALUES(%s,%s,1,'customer','test','Клиент','Тест','1')",
            (mid, cid),
        )
        conversation = await one(conn, "SELECT * FROM conversations WHERE id=%s", (cid,))
        await enqueue(conn, conversation, mid, 1)
        turn = await one(conn, "SELECT * FROM agent_turns WHERE conversation_id=%s", (cid,))
    assert turn["profile_revision"] == history["active"]["revision"]
    await admin.post(
        "/api/staff/agent/profile",
        json={
            "expected_revision": turn["profile_revision"],
            "settings": {**settings, "tone": "friendly"},
        },
    )
    async with pool.connection() as conn:
        context = json.loads(await context_for(conn, turn))
        assert "деловой" in context["communication_profile"]["prompt"]


async def test_selection_requires_observed_offer_and_remains_in_context(browsers):
    c, s = await browsers()
    other, _ = await browsers()
    cid = s["conversation"]["id"]
    path = f"/api/client/conversations/{cid}/selection"
    body = {"offer_id": "123", "selected": True}
    assert (await c.post(path, json=body)).status_code == 409
    assert (await other.post(path, json=body)).status_code == 404
    await append_message(
        cid,
        sender_key="customer",
        author_role="customer",
        author_label="Клиент",
        text="Выбор",
        external_id="synthetic",
    )
    async with pool.connection() as conn:
        await conn.execute(
            "INSERT INTO messages(id,conversation_id,seq,author_role,sender_key,author_label,body,external_message_id,presentation) VALUES(%s,%s,2,'assistant','test','ИИ','Предложение','2',%s)",
            (
                uuid4(),
                cid,
                Jsonb(
                    {
                        "offers": [
                            {
                                "offer_id": "123",
                                "name": "Лицензия",
                                "url": "https://store.softline.ru/",
                            }
                        ]
                    }
                ),
            ),
        )
    for _ in range(2):
        response = await c.post(path, json=body)
        assert response.status_code == 200 and len(response.json()["selected_offers"]) == 1
    assert (await c.post(path, json={**body, "selected": False})).json()["selected_offers"] == []


async def test_metrics_and_profile_read_are_protected(browsers):
    manager, _ = await browsers("one")
    anon, _ = await browsers()
    assert (await anon.get("/api/staff/metrics")).status_code == 401
    response = await manager.get("/api/staff/metrics")
    assert response.status_code == 200 and response.json()["resolution_rate"] is None
    async with pool.connection() as conn:
        assert len(await many(conn, "SELECT * FROM agent_profiles")) == 1
