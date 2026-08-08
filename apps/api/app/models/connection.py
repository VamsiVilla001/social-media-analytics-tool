"""Stored platform credentials.

The ciphertext never leaves the server: API responses carry status and a masked hint
only. Decryption happens inside the connector layer at collection time.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import ConnectionStatus, Platform
from app.models.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKey
from app.models.user import enum_column


class PlatformConnection(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "platform_connections"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    platform: Mapped[Platform] = mapped_column(
        enum_column(Platform, "connection_platform"), nullable=False, index=True
    )
    # API_KEY (YouTube Data API v3) | ACCESS_TOKEN (Instagram Graph) | OAUTH
    credential_type: Mapped[str] = mapped_column(String(32), nullable=False)
    encrypted_secret: Mapped[str] = mapped_column(Text, nullable=False)
    secret_hint: Mapped[str | None] = mapped_column(String(64))

    # --- OAuth ("platform login") ----------------------------------------
    # `manual` for a pasted key; `google` / `meta` for a signed-in account.
    auth_provider: Mapped[str] = mapped_column(
        String(24), nullable=False, default="manual"
    )
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    account_id: Mapped[str | None] = mapped_column(String(255))
    account_label: Mapped[str | None] = mapped_column(String(255))
    connected_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )
    configuration: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )
    status: Mapped[ConnectionStatus] = mapped_column(
        enum_column(ConnectionStatus, "connection_status"),
        nullable=False,
        default=ConnectionStatus.UNVERIFIED,
        index=True,
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("platform", "name", name="platform_connections_platform_name"),
    )

    @property
    def is_oauth(self) -> bool:
        return self.auth_provider in ("google", "meta")


class OAuthState(UUIDPrimaryKey, Base):
    """Single-use CSRF/PKCE state for an in-flight platform sign-in.

    The provider redirects the browser back with no credentials of ours attached, so
    this row is what proves the callback belongs to an authorisation *we* started, for
    *this* administrator. Rows are consumed on use and expire on their own.
    """

    __tablename__ = "oauth_states"

    state: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    platform: Mapped[Platform] = mapped_column(
        enum_column(Platform, "oauth_state_platform"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    code_verifier: Mapped[str | None] = mapped_column(String(128))
    connection_name: Mapped[str | None] = mapped_column(String(160))
    return_path: Mapped[str] = mapped_column(String(255), nullable=False, default="/connections")
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
