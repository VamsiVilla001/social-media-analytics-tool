"""Export writers.

Exporters are registered by format so PDF (or XLSX) becomes another entry rather than a
rewrite. Message exports **stream** — a session of two million rows is written in
batches and never materialised in memory or in the browser.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import AsyncIterator, Iterable
from datetime import datetime, timezone
from typing import Any, Protocol

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Message
from app.search.service import SearchFilters, apply_filters

BATCH_SIZE = 1000

MESSAGE_COLUMNS = [
    "id",
    "event_id",
    "session_id",
    "source_id",
    "platform",
    "external_message_id",
    "author_id",
    "author_name",
    "message_text",
    "message_type",
    "timestamp",
    "received_at",
    "language",
    "sentiment",
    "sentiment_score",
    "topic_id",
    "keywords",
    "is_spam",
    "is_duplicate",
    "is_deleted",
]


class Exporter(Protocol):
    media_type: str
    extension: str

    def render(self, rows: Iterable[dict[str, Any]]) -> Iterable[str]: ...


def _scoped(filters: SearchFilters) -> Select:
    """Structured filters plus a substring match, so an export mirrors the search that
    produced it."""
    stmt = apply_filters(select(Message), filters)
    if filters.query:
        needle = f"%{filters.query.lower()}%"
        stmt = stmt.where(func.lower(Message.message_text).like(needle))
    return stmt


def _serialise(message: Message) -> dict[str, Any]:
    return {
        "id": message.id,
        "event_id": message.event_id,
        "session_id": message.session_id,
        "source_id": message.source_id,
        "platform": message.platform.value,
        "external_message_id": message.external_message_id,
        "author_id": message.author_id,
        "author_name": message.author_name,
        "message_text": message.message_text,
        "message_type": message.message_type.value,
        "timestamp": message.timestamp.isoformat() if message.timestamp else None,
        "received_at": message.received_at.isoformat() if message.received_at else None,
        "language": message.language,
        "sentiment": message.sentiment.value if message.sentiment else None,
        "sentiment_score": message.sentiment_score,
        "topic_id": message.topic_id,
        "keywords": ", ".join(message.keywords or []),
        "is_spam": message.is_spam,
        "is_duplicate": message.is_duplicate,
        "is_deleted": message.is_deleted,
    }


async def stream_messages_csv(
    db: AsyncSession, filters: SearchFilters, *, max_rows: int | None = None
) -> AsyncIterator[str]:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=MESSAGE_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    yield buffer.getvalue()
    buffer.seek(0)
    buffer.truncate(0)

    exported = 0
    last_id = 0
    while True:
        stmt = _scoped(filters)
        rows = (
            await db.scalars(
                stmt.where(Message.id > last_id)
                .order_by(Message.id)
                .limit(BATCH_SIZE)
            )
        ).all()
        if not rows:
            break
        for message in rows:
            writer.writerow(_serialise(message))
            exported += 1
            if max_rows and exported >= max_rows:
                break
        last_id = rows[-1].id
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)
        if max_rows and exported >= max_rows:
            break


async def stream_messages_json(
    db: AsyncSession, filters: SearchFilters, *, max_rows: int | None = None
) -> AsyncIterator[str]:
    yield '{"exported_at":"%s","messages":[' % datetime.now(timezone.utc).isoformat()
    exported = 0
    last_id = 0
    first = True
    while True:
        stmt = _scoped(filters)
        rows = (
            await db.scalars(
                stmt.where(Message.id > last_id).order_by(Message.id).limit(BATCH_SIZE)
            )
        ).all()
        if not rows:
            break
        chunk: list[str] = []
        for message in rows:
            chunk.append(
                ("" if first else ",")
                + json.dumps(_serialise(message), ensure_ascii=False)
            )
            first = False
            exported += 1
            if max_rows and exported >= max_rows:
                break
        last_id = rows[-1].id
        yield "".join(chunk)
        if max_rows and exported >= max_rows:
            break
    yield '],"count":%d}' % exported


def analytics_to_csv(analytics: dict[str, Any]) -> str:
    """Flattens the parts of an analytics payload that are genuinely tabular."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)

    writer.writerow(["section", "key", "value", "extra"])
    for key in (
        "total_messages",
        "unique_users",
        "messages_per_minute",
        "peak_messages_per_minute",
        "peak_at",
        "duration_minutes",
        "spam_count",
        "average_message_length",
    ):
        if key in analytics:
            writer.writerow(["summary", key, analytics[key], ""])

    for label, value in (analytics.get("sentiment") or {}).items():
        writer.writerow(["sentiment", label, value, ""])
    for label, value in (analytics.get("platform_breakdown") or {}).items():
        writer.writerow(["platform", label, value, ""])
    for item in analytics.get("language_breakdown") or []:
        writer.writerow(["language", item.get("code"), item.get("count"), item.get("label")])
    for item in analytics.get("top_keywords") or []:
        writer.writerow(["keyword", item.get("term"), item.get("count"), ""])
    for item in analytics.get("topics") or []:
        writer.writerow(
            ["topic", item.get("name"), item.get("message_count"), item.get("percentage")]
        )
    for item in analytics.get("top_users") or []:
        writer.writerow(
            ["top_user", item.get("author_name"), item.get("messages"),
             item.get("average_sentiment")]
        )
    for item in analytics.get("timeline") or []:
        writer.writerow(["timeline", item.get("bucket"), item.get("total"), ""])
    for item in analytics.get("spikes") or []:
        writer.writerow(
            ["spike", item.get("timestamp"), item.get("peak_rate"),
             f"+{item.get('increase_pct')}%"]
        )

    return buffer.getvalue()


SUPPORTED_FORMATS = ("csv", "json")
# PDF hook: register a renderer here and it becomes available everywhere exports are
# offered — no endpoint or UI change required.
