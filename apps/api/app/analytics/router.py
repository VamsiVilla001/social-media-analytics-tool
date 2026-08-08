from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.analytics import aggregator, spikes
from app.core.deps import DbSession, RequireViewer
from app.models import AnalyticsSnapshot
from app.sessions import service as session_service

router = APIRouter(tags=["analytics"])


@router.get("/dashboard", summary="Operations dashboard overview")
async def dashboard(db: DbSession, _: RequireViewer) -> dict[str, Any]:
    return await aggregator.dashboard_overview(db)


@router.get("/sessions/{session_id}/analytics", summary="Session analytics")
async def session_analytics(
    session_id: str,
    db: DbSession,
    _: RequireViewer,
    refresh: Annotated[
        bool, Query(description="Recompute instead of reading the latest snapshot")
    ] = False,
) -> dict[str, Any]:
    session = await session_service.load_session(db, session_id)

    if not refresh:
        snapshot = await db.scalar(
            select(AnalyticsSnapshot)
            .where(AnalyticsSnapshot.session_id == session.id)
            .order_by(AnalyticsSnapshot.timestamp.desc())
            .limit(1)
        )
        if snapshot is not None:
            payload = snapshot.payload or {}
            return {
                "session_id": session.id,
                "session_code": session.session_code,
                "generated_at": snapshot.timestamp.isoformat(),
                "from_snapshot": True,
                "total_messages": snapshot.total_messages,
                "unique_users": snapshot.unique_users,
                "messages_per_minute": snapshot.messages_per_minute,
                "peak_messages_per_minute": snapshot.peak_messages_per_minute,
                "peak_at": snapshot.peak_at.isoformat() if snapshot.peak_at else None,
                "spam_count": snapshot.spam_count,
                "sentiment": {
                    "POSITIVE": snapshot.positive_count,
                    "NEUTRAL": snapshot.neutral_count,
                    "NEGATIVE": snapshot.negative_count,
                },
                "sentiment_ratio": payload.get("sentiment_ratio", {}),
                "platform_breakdown": snapshot.platform_breakdown,
                "language_breakdown": [
                    {"code": code, "count": count}
                    for code, count in (snapshot.language_breakdown or {}).items()
                ],
                "top_keywords": snapshot.top_keywords,
                **{
                    key: payload.get(key, [])
                    for key in (
                        "timeline",
                        "topics",
                        "top_users",
                        "top_messages",
                        "trending_teams",
                        "trending_players",
                        "trending_sponsors",
                        "spikes",
                    )
                },
                "duration_minutes": payload.get("duration_minutes", 0),
                "average_message_length": payload.get("average_message_length", 0),
            }

    analytics = await aggregator.build_session_analytics(db, session)
    result = analytics.to_dict()
    result["session_code"] = session.session_code
    result["from_snapshot"] = False
    return result


@router.get("/sessions/{session_id}/spikes", summary="Activity spikes for a session")
async def session_spikes(
    session_id: str,
    db: DbSession,
    _: RequireViewer,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    session = await session_service.load_session(db, session_id)
    rows = await spikes.recent(db, session.id, limit=limit)
    return [
        {
            "id": spike.id,
            "timestamp": spike.timestamp.isoformat(),
            "window_start": spike.window_start.isoformat(),
            "window_end": spike.window_end.isoformat(),
            "baseline_rate": spike.baseline_rate,
            "peak_rate": spike.peak_rate,
            "increase_pct": spike.increase_pct,
            "message_count": spike.message_count,
            "dominant_sentiment": spike.dominant_sentiment,
            "top_keywords": spike.top_keywords,
            "sample_message_ids": spike.sample_message_ids,
            "explanation": spike.explanation,
        }
        for spike in rows
    ]


@router.get("/events/{event_id}/analytics", summary="Event-wide analytics")
async def event_analytics(
    event_id: str, db: DbSession, _: RequireViewer
) -> dict[str, Any]:
    event = await session_service.load_event(db, event_id)
    result = await aggregator.build_event_analytics(db, event.id)
    await db.commit()
    result["event_code"] = event.event_code
    result["event_name"] = event.name
    return result
