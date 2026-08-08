from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.core.enums import MessageType, Platform, ProcessingStatus, Sentiment


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: str
    session_id: str
    source_id: str
    platform: Platform
    external_message_id: str
    author_id: str | None
    author_name: str | None
    author_profile_url: str | None
    message_text: str
    message_type: MessageType
    timestamp: datetime
    received_at: datetime
    language: str | None
    sentiment: Sentiment | None
    sentiment_score: float | None
    topic_id: str | None
    keywords: list[str] | None
    is_spam: bool
    is_duplicate: bool
    is_deleted: bool
    processing_status: ProcessingStatus


class MessageDetail(MessageOut):
    clean_text: str | None = None
    entities: dict[str, Any] | None = None
    raw_payload: dict[str, Any] | None = None


class MessageFeed(BaseModel):
    items: list[MessageOut]
    next_before_id: int | None = None
    has_more: bool = False
