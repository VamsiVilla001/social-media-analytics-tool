"""Instagram connectors: post comments, reel comments and live comments."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, ClassVar

from app.connectors.base.connector import SocialConnector
from app.connectors.base.errors import AuthError, ConfigurationError
from app.connectors.base.types import (
    FetchResult,
    HealthReport,
    NormalizedMessage,
    SourceContext,
)
from app.connectors.instagram.client import InstagramClient
from app.core.config import settings
from app.core.enums import MessageType, Platform, SourceType

log = logging.getLogger(__name__)


def _parse_ts(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)


class _InstagramBase(SocialConnector):
    platform: ClassVar[Platform] = Platform.INSTAGRAM

    def __init__(self, context: SourceContext) -> None:
        super().__init__(context)
        self._client: InstagramClient | None = None
        self._media_id: str = ""

    def _token(self) -> str:
        token = self.context.credential or settings.instagram_access_token
        if not token:
            raise AuthError(
                "No Instagram access token available — add an Instagram connection "
                "and link it to this source"
            )
        return token

    async def connect(self) -> None:
        media_id = (self.context.external_source_id or "").strip()
        if not media_id:
            raise ConfigurationError("An Instagram media ID is required")
        self._media_id = media_id
        self._client = InstagramClient(
            self._token(),
            version=self.context.credential_config.get("graph_version")
            or settings.instagram_graph_version,
        )
        self._connected = True

    async def disconnect(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self._connected = False

    async def health_check(self) -> HealthReport:
        try:
            if self._client is None:
                await self.connect()
            assert self._client is not None
            media = await self._client.get_media(self._media_id)
            return HealthReport(
                healthy=True,
                detail=f"Reachable: {media.get('media_type', 'media')} {self._media_id}",
                checked_at=self._now(),
                metadata={
                    "media_type": media.get("media_type"),
                    "permalink": media.get("permalink"),
                },
            )
        except Exception as exc:
            return HealthReport(healthy=False, detail=str(exc), checked_at=self._now())

    def normalize_message(self, raw: dict[str, Any]) -> NormalizedMessage | None:
        comment_id = raw.get("id")
        text = (raw.get("text") or "").strip()
        if not comment_id or not text:
            return None
        username = raw.get("username")
        return NormalizedMessage(
            external_message_id=str(comment_id),
            message_text=text,
            timestamp=_parse_ts(raw.get("timestamp")),
            # Graph only exposes a stable numeric user id for owned business accounts;
            # the handle is the reliable identity for aggregation.
            author_id=str((raw.get("from") or {}).get("id") or username or ""),
            author_name=username,
            author_profile_url=f"https://www.instagram.com/{username}/" if username else None,
            message_type=MessageType.COMMENT,
            raw_payload=raw,
        )


class InstagramCommentsConnector(_InstagramBase):
    """Post and reel comments. Backfills, then tails."""

    supported_types: ClassVar[set[SourceType]] = {
        SourceType.COMMENTS,
        SourceType.POST,
        SourceType.REEL,
    }
    default_poll_seconds: ClassVar[float] = 45.0

    async def fetch_messages(self) -> FetchResult:
        if self._client is None:
            await self.connect()
        assert self._client is not None

        backfilling = not self._cursor.get("backfill_complete")
        after = self._cursor.get("after") if backfilling else None

        payload = await self._client.list_comments(
            self._media_id,
            after=after,
            limit=int(self.context.configuration.get("page_size", 50)),
        )

        newest_seen = self._cursor.get("newest_timestamp")
        newest_in_batch = newest_seen
        messages: list[NormalizedMessage] = []

        for item in payload.get("data") or []:
            for normalized in self._expand(item):
                stamp = normalized.timestamp.isoformat()
                if not backfilling and newest_seen and stamp <= newest_seen:
                    continue
                if newest_in_batch is None or stamp > newest_in_batch:
                    newest_in_batch = stamp
                messages.append(normalized)

        self._cursor["newest_timestamp"] = newest_in_batch
        next_after = ((payload.get("paging") or {}).get("cursors") or {}).get("after")
        has_next = bool((payload.get("paging") or {}).get("next"))

        if backfilling:
            if has_next and next_after:
                self._cursor["after"] = next_after
                return FetchResult(
                    messages=messages,
                    cursor=dict(self._cursor),
                    next_poll_in=1.0,
                    note="backfilling",
                )
            self._cursor["backfill_complete"] = True
            self._cursor.pop("after", None)
            return FetchResult(
                messages=messages,
                cursor=dict(self._cursor),
                next_poll_in=self.default_poll_seconds,
                note="backfill complete",
            )

        return FetchResult(
            messages=messages,
            cursor=dict(self._cursor),
            next_poll_in=self.default_poll_seconds,
        )

    def _expand(self, item: dict[str, Any]) -> list[NormalizedMessage]:
        out: list[NormalizedMessage] = []
        parent = self.normalize_message(item)
        if parent is not None:
            out.append(parent)
        for reply in (item.get("replies") or {}).get("data") or []:
            normalized = self.normalize_message(reply)
            if normalized is not None:
                normalized.message_type = MessageType.REPLY
                normalized.parent_external_id = str(item.get("id"))
                out.append(normalized)
        return out


class InstagramLiveCommentsConnector(_InstagramBase):
    """Live comments, where the account's permissions allow it.

    If the endpoint or scope is unavailable the client raises ``NotSupportedError`` /
    ``PermissionError_`` and the supervisor parks the source — no other source in the
    session is affected.
    """

    supported_types: ClassVar[set[SourceType]] = {SourceType.LIVE}
    default_poll_seconds: ClassVar[float] = 8.0

    async def fetch_messages(self) -> FetchResult:
        if self._client is None:
            await self.connect()
        assert self._client is not None

        payload = await self._client.list_live_comments(
            self._media_id,
            limit=int(self.context.configuration.get("page_size", 50)),
        )

        newest_seen = self._cursor.get("newest_timestamp")
        newest_in_batch = newest_seen
        messages: list[NormalizedMessage] = []

        for item in payload.get("data") or []:
            normalized = self.normalize_message(item)
            if normalized is None:
                continue
            stamp = normalized.timestamp.isoformat()
            if newest_seen and stamp <= newest_seen:
                continue
            if newest_in_batch is None or stamp > newest_in_batch:
                newest_in_batch = stamp
            messages.append(normalized)

        self._cursor["newest_timestamp"] = newest_in_batch
        return FetchResult(
            messages=messages,
            cursor=dict(self._cursor),
            next_poll_in=self.default_poll_seconds,
        )


__all__ = ["InstagramCommentsConnector", "InstagramLiveCommentsConnector"]
