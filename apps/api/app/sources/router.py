from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.audit import service as audit
from app.connections import service as connection_service
from app.connectors import registry
from app.connectors.base.errors import ConnectorError
from app.connectors.base.types import SourceContext
from app.core.deps import Context, DbSession, RequireAnalyst, RequireViewer
from app.core.enums import (
    AuditAction,
    Platform,
    SessionStatus,
    SourceStatus,
    SourceType,
)
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models import CollectionSession, PlatformConnection, Source
from app.sessions import service as session_service

router = APIRouter(prefix="/sources", tags=["sources"])
session_router = APIRouter(prefix="/sessions", tags=["sources"])


class SourceCreate(BaseModel):
    session_id: str
    platform: Platform
    source_type: SourceType
    external_source_id: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=2, max_length=200)
    url: str | None = Field(default=None, max_length=600)
    connection_id: str | None = None
    configuration: dict[str, Any] = Field(default_factory=dict)


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    url: str | None = Field(default=None, max_length=600)
    external_source_id: str | None = Field(default=None, min_length=1, max_length=255)
    connection_id: str | None = None
    configuration: dict[str, Any] | None = None


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    session_id: str
    platform: Platform
    source_type: SourceType
    external_source_id: str
    name: str
    url: str | None
    status: SourceStatus
    configuration: dict[str, Any]
    connection_id: str | None
    is_collecting: bool
    messages_collected: int
    last_polled_at: datetime | None
    last_message_at: datetime | None
    last_error: str | None
    consecutive_errors: int
    created_at: datetime
    updated_at: datetime


class SourceHealthResult(BaseModel):
    source_id: str
    healthy: bool
    status: SourceStatus
    detail: str
    checked_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


async def _load_source(db, source_id: str) -> Source:
    source = await db.get(Source, source_id)
    if source is None:
        raise NotFoundError("Source not found")
    return source


async def _credential_for(db, source: Source) -> tuple[str | None, dict[str, Any]]:
    """Returns (secret, connection configuration). Secrets never leave this layer."""
    if not source.connection_id:
        return None, {}
    connection = await db.get(PlatformConnection, source.connection_id)
    return await connection_service.resolve_credential(db, connection)


def _to_context(source: Source, session: CollectionSession, secret, config) -> SourceContext:
    return SourceContext(
        source_id=source.id,
        session_id=source.session_id,
        event_id=session.event_id,
        platform=source.platform,
        source_type=source.source_type,
        external_source_id=source.external_source_id,
        name=source.name,
        url=source.url,
        configuration=source.configuration or {},
        cursor=source.cursor or {},
        credential=secret,
        credential_config=config,
    )


@session_router.post(
    "/{session_id}/sources",
    response_model=SourceOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a source to a session",
)
async def add_source(
    session_id: str,
    payload: SourceCreate,
    db: DbSession,
    actor: RequireAnalyst,
    context: Context,
) -> SourceOut:
    session = await session_service.load_session(db, session_id)
    if session.status == SessionStatus.ARCHIVED:
        raise ConflictError("Cannot add sources to an archived session")

    if not registry.is_supported(payload.platform, payload.source_type):
        supported = ", ".join(
            t.value for t in registry.supported_source_types(payload.platform)
        )
        raise ValidationError(
            f"{payload.platform.value} does not support {payload.source_type.value}."
            + (f" Supported: {supported}" if supported else "")
        )

    if payload.connection_id:
        connection = await db.get(PlatformConnection, payload.connection_id)
        if connection is None:
            raise NotFoundError("Connection not found")
        if connection.platform != payload.platform:
            raise ValidationError(
                "The selected connection belongs to a different platform"
            )

    duplicate = await db.scalar(
        select(Source.id).where(
            Source.session_id == session.id,
            Source.platform == payload.platform,
            Source.source_type == payload.source_type,
            Source.external_source_id == payload.external_source_id,
        )
    )
    if duplicate:
        raise ConflictError("That source is already attached to this session")

    source = Source(
        session_id=session.id,
        platform=payload.platform,
        source_type=payload.source_type,
        external_source_id=payload.external_source_id.strip(),
        name=payload.name.strip(),
        url=payload.url,
        connection_id=payload.connection_id,
        configuration=payload.configuration,
        status=SourceStatus.IDLE,
    )
    db.add(source)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.SOURCE_CREATE,
        user=actor,
        entity_type="source",
        entity_id=source.id,
        new_value={
            "session_id": session.id,
            "platform": source.platform.value,
            "source_type": source.source_type.value,
            "external_source_id": source.external_source_id,
        },
        context=context,
    )
    await db.commit()
    return SourceOut.model_validate(source)


