"""Instagram Graph API client.

Official API only. Where a capability depends on permissions the account may not have
(live comments in particular), the error is translated into a typed
``NotSupportedError``/``PermissionError_`` so the source degrades visibly instead of
crashing the collector.
"""

from __future__ import annotations

from typing import Any

from app.connectors.base.errors import (
    AuthError,
    NotSupportedError,
    PermissionError_,
    RateLimitError,
    ResourceGoneError,
)
from app.connectors.base.http import RetryingHTTPClient
from app.core.config import settings

GRAPH_BASE = "https://graph.facebook.com"

# Graph API error codes → typed connector failures.
_AUTH_CODES = {102, 190, 458, 459, 460, 463, 464, 467}
_PERMISSION_CODES = {10, 200, 803}
_RATE_LIMIT_CODES = {4, 17, 32, 613}
_GONE_CODES = {100, 803}

COMMENT_FIELDS = "id,text,timestamp,username,like_count,hidden,replies{id,text,timestamp,username,like_count}"
LIVE_COMMENT_FIELDS = "id,text,timestamp,username"


class InstagramClient:
    def __init__(self, access_token: str, *, version: str | None = None) -> None:
        token = access_token or settings.instagram_access_token
        if not token:
            raise AuthError(
                "No Instagram access token is configured for this source"
            )
        self._token = token
        self._version = version or settings.instagram_graph_version
        self._http = RetryingHTTPClient(base_url=f"{GRAPH_BASE}/{self._version}")

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        merged = {**(params or {}), "access_token": self._token}
        try:
            payload = await self._http.get_json(path, params=merged)
        except PermissionError_ as exc:
            raise self._refine(exc.message) from exc
        if isinstance(payload.get("error"), dict):
            raise self._refine_from_error(payload["error"])
        return payload

    @staticmethod
    def _refine_from_error(error: dict[str, Any]) -> Exception:
        code = int(error.get("code") or 0)
        message = str(error.get("message") or "Instagram request failed")
        if code in _AUTH_CODES:
            return AuthError(message)
        if code in _RATE_LIMIT_CODES:
            return RateLimitError(message)
        if code in _PERMISSION_CODES:
            return PermissionError_(message)
        if code in _GONE_CODES:
            return ResourceGoneError(message)
        return PermissionError_(message)

    @staticmethod
    def _refine(detail: str) -> Exception:
        lowered = detail.lower()
        if "does not support" in lowered or "nonexisting field" in lowered:
            return NotSupportedError(detail)
        if "permission" in lowered or "scope" in lowered:
            return PermissionError_(detail)
        if "rate limit" in lowered or "too many calls" in lowered:
            return RateLimitError(detail)
        if "session" in lowered or "access token" in lowered:
            return AuthError(detail)
        return PermissionError_(detail)

    # -- media ------------------------------------------------------------
    async def get_media(self, media_id: str) -> dict[str, Any]:
        return await self._get(
            f"/{media_id}",
            {"fields": "id,media_type,media_product_type,permalink,timestamp,username"},
        )

    async def list_comments(
        self, media_id: str, *, after: str | None = None, limit: int = 50
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"fields": COMMENT_FIELDS, "limit": max(1, min(limit, 100))}
        if after:
            params["after"] = after
        return await self._get(f"/{media_id}/comments", params)

    async def list_live_comments(
        self, live_media_id: str, *, after: str | None = None, limit: int = 50
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "fields": LIVE_COMMENT_FIELDS,
            "limit": max(1, min(limit, 100)),
        }
        if after:
            params["after"] = after
        return await self._get(f"/{live_media_id}/comments", params)

    async def verify(self) -> dict[str, Any]:
        payload = await self._get("/me", {"fields": "id,username"})
        return {"ok": True, "account": payload.get("username") or payload.get("id")}
