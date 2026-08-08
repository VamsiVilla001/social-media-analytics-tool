"""Session lifecycle. Starting/stopping collection only flips desired state —
the collector supervisor in the worker is the single owner of runtime behaviour."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import IMPLEMENTED_PLATFORMS, SessionStatus, SourceStatus
from app.core.errors import ConflictError, NotFoundError
from app.models import CollectionSession, Event, Source


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def load_session(db: AsyncSession, session_id: str) -> CollectionSession:
    """Accepts the UUID or the human-readable session_code."""
    session = await db.scalar(
        select(CollectionSession).where(
            or_(
                CollectionSession.id == session_id,
                CollectionSession.session_code == session_id,
            )
        )
    )
    if session is None:
        raise NotFoundError("Session not found")
    return session


async def load_event(db: AsyncSession, event_id: str) -> Event:
    event = await db.scalar(
        select(Event).where(or_(Event.id == event_id, Event.event_code == event_id))
    )
    if event is None:
        raise NotFoundError("Event not found")
    return event


async def start_collection(
    db: AsyncSession, session: CollectionSession
) -> tuple[list[str], list[dict[str, str]]]:
    if session.status == SessionStatus.ARCHIVED:
        raise ConflictError("Archived sessions cannot collect")

    sources = (
        await db.scalars(select(Source).where(Source.session_id == session.id))
    ).all()
    if not sources:
        raise ConflictError("Add at least one source before starting collection")

    started: list[str] = []
    skipped: list[dict[str, str]] = []
    for source in sources:
        if source.platform not in IMPLEMENTED_PLATFORMS:
            source.status = SourceStatus.NOT_SUPPORTED
            source.is_collecting = False
            source.last_error = f"{source.platform.value} connector is not implemented"
            skipped.append({"id": source.id, "reason": "connector_not_implemented"})
            continue
        if source.configuration.get("enabled") is False:
            skipped.append({"id": source.id, "reason": "disabled"})
            continue

        source.is_collecting = True
        source.status = SourceStatus.CONNECTING
        source.consecutive_errors = 0
        source.last_error = None
        source.next_poll_at = _now()
        started.append(source.id)

    if not started:
        raise ConflictError(
            "No source could be started — check platform support and configuration"
        )

    session.status = SessionStatus.LIVE
    if session.start_time is None:
        session.start_time = _now()
    session.end_time = None
    return started, skipped


async def stop_collection(
    db: AsyncSession, session: CollectionSession, *, final_status: SessionStatus
) -> list[str]:
    result = await db.execute(
        update(Source)
        .where(Source.session_id == session.id, Source.is_collecting.is_(True))
        .values(
            is_collecting=False,
            status=SourceStatus.DISCONNECTED,
            lease_owner=None,
            lease_expires_at=None,
            next_poll_at=None,
        )
        .returning(Source.id)
    )
    stopped = [row[0] for row in result.all()]

    session.status = final_status
    session.end_time = _now()
    return stopped


async def refresh_status_from_sources(
    db: AsyncSession, session: CollectionSession
) -> None:
    """A session is only LIVE while at least one source is actually collecting."""
    if session.status != SessionStatus.LIVE:
        return
    # The caller's pending `is_collecting = False` must reach the database before
    # this check, or a session stays LIVE after its last source was stopped.
    await db.flush()
    active = await db.scalar(
        select(Source.id).where(
            Source.session_id == session.id, Source.is_collecting.is_(True)
        )
    )
    if active is None:
        session.status = SessionStatus.STOPPED
        session.end_time = session.end_time or _now()
