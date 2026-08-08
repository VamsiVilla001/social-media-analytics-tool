"""Credential resolution shared by the collector, health checks and the API.

One rule: plaintext secrets exist only inside this process, only for the duration of a
call. Nothing here is ever serialised into a response.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.connections import oauth
from app.connectors.base.errors import ConnectorError
from app.core.crypto import (
    CredentialCipherError,
    decrypt_secret,
    encrypt_secret,
    mask_secret,
)
from app.core.enums import ConnectionStatus
from app.models import PlatformConnection

log = logging.getLogger(__name__)


def apply_tokens(
    connection: PlatformConnection, bundle: oauth.TokenBundle, *, provider_key: str
) -> None:
    """Persist a freshly issued token bundle onto a connection."""
    connection.auth_provider = provider_key
    connection.credential_type = "OAUTH"
    connection.encrypted_secret = encrypt_secret(bundle.access_token)
    connection.secret_hint = mask_secret(bundle.access_token)
    if bundle.refresh_token:
        connection.encrypted_refresh_token = encrypt_secret(bundle.refresh_token)
    connection.token_expires_at = bundle.expires_at
    if bundle.scopes:
        connection.scopes = bundle.scopes
    if bundle.account_id:
        connection.account_id = bundle.account_id
    if bundle.account_label:
        connection.account_label = bundle.account_label
    connection.status = ConnectionStatus.CONNECTED
    connection.last_error = None
    connection.last_checked_at = datetime.now(timezone.utc)


async def refresh_connection(
    db: AsyncSession, connection: PlatformConnection
) -> PlatformConnection:
    """Renew an OAuth access token in place. Raises ConnectorError on failure."""
    provider = oauth.provider_for(connection.platform)
    current = decrypt_secret(connection.encrypted_secret)
    refresh_token = (
        decrypt_secret(connection.encrypted_refresh_token)
        if connection.encrypted_refresh_token
        else None
    )
    bundle = await oauth.refresh(provider, current, refresh_token)
    apply_tokens(connection, bundle, provider_key=provider.key)
    return connection


async def resolve_credential(
    db: AsyncSession, connection: PlatformConnection | None
) -> tuple[str | None, dict[str, Any]]:
    """Return (secret, configuration) for a connection, refreshing it if it is about
    to expire. Never raises — a failure degrades to "no credential" so the caller can
    surface an auth error on the source rather than crashing the worker."""
    if connection is None or not connection.is_active:
        return None, {}

    configuration = dict(connection.configuration or {})

    if connection.is_oauth and oauth.needs_refresh(connection.token_expires_at):
        try:
            await refresh_connection(db, connection)
            await db.flush()
            log.info(
                "refreshed %s token for connection %s",
                connection.platform.value,
                connection.name,
            )
        except ConnectorError as exc:
            connection.status = ConnectionStatus.AUTH_REQUIRED
            connection.last_error = exc.message[:1000]
            connection.last_checked_at = datetime.now(timezone.utc)
            log.warning(
                "token refresh failed for connection %s: %s", connection.name, exc.message
            )
        except Exception as exc:  # pragma: no cover - defensive
            connection.status = ConnectionStatus.ERROR
            connection.last_error = str(exc)[:1000]
            log.exception("unexpected refresh failure for connection %s", connection.name)

    try:
        return decrypt_secret(connection.encrypted_secret), configuration
    except CredentialCipherError as exc:
        log.error(
            "credential for connection %s could not be decrypted: %s", connection.id, exc
        )
        return None, configuration
