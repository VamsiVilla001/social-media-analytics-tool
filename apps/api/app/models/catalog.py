"""Event → Session → Source: the collection catalogue."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import (
    EventStatus,
    Platform,
    SessionStatus,
    SourceStatus,
    SourceType,
)
from app.models.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKey
from app.models.user import enum_column


class Event(UUIDPrimaryKey, TimestampMixin, Base):
    """A tournament, campaign or broadcast programme — e.g. BGIS 2026."""

    __tablename__ = "events"

    event_code: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    game: Mapped[str | None] = mapped_column(String(120), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[EventStatus] = mapped_column(
        enum_column(EventStatus, "event_status"),
        nullable=False,
        default=EventStatus.DRAFT,
        index=True,
    )
    organizer: Mapped[str | None] = mapped_column(String(160))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONBType, nullable=False, default=dict
    )
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )

    sessions: Mapped[list["CollectionSession"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", lazy="noload"
    )


class CollectionSession(UUIDPrimaryKey, TimestampMixin, Base):
    """One day / match / broadcast window inside an event."""

    __tablename__ = "sessions"

    event_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_code: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    start_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[SessionStatus] = mapped_column(
        enum_column(SessionStatus, "session_status"),
        nullable=False,
        default=SessionStatus.DRAFT,
        index=True,
    )
    # Tournament / campaign context: teams, players, match number, stage, sponsors…
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONBType, nullable=False, default=dict
    )
    message_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )

    event: Mapped[Event] = relationship(back_populates="sessions", lazy="joined")
    sources: Mapped[list["Source"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", lazy="noload"
    )

    __table_args__ = (
        Index("ix_sessions_event_id_status", "event_id", "status"),
    )


class Source(UUIDPrimaryKey, TimestampMixin, Base):
    """A single platform endpoint being collected for a session."""

    __tablename__ = "sources"

    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    platform: Mapped[Platform] = mapped_column(
        enum_column(Platform, "source_platform"), nullable=False, index=True
    )
    source_type: Mapped[SourceType] = mapped_column(
        enum_column(SourceType, "source_type"), nullable=False
    )
    external_source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str | None] = mapped_column(String(600))
    status: Mapped[SourceStatus] = mapped_column(
        enum_column(SourceStatus, "source_status"),
        nullable=False,
        default=SourceStatus.IDLE,
        index=True,
    )
    configuration: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )

    # --- runtime state (owned exclusively by the collector supervisor) ----
    connection_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("platform_connections.id", ondelete="SET NULL")
    )
    is_collecting: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cursor: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_poll_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    messages_collected: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0
    )
    consecutive_errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    session: Mapped[CollectionSession] = relationship(
        back_populates="sources", lazy="noload"
    )

    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "platform",
            "source_type",
            "external_source_id",
            name="sources_session_platform_type_external",
        ),
        Index("ix_sources_status_next_poll_at", "status", "next_poll_at"),
    )
