"""Summary generation.

Critical rule from the spec, enforced here: **raw messages are never dumped into the
model.** The context is built from aggregates — topic shares, keyword counts, sentiment
distribution, spikes, and a small stratified sample of representative messages.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import client as ai_client
from app.ai.schemas import (
    EVENT_SUMMARY_SCHEMA,
    SESSION_SUMMARY_SCHEMA,
    SPIKE_EXPLANATION_SCHEMA,
)
from app.analytics import aggregator
from app.core.config import settings
from app.core.enums import SummaryType
from app.models import ActivitySpike, CollectionSession, Event, Message, Summary, User

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the audience-intelligence analyst for Tesseract Esports.

You read aggregated chat telemetry from esports broadcasts and write briefings for the
broadcast operations and marketing teams.

How to work:
- Ground every claim in the supplied aggregates. If the data does not support a claim,
  do not make it — say so in data_caveats instead.
- The audience is Indian esports viewers. Chat is code-mixed (English, Hindi, Hinglish,
  Telugu, Tamil, Kannada, Malayalam, Bengali), full of slang and abbreviations, and
  rarely grammatical. Read it charitably: "bakwas production" is production criticism,
  "op clutch bhai" is praise, "lag" is a technical complaint.
- Player, team, sponsor and game names are proper nouns, not typos. Keep them verbatim.
- Distinguish criticism of the *game/teams* from criticism of the *broadcast*. Only the
  latter is actionable for the production crew.
- Be concrete and quantitative where counts exist. Avoid hedging filler.
- Write for a reader who did not watch the stream."""


def _sentiment_line(sentiment: dict[str, int], ratio: dict[str, float]) -> str:
    total = sum(sentiment.values())
    if not total:
        return "No classified sentiment yet."
    return (
        f"positive {sentiment.get('POSITIVE', 0)} ({ratio.get('POSITIVE', 0)}%), "
        f"neutral {sentiment.get('NEUTRAL', 0)} ({ratio.get('NEUTRAL', 0)}%), "
        f"negative {sentiment.get('NEGATIVE', 0)} ({ratio.get('NEGATIVE', 0)}%)"
    )


