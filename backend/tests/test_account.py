from sqlalchemy import select

from app.core.security import decrypt_secret
from app.models import UserApiKey


async def test_llm_settings_store_key_encrypted_and_never_return_it(client, auth_headers, db):
    r = await client.put(
        "/api/v1/settings/llm",
        json={"provider": "groq", "model": "llama-3.1-8b-instant", "api_key": "gsk_supersecretkey1234"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert (
        body["saved_keys"] == [{"provider": "groq", "last4": "1234"}]
        and body["active"]["source"] == "user"
        and body["active"]["provider"] == "groq"
    )
    assert "supersecret" not in r.text
    row = await db.scalar(select(UserApiKey))
    assert row.encrypted_key != "gsk_supersecretkey1234" and "supersecret" not in row.encrypted_key
    assert decrypt_secret(row.encrypted_key) == "gsk_supersecretkey1234"
    assert "supersecret" not in (await client.get("/api/v1/settings/llm", headers=auth_headers)).text
    assert (await client.delete("/api/v1/settings/llm/keys/groq", headers=auth_headers)).status_code == 204
    after = (await client.get("/api/v1/settings/llm", headers=auth_headers)).json()
    assert after["saved_keys"] == [] and after["active"]["configured"] is False


async def test_llm_settings_validation_and_isolation(client, auth_headers, other_auth_headers):
    assert (
        await client.put("/api/v1/settings/llm", json={"provider": "evilcorp"}, headers=auth_headers)
    ).status_code == 422
    await client.put(
        "/api/v1/settings/llm", json={"provider": "openai", "api_key": "sk-test-key-123456789"}, headers=auth_headers
    )
    other = (await client.get("/api/v1/settings/llm", headers=other_auth_headers)).json()
    assert other["saved_keys"] == [] and other["user_provider"] is None


async def test_dashboard_reports_real_numbers_only(client, auth_headers):
    empty = (await client.get("/api/v1/dashboard", headers=auth_headers)).json()
    assert (
        empty["totals"]["repositories"] == 0
        and empty["totals"]["chunks"] == 0
        and empty["recent_activity"] == []
        and empty["languages"] == {}
    )


async def test_password_change(client, auth_headers):
    bad = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "wrong-password", "new_password": "a-brand-new-password"},
        headers=auth_headers,
    )
    assert bad.status_code == 401
    ok = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "correct-horse-battery", "new_password": "a-brand-new-password"},
        headers=auth_headers,
    )
    assert ok.status_code == 204
    assert (
        await client.post("/api/v1/auth/login", json={"email": "dev@example.com", "password": "a-brand-new-password"})
    ).status_code == 200
    assert (
        await client.post("/api/v1/auth/login", json={"email": "dev@example.com", "password": "correct-horse-battery"})
    ).status_code == 401


async def test_saved_key_after_secret_key_rotation_gives_clear_error(client, auth_headers, db, monkeypatch):
    import pytest

    from app.core.config import get_settings
    from app.core.errors import ServiceUnavailableError
    from app.models import User
    from app.services.llm.resolve import resolve_llm

    await client.put(
        "/api/v1/settings/llm",
        json={"provider": "groq", "model": None, "api_key": "gsk_abcdef123456"},
        headers=auth_headers,
    )
    user = await db.scalar(select(User))
    monkeypatch.setattr(get_settings(), "secret_key", "a-different-secret-key-a-different-secret-key")
    with pytest.raises(ServiceUnavailableError, match="Re-enter it in Settings"):
        await resolve_llm(db, user)
