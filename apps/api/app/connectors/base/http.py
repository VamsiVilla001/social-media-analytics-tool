"""Shared HTTP client for connectors: retries, backoff, rate-limit translation.

Every platform call goes through here so quota handling and error classification are
implemented once rather than per connector.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any

import httpx

from app.connectors.base.errors import (
    AuthError,
    ConnectorError,
    PermissionError_,
    RateLimitError,
    ResourceGoneError,
    TransientError,
)
from app.core.config import settings

log = logging.getLogger(__name__)

_RETRY_STATUS = {408, 429, 500, 502, 503, 504}


class RetryingHTTPClient:
    """Thin async wrapper over httpx with platform-agnostic error mapping."""

    def __init__(
        self,
        *,
        base_url: str = "",
        timeout: float | None = None,
        max_retries: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout or settings.http_timeout_seconds,
            headers={"accept": "application/json", **(headers or {})},
            follow_redirects=True,
        )
        self._max_retries = (
            max_retries if max_retries is not None else settings.http_max_retries
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "RetryingHTTPClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def get_json(
        self, url: str, *, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return await self._request_json("GET", url, params=params)

    async def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        attempt = 0
        last_error: ConnectorError | None = None

        while attempt <= self._max_retries:
            try:
                response = await self._client.request(
                    method, url, params=params, json=json_body
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = TransientError(f"network error: {exc}")
            else:
                if response.status_code < 400:
                    if not response.content:
                        return {}
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise TransientError(
                            f"malformed JSON from upstream: {exc}"
                        ) from exc

                error = self._classify(response)
                if not error.retryable:
                    raise error
                last_error = error

            attempt += 1
            if attempt > self._max_retries:
                break

            delay = self._backoff(attempt, getattr(last_error, "retry_after", None))
            log.info(
                "retrying %s %s in %.1fs (attempt %d/%d): %s",
                method,
                url,
                delay,
                attempt,
                self._max_retries,
                last_error.message if last_error else "unknown",
            )
            await asyncio.sleep(delay)

        raise last_error or TransientError("request failed after retries")

    @staticmethod
    def _backoff(attempt: int, retry_after: float | None) -> float:
        if retry_after:
            return min(retry_after, 120.0)
        # Exponential with full jitter, capped so a stuck source polls sanely.
        return min(60.0, (2 ** attempt) * random.uniform(0.4, 0.9))

    @staticmethod
    def _classify(response: httpx.Response) -> ConnectorError:
        status = response.status_code
        detail = RetryingHTTPClient._extract_detail(response)

        if status in (401,):
            return AuthError(f"authentication rejected: {detail}")
        if status == 403:
            lowered = detail.lower()
            if any(
                marker in lowered
                for marker in ("quota", "ratelimit", "rate limit", "userratelimit")
            ):
                return RateLimitError(f"quota exceeded: {detail}")
            return PermissionError_(f"permission denied: {detail}")
        if status == 404:
            return ResourceGoneError(f"resource unavailable: {detail}")
        if status == 410:
            return ResourceGoneError(f"resource gone: {detail}")
        if status == 429:
            retry_after = response.headers.get("retry-after")
            return RateLimitError(
                f"rate limited: {detail}",
                retry_after=float(retry_after) if retry_after and retry_after.isdigit() else None,
            )
        if status in _RETRY_STATUS or status >= 500:
            return TransientError(f"upstream error {status}: {detail}")
        return TransientError(f"unexpected status {status}: {detail}")

    @staticmethod
    def _extract_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return response.text[:300]
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                return str(error.get("message") or error)[:300]
            if isinstance(error, str):
                return error[:300]
        return str(body)[:300]
