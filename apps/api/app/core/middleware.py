"""Request correlation, security headers and in-process rate limiting."""

from __future__ import annotations

import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.core.logging import request_id_var

Handler = Callable[[Request], Awaitable[Response]]


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Handler) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["x-request-id"] = request_id
        response.headers["x-response-time-ms"] = (
            f"{(time.perf_counter() - started) * 1000:.1f}"
        )
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Handler) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        if settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window limiter keyed by client + route class.

    Single-process and intentionally simple: it exists to blunt credential stuffing and
    runaway clients, not to be a distributed quota system. Put a real limiter at the
    edge for production traffic.
    """

    def __init__(self, app) -> None:
        super().__init__(app)
        self._hits: dict[str, deque[float]] = {}

    def _limit_for(self, request: Request) -> tuple[str, int]:
        path = request.url.path
        if path.startswith(f"{settings.api_prefix}/auth/login") or path.startswith(
            f"{settings.api_prefix}/auth/refresh"
        ):
            return "auth", settings.rate_limit_auth_per_minute
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            return "write", settings.rate_limit_write_per_minute
        return "read", settings.rate_limit_read_per_minute

    async def dispatch(self, request: Request, call_next: Handler) -> Response:
        if not settings.rate_limit_enabled or request.url.path.startswith("/ws"):
            return await call_next(request)

        bucket, limit = self._limit_for(request)
        client = request.client.host if request.client else "unknown"
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            client = forwarded.split(",")[0].strip()
        key = f"{bucket}:{client}"

        now = time.monotonic()
        window = self._hits.setdefault(key, deque())
        while window and now - window[0] > 60:
            window.popleft()

        if len(window) >= limit:
            retry_after = max(1, int(60 - (now - window[0])))
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": "rate_limited",
                        "message": "Too many requests. Slow down and retry shortly.",
                    }
                },
                headers={"Retry-After": str(retry_after)},
            )

        window.append(now)
        if len(self._hits) > 10_000:  # cheap eviction of idle keys
            for stale_key in [k for k, v in self._hits.items() if not v]:
                self._hits.pop(stale_key, None)
        return await call_next(request)
