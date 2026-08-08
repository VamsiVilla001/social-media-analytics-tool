"""Per-message enrichment. Runs in the worker, never in an HTTP request.

    clean → language → spam/duplicate → sentiment → keywords → topic (rules)
            → embedding (stored for semantic search & clustering)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select, text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics import cleaning, keywords as keyword_module, language, sentiment, spam
from app.analytics.embeddings import get_provider
from app.analytics.keywords import Gazetteer
from app.analytics.topics import classify_rules
from app.core.db import Capabilities
from app.core.enums import ProcessingStatus, Sentiment
from app.models import Message

log = logging.getLogger(__name__)


@dataclass(slots=True)
class EnrichedMessage:
    message_id: int
    clean_text: str
    language: str
    language_confidence: float
    sentiment_label: Sentiment
    sentiment_score: float
    is_spam: bool
    is_duplicate: bool
    keywords: list[str]
    entities: dict[str, list[str]]
    topic_key: str
    tokens: list[str]
    embedding: list[float] | None = None


def enrich_one(
    *,
    message_id: int,
    text: str,
    author_id: str | None,
    content_hash: str | None,
    gazetteer: Gazetteer,
    author_recent_hashes: set[str] | None = None,
    duplicate_hashes: set[str] | None = None,
) -> EnrichedMessage:
    cleaned = cleaning.clean(text)
    detected = language.detect(cleaned.clean or text)
    spam_result = spam.analyse(
        cleaned,
        author_recent_hashes=author_recent_hashes,
        content_hash=content_hash,
    )
    sentiment_result = sentiment.analyse(cleaned)
    keyword_result = keyword_module.extract(cleaned, gazetteer)
    topic = classify_rules(cleaned.tokens, cleaned.clean)

    is_duplicate = bool(
        content_hash and duplicate_hashes is not None and content_hash in duplicate_hashes
    )

    return EnrichedMessage(
        message_id=message_id,
        clean_text=cleaned.clean,
        language=detected.language,
        language_confidence=round(detected.confidence, 3),
        sentiment_label=sentiment_result.label,
        sentiment_score=sentiment_result.score,
        is_spam=spam_result.is_spam,
        is_duplicate=is_duplicate,
        keywords=keyword_result.keywords,
        entities=keyword_result.as_entities(),
        topic_key=topic.topic_key,
        tokens=cleaned.tokens,
    )


async def process_batch(db: AsyncSession, messages: list[Message]) -> int:
    """Enrich a batch of pending messages in place. Returns the number processed."""
    if not messages:
        return 0

    session_ids = {m.session_id for m in messages}
    gazetteers: dict[str, Gazetteer] = {}
    for session_id in session_ids:
        gazetteers[session_id] = await _gazetteer_for(db, session_id)

    # Recent content hashes per author, used for copypasta / duplicate detection.
    author_ids = {m.author_id for m in messages if m.author_id}
    recent_hashes: dict[str, set[str]] = {}
    if author_ids:
        rows = await db.execute(
            select(Message.author_id, Message.content_hash)
            .where(
                Message.author_id.in_(author_ids),
                Message.session_id.in_(session_ids),
                Message.content_hash.is_not(None),
                Message.processing_status == ProcessingStatus.PROCESSED,
            )
            .order_by(Message.id.desc())
            .limit(5000)
        )
        for author_id, digest in rows.all():
            recent_hashes.setdefault(author_id, set()).add(digest)

    seen_in_batch: set[str] = set()
    enriched: list[EnrichedMessage] = []

    for message in messages:
        try:
            result = enrich_one(
                message_id=message.id,
                text=message.message_text,
                author_id=message.author_id,
                content_hash=message.content_hash,
                gazetteer=gazetteers.get(message.session_id, Gazetteer()),
                author_recent_hashes=recent_hashes.get(message.author_id or "", set()),
                duplicate_hashes=seen_in_batch,
            )
            if message.content_hash:
                seen_in_batch.add(message.content_hash)
                recent_hashes.setdefault(message.author_id or "", set()).add(
                    message.content_hash
                )
        except Exception as exc:  # one bad message must not stall the queue
            log.exception("enrichment failed for message %s", message.id)
            message.processing_status = ProcessingStatus.FAILED
            message.processing_error = str(exc)[:500]
            message.processed_at = datetime.now(timezone.utc)
            continue

        message.clean_text = result.clean_text
        message.language = result.language
        message.language_confidence = result.language_confidence
        message.sentiment = result.sentiment_label
        message.sentiment_score = result.sentiment_score
        message.is_spam = result.is_spam
        message.is_duplicate = result.is_duplicate
        message.keywords = result.keywords
        message.entities = {**result.entities, "topic_rule": result.topic_key}
        message.processing_status = ProcessingStatus.PROCESSED
        message.processing_error = None
        message.processed_at = datetime.now(timezone.utc)
        enriched.append(result)

    await _store_embeddings(db, enriched)
    return len(enriched)


async def _gazetteer_for(db: AsyncSession, session_id: str) -> Gazetteer:
    from app.models import CollectionSession, Event

    session = await db.get(CollectionSession, session_id)
    metadata: dict = dict(session.metadata_json or {}) if session else {}
    if session is not None:
        event = await db.get(Event, session.event_id)
        if event is not None:
            metadata.setdefault("game", event.game)
            for key in ("teams", "players", "sponsors"):
                merged = list(metadata.get(key) or []) + list(
                    (event.metadata_json or {}).get(key) or []
                )
                if merged:
                    metadata[key] = merged
    return Gazetteer.from_metadata(metadata)


async def _store_embeddings(db: AsyncSession, enriched: list[EnrichedMessage]) -> None:
    """Embeddings live in their own table so the hot `messages` row stays narrow."""
    if not enriched or not Capabilities.pgvector:
        return

    provider = get_provider()
    texts = [e.clean_text or "" for e in enriched]
    try:
        vectors = provider.encode(texts)
    except Exception as exc:  # pragma: no cover - provider failure is non-fatal
        log.warning("embedding provider failed: %s", exc)
        return

    rows = [
        {
            "message_id": e.message_id,
            "embedding": "[" + ",".join(f"{v:.6f}" for v in vector) + "]",
        }
        for e, vector in zip(enriched, vectors)
        if vector
    ]
    if not rows:
        return

    await db.execute(
        sql_text(
            "INSERT INTO message_embeddings (message_id, embedding) "
            "VALUES (:message_id, CAST(:embedding AS vector)) "
            "ON CONFLICT (message_id) DO UPDATE SET embedding = EXCLUDED.embedding"
        ),
        rows,
    )
