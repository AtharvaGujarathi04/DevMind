import pytest

from app.core.security import hash_password, verify_password


async def test_register_login_me_flow(client):
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": "A@Example.com", "password": "correct-horse-battery", "display_name": "Ann"},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["user"]["email"] == "a@example.com"
    assert "password" not in str(body).lower().replace("password_", "")
    assert "devmind_session" in r.cookies

    r = await client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "correct-horse-battery"})
    assert r.status_code == 200
    token = r.json()["access_token"]
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["display_name"] == "Ann"


async def test_duplicate_registration_conflicts(client):
    payload = {"email": "a@example.com", "password": "correct-horse-battery", "display_name": "Ann"}
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201
    r = await client.post("/api/v1/auth/register", json=payload)
    assert r.status_code == 409 and r.json()["error"]["code"] == "conflict"


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "password": "correct-horse-battery", "display_name": "x"},
        {"email": "a@example.com", "password": "short", "display_name": "x"},
        {"email": "a@example.com", "password": "correct-horse-battery", "display_name": "   "},
    ],
)
async def test_registration_validation(client, payload):
    r = await client.post("/api/v1/auth/register", json=payload)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


async def test_login_rejects_bad_credentials_uniformly(client):
    await client.post(
        "/api/v1/auth/register",
        json={"email": "a@example.com", "password": "correct-horse-battery", "display_name": "Ann"},
    )
    wrong_pw = await client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "nope-nope-nope"})
    no_user = await client.post("/api/v1/auth/login", json={"email": "ghost@example.com", "password": "nope-nope-nope"})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json()["error"]["message"] == no_user.json()["error"]["message"]


async def test_protected_route_requires_auth(client):
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer garbage"})).status_code == 401


async def test_cookie_auth_requires_csrf_header_for_unsafe_methods(client):
    await client.post(
        "/api/v1/auth/register",
        json={"email": "a@example.com", "password": "correct-horse-battery", "display_name": "Ann"},
    )
    # cookie jar now holds the session cookie
    assert (await client.get("/api/v1/auth/me")).status_code == 200
    r = await client.patch("/api/v1/auth/me", json={"display_name": "New"})
    assert r.status_code == 403
    r = await client.patch("/api/v1/auth/me", json={"display_name": "New"}, headers={"X-Requested-With": "devmind"})
    assert r.status_code == 200 and r.json()["display_name"] == "New"


async def test_logout_clears_cookie(client):
    await client.post(
        "/api/v1/auth/register",
        json={"email": "a@example.com", "password": "correct-horse-battery", "display_name": "Ann"},
    )
    r = await client.post("/api/v1/auth/logout")
    assert r.status_code == 204
    client.cookies.clear()
    assert (await client.get("/api/v1/auth/me")).status_code == 401


def test_password_hash_is_salted_and_verifiable():
    h1, h2 = hash_password("a-long-passphrase"), hash_password("a-long-passphrase")
    assert h1 != h2 and "a-long-passphrase" not in h1
    assert verify_password("a-long-passphrase", h1)
    assert not verify_password("another", h1)
    # >72 bytes must not be truncated silently
    long_a, long_b = "x" * 80 + "A", "x" * 80 + "B"
    assert not verify_password(long_b, hash_password(long_a))


async def test_health_endpoints(client):
    assert (await client.get("/api/v1/health")).json() == {"status": "ok"}
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 200 and r.json()["pgvector"] != "missing"


async def test_rate_limit_on_auth(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    monkeypatch.setattr(get_settings(), "rate_limit_auth_per_minute", 3)
    codes = [
        (
            await client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "whatever-pw"})
        ).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]
