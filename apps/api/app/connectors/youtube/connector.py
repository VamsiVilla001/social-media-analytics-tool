"""YouTube connectors: live chat and video comments."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, ClassVar

from app.connectors.base.connector import SocialConnector
from app.connectors.base.errors import AuthError, ResourceGoneError
from app.connectors.base.types import (
    FetchResult,
    HealthReport,
    NormalizedMessage,
    SourceContext,
)
from app.connectors.youtube.client import YouTubeClient, extract_video_id
from app.core.config import settings
from app.core.enums import MessageType, Platform, SourceType

log = logging.getLogger(__name__)

# YouTube live-chat event types → our unified message types.
_CHAT_TYPE_MAP = {
    "textMessageEvent": MessageType.CHAT,
    "superChatEvent": MessageType.SUPER_CHAT,
    "superStickerEvent": MessageType.SUPER_CHAT,
    "newSponsorEvent": MessageType.MEMBERSHIP,
    "memberMilestoneChatEvent": MessageType.MEMBERSHIP,
    "membershipGiftingEvent": MessageType.MEMBERSHIP,
    "giftMembershipReceivedEvent": MessageType.MEMBERSHIP,
    "sponsorOnlyModeStartedEvent": MessageType.SYSTEM,
    "sponsorOnlyModeEndedEvent": MessageType.SYSTEM,
    "chatEndedEvent": MessageType.SYSTEM,
}
_DELETION_EVENTS = {"messageDeletedEvent", "userBannedEvent"}
_TERMINAL_EVENTS = {"chatEndedEvent"}


def _parse_ts(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)


class _YouTubeBase(SocialConnector):
    platform: ClassVar[Platform] = Platform.YOUTUBE

    def __init__(self, context: SourceContext) -> None:
        super().__init__(context)
        self._client: YouTubeClient | None = None
        self._video_id: str = ""

    def _api_key(self) -> str:
        key = self.context.credential or settings.youtube_api_key
        if not key:
            raise AuthError(
                "No YouTube API key available — add a YouTube connection and link it "
                "to this source"
            )
        return key

    async def connect(self) -> None:
        self._video_id = extract_video_id(
            self.context.external_source_id or self.context.url or ""
        )
        self._client = YouTubeClient(self._api_key())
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
            video = await self._client.get_video(self._video_id)
            snippet = video.get("snippet") or {}
            return HealthReport(
                healthy=True,
                detail=f"Reachable: {snippet.get('title', self._video_id)}",
                checked_at=self._now(),
                metadata={
                    "video_id": self._video_id,
                    "channel": snippet.get("channelTitle"),
                    "is_live": bool(
                        (video.get("liveStreamingDetails") or {}).get("activeLiveChatId")
                    ),
                },
            )
        except Exception as exc:
            return HealthReport(
                healthy=False, detail=str(exc), checked_at=self._now()
            )


class YouTubeLiveChatConnector(_YouTubeBase):
    """Polls `liveChat/messages`, honouring the API's own `pollingIntervalMillis`."""

    supported_types: ClassVar[set[SourceType]] = {SourceType.LIVE_CHAT, SourceType.LIVE}
    default_poll_seconds: ClassVar[float] = 5.0

    async def connect(self) -> None:
        await super().connect()
        assert self._client is not None
        if not self._cursor.get("live_chat_id"):
            self._cursor["live_chat_id"] = await self._client.get_active_live_chat_id(
                self._video_id
            )

    async def fetch_messages(self) -> FetchResult:
        if self._client is None:
            await self.connect()
        assert self._client is not None

        chat_id = self._cursor.get("live_chat_id")
        if not chat_id:
            chat_id = await self._client.get_active_live_chat_id(self._video_id)
            self._cursor["live_chat_id"] = chat_id

        payload = await self._client.list_live_chat_messages(
            chat_id,
            page_token=self._cursor.get("page_token"),
            max_results=int(self.context.configuration.get("max_results", 500)),
        )

        messages: list[NormalizedMessage] = []
        exhausted = False
        for item in payload.get("items") or []:
            if (item.get("snippet") or {}).get("type") in _TERMINAL_EVENTS:
                exhausted = True
            normalized = self.normalize_message(item)
            if normalized is not None:
                messages.append(normalized)

        self._cursor["page_token"] = payload.get("nextPageToken")
        poll_ms = payload.get("pollingIntervalMillis")
        next_poll = (
            max(1.0, float(poll_ms) / 1000.0)
            if isinstance(poll_ms, (int, float, str)) and str(poll_ms).isdigit()
            else self.default_poll_seconds
        )

        return FetchResult(
            messages=messages,
            cursor=dict(self._cursor),
            next_poll_in=next_poll,
            exhausted=exhausted,
            note="live chat ended" if exhausted else None,
        )

    def normalize_message(self, raw: dict[str, Any]) -> NormalizedMessage | None:
        snippet = raw.get("snippet") or {}
        author = raw.get("authorDetails") or {}
        event_type = snippet.get("type", "textMessageEvent")

        if event_type in _DELETION_EVENTS:
            # Retained as a tombstone so moderation activity is visible in analytics.
            target = (
                (snippet.get("messageDeletedDetails") or {}).get("deletedMessageId")
                or (snippet.get("userBannedDetails") or {}).get("bannedUserDetails", {}).get(
                    "channelId"
                )
                or raw.get("id")
            )
            return NormalizedMessage(
                external_message_id=str(raw.get("id") or target),
                message_text="",
                timestamp=_parse_ts(snippet.get("publishedAt")),
                author_id=author.get("channelId"),
                author_name=author.get("displayName"),
                message_type=MessageType.SYSTEM,
                is_deleted=True,
                parent_external_id=str(target) if target else None,
                raw_payload=raw,
            )

        text = (
            snippet.get("displayMessage")
            or (snippet.get("textMessageDetails") or {}).get("messageText")
            or (snippet.get("superChatDetails") or {}).get("userComment")
            or (snippet.get("superStickerDetails") or {}).get("superStickerMetadata", {}).get(
                "altText"
            )
            or ""
        ).strip()

        if not text and event_type not in _CHAT_TYPE_MAP:
            return None
        if not text:
            return None

        message_id = raw.get("id")
        if not message_id:
            return None

        return NormalizedMessage(
            external_message_id=str(message_id),
            message_text=text,
            timestamp=_parse_ts(snippet.get("publishedAt")),
            author_id=author.get("channelId"),
            author_name=author.get("displayName"),
            author_profile_url=author.get("channelUrl"),
            message_type=_CHAT_TYPE_MAP.get(event_type, MessageType.CHAT),
            raw_payload=raw,
        )


