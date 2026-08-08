from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query

from app.core.db import Capabilities
from app.core.deps import DbSession, RequireViewer
from app.core.enums import MessageType, Platform, Sentiment
from app.search.service import SearchFilters, search
from app.sessions import service as session_service

router = APIRouter(tags=["search"])


async def _resolve_ids(db, event_id: str | None, session_id: str | None):
    resolved_event = None
    resolved_session = None
    if event_id:
        resolved_event = (await session_service.load_event(db, event_id)).id
    if session_id:
        session = await session_service.load_session(db, session_id)
        resolved_session = session.id
        resolved_event = resolved_event or None
    return resolved_event, resolved_session


@router.get("/messages/search", summary="Search messages")
async def search_messages(
    db: DbSession,
    _: RequireViewer,
    q: Annotated[str | None, Query(description="Search text")] = None,
    mode: Annotated[
        Literal["auto", "text", "exact", "semantic"],
        Query(description="auto picks full-text when a query is present"),
    ] = "auto",
    event_id: Annotated[str | None, Query()] = None,
    session_id: Annotated[str | None, Query()] = None,
    source_id: Annotated[str | None, Query()] = None,
    platform: Annotated[Platform | None, Query()] = None,
    author: Annotated[str | None, Query(description="Username contains")] = None,
    sentiment: Annotated[Sentiment | None, Query()] = None,
    language: Annotated[str | None, Query()] = None,
    topic_id: Annotated[str | None, Query()] = None,
    message_type: Annotated[MessageType | None, Query()] = None,
    start: Annotated[datetime | None, Query()] = None,
    end: Annotated[datetime | None, Query()] = None,
    include_spam: Annotated[bool, Query()] = False,
    include_deleted: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    resolved_event, resolved_session = await _resolve_ids(db, event_id, session_id)
    filters = SearchFilters(
        query=q,
        event_id=resolved_event,
        session_id=resolved_session,
        source_id=source_id,
        platform=platform,
        author=author,
        sentiment=sentiment,
        language=language,
        topic_id=topic_id,
        message_type=message_type,
        start=start,
        end=end,
        include_spam=include_spam,
        include_deleted=include_deleted,
    )
    result = await search(db, filters, mode=mode, limit=limit, offset=offset)
    return {
        "items": result.items,
        "total": result.total,
        "limit": result.limit,
        "offset": result.offset,
        "mode": result.mode,
        "semantic_available": result.semantic_available,
        "has_more": result.offset + len(result.items) < result.total,
    }


@router.get("/search/capabilities", summary="Which search modes are available")
async def search_capabilities(_: RequireViewer) -> dict[str, Any]:
    return {
        "text": True,
        "exact": True,
        "semantic": Capabilities.pgvector,
        "notes": (
            "Semantic search requires the pgvector extension. "
            "Without it, semantic queries fall back to full-text ranking."
        ),
    }
