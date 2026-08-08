from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select

from app.audit import service as audit
from app.core.codes import slugify_code
from app.core.deps import Context, DbSession, RequireAnalyst, RequireViewer
from app.core.enums import AuditAction, EventStatus, SessionStatus
from app.core.errors import ConflictError, NotFoundError
from app.core.pagination import Page, PageParams, page_params
from app.events.schemas import (
    EventCreate,
    EventDetail,
    EventOut,
    EventSummaryStats,
    EventUpdate,
)
from app.models import CollectionSession, Event

router = APIRouter(prefix="/events", tags=["events"])


async def _load_event(db, event_id: str) -> Event:
    """Accepts either the UUID or the human-readable event_code."""
    event = await db.scalar(
        select(Event).where(or_(Event.id == event_id, Event.event_code == event_id))
    )
    if event is None:
        raise NotFoundError("Event not found")
    return event


async def _stats(db, event_id: str) -> EventSummaryStats:
    row = (
        await db.execute(
            select(
                func.count(CollectionSession.id),
                func.coalesce(func.sum(CollectionSession.message_count), 0),
            ).where(CollectionSession.event_id == event_id)
        )
    ).one()
    live = await db.scalar(
        select(func.count(CollectionSession.id)).where(
            CollectionSession.event_id == event_id,
            CollectionSession.status == SessionStatus.LIVE,
        )
    )
    return EventSummaryStats(
        session_count=int(row[0] or 0),
        live_session_count=int(live or 0),
        message_count=int(row[1] or 0),
    )


@router.get("", response_model=Page[EventOut], summary="List events")
async def list_events(
    db: DbSession,
    _: RequireViewer,
    params: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(description="Search name or code")] = None,
    status_filter: Annotated[EventStatus | None, Query(alias="status")] = None,
    game: Annotated[str | None, Query()] = None,
    include_archived: Annotated[bool, Query()] = False,
) -> Page[EventOut]:
    filters = []
    if q:
        needle = f"%{q.lower()}%"
        filters.append(
            or_(
                func.lower(Event.name).like(needle),
                func.lower(Event.event_code).like(needle),
            )
        )
    if status_filter:
        filters.append(Event.status == status_filter)
    elif not include_archived:
        filters.append(Event.status != EventStatus.ARCHIVED)
    if game:
        filters.append(Event.game == game)

    total = await db.scalar(select(func.count(Event.id)).where(*filters)) or 0
    rows = (
        await db.scalars(
            select(Event)
            .where(*filters)
            .order_by(Event.start_date.desc().nullslast(), Event.created_at.desc())
            .limit(params.limit)
            .offset(params.offset)
        )
    ).all()
    return Page.build([EventOut.model_validate(r) for r in rows], total, params)


@router.post(
    "", response_model=EventOut, status_code=status.HTTP_201_CREATED,
    summary="Create an event",
)
async def create_event(
    payload: EventCreate, db: DbSession, actor: RequireAnalyst, context: Context
) -> EventOut:
    code = payload.event_code or slugify_code(payload.name)
    if not code:
        code = "EVENT"
    if await db.scalar(select(Event.id).where(Event.event_code == code)):
        raise ConflictError(f"Event code '{code}' is already in use")

    event = Event(
        event_code=code,
        name=payload.name.strip(),
        game=payload.game,
        description=payload.description,
        organizer=payload.organizer,
        start_date=payload.start_date,
        end_date=payload.end_date,
        status=payload.status,
        metadata_json=payload.metadata,
        created_by=actor.id,
    )
    db.add(event)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.EVENT_CREATE,
        user=actor,
        entity_type="event",
        entity_id=event.id,
        new_value={"event_code": event.event_code, "name": event.name},
        context=context,
    )
    await db.commit()
    return EventOut.model_validate(event)


@router.get("/{event_id}", response_model=EventDetail, summary="Get an event")
async def get_event(event_id: str, db: DbSession, _: RequireViewer) -> EventDetail:
    event = await _load_event(db, event_id)
    detail = EventDetail.model_validate(event)
    detail.stats = await _stats(db, event.id)
    return detail


@router.patch("/{event_id}", response_model=EventOut, summary="Update an event")
async def update_event(
    event_id: str,
    payload: EventUpdate,
    db: DbSession,
    actor: RequireAnalyst,
    context: Context,
) -> EventOut:
    event = await _load_event(db, event_id)
    before = {
        "name": event.name,
        "status": event.status.value,
        "game": event.game,
        "start_date": event.start_date,
        "end_date": event.end_date,
    }
    data = payload.model_dump(exclude_unset=True)
    if "metadata" in data and data["metadata"] is not None:
        event.metadata_json = data.pop("metadata")
    data.pop("metadata", None)
    for field, value in data.items():
        setattr(event, field, value)

    await audit.record(
        db,
        action=AuditAction.EVENT_UPDATE,
        user=actor,
        entity_type="event",
        entity_id=event.id,
        previous_value=before,
        new_value={"name": event.name, "status": event.status.value},
        context=context,
    )
    await db.commit()
    return EventOut.model_validate(event)


@router.post("/{event_id}/archive", response_model=EventOut, summary="Archive an event")
async def archive_event(
    event_id: str, db: DbSession, actor: RequireAnalyst, context: Context
) -> EventOut:
    event = await _load_event(db, event_id)
    live = await db.scalar(
        select(func.count(CollectionSession.id)).where(
            CollectionSession.event_id == event.id,
            CollectionSession.status == SessionStatus.LIVE,
        )
    )
    if live:
        raise ConflictError(
            "Stop all live sessions before archiving this event"
        )

    previous = event.status.value
    event.status = EventStatus.ARCHIVED
    await audit.record(
        db,
        action=AuditAction.EVENT_ARCHIVE,
        user=actor,
        entity_type="event",
        entity_id=event.id,
        previous_value={"status": previous},
        new_value={"status": event.status.value},
        context=context,
    )
    await db.commit()
    return EventOut.model_validate(event)
