from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response, StreamingResponse

from app.analytics import aggregator
from app.audit import service as audit
from app.core.deps import Context, DbSession, RequireAnalyst
from app.core.enums import AuditAction, Platform, Sentiment
from app.core.errors import ValidationError
from app.exports import service
from app.search.service import SearchFilters
from app.sessions import service as session_service

router = APIRouter(prefix="/exports", tags=["exports"])

MAX_EXPORT_ROWS = 500_000


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


@router.get("/messages", summary="Export messages (streamed CSV or JSON)")
async def export_messages(
    db: DbSession,
    actor: RequireAnalyst,
    context: Context,
    fmt: Annotated[Literal["csv", "json"], Query(alias="format")] = "csv",
    session_id: Annotated[str | None, Query()] = None,
    event_id: Annotated[str | None, Query()] = None,
    source_id: Annotated[str | None, Query()] = None,
    platform: Annotated[Platform | None, Query()] = None,
    sentiment: Annotated[Sentiment | None, Query()] = None,
    language: Annotated[str | None, Query()] = None,
    author: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query(description="Substring filter")] = None,
    start: Annotated[datetime | None, Query()] = None,
    end: Annotated[datetime | None, Query()] = None,
    include_spam: Annotated[bool, Query()] = False,
    include_deleted: Annotated[bool, Query()] = False,
    max_rows: Annotated[int, Query(ge=1, le=MAX_EXPORT_ROWS)] = 100_000,
) -> StreamingResponse:
    if not session_id and not event_id:
        raise ValidationError("Specify session_id or event_id to scope the export")

    resolved_session = None
    resolved_event = None
    label = "messages"
    if session_id:
        session = await session_service.load_session(db, session_id)
        resolved_session = session.id
        label = session.session_code
    if event_id:
        event = await session_service.load_event(db, event_id)
        resolved_event = event.id
        label = label if session_id else event.event_code

    filters = SearchFilters(
        session_id=resolved_session,
        event_id=resolved_event,
        source_id=source_id,
        platform=platform,
        sentiment=sentiment,
        language=language,
        author=author,
        start=start,
        end=end,
        include_spam=include_spam,
        include_deleted=include_deleted,
    )
    # `q` is applied as a substring filter so an export always matches the search that
    # produced it.
    if q:
        filters.query = q

    await audit.record(
        db,
        action=AuditAction.EXPORT_DATA,
        user=actor,
        entity_type="session" if resolved_session else "event",
        entity_id=resolved_session or resolved_event,
        new_value={"format": fmt, "max_rows": max_rows, "filters": {
            "platform": platform.value if platform else None,
            "sentiment": sentiment.value if sentiment else None,
            "language": language,
            "author": author,
            "query": q,
        }},
        context=context,
    )
    await db.commit()

    filename = f"{label}-{_stamp()}.{fmt}"
    if fmt == "csv":
        stream = service.stream_messages_csv(db, filters, max_rows=max_rows)
        media_type = "text/csv"
    else:
        stream = service.stream_messages_json(db, filters, max_rows=max_rows)
        media_type = "application/json"

    return StreamingResponse(
        stream,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/analytics", summary="Export session or event analytics")
async def export_analytics(
    db: DbSession,
    actor: RequireAnalyst,
    context: Context,
    fmt: Annotated[Literal["csv", "json"], Query(alias="format")] = "json",
    session_id: Annotated[str | None, Query()] = None,
    event_id: Annotated[str | None, Query()] = None,
) -> Response:
    if not session_id and not event_id:
        raise ValidationError("Specify session_id or event_id")

    if session_id:
        session = await session_service.load_session(db, session_id)
        analytics = (await aggregator.build_session_analytics(db, session)).to_dict()
        label = session.session_code
        entity_type, entity_id = "session", session.id
    else:
        event = await session_service.load_event(db, event_id or "")
        analytics = await aggregator.build_event_analytics(db, event.id)
        label = event.event_code
        entity_type, entity_id = "event", event.id

    await audit.record(
        db,
        action=AuditAction.EXPORT_DATA,
        user=actor,
        entity_type=entity_type,
        entity_id=entity_id,
        new_value={"format": fmt, "kind": "analytics"},
        context=context,
    )
    await db.commit()

    filename = f"{label}-analytics-{_stamp()}.{fmt}"
    if fmt == "csv":
        body = service.analytics_to_csv(analytics)
        media_type = "text/csv"
    else:
        body = json.dumps(analytics, ensure_ascii=False, indent=2, default=str)
        media_type = "application/json"

    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/formats", summary="Available export formats")
async def export_formats(_: RequireAnalyst) -> dict[str, object]:
    return {
        "formats": list(service.SUPPORTED_FORMATS),
        "planned": ["pdf"],
        "max_rows": MAX_EXPORT_ROWS,
    }
