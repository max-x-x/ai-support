import pytest

from app.origins import valid_widget_origin


@pytest.mark.parametrize(
    "value",
    ["https://demo.itc-hub.ru", "https://example.org:8443", "http://localhost:21882"],
)
def test_serialized_origins(value):
    assert valid_widget_origin(value)


@pytest.mark.parametrize(
    "value",
    [
        "http://public.example",
        "https://*.example.org",
        "https://user:pass@example.org",
        "https://example.org/",
        "https://example.org?x=1",
        "https://example.org#x",
        "https://EXAMPLE.org",
        "https://example.org:443",
        "https://example.org:65536",
        "https://example.org:0",
        "https://example.org\\@evil.org",
        "https://example.org\n",
        "https://example..org",
        "https://-example.org",
        "null",
    ],
)
def test_unsafe_or_noncanonical_origins(value):
    assert not valid_widget_origin(value)


async def test_public_widget_origin_requires_admin_registration(browsers):
    admin, _ = await browsers("admin")
    visitor, _ = await browsers()
    origin = "https://demo.itc-hub.ru"
    headers = {"Origin": origin, "Sec-Fetch-Site": "cross-site"}
    body = {"site_id": "server-demo"}
    assert (
        await visitor.post("/api/widget/bootstrap", json=body, headers=headers)
    ).status_code == 403
    response = await admin.post(
        "/api/staff/integrations/sites",
        json={
            "id": "server-demo",
            "name": "Server demo",
            "origins": [origin],
            "expected_revision": 0,
        },
    )
    assert response.status_code == 200
    response = await visitor.post("/api/widget/bootstrap", json=body, headers=headers)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "set-cookie" not in response.headers
    rejected = await visitor.post(
        "/api/widget/bootstrap", json=body, headers={"Origin": "https://demo.itc-hub.ru.evil.org"}
    )
    assert rejected.status_code == 403
