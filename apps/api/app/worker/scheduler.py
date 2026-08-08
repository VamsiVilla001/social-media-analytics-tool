"""Periodic work: analytics snapshots, spike detection, topic clustering, health.

Runs on a slow cadence and never inside an HTTP request.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.analytics import aggregator, spikes
from app.analytics.embeddings import encode
from app.analytics.cleaning import tokenize
from app.analytics.topics import discover
from app.core.bus import TOPIC_SYSTEM, bus, topic_analytics
from app.core.config import settings
from app.core.db import session_scope
from app.core.enums import SessionStatus
from app.models import CollectionSession, Message, Topic

log = logging.getLogger(__name__)

TOPIC_REFRESH_EVERY_TICKS = 10
MAX_MESSAGES_FOR_CLUSTERING = 4000


async def snapshot_active_sessions() -> int:
    """Roll up every live session and push the result to its analytics channel."""
    async with session_scope() as db:
        sessions = list(
            (
                await db.scalars(
                    select(CollectionSession).where(
                        CollectionSession.status == SessionStatus.LIVE
                    )
                )
            ).all()
        )

    count = 0
    for session in sessions:
        try:
            async with session_scope() as db:
                fresh = await db.get(CollectionSession, session.id)
                if fresh is None:
                    continue
                analytics = await aggregator.build_session_analytics(db, fresh)
                await aggregator.write_snapshot(db, fresh, analytics)
                await spikes.detect(db, fresh.id)
                payload = analytics.to_dict()

            await bus.publish(
                topic_analytics(session.id),
                {
                    "type": "analytics",
                    "session_id": session.id,
                    "total_messages": payload["total_messages"],
                    "unique_users": payload["unique_users"],
                    "messages_per_minute": payload["messages_per_minute"],
                    "peak_messages_per_minute": payload["peak_messages_per_minute"],
                    "sentiment": payload["sentiment"],
                    "sentiment_ratio": payload["sentiment_ratio"],
                    "platform_breakdown": payload["platform_breakdown"],
                    "top_keywords": payload["top_keywords"][:10],
                    "sources": payload["sources"],
                    "spikes": payload["spikes"][:3],
                    "generated_at": payload["generated_at"],
                },
            )
            count += 1
        except Exception:
            log.exception("snapshot failed for session %s", session.session_code)
    return count


async def refresh_topics(session_id: str) -> int:
    """Re-cluster a session's messages and persist the resulting topics."""
    async with session_scope() as db:
        rows = (
            await db.execute(
                select(Message.id, Message.clean_text, Message.message_text)
                .where(
                    Message.session_id == session_id,
                    Message.is_spam.is_(False),
                    Message.is_deleted.is_(False),
                    Message.clean_text.is_not(None),
                )
                .order_by(Message.id.desc())
                .limit(MAX_MESSAGES_FOR_CLUSTERING)
            )
        ).all()

        if len(rows) < 5:
            return 0

        message_ids = [row[0] for row in rows]
        texts = [(row[1] or row[2] or "") for row in rows]
        token_lists = [tokenize(text) for text in texts]

        vectors: list[list[float]] = []
        if len(rows) >= settings.topic_min_messages:
            try:
                vectors = encode(texts)
            except Exception as exc:
                log.warning("embedding failed during clustering: %s", exc)
                vectors = []

        discovered = discover(
            message_ids=message_ids,
            vectors=vectors,
            token_lists=token_lists,
            texts=texts,
            max_clusters=settings.topic_max_clusters,
            min_messages=settings.topic_min_messages,
        )
        if not discovered:
            return 0

        total = sum(topic.size for topic in discovered) or 1
        existing = {
            topic.topic_key: topic
            for topic in (
                await db.scalars(select(Topic).where(Topic.session_id == session_id))
            ).all()
        }

        assignments: dict[str, list[int]] = {}
        for topic in discovered:
            row = existing.get(topic.topic_key)
            if row is None:
                row = Topic(session_id=session_id, topic_key=topic.topic_key)
                db.add(row)
            row.name = topic.name
            row.category = topic.category
            row.keywords = topic.keywords
            row.message_count = topic.size
            row.percentage = round(topic.size * 100 / total, 2)
            row.is_dynamic = topic.is_dynamic
            row.representative_message_ids = topic.message_ids[:10]
            await db.flush()
            assignments[row.id] = topic.message_ids

        # Point messages at their topic in bounded chunks.
        for topic_id, ids in assignments.items():
            for start in range(0, len(ids), 500):
                chunk = ids[start : start + 500]
                await db.execute(
                    Message.__table__.update()
                    .where(Message.id.in_(chunk))
                    .values(topic_id=topic_id)
                )

        # Drop clusters that no longer exist.
        stale = set(existing) - {t.topic_key for t in discovered}
        for key in stale:
            await db.delete(existing[key])

        return len(discovered)


