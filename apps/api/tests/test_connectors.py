"""Connector contract: normalisation, pagination, error classification, recovery.

The HTTP layer is stubbed, so these tests exercise real connector logic without
touching YouTube or Instagram.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.connectors.base.errors import (
    AuthError,
    NotSupportedError,
    RateLimitError,
    ResourceGoneError,
    TransientError,
)
from app.connectors.base.types import SourceContext
from app.connectors.instagram.connector import InstagramCommentsConnector
from app.connectors.registry import build_connector, is_supported, supported_source_types
from app.connectors.youtube.client import extract_video_id
from app.connectors.youtube.connector import (
    YouTubeCommentsConnector,
    YouTubeLiveChatConnector,
)
from app.core.enums import MessageType, Platform, SourceType


def _context(**overrides) -> SourceContext:
    base = dict(
        source_id="src-1",
        session_id="ses-1",
        event_id="evt-1",
        platform=Platform.YOUTUBE,
        source_type=SourceType.LIVE_CHAT,
        external_source_id="dQw4w9WgXcQ",
        name="Main chat",
        url=None,
        configuration={},
        cursor={},
        credential="test-api-key",
        credential_config={},
    )
    base.update(overrides)
    return SourceContext(**base)


class StubYouTubeClient:
    """Replays scripted API responses and records the requests made."""

    def __init__(self, pages: list[dict], *, error: Exception | None = None) -> None:
        self.pages = pages
        self.error = error
        self.calls: list[dict] = []

    async def aclose(self) -> None:
        pass

    async def get_active_live_chat_id(self, video_id: str) -> str:
        if self.error:
            raise self.error
        return "chat-123"

    async def list_live_chat_messages(self, chat_id, *, page_token=None, max_results=200):
        if self.error:
            raise self.error
        self.calls.append({"page_token": page_token})
        return self.pages.pop(0) if self.pages else {"items": []}

    async def list_comment_threads(self, video_id, *, page_token=None, max_results=100, order="time"):
        if self.error:
            raise self.error
        self.calls.append({"page_token": page_token})
        return self.pages.pop(0) if self.pages else {"items": []}

    async def get_video(self, video_id: str) -> dict:
        if self.error:
            raise self.error
        return {"snippet": {"title": "Grand Final", "channelTitle": "Tesseract"}}


# --------------------------------------------------------------------------
# Video ID parsing
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/live/dQw4w9WgXcQ",
        "https://www.youtube.com/embed/dQw4w9WgXcQ?start=10",
    ],
)
def test_video_id_is_extracted_from_every_url_shape(value):
    assert extract_video_id(value) == "dQw4w9WgXcQ"


def test_unreadable_video_reference_is_a_configuration_error():
    from app.connectors.base.errors import ConfigurationError

    with pytest.raises(ConfigurationError):
        extract_video_id("not a youtube link")


# --------------------------------------------------------------------------
# Normalisation
# --------------------------------------------------------------------------


def test_live_chat_message_is_normalised():
    connector = YouTubeLiveChatConnector(_context())
    raw = {
        "id": "LCC.abc123",
        "snippet": {
            "type": "textMessageEvent",
            "displayMessage": "That clutch was insane!",
            "publishedAt": "2026-08-08T14:03:11.123456Z",
        },
        "authorDetails": {
            "channelId": "UC_author",
            "displayName": "esports_fan",
            "channelUrl": "https://youtube.com/channel/UC_author",
        },
    }
    message = connector.normalize_message(raw)
    assert message is not None
    assert message.external_message_id == "LCC.abc123"
    assert message.message_text == "That clutch was insane!"
    assert message.author_id == "UC_author"
    assert message.author_name == "esports_fan"
    assert message.message_type is MessageType.CHAT
    assert message.timestamp.tzinfo is not None
    assert message.raw_payload == raw


def test_super_chat_keeps_its_type_and_comment_text():
    connector = YouTubeLiveChatConnector(_context())
    message = connector.normalize_message(
        {
            "id": "LCC.super",
            "snippet": {
                "type": "superChatEvent",
                "publishedAt": "2026-08-08T14:03:11Z",
                "superChatDetails": {"userComment": "GG Soul!"},
            },
            "authorDetails": {"channelId": "UC1", "displayName": "whale"},
        }
    )
    assert message is not None
    assert message.message_type is MessageType.SUPER_CHAT
    assert message.message_text == "GG Soul!"


def test_deleted_message_becomes_a_tombstone_not_a_drop():
    connector = YouTubeLiveChatConnector(_context())
    message = connector.normalize_message(
        {
            "id": "LCC.del",
            "snippet": {
                "type": "messageDeletedEvent",
                "publishedAt": "2026-08-08T14:03:11Z",
                "messageDeletedDetails": {"deletedMessageId": "LCC.original"},
            },
            "authorDetails": {"channelId": "UC_mod", "displayName": "mod"},
        }
    )
    assert message is not None
    assert message.is_deleted is True
    assert message.parent_external_id == "LCC.original"


def test_messages_without_text_are_skipped():
    connector = YouTubeLiveChatConnector(_context())
    assert connector.normalize_message({"id": "x", "snippet": {"type": "textMessageEvent"}}) is None
    assert connector.normalize_message({"snippet": {"displayMessage": "hi"}}) is None


def test_comment_threads_expand_into_comments_and_replies():
    connector = YouTubeCommentsConnector(
        _context(source_type=SourceType.COMMENTS)
    )
    thread = {
        "id": "thread-1",
        "snippet": {
            "topLevelComment": {
                "id": "c1",
                "snippet": {
                    "textOriginal": "Best final ever",
                    "publishedAt": "2026-08-08T10:00:00Z",
                    "authorDisplayName": "viewer1",
                    "authorChannelId": {"value": "UC1"},
                },
            }
        },
        "replies": {
            "comments": [
                {
                    "id": "c1r1",
                    "snippet": {
                        "textOriginal": "true bhai",
                        "publishedAt": "2026-08-08T10:05:00Z",
                        "authorDisplayName": "viewer2",
                        "authorChannelId": {"value": "UC2"},
                        "parentId": "c1",
                    },
                }
            ]
        },
    }
    messages = connector._normalize_thread(thread)
    assert [m.message_type for m in messages] == [MessageType.COMMENT, MessageType.REPLY]
    assert messages[1].parent_external_id == "c1"


def test_instagram_comment_is_normalised_with_handle_identity():
    connector = InstagramCommentsConnector(
        _context(platform=Platform.INSTAGRAM, source_type=SourceType.COMMENTS,
                 external_source_id="17895695668004550")
    )
    message = connector.normalize_message(
        {
            "id": "17900000000000000",
            "text": "mast reel bhai 🔥",
            "timestamp": "2026-08-08T09:30:00+0000",
            "username": "esports_india",
        }
    )
    assert message is not None
    assert message.author_name == "esports_india"
    assert message.author_profile_url.endswith("/esports_india/")
    assert message.timestamp.tzinfo is not None


# --------------------------------------------------------------------------
# Pagination and cursor checkpointing
# --------------------------------------------------------------------------


async def test_live_chat_advances_its_page_token_and_honours_polling_interval():
    connector = YouTubeLiveChatConnector(_context())
    connector._client = StubYouTubeClient(
        [
            {
                "items": [
                    {
                        "id": "m1",
                        "snippet": {
                            "type": "textMessageEvent",
                            "displayMessage": "gg",
                            "publishedAt": "2026-08-08T14:00:00Z",
                        },
                        "authorDetails": {"channelId": "UC1", "displayName": "a"},
                    }
                ],
                "nextPageToken": "page-2",
                "pollingIntervalMillis": "3000",
            }
        ]
    )
    connector._connected = True
    connector._cursor["live_chat_id"] = "chat-123"

    result = await connector.fetch_messages()
    assert len(result.messages) == 1
    assert result.cursor["page_token"] == "page-2"
    assert result.next_poll_in == pytest.approx(3.0)
    assert result.exhausted is False


async def test_chat_ended_event_marks_the_source_exhausted():
    connector = YouTubeLiveChatConnector(_context())
    connector._client = StubYouTubeClient(
        [{"items": [{"id": "m2", "snippet": {"type": "chatEndedEvent",
                                            "publishedAt": "2026-08-08T15:00:00Z"}}]}]
    )
    connector._connected = True
    connector._cursor["live_chat_id"] = "chat-123"

    result = await connector.fetch_messages()
    assert result.exhausted is True


async def test_comments_backfill_pages_then_switches_to_tailing():
    connector = YouTubeCommentsConnector(_context(source_type=SourceType.COMMENTS))
    page = {
        "items": [
            {
                "id": "t1",
                "snippet": {
                    "topLevelComment": {
                        "id": "c1",
                        "snippet": {
                            "textOriginal": "hello",
                            "publishedAt": "2026-08-08T10:00:00Z",
                            "authorDisplayName": "v1",
                            "authorChannelId": {"value": "UC1"},
                        },
                    }
                },
            }
        ],
        "nextPageToken": "p2",
    }
    final_page = {"items": []}
    connector._client = StubYouTubeClient([page, final_page])
    connector._connected = True

    first = await connector.fetch_messages()
    assert first.cursor["page_token"] == "p2"
    assert first.cursor.get("backfill_complete") is not True

    second = await connector.fetch_messages()
    assert second.cursor["backfill_complete"] is True
    assert "page_token" not in second.cursor


# --------------------------------------------------------------------------
# Failure handling
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "expected_retryable"),
    [
        (AuthError("bad key"), False),
        (RateLimitError("quota"), True),
        (TransientError("500"), True),
        (NotSupportedError("no live chat"), False),
        (ResourceGoneError("deleted"), False),
    ],
)
def test_error_retry_policy_is_explicit(error, expected_retryable):
    assert error.retryable is expected_retryable


async def test_connector_failures_surface_as_typed_errors():
    connector = YouTubeLiveChatConnector(_context())
    connector._client = StubYouTubeClient([], error=RateLimitError("quotaExceeded"))
    connector._connected = True
    connector._cursor["live_chat_id"] = "chat-123"

    with pytest.raises(RateLimitError):
        await connector.fetch_messages()


async def test_health_check_never_raises():
    connector = YouTubeLiveChatConnector(_context())
    connector._client = StubYouTubeClient([], error=TransientError("network down"))
    connector._connected = True
    connector._video_id = "dQw4w9WgXcQ"

    report = await connector.health_check()
    assert report.healthy is False
    assert "network down" in report.detail


async def test_missing_credential_raises_auth_error(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "youtube_api_key", "")
    connector = YouTubeLiveChatConnector(_context(credential=None))
    with pytest.raises(AuthError):
        await connector.connect()


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------


def test_registry_reports_what_each_platform_supports():
    assert is_supported(Platform.YOUTUBE, SourceType.LIVE_CHAT)
    assert is_supported(Platform.INSTAGRAM, SourceType.REEL)
    assert not is_supported(Platform.TWITCH, SourceType.LIVE_CHAT)
    assert SourceType.COMMENTS in supported_source_types(Platform.YOUTUBE)


def test_registry_refuses_unimplemented_platforms():
    with pytest.raises(NotSupportedError):
        build_connector(_context(platform=Platform.DISCORD))


def test_registry_builds_the_right_connector_per_source_type():
    assert isinstance(build_connector(_context()), YouTubeLiveChatConnector)
    assert isinstance(
        build_connector(_context(source_type=SourceType.COMMENTS)),
        YouTubeCommentsConnector,
    )
    assert isinstance(
        build_connector(
            _context(platform=Platform.INSTAGRAM, source_type=SourceType.REEL)
        ),
        InstagramCommentsConnector,
    )


def test_normalised_timestamps_are_timezone_aware():
    connector = YouTubeLiveChatConnector(_context())
    message = connector.normalize_message(
        {
            "id": "m",
            "snippet": {"type": "textMessageEvent", "displayMessage": "x",
                        "publishedAt": "not-a-date"},
            "authorDetails": {"channelId": "UC", "displayName": "n"},
        }
    )
    assert message is not None
    assert message.timestamp.tzinfo is not None
    assert message.timestamp <= datetime.now(timezone.utc)
