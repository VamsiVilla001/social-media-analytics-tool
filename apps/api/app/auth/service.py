"""Authentication flows: login, refresh-token rotation, logout, password change."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit
from app.core.deps import RequestContext
from app.core.enums import AuditAction
from app.core.errors import AuthenticationError, ValidationError
from app.core.security import (
    JWTError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    token_fingerprint,
    verify_password,
)
from app.models import RefreshToken, User

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def authenticate(
    db: AsyncSession, *, email: str, password: str, context: RequestContext
) -> User:
    normalised = email.strip().lower()
    user = await db.scalar(select(User).where(User.email == normalised))

    # Constant-ish work on both branches so a missing account is not distinguishable
    # by timing from a wrong password.
    valid = verify_password(password, user.password_hash) if user else verify_password(
        password, "$2b$12$" + "x" * 53
    )

    if user is None or not valid:
        await audit.record(
            db,
            action=AuditAction.LOGIN_FAILED,
            user_email=normalised,
            entity_type="user",
            entity_id=user.id if user else None,
            context=context,
        )
        raise AuthenticationError("Incorrect email or password")

    if not user.is_active:
        await audit.record(
            db,
            action=AuditAction.LOGIN_FAILED,
            user=user,
            entity_type="user",
            entity_id=user.id,
            new_value={"reason": "inactive"},
            context=context,
        )
        raise AuthenticationError("This account has been deactivated")

    user.last_login = _now()
    await audit.record(
        db,
        action=AuditAction.LOGIN,
        user=user,
        entity_type="user",
        entity_id=user.id,
        context=context,
    )
    return user


async def issue_tokens(
    db: AsyncSession, user: User, *, context: RequestContext
) -> tuple[str, datetime, str]:
    """Returns (access_token, access_expires_at, refresh_token)."""
    access_token, access_expires = create_access_token(user.id, role=user.role.value)
    refresh_token, jti, refresh_expires = create_refresh_token(user.id)

    db.add(
        RefreshToken(
            user_id=user.id,
            jti=jti,
            token_hash=token_fingerprint(refresh_token),
            expires_at=refresh_expires,
            created_at=_now(),
            ip_address=context.ip_address,
            user_agent=(context.user_agent or "")[:400] or None,
        )
    )
    await db.flush()
    return access_token, access_expires, refresh_token


async def rotate_refresh_token(
    db: AsyncSession, raw_token: str, *, context: RequestContext
) -> tuple[User, str, datetime, str]:
    try:
        payload = decode_token(raw_token, expected_type="refresh")
    except JWTError as exc:
        raise AuthenticationError("Session expired — sign in again") from exc

    jti = payload.get("jti")
    stored = await db.scalar(select(RefreshToken).where(RefreshToken.jti == jti))
    if stored is None or stored.token_hash != token_fingerprint(raw_token):
        raise AuthenticationError("Session expired — sign in again")

    if stored.revoked_at is not None:
        # Replayed token: the family is compromised, revoke everything for this user.
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == stored.user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
        log.warning("refresh token replay detected for user=%s", stored.user_id)
        raise AuthenticationError("Session expired — sign in again")

    if stored.expires_at.replace(tzinfo=timezone.utc) <= _now():
        raise AuthenticationError("Session expired — sign in again")

    user = await db.scalar(select(User).where(User.id == stored.user_id))
    if user is None or not user.is_active:
        raise AuthenticationError("Account is unavailable")

    access_token, access_expires, new_refresh = await issue_tokens(
        db, user, context=context
    )
    stored.revoked_at = _now()
    stored.replaced_by = decode_token(new_refresh, expected_type="refresh")["jti"]
    return user, access_token, access_expires, new_refresh


async def revoke_refresh_token(db: AsyncSession, raw_token: str | None) -> None:
    if not raw_token:
        return
    try:
        payload = decode_token(raw_token, expected_type="refresh")
    except JWTError:
        return
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.jti == payload.get("jti"), RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def change_password(
    db: AsyncSession,
    user: User,
    *,
    current_password: str,
    new_password: str,
    context: RequestContext,
) -> None:
    if not verify_password(current_password, user.password_hash):
        raise AuthenticationError("Current password is incorrect")
    if current_password == new_password:
        raise ValidationError("The new password must differ from the current one")

    user.password_hash = hash_password(new_password)
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    await audit.record(
        db,
        action=AuditAction.USER_UPDATE,
        user=user,
        entity_type="user",
        entity_id=user.id,
        new_value={"password_changed": True},
        context=context,
    )
