"""Connections: stored platform credentials.

The plaintext secret is accepted once on write and never returned. Responses carry
status, a masked hint and the last verification result only.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.audit import service as audit
from app.connections import service as conn_service
from app.connectors import registry
from app.connectors.base.errors import ConnectorError
from app.core.crypto import encrypt_secret, mask_secret
from app.core.deps import Context, DbSession, RequireAdmin, RequireViewer
from app.core.enums import AuditAction, ConnectionStatus, Platform, SourceStatus
from app.core.errors import ConflictError, NotFoundError
from app.models import PlatformConnection, Source

router = APIRouter(prefix="/connections", tags=["connections"])

_CREDENTIAL_TYPES = {
    Platform.YOUTUBE: "API_KEY",
    Platform.INSTAGRAM: "ACCESS_TOKEN",
}

# Connector failures speak in source statuses; the Connections screen speaks in
# connection statuses.
_SOURCE_TO_CONNECTION_STATUS = {
    SourceStatus.AUTH_REQUIRED: ConnectionStatus.AUTH_REQUIRED,
    SourceStatus.RATE_LIMITED: ConnectionStatus.RATE_LIMITED,
    SourceStatus.DISCONNECTED: ConnectionStatus.DISCONNECTED,
    SourceStatus.NOT_SUPPORTED: ConnectionStatus.ERROR,
    SourceStatus.ERROR: ConnectionStatus.ERROR,
    SourceStatus.COMPLETED: ConnectionStatus.CONNECTED,
}


class ConnectionCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    platform: Platform
    secret: str = Field(min_length=8, max_length=4096, repr=False)
    configuration: dict[str, Any] = Field(default_factory=dict)


class ConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    secret: str | None = Field(default=None, min_length=8, max_length=4096, repr=False)
    configuration: dict[str, Any] | None = None
    is_active: bool | None = None


class ConnectionOut(BaseModel):
    """Never carries a secret — only status and a masked hint."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    platform: Platform
    credential_type: str
    auth_provider: str
    secret_hint: str | None
    configuration: dict[str, Any]
    status: ConnectionStatus
    last_checked_at: datetime | None
    last_error: str | None
    is_active: bool
    account_id: str | None = None
    account_label: str | None = None
    scopes: list[str] = Field(default_factory=list)
    token_expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ConnectionTestResult(BaseModel):
    status: ConnectionStatus
    detail: str
    checked_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class PlatformCapability(BaseModel):
    platform: Platform
    implemented: bool
    credential_type: str | None
    source_types: list[str]


@router.get(
    "/platforms",
    response_model=list[PlatformCapability],
    summary="Platforms and the source types they support",
)
async def list_platforms(_: RequireViewer) -> list[PlatformCapability]:
    out: list[PlatformCapability] = []
    for platform in Platform:
        types = registry.supported_source_types(platform)
        out.append(
            PlatformCapability(
                platform=platform,
                implemented=bool(types),
                credential_type=_CREDENTIAL_TYPES.get(platform),
                source_types=[t.value for t in types],
            )
        )
    return out


@router.get("", response_model=list[ConnectionOut], summary="List connections")
async def list_connections(
    db: DbSession,
    _: RequireViewer,
    platform: Annotated[Platform | None, Query()] = None,
) -> list[ConnectionOut]:
    stmt = select(PlatformConnection).order_by(
        PlatformConnection.platform, PlatformConnection.name
    )
    if platform:
        stmt = stmt.where(PlatformConnection.platform == platform)
    rows = (await db.scalars(stmt)).all()
    return [ConnectionOut.model_validate(r) for r in rows]


@router.post(
    "", response_model=ConnectionOut, status_code=status.HTTP_201_CREATED,
    summary="Create a connection",
)
async def create_connection(
    payload: ConnectionCreate, db: DbSession, actor: RequireAdmin, context: Context
) -> ConnectionOut:
    exists = await db.scalar(
        select(PlatformConnection.id).where(
            PlatformConnection.platform == payload.platform,
            PlatformConnection.name == payload.name,
        )
    )
    if exists:
        raise ConflictError("A connection with that name already exists for this platform")

    connection = PlatformConnection(
        name=payload.name.strip(),
        platform=payload.platform,
        credential_type=_CREDENTIAL_TYPES.get(payload.platform, "API_KEY"),
        auth_provider="manual",
        encrypted_secret=encrypt_secret(payload.secret),
        secret_hint=mask_secret(payload.secret),
        configuration=payload.configuration,
        status=ConnectionStatus.UNVERIFIED,
        created_by=actor.id,
    )
    db.add(connection)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.CONNECTION_CREATE,
        user=actor,
        entity_type="connection",
        entity_id=connection.id,
        new_value={"platform": connection.platform.value, "name": connection.name},
        context=context,
    )
    await db.commit()
    return ConnectionOut.model_validate(connection)


