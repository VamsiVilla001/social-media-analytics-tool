"""Platform sign-in endpoints.

`start` is admin-authenticated and returns a URL. `callback` is hit by the operator's
browser after the provider redirects, so it carries no Authorization header — the
single-use `state` row (bound to the admin who started the flow) is what authorises it.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.audit import service as audit
from app.connections import oauth, service
from app.connectors.base.errors import ConnectorError
from app.core.config import settings
from app.core.deps import Context, DbSession, RequireAdmin, RequireViewer
from app.core.enums import AuditAction, ConnectionStatus, Platform
from app.core.errors import NotFoundError, ValidationError
from app.models import OAuthState, PlatformConnection

log = logging.getLogger(__name__)

router = APIRouter(prefix="/connections/oauth", tags=["connections"])


class ProviderOut(BaseModel):
    provider: str
    platform: Platform
    label: str
    description: str
    configured: bool
    scopes: list[str]
    redirect_uri: str
    setup_url: str
    setup_hint: str


class StartRequest(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    return_path: str = Field(default="/connections", max_length=255)


class StartResponse(BaseModel):
    authorization_url: str
    state: str
    expires_at: datetime


def _setup_hint(provider: oauth.Provider) -> str:
    if provider.key == "google":
        return (
            "Create an OAuth client (type: Web application) in Google Cloud, enable the "
            "YouTube Data API v3, add the redirect URI below, then set GOOGLE_CLIENT_ID "
            "and GOOGLE_CLIENT_SECRET."
        )
    return (
        "Create a Meta app with Facebook Login, add the redirect URI below as a valid "
        "OAuth redirect, then set META_APP_ID and META_APP_SECRET. The Instagram account "
        "must be a professional account linked to a Facebook Page."
    )


@router.get(
    "/providers",
    response_model=list[ProviderOut],
    summary="Platform sign-in providers and whether they are configured",
)
async def list_providers(_: RequireViewer) -> list[ProviderOut]:
    return [
        ProviderOut(
            provider=provider.key,
            platform=provider.platform,
            label=provider.label,
            description=provider.description,
            configured=provider.configured,
            scopes=provider.scope_list,
            redirect_uri=oauth.redirect_uri(provider),
            setup_url=provider.docs_url,
            setup_hint=_setup_hint(provider),
        )
        for provider in (oauth.GOOGLE, oauth.META)
    ]


@router.post(
    "/{platform}/start",
    response_model=StartResponse,
    summary="Begin a platform sign-in and get the authorization URL",
)
async def start(
    platform: Platform,
    payload: StartRequest,
    db: DbSession,
    actor: RequireAdmin,
    context: Context,
) -> StartResponse:
    provider = oauth.provider_for(platform)
    if not provider.configured:
        raise ValidationError(
            f"{provider.label} is not configured on this deployment. {_setup_hint(provider)}"
        )
    if not payload.return_path.startswith("/"):
        raise ValidationError("return_path must be an application-relative path")

    state_value = oauth.new_state()
    verifier, challenge = oauth.new_pkce_pair() if provider.uses_pkce else (None, None)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=settings.oauth_state_ttl_seconds)

    db.add(
        OAuthState(
            state=state_value,
            platform=platform,
            provider=provider.key,
            code_verifier=verifier,
            connection_name=(payload.name or "").strip() or None,
            return_path=payload.return_path,
            created_by=actor.id,
            expires_at=expires_at,
            created_at=now,
        )
    )
    await audit.record(
        db,
        action=AuditAction.CONNECTION_UPDATE,
        user=actor,
        entity_type="connection",
        entity_id=None,
        new_value={"oauth_start": provider.key, "platform": platform.value},
        context=context,
    )
    await db.commit()

    return StartResponse(
        authorization_url=oauth.authorization_url(
            provider, state=state_value, code_challenge=challenge
        ),
        state=state_value,
        expires_at=expires_at,
    )


def _bounce(return_path: str, params: dict[str, Any]) -> RedirectResponse:
    base = settings.web_base_url.rstrip("/")
    path = return_path if return_path.startswith("/") else "/connections"
    return RedirectResponse(url=f"{base}{path}?{urlencode(params)}", status_code=303)


@router.get(
    "/callback/{provider_key}",
    include_in_schema=False,
    summary="OAuth redirect target (browser only)",
)
async def callback(
    provider_key: str,
    db: DbSession,
    code: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
    error: Annotated[str | None, Query()] = None,
    error_description: Annotated[str | None, Query()] = None,
) -> RedirectResponse:
    # Resolve the state first so even a failure lands the operator back where they were.
    record = (
        await db.scalar(select(OAuthState).where(OAuthState.state == state))
        if state
        else None
    )
    return_path = record.return_path if record else "/connections"

    if error:
        log.info("platform sign-in cancelled or denied: %s", error_description or error)
        return _bounce(
            return_path,
            {"oauth": "error", "message": error_description or error},
        )

    if record is None or not code:
        return _bounce(
            return_path,
            {"oauth": "error", "message": "This sign-in link is no longer valid."},
        )

    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if record.consumed_at is not None or expires_at <= datetime.now(timezone.utc):
        return _bounce(
            return_path,
            {"oauth": "error", "message": "This sign-in expired. Start it again."},
        )
    if record.provider != provider_key:
        return _bounce(
            return_path, {"oauth": "error", "message": "Provider mismatch."}
        )

    # Consume the state before the exchange so a replayed callback cannot mint a
    # second connection.
    record.consumed_at = datetime.now(timezone.utc)
    await db.flush()

    provider = oauth.provider_for(record.platform)
    try:
        bundle = await oauth.exchange_code(
            provider, code=code, code_verifier=record.code_verifier
        )
    except ConnectorError as exc:
        await db.commit()
        return _bounce(return_path, {"oauth": "error", "message": exc.message})
    except Exception as exc:  # pragma: no cover - defensive
        log.exception("token exchange failed for %s", provider.key)
        await db.commit()
        return _bounce(
            return_path, {"oauth": "error", "message": f"Token exchange failed: {exc}"}
        )

    name = (
        record.connection_name
        or (f"{bundle.account_label} ({provider.platform.value.title()})"
            if bundle.account_label
            else f"{provider.platform.value.title()} account")
    )

    # Re-signing in to the same account updates that connection instead of piling up
    # duplicates that all point at the same channel.
    connection: PlatformConnection | None = None
    if bundle.account_id:
        connection = await db.scalar(
            select(PlatformConnection).where(
                PlatformConnection.platform == provider.platform,
                PlatformConnection.account_id == bundle.account_id,
            )
        )
    if connection is None:
        connection = await db.scalar(
            select(PlatformConnection).where(
                PlatformConnection.platform == provider.platform,
                PlatformConnection.name == name,
            )
        )
    created = connection is None
    if connection is None:
        connection = PlatformConnection(
            name=name,
            platform=provider.platform,
            credential_type="OAUTH",
            encrypted_secret="",
            configuration={},
            created_by=record.created_by,
        )
        db.add(connection)

    service.apply_tokens(connection, bundle, provider_key=provider.key)
    connection.connected_by = record.created_by
    connection.is_active = True
    await db.flush()

    await audit.record(
        db,
        action=AuditAction.CONNECTION_CREATE if created else AuditAction.CONNECTION_UPDATE,
        user=None,
        user_email=None,
        entity_type="connection",
        entity_id=connection.id,
        new_value={
            "provider": provider.key,
            "platform": provider.platform.value,
            "account": bundle.account_label,
            "scopes": bundle.scopes,
            "via": "oauth_callback",
        },
    )
    await db.commit()

    return _bounce(
        return_path,
        {
            "oauth": "success",
            "connection": connection.id,
            "account": bundle.account_label or connection.name,
        },
    )


@router.post(
    "/{connection_id}/refresh",
    summary="Force a token refresh for an OAuth connection",
)
async def refresh_connection(
    connection_id: str, db: DbSession, actor: RequireAdmin, context: Context
) -> dict[str, Any]:
    connection = await db.get(PlatformConnection, connection_id)
    if connection is None:
        raise NotFoundError("Connection not found")
    if not connection.is_oauth:
        raise ValidationError(
            "This connection uses a manually entered key — replace the secret instead."
        )

    try:
        await service.refresh_connection(db, connection)
        detail = "Access token renewed"
    except ConnectorError as exc:
        connection.status = ConnectionStatus.AUTH_REQUIRED
        connection.last_error = exc.message
        detail = exc.message

    await audit.record(
        db,
        action=AuditAction.CONNECTION_UPDATE,
        user=actor,
        entity_type="connection",
        entity_id=connection.id,
        new_value={"refresh": connection.status.value},
        context=context,
    )
    await db.commit()
    return {
        "status": connection.status.value,
        "detail": detail,
        "token_expires_at": connection.token_expires_at,
    }