async def broadcast_system_status() -> None:
    from app.websocket.router import collect_system_status

    try:
        await bus.publish(TOPIC_SYSTEM, await collect_system_status())
    except Exception:
        log.exception("system status broadcast failed")


async def finalise_stopped_sessions() -> int:
    """Write a final snapshot and topic set for sessions that just stopped."""
    async with session_scope() as db:
        candidates = list(
            (
                await db.scalars(
                    select(CollectionSession).where(
                        CollectionSession.status.in_(
                            [SessionStatus.STOPPED, SessionStatus.COMPLETED]
                        ),
                        CollectionSession.message_count > 0,
                    )
                )
            ).all()
        )

    finalised = 0
    for session in candidates:
        async with session_scope() as db:
            from app.models import AnalyticsSnapshot

            has_final = await db.scalar(
                select(func.count(AnalyticsSnapshot.id)).where(
                    AnalyticsSnapshot.session_id == session.id,
                    AnalyticsSnapshot.is_final.is_(True),
                )
            )
            if has_final:
                continue
            pending = await db.scalar(
                select(func.count(Message.id)).where(
                    Message.session_id == session.id,
                    Message.processing_status.in_(["PENDING", "PROCESSING"]),
                )
            )
            if pending:
                continue  # wait for enrichment to finish before finalising

        try:
            await refresh_topics(session.id)
            async with session_scope() as db:
                fresh = await db.get(CollectionSession, session.id)
                if fresh is None:
                    continue
                analytics = await aggregator.build_session_analytics(db, fresh)
                await aggregator.write_snapshot(db, fresh, analytics, is_final=True)
            finalised += 1
            log.info("finalised analytics for session %s", session.session_code)
        except Exception:
            log.exception("finalisation failed for session %s", session.session_code)
    return finalised


async def run(stop_event: asyncio.Event) -> None:
    from app.worker.collector import release_stale_leases
    from app.worker.processor import requeue_stuck_messages

    log.info("scheduler started")
    tick = 0
    while not stop_event.is_set():
        tick += 1
        started = datetime.now(timezone.utc)
        try:
            await release_stale_leases()
            await requeue_stuck_messages()
            await snapshot_active_sessions()
            await broadcast_system_status()
            await finalise_stopped_sessions()

            if tick % TOPIC_REFRESH_EVERY_TICKS == 0:
                async with session_scope() as db:
                    live = list(
                        (
                            await db.scalars(
                                select(CollectionSession.id).where(
                                    CollectionSession.status == SessionStatus.LIVE
                                )
                            )
                        ).all()
                    )
                for session_id in live:
                    try:
                        await refresh_topics(session_id)
                    except Exception:
                        log.exception("topic refresh failed for %s", session_id)
        except Exception:
            log.exception("scheduler tick failed")

        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        delay = max(1.0, settings.snapshot_interval_seconds - elapsed)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            continue
    log.info("scheduler stopped")