@router.patch("/{connection_id}", response_model=ConnectionOut, summary="Update")
async def update_connection(
    connection_id: str,
    payload: ConnectionUpdate,
    db: DbSession,
    actor: RequireAdmin,
    context: Context,
) -> ConnectionOut:
    connection = await db.get(PlatformConnection, connection_id)
    if connection is None:
        raise NotFoundError("Connection not found")

    changed: list[str] = []
    if payload.name is not None:
        connection.name = payload.name.strip()
        changed.append("name")
    if payload.configuration is not None:
        connection.configuration = payload.configuration
        changed.append("configuration")
    if payload.is_active is not None:
        connection.is_active = payload.is_active
        changed.append("is_active")
    if payload.secret:
        connection.encrypted_secret = encrypt_secret(payload.secret)
        connection.secret_hint = mask_secret(payload.secret)
        connection.status = ConnectionStatus.UNVERIFIED
        connection.last_error = None
        # A hand-entered secret replaces whatever the sign-in flow stored.
        connection.auth_provider = "manual"
        connection.credential_type = _CREDENTIAL_TYPES.get(
            connection.platform, "API_KEY"
        )
        connection.encrypted_refresh_token = None
        connection.token_expires_at = None
        changed.append("secret")

    await audit.record(
        db,
        action=AuditAction.CONNECTION_UPDATE,
        user=actor,
        entity_type="connection",
        entity_id=connection.id,
        new_value={"changed": changed},
        context=context,
    )
    await db.commit()
    return ConnectionOut.model_validate(connection)


@router.post(
    "/{connection_id}/test",
    response_model=ConnectionTestResult,
    summary="Verify a connection against the live platform API",
)
async def test_connection(
    connection_id: str, db: DbSession, actor: RequireAdmin, context: Context
) -> ConnectionTestResult:
    connection = await db.get(PlatformConnection, connection_id)
    if connection is None:
        raise NotFoundError("Connection not found")

    checked_at = datetime.now(timezone.utc)
    try:
        # Renews an about-to-expire OAuth token first, so "Test" reflects the
        # credential the collector would actually use.
        secret, configuration = await conn_service.resolve_credential(db, connection)
        if not secret:
            raise ConnectorError(connection.last_error or "No usable credential stored")
        result = await registry.verify_credential(
            connection.platform, secret, configuration
        )
        connection.status = ConnectionStatus.CONNECTED
        connection.last_error = None
        detail = "Credentials accepted by the platform"
        metadata = result
    except ConnectorError as exc:
        connection.status = _SOURCE_TO_CONNECTION_STATUS.get(
            exc.status, ConnectionStatus.ERROR
        )
        connection.last_error = exc.message
        detail = exc.message
        metadata = {}
    except Exception as exc:  # never surface a stack trace to the operator
        connection.status = ConnectionStatus.ERROR
        connection.last_error = str(exc)
        detail = str(exc)
        metadata = {}

    connection.last_checked_at = checked_at
    await audit.record(
        db,
        action=AuditAction.CONNECTION_TEST,
        user=actor,
        entity_type="connection",
        entity_id=connection.id,
        new_value={"status": connection.status.value},
        context=context,
    )
    await db.commit()
    return ConnectionTestResult(
        status=connection.status,
        detail=detail,
        checked_at=checked_at,
        metadata=metadata,
    )


@router.delete(
    "/{connection_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete"
)
async def delete_connection(
    connection_id: str, db: DbSession, actor: RequireAdmin, context: Context
) -> Response:
    connection = await db.get(PlatformConnection, connection_id)
    if connection is None:
        raise NotFoundError("Connection not found")

    in_use = await db.scalar(
        select(Source.id).where(Source.connection_id == connection.id).limit(1)
    )
    if in_use:
        raise ConflictError(
            "This connection is still linked to one or more sources. "
            "Unlink them first, or deactivate the connection instead."
        )

    await audit.record(
        db,
        action=AuditAction.CONNECTION_DELETE,
        user=actor,
        entity_type="connection",
        entity_id=connection.id,
        previous_value={"platform": connection.platform.value, "name": connection.name},
        context=context,
    )
    await db.delete(connection)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
