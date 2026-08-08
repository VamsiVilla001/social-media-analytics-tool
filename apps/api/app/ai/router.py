from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.ai import client as ai_client, service
from app.audit import service as audit
from app.core.deps import Context, DbSession, RequireAnalyst, RequireViewer
from app.core.enums import AuditAction, SummaryType
from app.core.errors import NotFoundError
from app.models import Summary
from app.sessions import service as session_service

router = APIRouter(tags=["ai"])


class SummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_id: str | None
    session_id: str | None
    summary_type: str
    content: dict[str, Any]
    metadata: dict[str, Any] = Field(validation_alias="metadata_json")
    model: str | None
    generated_by: str | None
    created_at: datetime
    updated_at: datetime


@router.get("/ai/status", summary="Is AI summarisation available?")
async def ai_status(_: RequireViewer) -> dict[str, Any]:
    from app.core.config import settings

    return {
        "enabled": ai_client.is_configured(),
        "model": settings.ai_model if ai_client.is_configured() else None,
        "effort": settings.ai_effort,
        "fallback": "deterministic analytics summary",
    }


@router.get(
    "/sessions/{session_id}/summary",
    response_model=SummaryOut,
    summary="Latest session summary",
)
async def get_session_summary(
    session_id: str, db: DbSession, _: RequireViewer
) -> SummaryOut:
    session = await session_service.load_session(db, session_id)
    summary = await db.scalar(
        select(Summary)
        .where(Summary.session_id == session.id)
        .order_by(Summary.created_at.desc())
        .limit(1)
    )
    if summary is None:
        raise NotFoundError(
            "No summary has been generated for this session yet"
        )
    return SummaryOut.model_validate(summary)


@router.post(
    "/sessions/{session_id}/summary",
    response_model=SummaryOut,
    summary="Generate a session summary",
)
async def create_session_summary(
    session_id: str,
    db: DbSession,
    actor: RequireAnalyst,
    context: Context,
    live: Annotated[
        bool, Query(description="Mark as an in-flight LIVE summary")
    ] = False,
) -> SummaryOut:
    session = await session_service.load_session(db, session_id)
    summary = await service.generate_session_summary(
        db,
        session,
        actor=actor,
        summary_type=SummaryType.LIVE if live else SummaryType.SESSION,
    )
    await audit.record(
        db,
        action=AuditAction.GENERATE_SUMMARY,
        user=actor,
        entity_type="session",
        entity_id=session.id,
        new_value={
            "summary_id": summary.id,
            "generator": (summary.metadata_json or {}).get("generator"),
        },
        context=context,
    )
    await db.commit()
    return SummaryOut.model_validate(summary)


@router.get(
    "/events/{event_id}/summary", response_model=SummaryOut, summary="Latest event summary"
)
async def get_event_summary(
    event_id: str, db: DbSession, _: RequireViewer
) -> SummaryOut:
    event = await session_service.load_event(db, event_id)
    summary = await db.scalar(
        select(Summary)
        .where(
            Summary.event_id == event.id,
            Summary.summary_type == SummaryType.EVENT.value,
        )
        .order_by(Summary.created_at.desc())
        .limit(1)
    )
    if summary is None:
        raise NotFoundError("No summary has been generated for this event yet")
    return SummaryOut.model_validate(summary)


@router.post(
    "/events/{event_id}/summary",
    response_model=SummaryOut,
    summary="Generate an event-wide summary",
)
async def create_event_summary(
    event_id: str, db: DbSession, actor: RequireAnalyst, context: Context
) -> SummaryOut:
    event = await session_service.load_event(db, event_id)
    summary = await service.generate_event_summary(db, event, actor=actor)
    await audit.record(
        db,
        action=AuditAction.GENERATE_SUMMARY,
        user=actor,
        entity_type="event",
        entity_id=event.id,
        new_value={"summary_id": summary.id},
        context=context,
    )
    await db.commit()
    return SummaryOut.model_validate(summary)


@router.get(
    "/summaries", response_model=list[SummaryOut], summary="Recent summaries (reports)"
)
async def list_summaries(
    db: DbSession,
    _: RequireViewer,
    event_id: Annotated[str | None, Query()] = None,
    session_id: Annotated[str | None, Query()] = None,
    summary_type: Annotated[SummaryType | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> list[SummaryOut]:
    filters = []
    if event_id:
        event = await session_service.load_event(db, event_id)
        filters.append(Summary.event_id == event.id)
    if session_id:
        session = await session_service.load_session(db, session_id)
        filters.append(Summary.session_id == session.id)
    if summary_type:
        filters.append(Summary.summary_type == summary_type.value)

    rows = (
        await db.scalars(
            select(Summary)
            .where(*filters)
            .order_by(Summary.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [SummaryOut.model_validate(r) for r in rows]