async def _representative_messages(
    db: AsyncSession, session_id: str, *, limit: int
) -> list[dict[str, Any]]:
    """A stratified sample: the strongest positive, strongest negative, and the most
    engaged-with neutral messages. Bounded — never the whole session."""
    per_bucket = max(10, limit // 3)
    samples: list[dict[str, Any]] = []

    for order, label in (
        (Message.sentiment_score.desc(), "POSITIVE"),
        (Message.sentiment_score.asc(), "NEGATIVE"),
        (Message.id.desc(), "RECENT"),
    ):
        rows = (
            await db.execute(
                select(
                    Message.message_text,
                    Message.author_name,
                    Message.sentiment,
                    Message.language,
                    Message.timestamp,
                )
                .where(
                    Message.session_id == session_id,
                    Message.is_spam.is_(False),
                    Message.is_deleted.is_(False),
                    func.length(Message.message_text) > 12,
                )
                .order_by(order)
                .limit(per_bucket)
            )
        ).all()
        for text, author, sentiment, language, stamp in rows:
            samples.append(
                {
                    "bucket": label,
                    "text": text[:280],
                    "author": author,
                    "sentiment": sentiment.value if hasattr(sentiment, "value") else sentiment,
                    "language": language,
                    "at": stamp.isoformat() if stamp else None,
                }
            )
    return samples[:limit]


def _fallback_session_summary(analytics: dict[str, Any]) -> dict[str, Any]:
    """Deterministic summary used when no API key is configured.

    Not a mock integration: it is a real, useful, analytics-derived briefing so the
    product works end to end without a model.
    """
    sentiment = analytics.get("sentiment", {})
    ratio = analytics.get("sentiment_ratio", {})
    topics = analytics.get("topics", [])
    keywords = [k["term"] for k in analytics.get("top_keywords", [])[:12]]
    teams = analytics.get("trending_teams", [])
    players = analytics.get("trending_players", [])
    spikes = analytics.get("spikes", [])

    dominant = max(ratio.items(), key=lambda kv: kv[1])[0] if ratio else "NEUTRAL"
    headline = (
        f"{analytics.get('total_messages', 0):,} messages from "
        f"{analytics.get('unique_users', 0):,} viewers, "
        f"predominantly {dominant.lower()}."
    )

    return {
        "headline": headline,
        "overall_summary": (
            f"{analytics.get('total_messages', 0):,} messages were collected from "
            f"{analytics.get('unique_users', 0):,} unique viewers at an average of "
            f"{analytics.get('messages_per_minute', 0)} messages per minute "
            f"(peak {analytics.get('peak_messages_per_minute', 0)}). "
            f"Sentiment split: {_sentiment_line(sentiment, ratio)}. "
            f"The largest conversation clusters were "
            f"{', '.join(t['name'] for t in topics[:4]) or 'not yet computed'}."
        ),
        "audience_reaction": f"Sentiment distribution — {_sentiment_line(sentiment, ratio)}.",
        "main_topics": [
            {
                "name": topic["name"],
                "share_pct": topic.get("percentage", 0.0),
                "what_was_said": ", ".join((topic.get("keywords") or [])[:6]),
            }
            for topic in topics[:8]
        ],
        "trending_teams": [
            {
                "name": item["name"],
                "mentions": item["count"],
                "sentiment": "MIXED",
                "note": "Mention volume from the entity gazetteer.",
            }
            for item in teams[:8]
        ],
        "trending_players": [
            {
                "name": item["name"],
                "mentions": item["count"],
                "sentiment": "MIXED",
                "note": "Mention volume from the entity gazetteer.",
            }
            for item in players[:8]
        ],
        "positive_reactions": keywords[:6],
        "negative_feedback": [],
        "broadcast_feedback": [],
        "technical_complaints": [],
        "sponsor_mentions": [
            item["name"] for item in analytics.get("trending_sponsors", [])[:6]
        ],
        "memes_and_trends": [],
        "community_requests": [],
        "important_moments": [
            {
                "timestamp": spike["timestamp"],
                "what_happened": (
                    f"Chat volume rose {spike['increase_pct']}% "
                    f"({spike['baseline_rate']} → {spike['peak_rate']} msgs/min)"
                ),
                "chat_reaction": spike.get("dominant_sentiment") or "UNKNOWN",
                "evidence": ", ".join((spike.get("top_keywords") or [])[:6]),
            }
            for spike in spikes[:8]
        ],
        "data_caveats": (
            "Generated without a language model (ANTHROPIC_API_KEY is not set). "
            "Figures are exact; interpretation is limited to statistical description."
        ),
    }


async def generate_session_summary(
    db: AsyncSession,
    session: CollectionSession,
    *,
    actor: User | None = None,
    summary_type: SummaryType = SummaryType.SESSION,
) -> Summary:
    analytics = (await aggregator.build_session_analytics(db, session)).to_dict()
    event = await db.get(Event, session.event_id)

    if ai_client.is_configured():
        samples = await _representative_messages(
            db, session.id, limit=settings.ai_sample_messages
        )
        context = {
            "event": {
                "code": event.event_code if event else None,
                "name": event.name if event else None,
                "game": event.game if event else None,
            },
            "session": {
                "code": session.session_code,
                "name": session.name,
                "status": session.status.value,
                "start_time": session.start_time.isoformat() if session.start_time else None,
                "end_time": session.end_time.isoformat() if session.end_time else None,
                "metadata": session.metadata_json,
            },
            "statistics": {
                key: analytics[key]
                for key in (
                    "total_messages",
                    "unique_users",
                    "messages_per_minute",
                    "peak_messages_per_minute",
                    "peak_at",
                    "duration_minutes",
                    "spam_count",
                    "sentiment",
                    "sentiment_ratio",
                    "platform_breakdown",
                    "language_breakdown",
                )
            },
            "topics": analytics["topics"],
            "top_keywords": analytics["top_keywords"],
            "trending_teams": analytics["trending_teams"],
            "trending_players": analytics["trending_players"],
            "trending_sponsors": analytics["trending_sponsors"],
            "activity_spikes": analytics["spikes"],
            "top_users": analytics["top_users"],
            "representative_messages": samples,
        }
        prompt = (
            "Write the audience briefing for this broadcast session.\n\n"
            "AGGREGATED TELEMETRY (this is the complete evidence base — there is no "
            "additional raw data):\n"
            f"{json.dumps(context, ensure_ascii=False, default=str)}"
        )
        try:
            result = await ai_client.generate_structured(
                system=SYSTEM_PROMPT,
                prompt=prompt,
                schema=SESSION_SUMMARY_SCHEMA,
            )
            content = result.data
            metadata = {
                "generator": "anthropic",
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "messages_analysed": analytics["total_messages"],
                "sample_size": len(samples),
            }
            model = result.model
        except ai_client.AIUnavailable as exc:
            log.warning("AI summary unavailable, using deterministic fallback: %s", exc)
            content = _fallback_session_summary(analytics)
            metadata = {"generator": "deterministic", "reason": str(exc)}
            model = None
    else:
        content = _fallback_session_summary(analytics)
        metadata = {"generator": "deterministic", "reason": "no API key configured"}
        model = None

    metadata["generated_at"] = datetime.now(timezone.utc).isoformat()
    metadata["total_messages"] = analytics["total_messages"]

    summary = Summary(
        event_id=session.event_id,
        session_id=session.id,
        summary_type=summary_type.value,
        content=content,
        metadata_json=metadata,
        model=model,
        generated_by=actor.id if actor else None,
    )
    db.add(summary)
    await db.flush()
    return summary


async def generate_event_summary(
    db: AsyncSession, event: Event, *, actor: User | None = None
) -> Summary:
    analytics = await aggregator.build_event_analytics(db, event.id)

    session_summaries: list[dict[str, Any]] = []
    for entry in analytics["sessions"]:
        latest = await db.scalar(
            select(Summary)
            .where(
                Summary.session_id == entry["id"],
                Summary.summary_type == SummaryType.SESSION.value,
            )
            .order_by(Summary.created_at.desc())
            .limit(1)
        )
        if latest is not None:
            content = latest.content or {}
            session_summaries.append(
                {
                    "session": entry["name"],
                    "headline": content.get("headline"),
                    "audience_reaction": content.get("audience_reaction"),
                    "broadcast_feedback": content.get("broadcast_feedback", [])[:5],
                    "technical_complaints": content.get("technical_complaints", [])[:5],
                    "main_topics": [
                        t.get("name") for t in (content.get("main_topics") or [])[:5]
                    ],
                }
            )

    if ai_client.is_configured():
        context = {
            "event": {
                "code": event.event_code,
                "name": event.name,
                "game": event.game,
                "organizer": event.organizer,
                "metadata": event.metadata_json,
            },
            "aggregates": {
                key: analytics[key]
                for key in (
                    "session_count",
                    "total_messages",
                    "unique_users",
                    "sentiment",
                    "sentiment_ratio",
                    "platform_breakdown",
                    "language_breakdown",
                    "top_keywords",
                    "trending_teams",
                    "trending_players",
                    "spike_count",
                )
            },
            "per_session": analytics["sessions"],
            "session_briefings": session_summaries,
        }
        prompt = (
            "Write the event-wide audience briefing across every session below.\n\n"
            "AGGREGATED TELEMETRY:\n"
            f"{json.dumps(context, ensure_ascii=False, default=str)}"
        )
        try:
            result = await ai_client.generate_structured(
                system=SYSTEM_PROMPT, prompt=prompt, schema=EVENT_SUMMARY_SCHEMA
            )
            content = result.data
            metadata = {
                "generator": "anthropic",
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            }
            model = result.model
        except ai_client.AIUnavailable as exc:
            log.warning("AI event summary unavailable: %s", exc)
            content = _fallback_event_summary(analytics)
            metadata = {"generator": "deterministic", "reason": str(exc)}
            model = None
    else:
        content = _fallback_event_summary(analytics)
        metadata = {"generator": "deterministic", "reason": "no API key configured"}
        model = None

    metadata["generated_at"] = datetime.now(timezone.utc).isoformat()
    summary = Summary(
        event_id=event.id,
        session_id=None,
        summary_type=SummaryType.EVENT.value,
        content=content,
        metadata_json=metadata,
        model=model,
        generated_by=actor.id if actor else None,
    )
    db.add(summary)
    await db.flush()
    return summary


def _fallback_event_summary(analytics: dict[str, Any]) -> dict[str, Any]:
    sentiment = analytics.get("sentiment", {})
    ratio = analytics.get("sentiment_ratio", {})
    return {
        "headline": (
            f"{analytics.get('session_count', 0)} sessions, "
            f"{analytics.get('total_messages', 0):,} messages, "
            f"{analytics.get('unique_users', 0):,} unique viewers."
        ),
        "overall_summary": (
            f"Across {analytics.get('session_count', 0)} sessions the event collected "
            f"{analytics.get('total_messages', 0):,} messages from "
            f"{analytics.get('unique_users', 0):,} unique viewers. "
            f"Sentiment: {_sentiment_line(sentiment, ratio)}."
        ),
        "audience_reaction": _sentiment_line(sentiment, ratio),
        "narrative_arc": "Per-session message volumes are listed in session_highlights.",
        "main_topics": [],
        "trending_teams": [
            {"name": t["name"], "mentions": t["count"], "sentiment": "MIXED", "note": ""}
            for t in analytics.get("trending_teams", [])[:10]
        ],
        "trending_players": [
            {"name": p["name"], "mentions": p["count"], "sentiment": "MIXED", "note": ""}
            for p in analytics.get("trending_players", [])[:10]
        ],
        "session_highlights": [
            {
                "session": s["name"],
                "highlight": (
                    f"{s['total_messages']:,} messages, "
                    f"{s['unique_users']:,} viewers, peak "
                    f"{s['peak_messages_per_minute']} msgs/min"
                ),
            }
            for s in analytics.get("sessions", [])
        ],
        "positive_reactions": [],
        "negative_feedback": [],
        "broadcast_feedback": [],
        "technical_complaints": [],
        "sponsor_mentions": [],
        "memes_and_trends": [],
        "recommendations": [],
        "data_caveats": (
            "Generated without a language model (ANTHROPIC_API_KEY is not set)."
        ),
    }


async def explain_spike(db: AsyncSession, spike: ActivitySpike) -> str | None:
    """Attach a probable cause to a chat spike using the messages inside its window."""
    if not ai_client.is_configured():
        return None

    rows = (
        await db.execute(
            select(Message.message_text, Message.author_name, Message.sentiment)
            .where(
                Message.session_id == spike.session_id,
                Message.timestamp >= spike.window_start,
                Message.timestamp < spike.window_end,
                Message.is_spam.is_(False),
                Message.is_deleted.is_(False),
            )
            .order_by(Message.id)
            .limit(120)
        )
    ).all()
    if not rows:
        return None

    context = {
        "window": {
            "start": spike.window_start.isoformat(),
            "end": spike.window_end.isoformat(),
            "baseline_msgs_per_min": spike.baseline_rate,
            "peak_msgs_per_min": spike.peak_rate,
            "increase_pct": spike.increase_pct,
            "dominant_sentiment": spike.dominant_sentiment,
        },
        "top_keywords": spike.top_keywords,
        "messages": [
            {"text": text[:200], "author": author, "sentiment": (
                sentiment.value if hasattr(sentiment, "value") else sentiment
            )}
            for text, author, sentiment in rows
        ],
    }
    try:
        result = await ai_client.generate_structured(
            system=SYSTEM_PROMPT,
            prompt=(
                "Chat volume spiked during this window. From the messages, state the "
                "single most likely on-stream cause. If the messages do not explain it, "
                "say so and set confidence LOW.\n\n"
                f"{json.dumps(context, ensure_ascii=False, default=str)}"
            ),
            schema=SPIKE_EXPLANATION_SCHEMA,
            max_tokens=2000,
        )
    except ai_client.AIUnavailable as exc:
        log.info("spike explanation unavailable: %s", exc)
        return None

    cause = result.data.get("likely_cause")
    confidence = result.data.get("confidence", "LOW")
    if not cause:
        return None
    spike.explanation = f"{cause} (confidence: {confidence})"
    spike.explained_at = datetime.now(timezone.utc)
    return spike.explanation
