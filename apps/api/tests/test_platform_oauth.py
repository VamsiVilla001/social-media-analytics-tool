"""Platform sign-in: state handling, token exchange, storage and refresh.

The providers themselves are stubbed — these tests are about *our* half of the flow:
that state is single-use and scoped, that tokens land encrypted, that a re-sign-in
updates rather than duplicates, and that an expiring token is renewed before use.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.connections import oauth, service
from app.core.config import settings
from app.core.crypto import decrypt_secret
from app.core.enums import ConnectionStatus, Platform
from app.models import OAuthState, PlatformConnection


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    """Pretend both provider apps are registered."""
    monkeypatch.setattr(settings, "google_client_id", "google-client-id")
    monkeypatch.setattr(settings, "google_client_secret", "google-client-secret")
    monkeypatch.setattr(settings, "meta_app_id", "meta-app-id")
    monkeypatch.setattr(settings, "meta_app_secret", "meta-app-secret")
    monkeypatch.setattr(settings, "public_api_url", "https://api.tesseract.test")
    monkeypatch.setattr(settings, "web_base_url", "https://si.tesseract.test")


def _bundle(**overrides) -> oauth.TokenBundle:
    payload = {
        "access_token": "ya29.new-access-token",
        "refresh_token": "1//refresh-token",
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        "scopes": ["https://www.googleapis.com/auth/youtube.readonly"],
        "account_id": "UC_tesseract",
        "account_label": "Tesseract Esports",
    }
    payload.update(overrides)
    return oauth.TokenBundle(**payload)


# ---------------------------------------------------------------------------
# Provider metadata
# ---------------------------------------------------------------------------


async def test_providers_are_listed_with_their_redirect_uri(client, auth_headers):
    response = await client.get(
        "/api/connections/oauth/providers", headers=auth_headers["VIEWER"]
    )
    assert response.status_code == 200
    providers = {item["provider"]: item for item in response.json()}

    assert providers["google"]["platform"] == "YOUTUBE"
    assert providers["meta"]["platform"] == "INSTAGRAM"
    assert all(item["configured"] for item in providers.values())
    assert providers["google"]["redirect_uri"] == (
        "https://api.tesseract.test/api/connections/oauth/callback/google"
    )
    # The operator needs to know what they are granting.
    assert any("youtube" in scope for scope in providers["google"]["scopes"])
    assert "instagram_manage_comments" in providers["meta"]["scopes"]


async def test_unconfigured_provider_is_reported_not_hidden(
    client, auth_headers, monkeypatch
):
    monkeypatch.setattr(settings, "meta_app_id", "")
    monkeypatch.setattr(settings, "meta_app_secret", "")
    response = await client.get(
        "/api/connections/oauth/providers", headers=auth_headers["ADMIN"]
    )
    providers = {item["provider"]: item for item in response.json()}
    assert providers["meta"]["configured"] is False
    assert "META_APP_ID" in providers["meta"]["setup_hint"]


# ---------------------------------------------------------------------------
# Starting a sign-in
# ---------------------------------------------------------------------------


async def test_start_returns_an_authorization_url_with_pkce(client, auth_headers, db):
    response = await client.post(
        "/api/connections/oauth/YOUTUBE/start",
        headers=auth_headers["ADMIN"],
        json={"name": "Broadcast desk"},
    )
    assert response.status_code == 200
    body = response.json()

    assert body["authorization_url"].startswith(
        "https://accounts.google.com/o/oauth2/v2/auth?"
    )
    assert "code_challenge=" in body["authorization_url"]
    assert "code_challenge_method=S256" in body["authorization_url"]
    # Without these Google never returns a refresh token.
    assert "access_type=offline" in body["authorization_url"]
    assert "prompt=consent" in body["authorization_url"]
    assert f"state={body['state']}" in body["authorization_url"]

    stored = await db.scalar(select(OAuthState).where(OAuthState.state == body["state"]))
    assert stored is not None
    assert stored.provider == "google"
    assert stored.code_verifier
    assert stored.connection_name == "Broadcast desk"


async def test_meta_start_has_no_pkce_but_requests_comment_scopes(client, auth_headers):
    response = await client.post(
        "/api/connections/oauth/INSTAGRAM/start",
        headers=auth_headers["ADMIN"],
        json={},
    )
    url = response.json()["authorization_url"]
    assert url.startswith("https://www.facebook.com/")
    assert "code_challenge" not in url
    assert "instagram_manage_comments" in url


async def test_only_admins_can_start_a_sign_in(client, auth_headers):
    for role in ("ANALYST", "VIEWER"):
        response = await client.post(
            "/api/connections/oauth/YOUTUBE/start",
            headers=auth_headers[role],
            json={},
        )
        assert response.status_code == 403


async def test_start_fails_clearly_when_the_provider_is_not_configured(
    client, auth_headers, monkeypatch
):
    monkeypatch.setattr(settings, "google_client_id", "")
    monkeypatch.setattr(settings, "google_client_secret", "")
    response = await client.post(
        "/api/connections/oauth/YOUTUBE/start", headers=auth_headers["ADMIN"], json={}
    )
    assert response.status_code == 422
    assert "not configured" in response.json()["error"]["message"]


async def test_start_rejects_an_absolute_return_path(client, auth_headers):
    response = await client.post(
        "/api/connections/oauth/YOUTUBE/start",
        headers=auth_headers["ADMIN"],
        json={"return_path": "https://evil.example/steal"},
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Callback
# ---------------------------------------------------------------------------


async def _start(client, headers, platform="YOUTUBE", **payload) -> str:
    response = await client.post(
        f"/api/connections/oauth/{platform}/start", headers=headers, json=payload
    )
    assert response.status_code == 200
    return response.json()["state"]


async def test_callback_stores_an_encrypted_connection(
    client, auth_headers, db, monkeypatch
):
    state = await _start(client, auth_headers["ADMIN"])

    async def fake_exchange(provider, *, code, code_verifier):
        assert code == "auth-code-123"
        assert code_verifier  # PKCE verifier round-tripped from the stored state
        return _bundle()

    monkeypatch.setattr(oauth, "exchange_code", fake_exchange)

    response = await client.get(
        "/api/connections/oauth/callback/google",
        params={"code": "auth-code-123", "state": state},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith(
        "https://si.tesseract.test/connections?"
    )
    assert "oauth=success" in response.headers["location"]

    connection = await db.scalar(
        select(PlatformConnection).where(PlatformConnection.platform == Platform.YOUTUBE)
    )
    assert connection is not None
    assert connection.auth_provider == "google"
    assert connection.credential_type == "OAUTH"
    assert connection.status is ConnectionStatus.CONNECTED
    assert connection.account_label == "Tesseract Esports"
    # Tokens are encrypted at rest, and the hint never reveals the whole secret.
    assert connection.encrypted_secret != "ya29.new-access-token"
    assert decrypt_secret(connection.encrypted_secret) == "ya29.new-access-token"
    assert decrypt_secret(connection.encrypted_refresh_token) == "1//refresh-token"
    assert "ya29.new-access-token" not in (connection.secret_hint or "")


async def test_callback_state_is_single_use(client, auth_headers, db, monkeypatch):
    state = await _start(client, auth_headers["ADMIN"])
    monkeypatch.setattr(
        oauth, "exchange_code", lambda *a, **k: _async(_bundle())
    )

    first = await client.get(
        "/api/connections/oauth/callback/google",
        params={"code": "code-1", "state": state},
        follow_redirects=False,
    )
    assert "oauth=success" in first.headers["location"]

    replay = await client.get(
        "/api/connections/oauth/callback/google",
        params={"code": "code-1", "state": state},
        follow_redirects=False,
    )
    assert "oauth=error" in replay.headers["location"]

    count = len(
        (await db.scalars(select(PlatformConnection))).all()
    )
    assert count == 1


async def test_callback_rejects_an_unknown_state(client):
    response = await client.get(
        "/api/connections/oauth/callback/google",
        params={"code": "x", "state": "not-a-real-state"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "oauth=error" in response.headers["location"]


async def test_callback_rejects_an_expired_state(client, auth_headers, db):
    state = await _start(client, auth_headers["ADMIN"])
    record = await db.scalar(select(OAuthState).where(OAuthState.state == state))
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db.commit()

    response = await client.get(
        "/api/connections/oauth/callback/google",
        params={"code": "x", "state": state},
        follow_redirects=False,
    )
    assert "oauth=error" in response.headers["location"]
    assert "expired" in response.headers["location"].lower()


async def test_callback_rejects_a_provider_mismatch(client, auth_headers):
    state = await _start(client, auth_headers["ADMIN"], platform="YOUTUBE")
    response = await client.get(
        "/api/connections/oauth/callback/meta",
        params={"code": "x", "state": state},
        follow_redirects=False,
    )
    assert "oauth=error" in response.headers["location"]


async def test_user_denial_bounces_back_with_the_reason(client, auth_headers):
    state = await _start(client, auth_headers["ADMIN"])
    response = await client.get(
        "/api/connections/oauth/callback/google",
        params={
            "state": state,
            "error": "access_denied",
            "error_description": "The user denied the request",
        },
        follow_redirects=False,
    )
    assert "oauth=error" in response.headers["location"]
    assert "denied" in response.headers["location"]


async def test_re_signin_updates_the_same_account_instead_of_duplicating(
    client, auth_headers, db, monkeypatch
):
    monkeypatch.setattr(
        oauth, "exchange_code", lambda *a, **k: _async(_bundle())
    )
    for _ in range(2):
        state = await _start(client, auth_headers["ADMIN"])
        await client.get(
            "/api/connections/oauth/callback/google",
            params={"code": "code", "state": state},
            follow_redirects=False,
        )

    connections = list((await db.scalars(select(PlatformConnection))).all())
    assert len(connections) == 1
    assert connections[0].account_id == "UC_tesseract"


# ---------------------------------------------------------------------------
# Refresh
# ---------------------------------------------------------------------------


def _async(value):
    async def _run(*_args, **_kwargs):
        return value

    return _run()


async def test_expiring_token_is_refreshed_before_use(db, monkeypatch):
    from app.core.crypto import encrypt_secret

    connection = PlatformConnection(
        name="YouTube desk",
        platform=Platform.YOUTUBE,
        credential_type="OAUTH",
        auth_provider="google",
        encrypted_secret=encrypt_secret("old-access-token"),
        encrypted_refresh_token=encrypt_secret("the-refresh-token"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(seconds=30),
        status=ConnectionStatus.CONNECTED,
    )
    db.add(connection)
    await db.commit()

    async def fake_refresh(provider, current, refresh_token):
        assert refresh_token == "the-refresh-token"
        return _bundle(access_token="brand-new-token", account_label=None)

    monkeypatch.setattr(oauth, "refresh", fake_refresh)

    secret, _config = await service.resolve_credential(db, connection)
    assert secret == "brand-new-token"
    await db.refresh(connection)
    assert decrypt_secret(connection.encrypted_secret) == "brand-new-token"
    assert connection.status is ConnectionStatus.CONNECTED


async def test_a_valid_token_is_not_refreshed(db, monkeypatch):
    from app.core.crypto import encrypt_secret

    connection = PlatformConnection(
        name="YouTube desk",
        platform=Platform.YOUTUBE,
        credential_type="OAUTH",
        auth_provider="google",
        encrypted_secret=encrypt_secret("still-valid"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=6),
        status=ConnectionStatus.CONNECTED,
    )
    db.add(connection)
    await db.commit()

    def explode(*_args, **_kwargs):  # pragma: no cover - must not be called
        raise AssertionError("refresh should not have been attempted")

    monkeypatch.setattr(oauth, "refresh", explode)
    secret, _ = await service.resolve_credential(db, connection)
    assert secret == "still-valid"


async def test_failed_refresh_marks_the_connection_auth_required(db, monkeypatch):
    from app.connectors.base.errors import AuthError
    from app.core.crypto import encrypt_secret

    connection = PlatformConnection(
        name="YouTube desk",
        platform=Platform.YOUTUBE,
        credential_type="OAUTH",
        auth_provider="google",
        encrypted_secret=encrypt_secret("expiring"),
        encrypted_refresh_token=encrypt_secret("revoked"),
        token_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        status=ConnectionStatus.CONNECTED,
    )
    db.add(connection)
    await db.commit()

    async def fake_refresh(*_args, **_kwargs):
        raise AuthError("refresh token revoked")

    monkeypatch.setattr(oauth, "refresh", fake_refresh)

    # Degrades rather than raising: the collector must keep running.
    secret, _ = await service.resolve_credential(db, connection)
    assert secret == "expiring"
    assert connection.status is ConnectionStatus.AUTH_REQUIRED
    assert "revoked" in (connection.last_error or "")


async def test_inactive_connection_yields_no_credential(db):
    from app.core.crypto import encrypt_secret

    connection = PlatformConnection(
        name="Disabled",
        platform=Platform.YOUTUBE,
        credential_type="API_KEY",
        encrypted_secret=encrypt_secret("AIzaSomeKey"),
        is_active=False,
    )
    db.add(connection)
    await db.commit()

    secret, _ = await service.resolve_credential(db, connection)
    assert secret is None


# ---------------------------------------------------------------------------
# Secrets never leave the server
# ---------------------------------------------------------------------------


async def test_connection_listing_never_returns_a_secret(
    client, auth_headers, db, monkeypatch
):
    monkeypatch.setattr(oauth, "exchange_code", lambda *a, **k: _async(_bundle()))
    state = await _start(client, auth_headers["ADMIN"])
    await client.get(
        "/api/connections/oauth/callback/google",
        params={"code": "code", "state": state},
        follow_redirects=False,
    )

    response = await client.get("/api/connections", headers=auth_headers["VIEWER"])
    assert response.status_code == 200
    body = response.text
    assert "ya29.new-access-token" not in body
    assert "1//refresh-token" not in body

    connection = response.json()[0]
    assert connection["auth_provider"] == "google"
    assert connection["account_label"] == "Tesseract Esports"
    assert "encrypted_secret" not in connection
    assert "encrypted_refresh_token" not in connection


async def test_youtube_client_uses_bearer_auth_for_an_oauth_token():
    from app.connectors.youtube.client import YouTubeClient, looks_like_api_key

    assert looks_like_api_key("AIzaSyD-ExampleKeyValue123456789") is True
    assert looks_like_api_key("ya29.a0AfB_byC" + "x" * 80) is False

    oauth_client = YouTubeClient("ya29.a0AfB_byC" + "x" * 80)
    assert oauth_client._is_api_key is False
    assert oauth_client._http._client.headers["authorization"].startswith("Bearer ")
    await oauth_client.aclose()

    key_client = YouTubeClient("AIzaSyD-ExampleKeyValue123456789")
    assert key_client._is_api_key is True
    assert "authorization" not in key_client._http._client.headers
    await key_client.aclose()
