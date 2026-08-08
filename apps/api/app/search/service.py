"""Message search.

PostgreSQL full-text search is the primary path (`search_vector`, configuration
``simple`` so transliterated and code-mixed text is not stemmed into nonsense).
Semantic search runs only when pgvector is present; the API advertises which mode
answered the query so the UI never lies about what it did.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, or_, select, text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import Capabilities
from app.core.enums import MessageType, Platform, Sentiment
from app.models import Message

log = logging.getLogger(__name__)


@dataclass(slots=True)
class SearchFilters:
    query: str | None = None
    event_id: str | None = None
    session_id: str | None = None
    source_id: str | None = None
    platform: Platform | None = None
    author: str | None = None
    sentiment: Sentiment | None = None
    language: str | None = None
    topic_id: str | None = None
    message_type: MessageType | None = None
    start: datetime | None = None
    end: datetime | None = None
    include_spam: bool = False
    include_deleted: bool = False


@dataclass(slots=True)
class SearchResult:
    items: list[dict[str, Any]] = field(default_factory=list)
    total: int = 0
    mode: str = "filter"
    limit: int = 50
    offset: int = 0
    semantic_available: bool = False


def apply_filters(stmt: Select, filters: SearchFilters) -> Select:
    """Applies every structured filter. The free-text ``query`` is handled separately
    because full-text, exact and semantic modes each treat it differently."""
    if filters.event_id:
        stmt = stmt.where(Message.event_id == filters.event_id)
    if filters.session_id:
        stmt = stmt.where(Message.session_id == filters.session_id)
    if filters.source_id:
        stmt = stmt.where(Message.source_id == filters.source_id)
    if filters.platform:
        stmt = stmt.where(Message.platform == filters.platform)
    if filters.sentiment:
        stmt = stmt.where(Message.sentiment == filters.sentiment)
    if filters.language:
        stmt = stmt.where(Message.language == filters.language)
    if filters.topic_id:
        stmt = stmt.where(Message.topic_id == filters.topic_id)
    if filters.message_type:
        stmt = stmt.where(Message.message_type == filters.message_type)
    if filters.author:
        needle = f"%{filters.author.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Message.author_name).like(needle),
                func.lower(Message.author_id).like(needle),
            )
        )
    if filters.start:
        stmt = stmt.where(Message.timestamp >= filters.start)
    if filters.end:
        stmt = stmt.where(Message.timestamp <= filters.end)
    if not filters.include_spam:
        stmt = stmt.where(Message.is_spam.is_(False))
    if not filters.include_deleted:
        stmt = stmt.where(Message.is_deleted.is_(False))
    return stmt


def _row(message: Message, score: float | None = None) -> dict[str, Any]:
    return {
        "id": message.id,
        "event_id": message.event_id,
        "session_id": message.session_id,
        "source_id": message.source_id,
        "platform": message.platform.value,
        "author_id": message.author_id,
        "author_name": message.author_name,
        "message_text": message.message_text,
        "message_type": message.message_type.value,
        "timestamp": message.timestamp.isoformat() if message.timestamp else None,
        "language": message.language,
        "sentiment": message.sentiment.value if message.sentiment else None,
        "sentiment_score": message.sentiment_score,
        "topic_id": message.topic_id,
        "keywords": message.keywords,
        "is_spam": message.is_spam,
        "score": score,
    }


async def search(
    db: AsyncSession,
    filters: SearchFilters,
    *,
    mode: str = "auto",
    limit: int = 50,
    offset: int = 0,
) -> SearchResult:
    """``mode``: ``auto`` | ``text`` | ``exact`` | ``semantic``."""
    dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
    semantic_available = Capabilities.pgvector and dialect == "postgresql"

    query = (filters.query or "").strip()
    resolved = mode
    if mode == "auto":
        resolved = "text" if query else "filter"
    if resolved == "semantic" and not semantic_available:
        log.info("semantic search requested but pgvector is unavailable — using text")
        resolved = "text" if query else "filter"

    if resolved == "semantic" and query:
        return await _semantic(db, filters, query, limit=limit, offset=offset)

    stmt = select(Message)
    stmt = apply_filters(stmt, filters)
    count_stmt = apply_filters(select(func.count(Message.id)), filters)

    if query:
        if resolved == "exact":
            needle = f"%{query.lower()}%"
            condition = func.lower(Message.message_text).like(needle)
            stmt = stmt.where(condition).order_by(Message.timestamp.desc())
            count_stmt = count_stmt.where(condition)
        elif dialect == "postgresql":
            ts_query = func.websearch_to_tsquery("simple", query)
            condition = sql_text("search_vector @@ websearch_to_tsquery('simple', :q)")
            rank = func.ts_rank(sql_text("search_vector"), ts_query)
            stmt = (
                stmt.where(condition)
                .params(q=query)
                .order_by(rank.desc(), Message.timestamp.desc())
            )
            count_stmt = count_stmt.where(condition).params(q=query)
        else:
            needle = f"%{query.lower()}%"
            condition = func.lower(Message.message_text).like(needle)
            stmt = stmt.where(condition).order_by(Message.timestamp.desc())
            count_stmt = count_stmt.where(condition)
    else:
        stmt = stmt.order_by(Message.timestamp.desc())

    total = int(await db.scalar(count_stmt) or 0)
    rows = (await db.scalars(stmt.limit(limit).offset(offset))).all()

    return SearchResult(
        items=[_row(r) for r in rows],
        total=total,
        mode=resolved,
        limit=limit,
        offset=offset,
        semantic_available=semantic_available,
    )


async def _semantic(
    db: AsyncSession,
    filters: SearchFilters,
    query: str,
    *,
    limit: int,
    offset: int,
) -> SearchResult:
    """Nearest-neighbour search over stored embeddings.

    Filters are applied in SQL alongside the vector distance so a semantic query is
    still scoped to the right session/platform/time range.
    """
    from app.analytics.embeddings import encode

    vector = encode([query])[0]
    literal_vector = "[" + ",".join(f"{v:.6f}" for v in vector) + "]"

    conditions: list[str] = ["m.id = e.message_id"]
    params: dict[str, Any] = {"vec": literal_vector, "limit": limit, "offset": offset}

    mapping = [
        ("event_id", filters.event_id),
        ("session_id", filters.session_id),
        ("source_id", filters.source_id),
        ("topic_id", filters.topic_id),
        ("language", filters.language),
    ]
    for column, value in mapping:
        if value:
            conditions.append(f"m.{column} = :{column}")
            params[column] = value
    if filters.platform:
        conditions.append("m.platform = :platform")
        params["platform"] = filters.platform.value
    if filters.sentiment:
        conditions.append("m.sentiment = :sentiment")
        params["sentiment"] = filters.sentiment.value
    if filters.author:
        conditions.append("lower(m.author_name) LIKE :author")
        params["author"] = f"%{filters.author.lower()}%"
    if filters.start:
        conditions.append("m.timestamp >= :start")
        params["start"] = filters.start
    if filters.end:
        conditions.append("m.timestamp <= :end")
        params["end"] = filters.end
    if not filters.include_spam:
        conditions.append("m.is_spam = false")
    if not filters.include_deleted:
        conditions.append("m.is_deleted = false")

    where_clause = " AND ".join(conditions)
    rows = (
        await db.execute(
            sql_text(
                f"""
                SELECT m.id, 1 - (e.embedding <=> CAST(:vec AS vector)) AS score
                FROM messages m, message_embeddings e
                WHERE {where_clause}
                ORDER BY e.embedding <=> CAST(:vec AS vector)
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        )
    ).all()

    if not rows:
        return SearchResult(mode="semantic", limit=limit, offset=offset, semantic_available=True)

    scores = {int(row[0]): float(row[1]) for row in rows}
    messages = (
        await db.scalars(select(Message).where(Message.id.in_(list(scores.keys()))))
    ).all()
    ordered = sorted(messages, key=lambda m: scores.get(m.id, 0.0), reverse=True)

    count_params = {
        key: value
        for key, value in params.items()
        if key not in ("vec", "limit", "offset")
    }
    total = int(
        await db.scalar(
            sql_text(
                f"SELECT count(*) FROM messages m, message_embeddings e "
                f"WHERE {where_clause}"
            ),
            count_params,
        )
        or 0
    )

    return SearchResult(
        items=[_row(m, scores.get(m.id)) for m in ordered],
        total=total,
        mode="semantic",
        limit=limit,
        offset=offset,
        semantic_available=True,
    )
