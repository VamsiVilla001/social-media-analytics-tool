"""Chat activity spike detection.

Compares the newest window's message rate against a rolling baseline of the preceding
windows. A spike row is written once per window; the AI layer later attaches a probable
cause using the messages inside that window.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import ActivitySpike, Message

log = logging.getLogger(__name__)


def _floor(moment: datetime, seconds: int) -> datetime:
    epoch = int(moment.timestamp())
    return datetime.fromtimestamp(epoch - (epoch % seconds), tz=timezone.utc)


async def detect(
    db: AsyncSession, session_id: str, *, now: datetime | None = None
) -> list[ActivitySpike]:
    """Evaluate the most recently completed window for this session."""
    window = settings.spike_window_seconds
    now = now or datetime.now(timezone.utc)
    current_start = _floor(now, window) - timedelta(seconds=window)
    current_end = current_start + timedelta(seconds=window)
    history_start = current_start - timedelta(
        seconds=window * settings.spike_baseline_windows
    )

    rows = (
        await db.execute(
            select(Message.timestamp).where(
                Message.session_id == session_id,
                Message.timestamp >= history_start,
                Message.timestamp < current_end,
                Message.is_spam.is_(False),
                Message.is_deleted.is_(False),
            )
        )
    ).all()
    if not rows:
        return []

    buckets: Counter[datetime] = Counter()
    for (stamp,) in rows:
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        buckets[_floor(stamp, window)] += 1

    current_count = buckets.get(current_start, 0)
    if current_count < settings.spike_min_messages:
        return []

    baseline_counts = [
        buckets.get(current_start - timedelta(seconds=window * i), 0)
        for i in range(1, settings.spike_baseline_windows + 1)
    ]
    baseline_counts = [c for c in baseline_counts if c > 0]
    if len(baseline_counts) < 2:
        return []

    baseline = median(baseline_counts)
    if baseline <= 0:
        return []

    multiplier = current_count / baseline
    if multiplier < settings.spike_min_multiplier:
        return []

    existing = await db.scalar(
        select(ActivitySpike.id).where(
            ActivitySpike.session_id == session_id,
            ActivitySpike.window_start == current_start,
        )
    )
    if existing:
        return []

    per_minute = 60.0 / window
    detail = (
        await db.execute(
            select(
                Message.id, Message.sentiment, Message.keywords, Message.message_text
            )
            .where(
                Message.session_id == session_id,
                Message.timestamp >= current_start,
                Message.timestamp < current_end,
                Message.is_spam.is_(False),
                Message.is_deleted.is_(False),
            )
            .order_by(Message.id)
            .limit(400)
        )
    ).all()

    sentiments = Counter(row[1] for row in detail if row[1])
    keyword_counter: Counter[str] = Counter()
    for row in detail:
        for keyword in row[2] or []:
            keyword_counter[keyword] += 1

    spike = ActivitySpike(
        session_id=session_id,
        timestamp=current_start,
        window_start=current_start,
        window_end=current_end,
        baseline_rate=round(baseline * per_minute, 2),
        peak_rate=round(current_count * per_minute, 2),
        increase_pct=round((multiplier - 1) * 100, 1),
        message_count=current_count,
        dominant_sentiment=(
            sentiments.most_common(1)[0][0] if sentiments else None
        ),
        top_keywords=[word for word, _ in keyword_counter.most_common(10)],
        sample_message_ids=[row[0] for row in detail[:25]],
    )
    db.add(spike)
    log.info(
        "spike detected session=%s %+.0f%% (%.0f→%.0f msgs/min)",
        session_id,
        spike.increase_pct,
        spike.baseline_rate,
        spike.peak_rate,
    )
    return [spike]


async def recent(
    db: AsyncSession, session_id: str, *, limit: int = 50
) -> list[ActivitySpike]:
    return list(
        (
            await db.scalars(
                select(ActivitySpike)
                .where(ActivitySpike.session_id == session_id)
                .order_by(ActivitySpike.timestamp.desc())
                .limit(limit)
            )
        ).all()
    )


async def count_for_session(db: AsyncSession, session_id: str) -> int:
    return int(
        await db.scalar(
            select(func.count(ActivitySpike.id)).where(
                ActivitySpike.session_id == session_id
            )
        )
        or 0
    )
