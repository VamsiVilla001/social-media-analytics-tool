from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.codes import is_valid_code, slugify_code
from app.core.enums import SessionStatus


class SessionMetadata(BaseModel):
    """Free-form tournament / campaign context, validated loosely on purpose."""

    model_config = ConfigDict(extra="allow")

    tournament: str | None = None
    stage: str | None = None
    match: str | None = None
    day: str | None = None
    teams: list[str] = Field(default_factory=list)
    players: list[str] = Field(default_factory=list)
    sponsors: list[str] = Field(default_factory=list)
    campaign: str | None = None


class SessionCreate(BaseModel):
    event_id: str
    name: str = Field(min_length=2, max_length=200)
    session_code: str | None = Field(default=None, max_length=120)
    description: str | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    status: SessionStatus = SessionStatus.DRAFT
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("session_code")
    @classmethod
    def _normalise(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = slugify_code(value, max_length=120)
        if not is_valid_code(code):
            raise ValueError(
                "session_code must be 3+ characters of A-Z, 0-9 and underscores"
            )
        return code


class SessionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    status: SessionStatus | None = None
    metadata: dict[str, Any] | None = None


class SourceHealth(BaseModel):
    id: str
    name: str
    platform: str
    source_type: str
    status: str
    is_collecting: bool
    messages_collected: int
    last_message_at: datetime | None
    last_polled_at: datetime | None
    last_error: str | None
    consecutive_errors: int


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_id: str
    session_code: str
    name: str
    description: str | None
    start_time: datetime | None
    end_time: datetime | None
    status: SessionStatus
    metadata: dict[str, Any] = Field(validation_alias="metadata_json")
    message_count: int
    created_by: str | None
    created_at: datetime
    updated_at: datetime


class SessionDetail(SessionOut):
    event_code: str | None = None
    event_name: str | None = None
    sources: list[SourceHealth] = Field(default_factory=list)


class SessionStartResult(BaseModel):
    session: SessionOut
    started_sources: list[str]
    skipped_sources: list[dict[str, str]] = Field(default_factory=list)