class YouTubeCommentsConnector(_YouTubeBase):
    """Backfills every comment thread, then tails newly published comments.

    Phase 1 walks `nextPageToken` to completion (cursor survives restarts).
    Phase 2 re-reads the newest page and stops as soon as it sees a timestamp it has
    already collected — duplicates are rejected by the database regardless.
    """

    supported_types: ClassVar[set[SourceType]] = {
        SourceType.COMMENTS,
        SourceType.POST,
        SourceType.REEL,
    }
    default_poll_seconds: ClassVar[float] = 60.0

    async def fetch_messages(self) -> FetchResult:
        if self._client is None:
            await self.connect()
        assert self._client is not None

        backfilling = not self._cursor.get("backfill_complete")
        page_token = self._cursor.get("page_token") if backfilling else None

        payload = await self._client.list_comment_threads(
            self._video_id,
            page_token=page_token,
            max_results=int(self.context.configuration.get("max_results", 100)),
        )

        newest_seen = self._cursor.get("newest_published_at")
        newest_in_batch = newest_seen
        messages: list[NormalizedMessage] = []
        hit_known = False

        for thread in payload.get("items") or []:
            for normalized in self._normalize_thread(thread):
                published = normalized.timestamp.isoformat()
                if not backfilling and newest_seen and published <= newest_seen:
                    hit_known = True
                    continue
                if newest_in_batch is None or published > newest_in_batch:
                    newest_in_batch = published
                messages.append(normalized)

        self._cursor["newest_published_at"] = newest_in_batch
        next_token = payload.get("nextPageToken")

        if backfilling:
            if next_token:
                self._cursor["page_token"] = next_token
                return FetchResult(
                    messages=messages,
                    cursor=dict(self._cursor),
                    next_poll_in=1.0,  # keep paging promptly
                    note="backfilling",
                )
            self._cursor["backfill_complete"] = True
            self._cursor.pop("page_token", None)
            return FetchResult(
                messages=messages,
                cursor=dict(self._cursor),
                next_poll_in=self.default_poll_seconds,
                note="backfill complete",
            )

        # Tailing: if the whole first page was new, there is probably more.
        more_likely = bool(messages) and not hit_known and bool(next_token)
        return FetchResult(
            messages=messages,
            cursor=dict(self._cursor),
            next_poll_in=5.0 if more_likely else self.default_poll_seconds,
        )

    def _normalize_thread(self, thread: dict[str, Any]) -> list[NormalizedMessage]:
        out: list[NormalizedMessage] = []
        snippet = thread.get("snippet") or {}
        top = snippet.get("topLevelComment")
        if top:
            normalized = self.normalize_message(top)
            if normalized is not None:
                normalized.message_type = MessageType.COMMENT
                out.append(normalized)

        for reply in (thread.get("replies") or {}).get("comments") or []:
            normalized = self.normalize_message(reply)
            if normalized is not None:
                normalized.message_type = MessageType.REPLY
                normalized.parent_external_id = str(
                    (reply.get("snippet") or {}).get("parentId") or thread.get("id") or ""
                ) or None
                out.append(normalized)
        return out

    def normalize_message(self, raw: dict[str, Any]) -> NormalizedMessage | None:
        comment_id = raw.get("id")
        snippet = raw.get("snippet") or {}
        text = (snippet.get("textOriginal") or snippet.get("textDisplay") or "").strip()
        if not comment_id or not text:
            return None

        channel = snippet.get("authorChannelId") or {}
        return NormalizedMessage(
            external_message_id=str(comment_id),
            message_text=text,
            timestamp=_parse_ts(snippet.get("publishedAt")),
            author_id=channel.get("value") if isinstance(channel, dict) else None,
            author_name=snippet.get("authorDisplayName"),
            author_profile_url=snippet.get("authorChannelUrl"),
            message_type=MessageType.COMMENT,
            raw_payload=raw,
        )


__all__ = [
    "ResourceGoneError",
    "YouTubeCommentsConnector",
    "YouTubeLiveChatConnector",
]
