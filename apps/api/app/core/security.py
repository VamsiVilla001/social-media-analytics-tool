"""Password hashing and JWT issuing/verification."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import bcrypt
from jose import JWTError, jwt

from app.core.config import settings

TokenType = Literal["access", "refresh"]
_BCRYPT_ROUNDS = 12
_MAX_BCRYPT_BYTES = 72


def _prehash(password: str) -> bytes:
    """bcrypt silently truncates at 72 bytes; pre-hash so long passwords stay strong."""
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return digest.hex().encode("ascii")[:_MAX_BCRYPT_BYTES]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_prehash(password), bcrypt.gensalt(_BCRYPT_ROUNDS)).decode()


def verify_password(password: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(_prehash(password), hashed.encode())
    except (ValueError, TypeError):
        return False


def _encode(
    subject: str, token_type: TokenType, ttl: timedelta, extra: dict[str, Any] | None
) -> tuple[str, str, datetime]:
    now = datetime.now(timezone.utc)
    expires = now + ttl
    jti = uuid.uuid4().hex
    payload: dict[str, Any] = {
        "sub": subject,
        "typ": token_type,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
        "iss": "tesseract-si",
    }
    if extra:
        payload.update(extra)
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    return token, jti, expires


def create_access_token(
    subject: str, *, role: str, extra: dict[str, Any] | None = None
) -> tuple[str, datetime]:
    payload = {"role": role, **(extra or {})}
    token, _, expires = _encode(
        subject, "access", timedelta(minutes=settings.access_token_ttl_minutes), payload
    )
    return token, expires


def create_refresh_token(subject: str) -> tuple[str, str, datetime]:
    """Returns (token, jti, expires_at). The jti is persisted so it can be revoked."""
    return _encode(
        subject, "refresh", timedelta(days=settings.refresh_token_ttl_days), None
    )


def decode_token(token: str, *, expected_type: TokenType) -> dict[str, Any]:
    """Raises JWTError on anything invalid, expired or of the wrong type."""
    payload = jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.jwt_algorithm],
        issuer="tesseract-si",
    )
    if payload.get("typ") != expected_type:
        raise JWTError(f"expected {expected_type} token")
    return payload


def token_fingerprint(token: str) -> str:
    """Refresh tokens are stored as a digest, never in the clear."""
    return hashlib.sha256(token.encode()).hexdigest()


def generate_password(length: int = 20) -> str:
    return secrets.token_urlsafe(length)[:length]


__all__ = [
    "JWTError",
    "create_access_token",
    "create_refresh_token",
    "decode_token",
    "generate_password",
    "hash_password",
    "token_fingerprint",
    "verify_password",
]
