from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select

from app.audit import service as audit
from app.core.codes import build_session_code
from app.core.deps import Context, DbSession, RequireAnalyst, RequireViewer
from app.core.enums import AuditAction, SessionStatus
from app.core.errors import ConflictError
from app.core.pagination import Page, PageParams, page_params
from app.models import CollectionSession, Event, Source
from app.sessions import service
from app.sessions.schemas import (
    SessionCreate,
    SessionDetail,
    SessionOut,
    SessionStartResult,
    SessionUpdate,
    SourceHealth,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])
event_router = APIRouter(prefix="/events", tags=["sessions"])


def _source_health(source: Source) -> SourceHealth:
    return SourceHealth(
        id=source.id,
        name=source.name,
        platform=source.platform.value,
        source_type=source.source_type.value,
        status=source.status.value,
        is_collecting=source.is_collecting,
        messages_collected=source.messages_collected,
        last_message_at=source.last_message_at,
        last_polled_at=source.last_polled_at,
        last_error=source.last_error,
        consecutive_errors=source.consecutive_errors,
    )


async def _detail(db, session: CollectionSession) -> SessionDetail:
    detail = SessionDetail.model_validate(session)
    event = await db.get(Event, session.event_id)
    if event:
        detail.event_code = event.event_code
        detail.event_name = event.name
    sources = (
        await db.scalars(
            select(Source)
            .where(Source.session_id == session.id)
            .order_by(Source.created_at)
        )
    ).all()
    detail.sources = [_source_health(s) for s in sources]
    return detail


@router.get("", response_model=Page[SessionOut], summary="List sessions")
async def list_sessions(
    db: DbSession,
    _: RequireViewer,
    params: Annotated[PageParams, Depends(page_params)],
    event_id: Annotated[str | None, Query()] = None,
    status_filter: Annotated[SessionStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query()] = None,
    include_archived: Annotated[bool, Query()] = False,
) -> Page[SessionOut]:
    filters = []
    if event_id:
        event = await service.load_event(db, event_id)
        filters.append(CollectionSession.event_id == event.id)
    if status_filter:
        filters.append(CollectionSession.status == status_filter)
    elif not include_archived:
        filters.append(CollectionSession.status != SessionStatus.ARCHIVED)
    if q:
        needle = f"%{q.lower()}%"
        filters.append(
            or_(
                func.lower(CollectionSession.name).like(needle),
                func.lower(CollectionSession.session_code).like(needle),
            )
        )

    total = await db.scalar(select(func.count(CollectionSession.id)).where(*filters)) or 0
    rows = (
        await db.scalars(
            select(CollectionSession)
            .where(*filters)
            .order_by(
                CollectionSession.start_time.desc().nullslast(),
                CollectionSession.created_at.desc(),
            )
            .limit(params.limit)
            .offset(params.offset)
        )
    ).all()
    return Page.build([SessionOut.model_validate(r) for r in rows], total, params)


@event_router.get(
    "/{event_id}/sessions",
    response_model=list[SessionOut],
    summary="Sessions belonging to an event",
)
async def list_event_sessions(
    event_id: str,
    db: DbSession,
    _: RequireViewer,
    include_archived: Annotated[bool, Query()] = False,
) -> list[SessionOut]:
    event = await service.load_event(db, event_id)
    stmt = select(CollectionSession).where(CollectionSession.event_id == event.id)
    if not include_archived:
        stmt = stmt.where(CollectionSession.status != SessionStatus.ARCHIVED)
    rows = (
        await db.scalars(
            stmt.order_by(
                CollectionSession.start_time.asc().nullsfirst(),
                CollectionSession.created_at.asc(),
            )
        )
    ).all()
    return [SessionOut.model_validate(r) for r in rows]


@router.post(
    "", response_model=SessionDetail, status_code=status.HTTP_201_CREATED,
    summary="Create a session",
)
async def create_session(
    payload: SessionCreate, db: DbSession, actor: RequireAnalyst, context: Context
) -> SessionDetail:
    event = await service.load_event(db, payload.event_id)
    code = payload.session_code or build_session_code(event.event_code, payload.name)
    if await db.scalar(
        select(CollectionSession.id).where(CollectionSession.session_code == code)
    ):
        raise ConflictError(f"Session code '{code}' is already in use")

    session = CollectionSession(
        event_id=event.id,
        session_code=code,
        name=payload.name.strip(),
        description=payload.description,
        start_time=payload.start_time,
        end_time=payload.end_time,
        status=payload.status,
        metadata_json=payload.metadata,
        created_by=actor.id,
    )
    db.add(session)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.SESSION_CREATE,
        user=actor,
        entity_type="session",
        entity_id=session.id,
        new_value={"session_code": session.session_code, "event_id": event.id},
        context=context,
    )
    await db.commit()
    return await _detail(db, session)


