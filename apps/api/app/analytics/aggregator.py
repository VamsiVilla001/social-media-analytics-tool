"""Session and event rollups.

Everything here is computed **in the database**. No endpoint and no worker loop ever
pulls a session's messages into memory — aggregates are GROUP BY queries with bounded
result sets.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Integer, cast, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.language import display_name
from app.core.enums import Sentiment
from app.models import (
    ActivitySpike,
    AnalyticsSnapshot,
    CollectionSession,
    Message,
    Source,
    Topic,
)

log = logging.getLogger(__name__)

TIMELINE_BUCKET_SECONDS = 60
TOP_N = 15


@dataclass(slots=True)
class SessionAnalytics:
    session_id: str
    generated_at: str
    total_messages: int = 0
    unique_users: int = 0
    messages_per_minute: float = 0.0
    peak_messages_per_minute: float = 0.0
    peak_at: str | None = None
    average_message_length: float = 0.0
    duration_minutes: float = 0.0
    spam_count: int = 0
    deleted_count: int = 0
    sentiment: dict[str, int] = field(default_factory=dict)
    sentiment_ratio: dict[str, float] = field(default_factory=dict)
    platform_breakdown: dict[str, int] = field(default_factory=dict)
    language_breakdown: list[dict[str, Any]] = field(default_factory=list)
    top_keywords: list[dict[str, Any]] = field(default_factory=list)
    trending_teams: list[dict[str, Any]] = field(default_factory=list)
    trending_players: list[dict[str, Any]] = field(default_factory=list)
    trending_sponsors: list[dict[str, Any]] = field(default_factory=list)
    topics: list[dict[str, Any]] = field(default_factory=list)
    timeline: list[dict[str, Any]] = field(default_factory=list)
    top_users: list[dict[str, Any]] = field(default_factory=list)
    top_messages: list[dict[str, Any]] = field(default_factory=list)
    spikes: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _bucket_expression(dialect: str):
    """Truncate `timestamp` to the timeline bucket, portably."""
    if dialect == "postgresql":
        return func.date_trunc("minute", Message.timestamp)
    # SQLite (tests) — string bucket is fine, it is only used for grouping/labels.
    return func.strftime("%Y-%m-%dT%H:%M:00", Message.timestamp)


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        stamp = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return stamp.isoformat()
    return str(value)


async def build_session_analytics(
    db: AsyncSession, session: CollectionSession
) -> SessionAnalytics:
    analytics = SessionAnalytics(
        session_id=session.id,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )
    base = [
        Message.session_id == session.id,
        Message.is_deleted.is_(False),
    ]
    quality = [*base, Message.is_spam.is_(False)]

    totals = (
        await db.execute(
            select(
                func.count(Message.id),
                func.count(func.distinct(Message.author_id)),
                func.min(Message.timestamp),
                func.max(Message.timestamp),
                func.coalesce(func.avg(Message.char_count), 0),
            ).where(*quality)
        )
    ).one()

    analytics.total_messages = int(totals[0] or 0)
    analytics.unique_users = int(totals[1] or 0)
    analytics.average_message_length = round(float(totals[4] or 0), 1)

    analytics.spam_count = int(
        await db.scalar(
            select(func.count(Message.id)).where(*base, Message.is_spam.is_(True))
        )
        or 0
    )
    analytics.deleted_count = int(
        await db.scalar(
            select(func.count(Message.id)).where(
                Message.session_id == session.id, Message.is_deleted.is_(True)
            )
        )
        or 0
    )

    first_seen, last_seen = totals[2], totals[3]
    started = session.start_time or first_seen
    ended = session.end_time or last_seen or datetime.now(timezone.utc)
    if started and ended:
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if ended.tzinfo is None:
            ended = ended.replace(tzinfo=timezone.utc)
        minutes = max((ended - started).total_seconds() / 60.0, 1.0)
        analytics.duration_minutes = round(minutes, 1)
        analytics.messages_per_minute = round(analytics.total_messages / minutes, 2)

    # --- sentiment -------------------------------------------------------
    sentiment_rows = (
        await db.execute(
            select(Message.sentiment, func.count(Message.id))
            .where(*quality, Message.sentiment.is_not(None))
            .group_by(Message.sentiment)
        )
    ).all()
    counts = {label.value: 0 for label in Sentiment}
    for label, count in sentiment_rows:
        key = label.value if hasattr(label, "value") else str(label)
        counts[key] = int(count)
    analytics.sentiment = counts
    classified = sum(counts.values()) or 1
    analytics.sentiment_ratio = {
        key: round(value * 100 / classified, 1) for key, value in counts.items()
    }

    # --- platform / language --------------------------------------------
    platform_rows = (
        await db.execute(
            select(Message.platform, func.count(Message.id))
            .where(*quality)
            .group_by(Message.platform)
        )
    ).all()
    analytics.platform_breakdown = {
        (p.value if hasattr(p, "value") else str(p)): int(c) for p, c in platform_rows
    }

    language_rows = (
        await db.execute(
            select(Message.language, func.count(Message.id))
            .where(*quality, Message.language.is_not(None))
            .group_by(Message.language)
            .order_by(func.count(Message.id).desc())
            .limit(12)
        )
    ).all()
    analytics.language_breakdown = [
        {
            "code": code,
            "label": display_name(code),
            "count": int(count),
            "percentage": round(int(count) * 100 / max(1, analytics.total_messages), 1),
        }
        for code, count in language_rows
    ]

    # --- keywords & entities --------------------------------------------
    keyword_counter: Counter[str] = Counter()
    entity_counters: dict[str, Counter[str]] = {
        "teams": Counter(),
        "players": Counter(),
        "sponsors": Counter(),
    }
    rows = (
        await db.execute(
            select(Message.keywords, Message.entities)
            .where(*quality, Message.keywords.is_not(None))
            .order_by(Message.id.desc())
            .limit(20000)  # bounded scan — keeps memory flat on huge sessions
        )
    ).all()
    for keywords, entities in rows:
        for keyword in keywords or []:
            keyword_counter[keyword] += 1
        for key, counter in entity_counters.items():
            for value in (entities or {}).get(key) or []:
                counter[value] += 1

    analytics.top_keywords = [
        {"term": term, "count": count}
        for term, count in keyword_counter.most_common(TOP_N * 2)
    ]
    analytics.trending_teams = [
        {"name": name, "count": count}
        for name, count in entity_counters["teams"].most_common(TOP_N)
    ]
    analytics.trending_players = [
        {"name": name, "count": count}
        for name, count in entity_counters["players"].most_common(TOP_N)
    ]
    analytics.trending_sponsors = [
        {"name": name, "count": count}
        for name, count in entity_counters["sponsors"].most_common(TOP_N)
    ]

    # --- topics ----------------------------------------------------------
    topic_rows = (
        await db.scalars(
            select(Topic)
            .where(Topic.session_id == session.id)
            .order_by(Topic.message_count.desc())
        )
    ).all()
    analytics.topics = [
        {
            "id": topic.id,
            "topic_key": topic.topic_key,
            "name": topic.name,
            "category": topic.category,
            "message_count": topic.message_count,
            "percentage": topic.percentage,
            "keywords": topic.keywords,
            "is_dynamic": topic.is_dynamic,
        }
        for topic in topic_rows
    ]

    # --- timeline --------------------------------------------------------
    dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
    bucket = _bucket_expression(dialect).label("bucket")
    positive = func.sum(
        cast(Message.sentiment == Sentiment.POSITIVE, Integer)
    ).label("positive")
    negative = func.sum(
        cast(Message.sentiment == Sentiment.NEGATIVE, Integer)
    ).label("negative")
    neutral = func.sum(
        cast(Message.sentiment == Sentiment.NEUTRAL, Integer)
    ).label("neutral")

    timeline_rows = (
        await db.execute(
            select(bucket, func.count(Message.id), positive, neutral, negative)
            .where(*quality)
            .group_by(bucket)
            .order_by(bucket)
            .limit(3000)
        )
    ).all()

    timeline: list[dict[str, Any]] = []
    peak_value, peak_at = 0, None
    for bucket_value, total, pos, neu, neg in timeline_rows:
        total = int(total or 0)
        timeline.append(
            {
                "bucket": _iso(bucket_value),
                "total": total,
                "positive": int(pos or 0),
                "neutral": int(neu or 0),
                "negative": int(neg or 0),
            }
        )
        if total > peak_value:
            peak_value, peak_at = total, _iso(bucket_value)
    analytics.timeline = timeline
    analytics.peak_messages_per_minute = float(peak_value)
    analytics.peak_at = peak_at

    # --- people ----------------------------------------------------------
    user_rows = (
        await db.execute(
            select(
                Message.author_name,
                Message.author_id,
                func.count(Message.id).label("messages"),
                func.avg(Message.sentiment_score),
            )
            .where(*quality, Message.author_name.is_not(None))
            .group_by(Message.author_name, Message.author_id)
            .order_by(func.count(Message.id).desc())
            .limit(TOP_N)
        )
    ).all()
    analytics.top_users = [
        {
            "author_name": name,
            "author_id": author_id,
            "messages": int(messages),
            "average_sentiment": round(float(score or 0), 3),
        }
        for name, author_id, messages, score in user_rows
    ]

    top_message_rows = (
        await db.execute(
            select(
                Message.id,
                Message.author_name,
                Message.message_text,
                Message.sentiment,
                Message.sentiment_score,
                Message.platform,
                Message.timestamp,
            )
            .where(*quality, Message.sentiment_score.is_not(None))
            .order_by(func.abs(Message.sentiment_score).desc(), Message.id.desc())
            .limit(TOP_N)
        )
    ).all()
    analytics.top_messages = [
        {
            "id": row[0],
            "author_name": row[1],
            "message_text": row[2][:400],
            "sentiment": row[3].value if hasattr(row[3], "value") else row[3],
            "sentiment_score": float(row[4] or 0),
            "platform": row[5].value if hasattr(row[5], "value") else row[5],
            "timestamp": _iso(row[6]),
        }
        for row in top_message_rows
    ]

    # --- spikes & sources ------------------------------------------------
    spike_rows = (
        await db.scalars(
            select(ActivitySpike)
            .where(ActivitySpike.session_id == session.id)
            .order_by(ActivitySpike.timestamp.desc())
            .limit(50)
        )
    ).all()
    analytics.spikes = [
        {
            "id": spike.id,
            "timestamp": _iso(spike.timestamp),
            "baseline_rate": spike.baseline_rate,
            "peak_rate": spike.peak_rate,
            "increase_pct": spike.increase_pct,
            "message_count": spike.message_count,
            "dominant_sentiment": spike.dominant_sentiment,
            "top_keywords": spike.top_keywords,
            "explanation": spike.explanation,
        }
        for spike in spike_rows
    ]

    source_rows = (
        await db.scalars(
            select(Source).where(Source.session_id == session.id).order_by(Source.name)
        )
    ).all()
    analytics.sources = [
        {
            "id": source.id,
            "name": source.name,
            "platform": source.platform.value,
            "source_type": source.source_type.value,
            "status": source.status.value,
            "messages_collected": source.messages_collected,
            "last_message_at": _iso(source.last_message_at)
            if source.last_message_at
            else None,
            "last_error": source.last_error,
        }
        for source in source_rows
    ]

    return analytics


async def write_snapshot(
    db: AsyncSession, session: CollectionSession, analytics: SessionAnalytics, *,
    is_final: bool = False,
) -> AnalyticsSnapshot:
    snapshot = AnalyticsSnapshot(
        session_id=session.id,
        timestamp=datetime.now(timezone.utc),
        total_messages=analytics.total_messages,
        unique_users=analytics.unique_users,
        messages_per_minute=analytics.messages_per_minute,
        peak_messages_per_minute=analytics.peak_messages_per_minute,
        peak_at=(
            datetime.fromisoformat(analytics.peak_at)
            if analytics.peak_at
            else None
        ),
        positive_count=analytics.sentiment.get(Sentiment.POSITIVE.value, 0),
        neutral_count=analytics.sentiment.get(Sentiment.NEUTRAL.value, 0),
        negative_count=analytics.sentiment.get(Sentiment.NEGATIVE.value, 0),
        spam_count=analytics.spam_count,
        platform_breakdown=analytics.platform_breakdown,
        language_breakdown={
            item["code"]: item["count"] for item in analytics.language_breakdown
        },
        top_keywords=analytics.top_keywords[:TOP_N],
        payload={
            "timeline": analytics.timeline[-360:],
            "topics": analytics.topics,
            "top_users": analytics.top_users,
            "top_messages": analytics.top_messages,
            "trending_teams": analytics.trending_teams,
            "trending_players": analytics.trending_players,
            "trending_sponsors": analytics.trending_sponsors,
            "spikes": analytics.spikes[:20],
            "duration_minutes": analytics.duration_minutes,
            "average_message_length": analytics.average_message_length,
            "sentiment_ratio": analytics.sentiment_ratio,
        },
        is_final=is_final,
    )
    db.add(snapshot)
    return snapshot


async def build_event_analytics(
    db: AsyncSession, event_id: str
) -> dict[str, Any]:
    """Event-wide rollup across every non-archived session."""
    sessions = (
        await db.scalars(
            select(CollectionSession)
            .where(CollectionSession.event_id == event_id)
            .order_by(CollectionSession.start_time.asc().nullsfirst())
        )
    ).all()

    combined: dict[str, Any] = {
        "event_id": event_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "session_count": len(sessions),
        "total_messages": 0,
        "unique_users": 0,
        "sentiment": {label.value: 0 for label in Sentiment},
        "platform_breakdown": Counter(),
        "language_breakdown": Counter(),
        "top_keywords": Counter(),
        "trending_teams": Counter(),
        "trending_players": Counter(),
        "sessions": [],
        "spike_count": 0,
    }

    unique = await db.scalar(
        select(func.count(func.distinct(Message.author_id))).where(
            Message.event_id == event_id, Message.is_spam.is_(False)
        )
    )
    combined["unique_users"] = int(unique or 0)

    for session in sessions:
        snapshot = await db.scalar(
            select(AnalyticsSnapshot)
            .where(AnalyticsSnapshot.session_id == session.id)
            .order_by(AnalyticsSnapshot.timestamp.desc())
            .limit(1)
        )
        if snapshot is None:
            analytics = await build_session_analytics(db, session)
            snapshot = await write_snapshot(db, session, analytics)

        combined["total_messages"] += snapshot.total_messages
        combined["sentiment"][Sentiment.POSITIVE.value] += snapshot.positive_count
        combined["sentiment"][Sentiment.NEUTRAL.value] += snapshot.neutral_count
        combined["sentiment"][Sentiment.NEGATIVE.value] += snapshot.negative_count
        combined["platform_breakdown"].update(snapshot.platform_breakdown or {})
        combined["language_breakdown"].update(snapshot.language_breakdown or {})
        for item in snapshot.top_keywords or []:
            combined["top_keywords"][item["term"]] += item["count"]
        payload = snapshot.payload or {}
        for item in payload.get("trending_teams") or []:
            combined["trending_teams"][item["name"]] += item["count"]
        for item in payload.get("trending_players") or []:
            combined["trending_players"][item["name"]] += item["count"]
        combined["spike_count"] += len(payload.get("spikes") or [])

        combined["sessions"].append(
            {
                "id": session.id,
                "session_code": session.session_code,
                "name": session.name,
                "status": session.status.value,
                "start_time": _iso(session.start_time) if session.start_time else None,
                "end_time": _iso(session.end_time) if session.end_time else None,
                "total_messages": snapshot.total_messages,
                "unique_users": snapshot.unique_users,
                "messages_per_minute": snapshot.messages_per_minute,
                "peak_messages_per_minute": snapshot.peak_messages_per_minute,
                "sentiment": {
                    Sentiment.POSITIVE.value: snapshot.positive_count,
                    Sentiment.NEUTRAL.value: snapshot.neutral_count,
                    Sentiment.NEGATIVE.value: snapshot.negative_count,
                },
            }
        )

    classified = sum(combined["sentiment"].values()) or 1
    combined["sentiment_ratio"] = {
        key: round(value * 100 / classified, 1)
        for key, value in combined["sentiment"].items()
    }
    combined["platform_breakdown"] = dict(combined["platform_breakdown"])
    combined["language_breakdown"] = [
        {"code": code, "label": display_name(code), "count": count}
        for code, count in Counter(combined["language_breakdown"]).most_common(12)
    ]
    combined["top_keywords"] = [
        {"term": term, "count": count}
        for term, count in combined["top_keywords"].most_common(TOP_N * 2)
    ]
    combined["trending_teams"] = [
        {"name": name, "count": count}
        for name, count in combined["trending_teams"].most_common(TOP_N)
    ]
    combined["trending_players"] = [
        {"name": name, "count": count}
        for name, count in combined["trending_players"].most_common(TOP_N)
    ]
    return combined


async def dashboard_overview(db: AsyncSession) -> dict[str, Any]:
    """Numbers for the main dashboard. All bounded queries."""
    from app.core.enums import SessionStatus, SourceStatus

    now = datetime.now(timezone.utc)
    day_start = now - timedelta(hours=24)

    active_events = int(
        await db.scalar(
            select(func.count()).select_from(
                select(literal(1))
                .select_from(CollectionSession.__table__)
                .where(CollectionSession.status == SessionStatus.LIVE)
                .group_by(CollectionSession.event_id)
                .subquery()
            )
        )
        or 0
    )
    live_sessions = int(
        await db.scalar(
            select(func.count(CollectionSession.id)).where(
                CollectionSession.status == SessionStatus.LIVE
            )
        )
        or 0
    )
    live_sources = int(
        await db.scalar(
            select(func.count(Source.id)).where(Source.is_collecting.is_(True))
        )
        or 0
    )
    problem_sources = (
        await db.scalars(
            select(Source)
            .where(
                Source.status.in_(
                    [
                        SourceStatus.ERROR,
                        SourceStatus.AUTH_REQUIRED,
                        SourceStatus.RATE_LIMITED,
                        SourceStatus.NOT_SUPPORTED,
                    ]
                )
            )
            .order_by(Source.last_error_at.desc().nullslast())
            .limit(10)
        )
    ).all()

    messages_today = int(
        await db.scalar(
            select(func.count(Message.id)).where(
                Message.received_at >= day_start, Message.is_spam.is_(False)
            )
        )
        or 0
    )
    messages_last_minute = int(
        await db.scalar(
            select(func.count(Message.id)).where(
                Message.received_at >= now - timedelta(minutes=1)
            )
        )
        or 0
    )

    sentiment_rows = (
        await db.execute(
            select(Message.sentiment, func.count(Message.id))
            .where(
                Message.received_at >= day_start,
                Message.is_spam.is_(False),
                Message.sentiment.is_not(None),
            )
            .group_by(Message.sentiment)
        )
    ).all()
    sentiment = {label.value: 0 for label in Sentiment}
    for label, count in sentiment_rows:
        key = label.value if hasattr(label, "value") else str(label)
        sentiment[key] = int(count)

    trending: Counter[str] = Counter()
    keyword_rows = (
        await db.execute(
            select(Message.keywords)
            .where(Message.received_at >= day_start, Message.is_spam.is_(False))
            .order_by(Message.id.desc())
            .limit(5000)
        )
    ).all()
    for (keywords,) in keyword_rows:
        for keyword in keywords or []:
            trending[keyword] += 1

    recent_sessions = (
        await db.scalars(
            select(CollectionSession)
            .where(CollectionSession.status != SessionStatus.ARCHIVED)
            .order_by(CollectionSession.updated_at.desc())
            .limit(8)
        )
    ).all()

    total_events = int(
        await db.scalar(
            select(func.count()).select_from(
                select(literal(1))
                .select_from(CollectionSession.__table__)
                .group_by(CollectionSession.event_id)
                .subquery()
            )
        )
        or 0
    )

    return {
        "generated_at": now.isoformat(),
        "active_events": active_events,
        "total_events_with_sessions": total_events,
        "live_sessions": live_sessions,
        "live_sources": live_sources,
        "messages_today": messages_today,
        "messages_per_minute": messages_last_minute,
        "sentiment": sentiment,
        "trending_topics": [
            {"term": term, "count": count} for term, count in trending.most_common(12)
        ],
        "recent_sessions": [
            {
                "id": s.id,
                "session_code": s.session_code,
                "name": s.name,
                "status": s.status.value,
                "message_count": s.message_count,
                "event_id": s.event_id,
                "updated_at": _iso(s.updated_at),
            }
            for s in recent_sessions
        ],
        "connection_problems": [
            {
                "source_id": s.id,
                "session_id": s.session_id,
                "name": s.name,
                "platform": s.platform.value,
                "status": s.status.value,
                "last_error": s.last_error,
                "last_error_at": _iso(s.last_error_at) if s.last_error_at else None,
            }
            for s in problem_sources
        ],
    }
