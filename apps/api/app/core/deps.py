"""Shared FastAPI dependencies: authentication, RBAC and request context."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.enums import ROLE_RANK, Role
from app.core.errors import AuthenticationError, PermissionError_
from app.core.security import JWTError, decode_token
from app.models import User

bearer_scheme = HTTPBearer(auto_error=False, description="Access token")

DbSession = Annotated[AsyncSession, Depends(get_db)]


@dataclass(frozen=True)
class RequestContext:
    ip_address: str | None
    user_agent: str | None


def get_request_context(request: Request) -> RequestContext:
    forwarded = request.headers.get("x-forwarded-for")
    ip = (
        forwarded.split(",")[0].strip()
        if forwarded
        else (request.client.host if request.client else None)
    )
    return RequestContext(ip_address=ip, user_agent=request.headers.get("user-agent"))


Context = Annotated[RequestContext, Depends(get_request_context)]


async def get_current_user(
    db: DbSession,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ] = None,
) -> User:
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Authentication required")
    try:
        payload = decode_token(credentials.credentials, expected_type="access")
    except JWTError as exc:
        raise AuthenticationError("Invalid or expired token") from exc

    user_id = payload.get("sub")
    if not user_id:
        raise AuthenticationError("Malformed token")

    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise AuthenticationError("Account no longer exists")
    if not user.is_active:
        raise AuthenticationError("Account is deactivated")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(minimum: Role):
    """Dependency factory enforcing a minimum role rank."""

    async def _guard(user: CurrentUser) -> User:
        if ROLE_RANK.get(user.role, 0) < ROLE_RANK[minimum]:
            raise PermissionError_(
                f"This action requires the {minimum.value} role or higher"
            )
        return user

    return _guard


RequireViewer = Annotated[User, Depends(require_role(Role.VIEWER))]
RequireAnalyst = Annotated[User, Depends(require_role(Role.ANALYST))]
RequireAdmin = Annotated[User, Depends(require_role(Role.ADMIN))]
