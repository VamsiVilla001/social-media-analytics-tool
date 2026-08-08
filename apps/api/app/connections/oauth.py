"""Platform sign-in (OAuth 2.0) for YouTube and Instagram.

Why this exists: an Instagram Graph token cannot be typed by hand — it is only issued
through Facebook Login — and a YouTube API key cannot read a broadcast's live chat on
the operator's behalf. Signing in is the supported way to obtain live credentials for
both platforms.

Shape of the flow:

    POST /connections/oauth/{platform}/start   → authorization URL + one-time state
    (operator authorises at Google / Meta)
    GET  /connections/oauth/callback/{platform} → code → tokens → encrypted connection

Only the authorization URL and the provider's own callback are public surface; the
browser never sees a token, and the refresh token never leaves the database in clear.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx

from app.connectors.base.errors import AuthError, ConnectorError, TransientError
from app.core.config import settings
from app.core.enums import Platform

log = logging.getLogger(__name__)


@dataclass(slots=True)
class TokenBundle:
    access_token: str
    refresh_token: str | None = None
    expires_at: datetime | None = None
    scopes: list[str] = field(default_factory=list)
    account_id: str | None = None
    account_label: str | None = None


@dataclass(frozen=True, slots=True)
class Provider:
    key: str
    platform: Platform
    label: str
    description: str
    authorize_url: str
    token_url: str
    scopes: str
    uses_pkce: bool
    docs_url: str

    @property
    def configured(self) -> bool:
        return (
            settings.google_oauth_configured
            if self.key == "google"
            else settings.meta_oauth_configured
        )

    @property
    def client_id(self) -> str:
        return settings.google_client_id if self.key == "google" else settings.meta_app_id

    @property
    def client_secret(self) -> str:
        return (
            settings.google_client_secret
            if self.key == "google"
            else settings.meta_app_secret
        )

    @property
    def scope_list(self) -> list[str]:
        return [s for s in self.scopes.replace(",", " ").split() if s]


GOOGLE = Provider(
    key="google",
    platform=Platform.YOUTUBE,
    label="Sign in with Google",
    description=(
        "Connects a YouTube channel so live chat and video comments can be collected "
        "on that account's behalf."
    ),
    authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
    token_url="https://oauth2.googleapis.com/token",
    scopes=settings.google_scopes,
    uses_pkce=True,
    docs_url="https://console.cloud.google.com/apis/credentials",
)

META = Provider(
    key="meta",
    platform=Platform.INSTAGRAM,
    label="Continue with Facebook",
    description=(
        "Connects an Instagram professional account through its linked Facebook Page, "
        "so post, reel and live comments can be collected."
    ),
    authorize_url=f"https://www.facebook.com/{settings.instagram_graph_version}/dialog/oauth",
    token_url=(
        f"https://graph.facebook.com/{settings.instagram_graph_version}/oauth/access_token"
    ),
    scopes=settings.meta_scopes,
    uses_pkce=False,
    docs_url="https://developers.facebook.com/apps",
)

PROVIDERS: dict[Platform, Provider] = {
    Platform.YOUTUBE: GOOGLE,
    Platform.INSTAGRAM: META,
}


def provider_for(platform: Platform) -> Provider:
    provider = PROVIDERS.get(platform)
    if provider is None:
        raise AuthError(f"{platform.value} does not support platform sign-in yet")
    return provider


def redirect_uri(provider: Provider) -> str:
    """Must match the redirect URI registered with Google/Meta exactly."""
    base = settings.public_api_url.rstrip("/")
    return f"{base}{settings.api_prefix}/connections/oauth/callback/{provider.key}"


def new_state() -> str:
    return secrets.token_urlsafe(32)


def new_pkce_pair() -> tuple[str, str]:
    """Returns (code_verifier, code_challenge) for S256."""
    verifier = secrets.token_urlsafe(64)[:128]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def authorization_url(
    provider: Provider, *, state: str, code_challenge: str | None
) -> str:
    if not provider.configured:
        raise AuthError(
            f"{provider.label} is not configured on this deployment — set the client "
            "ID and secret in the environment first."
        )

    params: dict[str, str] = {
        "client_id": provider.client_id,
        "redirect_uri": redirect_uri(provider),
        "response_type": "code",
        "state": state,
        "scope": provider.scopes if provider.key == "meta" else " ".join(provider.scope_list),
    }

    if provider.key == "google":
        # offline + consent is what actually returns a refresh token; without both,
        # Google issues one only on the very first authorisation ever.
        params["access_type"] = "offline"
        params["prompt"] = "consent"
        params["include_granted_scopes"] = "true"
        if code_challenge:
            params["code_challenge"] = code_challenge
            params["code_challenge_method"] = "S256"

    return f"{provider.authorize_url}?{urlencode(params)}"


async def _post_token(url: str, data: dict[str, str]) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
            response = await client.post(url, data=data)
    except httpx.HTTPError as exc:
        raise TransientError(f"could not reach the identity provider: {exc}") from exc

    try:
        payload = response.json()
    except ValueError as exc:
        raise TransientError("identity provider returned a non-JSON response") from exc

    if response.status_code >= 400 or "error" in payload:
        error = payload.get("error")
        detail = (
            error.get("message")
            if isinstance(error, dict)
            else payload.get("error_description") or error or response.text[:200]
        )
        raise AuthError(f"authorisation failed: {detail}")
    return payload


def _expires_at(payload: dict[str, Any]) -> datetime | None:
    seconds = payload.get("expires_in")
    if not seconds:
        return None
    try:
        return datetime.now(timezone.utc) + timedelta(seconds=int(seconds))
    except (TypeError, ValueError):
        return None


async def exchange_code(
    provider: Provider, *, code: str, code_verifier: str | None
) -> TokenBundle:
    data = {
        "client_id": provider.client_id,
        "client_secret": provider.client_secret,
        "redirect_uri": redirect_uri(provider),
        "code": code,
    }

    if provider.key == "google":
        data["grant_type"] = "authorization_code"
        if code_verifier:
            data["code_verifier"] = code_verifier
        payload = await _post_token(provider.token_url, data)
        bundle = TokenBundle(
            access_token=payload["access_token"],
            refresh_token=payload.get("refresh_token"),
            expires_at=_expires_at(payload),
            scopes=str(payload.get("scope", "")).split(),
        )
        await _attach_google_account(bundle)
        return bundle

    # Meta returns a short-lived token; immediately upgrade it to the ~60-day one so a
    # broadcast does not lose its connection mid-tournament.
    payload = await _post_token(provider.token_url, data)
    short_lived = payload["access_token"]
    long_lived = await _post_token(
        provider.token_url,
        {
            "grant_type": "fb_exchange_token",
            "client_id": provider.client_id,
            "client_secret": provider.client_secret,
            "fb_exchange_token": short_lived,
        },
    )
    bundle = TokenBundle(
        access_token=long_lived.get("access_token", short_lived),
        refresh_token=None,  # Meta re-exchanges the access token instead
        expires_at=_expires_at(long_lived) or _expires_at(payload),
        scopes=provider.scope_list,
    )
    await _attach_instagram_account(bundle)
    return bundle


async def refresh(provider: Provider, connection_secret: str, refresh_token: str | None) -> TokenBundle:
    """Renew an access token. Raises AuthError when the operator must sign in again."""
    if provider.key == "google":
        if not refresh_token:
            raise AuthError(
                "This Google connection has no refresh token — sign in again to renew it."
            )
        payload = await _post_token(
            provider.token_url,
            {
                "client_id": provider.client_id,
                "client_secret": provider.client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        return TokenBundle(
            access_token=payload["access_token"],
            # Google only re-issues a refresh token when it rotates one.
            refresh_token=payload.get("refresh_token") or refresh_token,
            expires_at=_expires_at(payload),
            scopes=str(payload.get("scope", "")).split(),
        )

    payload = await _post_token(
        provider.token_url,
        {
            "grant_type": "fb_exchange_token",
            "client_id": provider.client_id,
            "client_secret": provider.client_secret,
            "fb_exchange_token": connection_secret,
        },
    )
    return TokenBundle(
        access_token=payload["access_token"],
        refresh_token=None,
        expires_at=_expires_at(payload),
        scopes=provider.scope_list,
    )


async def _attach_google_account(bundle: TokenBundle) -> None:
    """Best effort: a friendly channel name for the Connections screen."""
    try:
        async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
            response = await client.get(
                "https://www.googleapis.com/youtube/v3/channels",
                params={"part": "snippet", "mine": "true"},
                headers={"Authorization": f"Bearer {bundle.access_token}"},
            )
        items = response.json().get("items") or []
        if items:
            bundle.account_id = items[0].get("id")
            bundle.account_label = (items[0].get("snippet") or {}).get("title")
    except Exception as exc:  # pragma: no cover - cosmetic only
        log.debug("could not resolve YouTube channel: %s", exc)


async def _attach_instagram_account(bundle: TokenBundle) -> None:
    """Resolve the Instagram professional account behind the operator's Page."""
    try:
        version = settings.instagram_graph_version
        async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
            response = await client.get(
                f"https://graph.facebook.com/{version}/me/accounts",
                params={
                    "fields": "name,instagram_business_account{id,username}",
                    "access_token": bundle.access_token,
                },
            )
        for page in response.json().get("data") or []:
            account = page.get("instagram_business_account")
            if account:
                bundle.account_id = account.get("id")
                bundle.account_label = account.get("username") or page.get("name")
                return
    except Exception as exc:  # pragma: no cover - cosmetic only
        log.debug("could not resolve Instagram account: %s", exc)


def needs_refresh(expires_at: datetime | None) -> bool:
    if expires_at is None:
        return False
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    leeway = timedelta(seconds=settings.oauth_refresh_leeway_seconds)
    return datetime.now(timezone.utc) + leeway >= expires_at


__all__ = [
    "ConnectorError",
    "GOOGLE",
    "META",
    "PROVIDERS",
    "Provider",
    "TokenBundle",
    "authorization_url",
    "exchange_code",
    "needs_refresh",
    "new_pkce_pair",
    "new_state",
    "provider_for",
    "redirect_uri",
    "refresh",
]
