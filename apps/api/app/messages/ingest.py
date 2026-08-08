"""Message ingestion: validate → dedupe → batch insert → publish.

This is the hot path. It must stay cheap: no sentiment, no language detection, no
embeddings. Enrichment happens later in the worker's processing loop, driven by
``processing_status``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base.types import NormalizedMessage
from app.core.bus import bus, topic_messages
from app.core.enums import ProcessingStatus
from app.messages.normalizer import content_hash, prepare, validate
from app.models import CollectionSession, Message, Source

log = logging.getLogger(__name__)

_LIVE_PREVIEW_LIMIT = 25


@dataclass(slots=True)
class IngestResult:
    accepted: int = 0
    duplicates: int = 0
    rejected: int = 0
    inserted_ids: list[int] = field(default_factory=list)
    latest_timestamp: datetime | None = None
    rejections: list[str] = field(default_factory=list)


def _insert_stmt(dialect: str):
    return sqlite_insert(Message) if dialect == "sqlite" else pg_insert(Message)


async def ingest_batch(
    db: AsyncSession,
    *,
    source: Source,
    session: CollectionSession,
    messages: list[NormalizedMessage],
) -> IngestResult:
    result = IngestResult()
    if not messages:
        return result

    rows: list[dict[str, Any]] = []
    seen_in_batch: set[str] = set()

    for message in messages:
        prepare(message)
        outcome = validate(message)
        if not outcome.ok:
            result.rejected += 1
            if outcome.reason and outcome.reason not in result.rejections:
                result.rejections.append(outcome.reason)
            continue

        # Cheap in-batch dedupe so the database only arbitrates cross-batch conflicts.
        if message.external_message_id in seen_in_batch:
            result.duplicates += 1
            continue
        seen_in_batch.add(message.external_message_id)

        rows.append(
            {
                "event_id": session.event_id,
                "session_id": session.id,
                "source_id": source.id,
                "platform": source.platform,
                "external_message_id": message.external_message_id,
                "author_id": message.author_id,
                "author_name": message.author_name,
                "author_profile_url": message.author_profile_url,
                "message_text": message.message_text,
                "message_type": message.message_type,
                "parent_external_id": message.parent_external_id,
                "char_count": len(message.message_text),
                "timestamp": message.timestamp,
                "received_at": datetime.now(timezone.utc),
                "is_deleted": message.is_deleted,
                "raw_payload": message.raw_payload or None,
                "content_hash": content_hash(message.author_id, message.message_text),
                "processing_status": ProcessingStatus.PENDING,
            }
        )

    if not rows:
        return result

    dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
    stmt = (
        _insert_stmt(dialect)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["source_id", "external_message_id"])
        .returning(Message.id, Message.timestamp)
    )
    inserted = (await db.execute(stmt)).all()

    result.accepted = len(inserted)
    result.duplicates += len(rows) - len(inserted)
    result.inserted_ids = [row[0] for row in inserted]
    if inserted:
        result.latest_timestamp = max(row[1] for row in inserted)

    if result.accepted:
        # SQL-level increments: several sources of the same session can be collected
        # concurrently by different workers, so read-modify-write in Python would
        # lose counts.
        await db.execute(
            update(Source)
            .where(Source.id == source.id)
            .values(
                messages_collected=Source.messages_collected + result.accepted,
                last_message_at=result.latest_timestamp,
            )
        )
        await db.execute(
            update(CollectionSession)
            .where(CollectionSession.id == session.id)
            .values(message_count=CollectionSession.message_count + result.accepted)
        )
        # Re-sync the identity-mapped rows so callers don't act on stale counters.
        await db.refresh(source, ["messages_collected", "last_message_at"])
        await db.refresh(session, ["message_count"])

    return result


async def publish_live(
    *,
    session_id: str,
    source: Source,
    messages: list[NormalizedMessage],
    accepted_ids: list[int],
) -> None:
    """Push the newest slice to the live monitor. Best effort — never blocks ingest."""
    if not accepted_ids:
        return
    preview = messages[-_LIVE_PREVIEW_LIMIT:]
    payload = {
        "type": "messages",
        "session_id": session_id,
        "source_id": source.id,
        "platform": source.platform.value,
        "count": len(accepted_ids),
        "messages": [
            {
                "external_message_id": m.external_message_id,
                "author_name": m.author_name,
                "author_id": m.author_id,
                "message_text": m.message_text[:400],
                "message_type": m.message_type.value,
                "timestamp": m.timestamp.isoformat(),
                "platform": source.platform.value,
                "source_id": source.id,
                "source_name": source.name,
            }
            for m in preview
            if not m.is_deleted
        ],
    }
    try:
        await bus.publish(topic_messages(session_id), payload)
    except Exception as exc:  # pragma: no cover - realtime is best effort
        log.debug("live publish failed: %s", exc)