@router.get("/{source_id}", response_model=SourceOut, summary="Get a source")
async def get_source(source_id: str, db: DbSession, _: RequireViewer) -> SourceOut:
    return SourceOut.model_validate(await _load_source(db, source_id))


@router.patch("/{source_id}", response_model=SourceOut, summary="Update a source")
async def update_source(
    source_id: str,
    payload: SourceUpdate,
    db: DbSession,
    actor: RequireAnalyst,
    context: Context,
) -> SourceOut:
    source = await _load_source(db, source_id)
    if source.is_collecting:
        raise ConflictError("Stop this source before editing it")

    data = payload.model_dump(exclude_unset=True)
    if "external_source_id" in data:
        # Changing the target invalidates the collection checkpoint.
        source.cursor = {}
    for field, value in data.items():
        setattr(source, field, value)

    await audit.record(
        db,
        action=AuditAction.SOURCE_UPDATE,
        user=actor,
        entity_type="source",
        entity_id=source.id,
        new_value={"changed": sorted(data.keys())},
        context=context,
    )
    await db.commit()
    return SourceOut.model_validate(source)


@router.delete(
    "/{source_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a source"
)
async def delete_source(
    source_id: str, db: DbSession, actor: RequireAnalyst, context: Context
) -> Response:
    source = await _load_source(db, source_id)
    if source.is_collecting:
        raise ConflictError("Stop this source before removing it")
    await audit.record(
        db,
        action=AuditAction.SOURCE_DELETE,
        user=actor,
        entity_type="source",
        entity_id=source.id,
        previous_value={
            "session_id": source.session_id,
            "platform": source.platform.value,
            "external_source_id": source.external_source_id,
        },
        context=context,
    )
    await db.delete(source)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{source_id}/start", response_model=SourceOut, summary="Start one source")
async def start_source(
    source_id: str, db: DbSession, actor: RequireAnalyst, context: Context
) -> SourceOut:
    source = await _load_source(db, source_id)
    session = await db.get(CollectionSession, source.session_id)
    if session is None:
        raise NotFoundError("Session not found")
    if session.status == SessionStatus.ARCHIVED:
        raise ConflictError("Archived sessions cannot collect")
    if not registry.is_supported(source.platform, source.source_type):
        source.status = SourceStatus.NOT_SUPPORTED
        await db.commit()
        raise ConflictError(f"{source.platform.value} connector is not implemented")

    source.is_collecting = True
    source.status = SourceStatus.CONNECTING
    source.consecutive_errors = 0
    source.last_error = None
    source.next_poll_at = datetime.now(timezone.utc)
    if session.status != SessionStatus.LIVE:
        session.status = SessionStatus.LIVE
        session.start_time = session.start_time or datetime.now(timezone.utc)
        session.end_time = None

    await audit.record(
        db,
        action=AuditAction.SOURCE_START,
        user=actor,
        entity_type="source",
        entity_id=source.id,
        context=context,
    )
    await db.commit()
    return SourceOut.model_validate(source)


@router.post("/{source_id}/stop", response_model=SourceOut, summary="Stop one source")
async def stop_source(
    source_id: str, db: DbSession, actor: RequireAnalyst, context: Context
) -> SourceOut:
    source = await _load_source(db, source_id)
    source.is_collecting = False
    source.status = SourceStatus.DISCONNECTED
    source.lease_owner = None
    source.lease_expires_at = None
    source.next_poll_at = None

    session = await db.get(CollectionSession, source.session_id)
    if session is not None:
        await session_service.refresh_status_from_sources(db, session)

    await audit.record(
        db,
        action=AuditAction.SOURCE_STOP,
        user=actor,
        entity_type="source",
        entity_id=source.id,
        context=context,
    )
    await db.commit()
    return SourceOut.model_validate(source)


@router.get(
    "/{source_id}/health",
    response_model=SourceHealthResult,
    summary="Probe the platform for this source",
)
async def source_health(
    source_id: str, db: DbSession, _: RequireViewer
) -> SourceHealthResult:
    source = await _load_source(db, source_id)
    session = await db.get(CollectionSession, source.session_id)
    if session is None:
        raise NotFoundError("Session not found")

    secret, config = await _credential_for(db, source)
    checked_at = datetime.now(timezone.utc)

    try:
        connector = registry.build_connector(_to_context(source, session, secret, config))
    except ConnectorError as exc:
        return SourceHealthResult(
            source_id=source.id,
            healthy=False,
            status=exc.status,
            detail=exc.message,
            checked_at=checked_at,
        )

    try:
        report = await connector.health_check()
    finally:
        await connector.disconnect()

    return SourceHealthResult(
        source_id=source.id,
        healthy=report.healthy,
        status=SourceStatus.CONNECTED if report.healthy else source.status,
        detail=report.detail,
        checked_at=report.checked_at,
        metadata=report.metadata,
    )
