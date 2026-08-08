"""Thin typed wrapper over the official YouTube Data API v3.

No scraping. Everything here is a documented public endpoint; quota-heavy calls are
avoided (the live-chat poll cadence comes from the API itself).
"""

from __future__ import annotations

import re
from typing import Any

from app.connectors.base.errors import (
    AuthError,
    ConfigurationError,
    NotSupportedError,
    PermissionError_,
    RateLimitError,
    ResourceGoneError,
)
from app.connectors.base.http import RetryingHTTPClient

API_BASE = "https://www.googleapis.com/youtube/v3"

_VIDEO_ID_PATTERNS = (
    re.compile(r"(?:v=|/v/|youtu\.be/|/live/|/shorts/|/embed/)([A-Za-z0-9_-]{11})"),
    re.compile(r"^([A-Za-z0-9_-]{11})$"),
)

# 403 reasons that mean "this will never work", not "try again later".
_FATAL_REASONS = {
    "commentsDisabled": NotSupportedError,
    "forbidden": PermissionError_,
    "videoNotFound": ResourceGoneError,
    "liveChatDisabled": NotSupportedError,
    "liveChatEnded": ResourceGoneError,
    "liveChatNotFound": ResourceGoneError,
    "processingFailure": PermissionError_,
}
_QUOTA_REASONS = {"quotaExceeded", "rateLimitExceeded", "userRateLimitExceeded"}


def extract_video_id(value: str) -> str:
    """Accepts a bare ID, a watch URL, a /live/ URL, youtu.be or a Shorts link."""
    candidate = (value or "").strip()
    if not candidate:
        raise ConfigurationError("A YouTube video ID or URL is required")
    for pattern in _VIDEO_ID_PATTERNS:
        match = pattern.search(candidate)
        if match:
            return match.group(1)
    raise ConfigurationError(f"Could not read a YouTube video ID from '{value}'")


def looks_like_api_key(credential: str) -> bool:
    """Google API keys start with `AIza` and contain no dots; OAuth access tokens
    start with `ya29.` and are much longer. Guessing wrong only changes which auth
    header is sent, and the API tells us immediately, but getting it right avoids a
    confusing round trip."""
    value = (credential or "").strip()
    return value.startswith("AIza") or (len(value) < 60 and "." not in value)


class YouTubeClient:
    """Accepts either a Data API key or an OAuth access token.

    An API key can read public live chat and comments. Reading a broadcast on the
    operator's behalf — including members-only chat and their own unlisted streams —
    requires the OAuth token that the platform sign-in flow provides.
    """

    def __init__(self, credential: str) -> None:
        if not credential:
            raise AuthError("No YouTube credential is configured for this source")
        self._is_api_key = looks_like_api_key(credential)
        self._api_key = credential if self._is_api_key else ""
        headers = (
            {} if self._is_api_key else {"Authorization": f"Bearer {credential}"}
        )
        self._http = RetryingHTTPClient(base_url=API_BASE, headers=headers)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        merged = {**params, "key": self._api_key} if self._is_api_key else dict(params)
        try:
            return await self._http.get_json(path, params=merged)
        except PermissionError_ as exc:
            raise self._refine(exc.message) from exc

    @staticmethod
    def _refine(detail: str) -> Exception:
        """Google puts the actionable reason in the message body, not the status."""
        for reason, error_cls in _FATAL_REASONS.items():
            if reason.lower() in detail.lower():
                return error_cls(detail)
        for reason in _QUOTA_REASONS:
            if reason.lower() in detail.lower():
                return RateLimitError(detail)
        return PermissionError_(detail)

    # -- videos -----------------------------------------------------------
    async def get_video(self, video_id: str) -> dict[str, Any]:
        payload = await self._get(
            "/videos",
            {"part": "snippet,liveStreamingDetails,statistics", "id": video_id},
        )
        items = payload.get("items") or []
        if not items:
            raise ResourceGoneError(f"YouTube video '{video_id}' was not found")
        return items[0]

    async def get_active_live_chat_id(self, video_id: str) -> str:
        video = await self.get_video(video_id)
        details = video.get("liveStreamingDetails") or {}
        chat_id = details.get("activeLiveChatId")
        if not chat_id:
            if details.get("actualEndTime"):
                raise ResourceGoneError(
                    "This broadcast has ended — live chat is no longer available"
                )
            raise NotSupportedError(
                "This video has no active live chat (not live, or chat is disabled)"
            )
        return chat_id

    # -- live chat --------------------------------------------------------
    async def list_live_chat_messages(
        self, live_chat_id: str, *, page_token: str | None = None, max_results: int = 200
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "liveChatId": live_chat_id,
            "part": "id,snippet,authorDetails",
            "maxResults": max(1, min(max_results, 2000)),
        }
        if page_token:
            params["pageToken"] = page_token
        return await self._get("/liveChat/messages", params)

    # -- comments ---------------------------------------------------------
    async def list_comment_threads(
        self,
        video_id: str,
        *,
        page_token: str | None = None,
        max_results: int = 100,
        order: str = "time",
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "part": "id,snippet,replies",
            "videoId": video_id,
            "maxResults": max(1, min(max_results, 100)),
            "order": order,
            "textFormat": "plainText",
        }
        if page_token:
            params["pageToken"] = page_token
        return await self._get("/commentThreads", params)

    async def verify(self) -> dict[str, Any]:
        """Cheapest possible authenticated call — used by the Connections screen."""
        if not self._is_api_key:
            # An OAuth token can identify its own channel, which is a far more useful
            # confirmation than "the key is valid".
            payload = await self._get("/channels", {"part": "snippet", "mine": "true"})
            items = payload.get("items") or []
            channel = (items[0].get("snippet") or {}).get("title") if items else None
            return {"ok": True, "auth": "oauth", "channel": channel}

        payload = await self._get(
            "/videos", {"part": "id", "chart": "mostPopular", "maxResults": 1}
        )
        return {"ok": True, "auth": "api_key", "items": len(payload.get("items") or [])}
