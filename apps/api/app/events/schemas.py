from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.codes import is_valid_code, slugify_code
from app.core.enums import EventStatus


class EventBase(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    game: str | None = Field(default=None, max_length=120)
    description: str | None = None
    organizer: str | None = Field(default=None, max_length=160)
    start_date: datetime | None = None
    end_date: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class EventCreate(EventBase):
    event_code: str | None = Field(default=None, max_length=80)
    status: EventStatus = EventStatus.DRAFT

    @field_validator("event_code")
    @classmethod
    def _normalise_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = slugify_code(value)
        if not is_valid_code(code):
            raise ValueError(
                "event_code must be 3+ characters of A-Z, 0-9 and underscores"
            )
        return code


class EventUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    game: str | None = Field(default=None, max_length=120)
    description: str | None = None
    organizer: str | None = Field(default=None, max_length=160)
    start_date: datetime | None = None
    end_date: datetime | None = None
    status: EventStatus | None = None
    metadata: dict[str, Any] | None = None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_code: str
    name: str
    game: str | None
    description: str | None
    organizer: str | None
    start_date: datetime | None
    end_date: datetime | None
    status: EventStatus
    metadata: dict[str, Any] = Field(validation_alias="metadata_json")
    created_by: str | None
    created_at: datetime
    updated_at: datetime


class EventSummaryStats(BaseModel):
    session_count: int = 0
    live_session_count: int = 0
    message_count: int = 0


class EventDetail(EventOut):
    stats: EventSummaryStats = Field(default_factory=EventSummaryStats)
