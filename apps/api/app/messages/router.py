"""Message listing. Keyset paginated — a session's messages are never loaded whole."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.core.deps import DbSession, RequireViewer
from app.core.enums import Platform, Sentiment
from app.core.errors import NotFoundError
from app.messages.schemas import MessageDetail, MessageFeed, MessageOut
from app.models import Message
from app.sessions import service as session_service

router = APIRouter(prefix="/messages", tags=["messages"])

MAX_FEED_LIMIT = 200


@router.get("", response_model=MessageFeed, summary="Message feed (keyset paginated)")
async def list_messages(
    db: DbSession,
    _: RequireViewer,
    session_id: Annotated[str | None, Query()] = None,
    event_id: Annotated[str | None, Query()] = None,
    source_id: Annotated[str | None, Query()] = None,
    platform: Annotated[Platform | None, Query()] = None,
    sentiment: Annotated[Sentiment | None, Query()] = None,
    language: Annotated[str | None, Query()] = None,
    author: Annotated[str | None, Query(description="Exact author name")] = None,
    topic_id: Annotated[str | None, Query()] = None,
    include_spam: Annotated[bool, Query()] = False,
    include_deleted: Annotated[bool, Query()] = False,
    start: Annotated[datetime | None, Query()] = None,
    end: Annotated[datetime | None, Query()] = None,
    before_id: Annotated[int | None, Query(description="Keyset cursor")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_FEED_LIMIT)] = 50,
) -> MessageFeed:
    filters = []
    if session_id:
        session = await session_service.load_session(db, session_id)
        filters.append(Message.session_id == session.id)
    if event_id:
        event = await session_service.load_event(db, event_id)
        filters.append(Message.event_id == event.id)
    if source_id:
        filters.append(Message.source_id == source_id)
    if platform:
        filters.append(Message.platform == platform)
    if sentiment:
        filters.append(Message.sentiment == sentiment)
    if language:
        filters.append(Message.language == language)
    if author:
        filters.append(Message.author_name == author)
    if topic_id:
        filters.append(Message.topic_id == topic_id)
    if not include_spam:
        filters.append(Message.is_spam.is_(False))
    if not include_deleted:
        filters.append(Message.is_deleted.is_(False))
    if start:
        filters.append(Message.timestamp >= start)
    if end:
        filters.append(Message.timestamp <= end)
    if before_id:
        filters.append(Message.id < before_id)

    rows = (
        await db.scalars(
            select(Message)
            .where(*filters)
            .order_by(Message.id.desc())
            .limit(limit + 1)
        )
    ).all()

    has_more = len(rows) > limit
    page = rows[:limit]
    return MessageFeed(
        items=[MessageOut.model_validate(r) for r in page],
        next_before_id=page[-1].id if page and has_more else None,
        has_more=has_more,
    )


@router.get(
    "/{message_id}", response_model=MessageDetail, summary="Message detail with raw payload"
)
async def get_message(message_id: int, db: DbSession, _: RequireViewer) -> MessageDetail:
    message = await db.get(Message, message_id)
    if message is None:
        raise NotFoundError("Message not found")
    return MessageDetail.model_validate(message)
