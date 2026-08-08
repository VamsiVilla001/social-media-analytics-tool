"""Derived analytics: topics, periodic snapshots and activity spikes."""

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

from app.models.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKey


class Topic(UUIDPrimaryKey, Base):
    """A conversation cluster. Canonical taxonomy entries and dynamically discovered
    clusters live in the same table; ``is_dynamic`` distinguishes them."""

    __tablename__ = "topics"

    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    topic_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(64), index=True)
    keywords: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    percentage: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_dynamic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    representative_message_ids: Mapped[list[int]] = mapped_column(
        JSONBType, nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("session_id", "topic_key", name="topics_session_key"),
    )


class AnalyticsSnapshot(UUIDPrimaryKey, Base):
    """A point-in-time rollup for a session. The most recent row is the live view;
    older rows form the historical engagement curve."""

    __tablename__ = "analytics_snapshots"

    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    total_messages: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    unique_users: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    messages_per_minute: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    peak_messages_per_minute: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0
    )
    peak_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    positive_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    neutral_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    negative_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    spam_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    platform_breakdown: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )
    language_breakdown: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )
    top_keywords: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONBType, nullable=False, default=list
    )
    # timeline, topic distribution, top users, top messages, trending teams/players
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )
    is_final: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_analytics_snapshots_session_timestamp", "session_id", "timestamp"),
    )


class ActivitySpike(UUIDPrimaryKey, Base):
    """An unusual burst of chat volume, later explained by the AI layer."""

    __tablename__ = "activity_spikes"

    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    baseline_rate: Mapped[float] = mapped_column(Float, nullable=False)
    peak_rate: Mapped[float] = mapped_column(Float, nullable=False)
    increase_pct: Mapped[float] = mapped_column(Float, nullable=False)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dominant_sentiment: Mapped[str | None] = mapped_column(String(16))
    top_keywords: Mapped[list[str]] = mapped_column(
        JSONBType, nullable=False, default=list
    )
    sample_message_ids: Mapped[list[int]] = mapped_column(
        JSONBType, nullable=False, default=list
    )
    explanation: Mapped[str | None] = mapped_column(Text)
    explained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("session_id", "window_start", name="spikes_session_window"),
    )


class Summary(UUIDPrimaryKey, TimestampMixin, Base):
    """AI-generated (or deterministically derived) narrative for a session or event."""

    __tablename__ = "summaries"

    event_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    session_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), index=True
    )
    summary_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    content: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONBType, nullable=False, default=dict
    )
    model: Mapped[str | None] = mapped_column(String(80))
    generated_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )
