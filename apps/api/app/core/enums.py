"""Shared domain enumerations. Values are the wire format and the stored format."""

from __future__ import annotations

from enum import Enum


class StrEnum(str, Enum):
    def __str__(self) -> str:  # pragma: no cover - convenience
        return self.value


class Role(StrEnum):
    ADMIN = "ADMIN"
    ANALYST = "ANALYST"
    VIEWER = "VIEWER"


ROLE_RANK: dict[str, int] = {Role.VIEWER: 1, Role.ANALYST: 2, Role.ADMIN: 3}


class EventStatus(StrEnum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    ARCHIVED = "ARCHIVED"


class SessionStatus(StrEnum):
    DRAFT = "DRAFT"
    READY = "READY"
    LIVE = "LIVE"
    STOPPED = "STOPPED"
    COMPLETED = "COMPLETED"
    ERROR = "ERROR"
    ARCHIVED = "ARCHIVED"


LIVE_SESSION_STATUSES = {SessionStatus.LIVE}
EDITABLE_SESSION_STATUSES = {
    SessionStatus.DRAFT,
    SessionStatus.READY,
    SessionStatus.STOPPED,
    SessionStatus.COMPLETED,
    SessionStatus.ERROR,
}


class Platform(StrEnum):
    YOUTUBE = "YOUTUBE"
    INSTAGRAM = "INSTAGRAM"
    # Registered but not implemented in V1 — the connector registry rejects these
    # with NOT_SUPPORTED rather than pretending to work.
    TWITCH = "TWITCH"
    X = "X"
    FACEBOOK = "FACEBOOK"
    DISCORD = "DISCORD"


IMPLEMENTED_PLATFORMS = {Platform.YOUTUBE, Platform.INSTAGRAM}


class SourceType(StrEnum):
    LIVE_CHAT = "LIVE_CHAT"
    COMMENTS = "COMMENTS"
    POST = "POST"
    REEL = "REEL"
    LIVE = "LIVE"


class SourceStatus(StrEnum):
    IDLE = "IDLE"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    RATE_LIMITED = "RATE_LIMITED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


ACTIVE_SOURCE_STATUSES = {
    SourceStatus.CONNECTING,
    SourceStatus.CONNECTED,
    SourceStatus.RATE_LIMITED,
}


class MessageType(StrEnum):
    CHAT = "CHAT"
    COMMENT = "COMMENT"
    REPLY = "REPLY"
    SUPER_CHAT = "SUPER_CHAT"
    MEMBERSHIP = "MEMBERSHIP"
    SYSTEM = "SYSTEM"


class Sentiment(StrEnum):
    POSITIVE = "POSITIVE"
    NEUTRAL = "NEUTRAL"
    NEGATIVE = "NEGATIVE"


class ProcessingStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"


class SummaryType(StrEnum):
    LIVE = "LIVE"
    SESSION = "SESSION"
    EVENT = "EVENT"


class ConnectionStatus(StrEnum):
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    RATE_LIMITED = "RATE_LIMITED"
    ERROR = "ERROR"
    UNVERIFIED = "UNVERIFIED"


class AuditAction(StrEnum):
    LOGIN = "LOGIN"
    LOGIN_FAILED = "LOGIN_FAILED"
    LOGOUT = "LOGOUT"
    USER_CREATE = "USER_CREATE"
    USER_UPDATE = "USER_UPDATE"
    USER_DEACTIVATE = "USER_DEACTIVATE"
    EVENT_CREATE = "EVENT_CREATE"
    EVENT_UPDATE = "EVENT_UPDATE"
    EVENT_ARCHIVE = "EVENT_ARCHIVE"
    SESSION_CREATE = "SESSION_CREATE"
    SESSION_UPDATE = "SESSION_UPDATE"
    SESSION_START = "SESSION_START"
    SESSION_STOP = "SESSION_STOP"
    SESSION_ARCHIVE = "SESSION_ARCHIVE"
    SOURCE_CREATE = "SOURCE_CREATE"
    SOURCE_UPDATE = "SOURCE_UPDATE"
    SOURCE_DELETE = "SOURCE_DELETE"
    SOURCE_START = "SOURCE_START"
    SOURCE_STOP = "SOURCE_STOP"
    CONNECTION_CREATE = "CONNECTION_CREATE"
    CONNECTION_UPDATE = "CONNECTION_UPDATE"
    CONNECTION_DELETE = "CONNECTION_DELETE"
    CONNECTION_TEST = "CONNECTION_TEST"
    EXPORT_DATA = "EXPORT_DATA"
    GENERATE_SUMMARY = "GENERATE_SUMMARY"


# Canonical topic taxonomy. Clustering may also emit dynamic topics outside this list.
CANONICAL_TOPICS: list[tuple[str, str]] = [
    ("TEAM_PERFORMANCE", "Team Performance"),
    ("PLAYER_PERFORMANCE", "Player Performance"),
    ("GAMEPLAY", "Gameplay"),
    ("BROADCAST_PRODUCTION", "Broadcast Production"),
    ("TECHNICAL_ISSUES", "Technical Issues"),
    ("GAME_UPDATES", "Game Updates"),
    ("MEMES", "Memes"),
    ("GENERAL_CHAT", "General Chat"),
    ("SPONSORS", "Sponsors"),
    ("COMMUNITY_FEEDBACK", "Community Feedback"),
]
