"""The contract every platform connector implements.

Nothing outside ``app/connectors`` knows how any platform works, and nothing inside it
knows anything about analytics, sentiment or topics.
"""

from __future__ import annotations

import abc
from datetime import datetime, timezone
from typing import Any, ClassVar

from app.connectors.base.types import (
    FetchResult,
    HealthReport,
    NormalizedMessage,
    SourceContext,
)
from app.core.enums import Platform, SourceType


class SocialConnector(abc.ABC):
    """Lifecycle: connect → start_collection → fetch_messages* → stop_collection →
    disconnect. ``fetch_messages`` is called repeatedly by the supervisor and must be
    safe to call after a process restart (state lives in the cursor, not in memory)."""

    platform: ClassVar[Platform]
    supported_types: ClassVar[set[SourceType]]
    default_poll_seconds: ClassVar[float] = 5.0

    def __init__(self, context: SourceContext) -> None:
        self.context = context
        self._cursor: dict[str, Any] = dict(context.cursor or {})
        self._connected = False
        self._collecting = False

    # -- lifecycle --------------------------------------------------------
    @abc.abstractmethod
    async def connect(self) -> None:
        """Validate credentials and resolve any handles the platform needs."""

    @abc.abstractmethod
    async def disconnect(self) -> None:
        """Release sockets and clients. Must be safe to call twice."""

    async def start_collection(self) -> None:
        if not self._connected:
            await self.connect()
        self._collecting = True

    async def stop_collection(self) -> None:
        self._collecting = False

    @abc.abstractmethod
    async def fetch_messages(self) -> FetchResult:
        """Collect the next batch and return the advanced cursor."""

    @abc.abstractmethod
    def normalize_message(self, raw: dict[str, Any]) -> NormalizedMessage | None:
        """Platform payload → unified model. Return ``None`` to skip the item."""

    @abc.abstractmethod
    async def health_check(self) -> HealthReport:
        """Cheap liveness probe; must not consume meaningful quota."""

    # -- helpers ----------------------------------------------------------
    @property
    def cursor(self) -> dict[str, Any]:
        return self._cursor

    @property
    def is_collecting(self) -> bool:
        return self._collecting

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    async def __aenter__(self) -> "SocialConnector":
        await self.connect()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.disconnect()
