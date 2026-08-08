"""Platform-neutral data structures exchanged between connectors and ingestion."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.core.enums import MessageType, Platform, SourceType


@dataclass(slots=True)
class NormalizedMessage:
    """The single shape every platform is reduced to before it touches the database."""

    external_message_id: str
    message_text: str
    timestamp: datetime
    author_id: str | None = None
    author_name: str | None = None
    author_profile_url: str | None = None
    message_type: MessageType = MessageType.CHAT
    parent_external_id: str | None = None
    is_deleted: bool = False
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class FetchResult:
    """One collection pass."""

    messages: list[NormalizedMessage] = field(default_factory=list)
    cursor: dict[str, Any] = field(default_factory=dict)
    # Seconds until the next poll. Platforms that advertise a cadence (YouTube live
    # chat) set this explicitly; others fall back to the connector default.
    next_poll_in: float = 5.0
    exhausted: bool = False
    note: str | None = None


@dataclass(slots=True)
class HealthReport:
    healthy: bool
    detail: str
    checked_at: datetime
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SourceContext:
    """Everything a connector needs, with no ORM objects crossing the boundary."""

    source_id: str
    session_id: str
    event_id: str
    platform: Platform
    source_type: SourceType
    external_source_id: str
    name: str
    url: str | None
    configuration: dict[str, Any]
    cursor: dict[str, Any]
    credential: str | None
    credential_config: dict[str, Any] = field(default_factory=dict)
