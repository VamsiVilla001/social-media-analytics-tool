"""The unified, platform-agnostic message table.

Every connector normalises into this shape. The untouched platform payload is kept in
``raw_payload`` so a normalisation bug is always recoverable without re-collection.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import MessageType, Platform, ProcessingStatus, Sentiment
from app.models.base import Base, JSONBType
from app.models.user import enum_column


class Message(Base):
    __tablename__ = "messages"

    # BIGINT on PostgreSQL; SQLite only auto-increments a plain INTEGER primary key.
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )

    # --- ownership -------------------------------------------------------
    event_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )

    # --- platform identity ----------------------------------------------
    platform: Mapped[Platform] = mapped_column(
        enum_column(Platform, "message_platform"), nullable=False
    )
    external_message_id: Mapped[str] = mapped_column(String(255), nullable=False)

    # --- author ----------------------------------------------------------
    author_id: Mapped[str | None] = mapped_column(String(255))
    author_name: Mapped[str | None] = mapped_column(String(255))
    author_profile_url: Mapped[str | None] = mapped_column(String(600))

    # --- content ---------------------------------------------------------
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    clean_text: Mapped[str | None] = mapped_column(Text)
    message_type: Mapped[MessageType] = mapped_column(
        enum_column(MessageType, "message_type"),
        nullable=False,
        default=MessageType.CHAT,
    )
    parent_external_id: Mapped[str | None] = mapped_column(String(255))
    char_count: Mapped[int | None] = mapped_column(Integer)

    # --- time ------------------------------------------------------------
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # --- enrichment ------------------------------------------------------
    language: Mapped[str | None] = mapped_column(String(16))
    language_confidence: Mapped[float | None] = mapped_column(Float)
    sentiment: Mapped[Sentiment | None] = mapped_column(
        enum_column(Sentiment, "message_sentiment")
    )
    sentiment_score: Mapped[float | None] = mapped_column(Float)
    topic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("topics.id", ondelete="SET NULL")
    )
    keywords: Mapped[list[str] | None] = mapped_column(JSONBType)
    entities: Mapped[dict[str, Any] | None] = mapped_column(JSONBType)

    # --- flags -----------------------------------------------------------
    is_spam: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # --- provenance / pipeline -------------------------------------------
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONBType)
    content_hash: Mapped[str | None] = mapped_column(String(40))
    processing_status: Mapped[ProcessingStatus] = mapped_column(
        enum_column(ProcessingStatus, "message_processing_status"),
        nullable=False,
        default=ProcessingStatus.PENDING,
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        # Prevents the same platform message being imported twice.
        UniqueConstraint(
            "source_id", "external_message_id", name="messages_source_external_id"
        ),
        Index("ix_messages_event_id", "event_id"),
        Index("ix_messages_session_id", "session_id"),
        Index("ix_messages_source_id", "source_id"),
        Index("ix_messages_platform", "platform"),
        Index("ix_messages_timestamp", "timestamp"),
        Index("ix_messages_author_id", "author_id"),
        Index("ix_messages_language", "language"),
        Index("ix_messages_sentiment", "sentiment"),
        Index("ix_messages_external_message_id", "external_message_id"),
        # Feed + timeline workhorse.
        Index("ix_messages_session_timestamp", "session_id", "timestamp"),
        Index("ix_messages_event_timestamp", "event_id", "timestamp"),
        Index("ix_messages_session_author", "session_id", "author_id"),
        Index("ix_messages_topic_id", "topic_id"),
    )