@router.get("/{session_id}", response_model=SessionDetail, summary="Get a session")
async def get_session(session_id: str, db: DbSession, _: RequireViewer) -> SessionDetail:
    session = await service.load_session(db, session_id)
    return await _detail(db, session)


@router.patch("/{session_id}", response_model=SessionDetail, summary="Update a session")
async def update_session(
    session_id: str,
    payload: SessionUpdate,
    db: DbSession,
    actor: RequireAnalyst,
    context: Context,
) -> SessionDetail:
    session = await service.load_session(db, session_id)
    before = {"name": session.name, "status": session.status.value}
    data = payload.model_dump(exclude_unset=True)
    if data.get("metadata") is not None:
        session.metadata_json = data["metadata"]
    data.pop("metadata", None)
    for field, value in data.items():
        setattr(session, field, value)

    await audit.record(
        db,
        action=AuditAction.SESSION_UPDATE,
        user=actor,
        entity_type="session",
        entity_id=session.id,
        previous_value=before,
        new_value={"name": session.name, "status": session.status.value},
        context=context,
    )
    await db.commit()
    return await _detail(db, session)


@router.post(
    "/{session_id}/start",
    response_model=SessionStartResult,
    summary="Start collection for every enabled source",
)
async def start_session(
    session_id: str, db: DbSession, actor: RequireAnalyst, context: Context
) -> SessionStartResult:
    session = await service.load_session(db, session_id)
    started, skipped = await service.start_collection(db, session)
    await audit.record(
        db,
        action=AuditAction.SESSION_START,
        user=actor,
        entity_type="session",
        entity_id=session.id,
        new_value={"started_sources": started, "skipped": skipped},
        context=context,
    )
    await db.commit()
    return SessionStartResult(
        session=SessionOut.model_validate(session),
        started_sources=started,
        skipped_sources=skipped,
    )


@router.post(
    "/{session_id}/stop", response_model=SessionDetail, summary="Stop collection"
)
async def stop_session(
    session_id: str,
    db: DbSession,
    actor: RequireAnalyst,
    context: Context,
    complete: Annotated[bool, Query(description="Mark COMPLETED instead of STOPPED")] = False,
) -> SessionDetail:
    session = await service.load_session(db, session_id)
    stopped = await service.stop_collection(
        db,
        session,
        final_status=SessionStatus.COMPLETED if complete else SessionStatus.STOPPED,
    )
    await audit.record(
        db,
        action=AuditAction.SESSION_STOP,
        user=actor,
        entity_type="session",
        entity_id=session.id,
        new_value={"stopped_sources": stopped, "status": session.status.value},
        context=context,
    )
    await db.commit()
    return await _detail(db, session)


@router.post(
    "/{session_id}/archive", response_model=SessionOut, summary="Archive a session"
)
async def archive_session(
    session_id: str, db: DbSession, actor: RequireAnalyst, context: Context
) -> SessionOut:
    session = await service.load_session(db, session_id)
    if session.status == SessionStatus.LIVE:
        raise ConflictError("Stop the session before archiving it")
    previous = session.status.value
    session.status = SessionStatus.ARCHIVED
    await audit.record(
        db,
        action=AuditAction.SESSION_ARCHIVE,
        user=actor,
        entity_type="session",
        entity_id=session.id,
        previous_value={"status": previous},
        new_value={"status": session.status.value},
        context=context,
    )
    await db.commit()
    return SessionOut.model_validate(session)


@router.get(
    "/{session_id}/sources",
    response_model=list[SourceHealth],
    summary="Source health for a session",
)
async def list_session_sources(
    session_id: str, db: DbSession, _: RequireViewer
) -> list[SourceHealth]:
    session = await service.load_session(db, session_id)
    rows = (
        await db.scalars(
            select(Source)
            .where(Source.session_id == session.id)
            .order_by(Source.created_at)
        )
    ).all()
    return [_source_health(s) for s in rows]
