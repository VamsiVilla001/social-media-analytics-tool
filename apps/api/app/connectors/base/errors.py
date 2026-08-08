"""Typed connector failures.

The supervisor maps each class onto a source status and a retry policy. Anything a
connector raises that is *not* one of these is treated as a transient bug and retried
with backoff, so a platform never takes the worker down.
"""

from __future__ import annotations

from app.core.enums import SourceStatus


class ConnectorError(Exception):
    """Base class. ``retryable`` drives whether the supervisor backs off or gives up."""

    status = SourceStatus.ERROR
    retryable = True

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after


class ConfigurationError(ConnectorError):
    """The source is mis-configured — retrying will not help."""

    status = SourceStatus.ERROR
    retryable = False


class AuthError(ConnectorError):
    """Missing, invalid or expired credentials."""

    status = SourceStatus.AUTH_REQUIRED
    retryable = False


class PermissionError_(ConnectorError):
    """Authenticated, but the token lacks the scope for this resource."""

    status = SourceStatus.AUTH_REQUIRED
    retryable = False


class RateLimitError(ConnectorError):
    """Quota exhausted. ``retry_after`` is honoured when present."""

    status = SourceStatus.RATE_LIMITED
    retryable = True


class TransientError(ConnectorError):
    """Network blip, 5xx, timeout — retry with backoff."""

    status = SourceStatus.DISCONNECTED
    retryable = True


class NotSupportedError(ConnectorError):
    """The platform does not expose this capability (or not for this account)."""

    status = SourceStatus.NOT_SUPPORTED
    retryable = False


class ResourceGoneError(ConnectorError):
    """The stream ended or the media was deleted — collection is complete."""

    status = SourceStatus.COMPLETED
    retryable = False
