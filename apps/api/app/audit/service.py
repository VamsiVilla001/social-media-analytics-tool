"""Audit trail. Writing an audit row must never break the action it describes."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import RequestContext
from app.core.enums import AuditAction
from app.models import AuditLog, User

log = logging.getLogger(__name__)

_MAX_VALUE_CHARS = 4000


def _sanitise(value: Any) -> Any:
    """Strip secrets and cap size before persisting a diff."""
    if value is None:
        return None
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if any(
                marker in key.lower()
                for marker in ("secret", "token", "password", "api_key", "credential")
            ):
                cleaned[key] = "***"
            else:
                cleaned[key] = _sanitise(item)
        return cleaned
    if isinstance(value, list):
        return [_sanitise(v) for v in value[:50]]
    if isinstance(value, str) and len(value) > _MAX_VALUE_CHARS:
        return value[:_MAX_VALUE_CHARS] + "…"
    return value


async def record(
    db: AsyncSession,
    *,
    action: AuditAction | str,
    user: User | None = None,
    user_email: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    previous_value: Any = None,
    new_value: Any = None,
    context: RequestContext | None = None,
) -> None:
    try:
        entry = AuditLog(
            user_id=user.id if user else None,
            user_email=user.email if user else user_email,
            action=str(action),
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            previous_value=_sanitise(previous_value),
            new_value=_sanitise(new_value),
            ip_address=context.ip_address if context else None,
            user_agent=(context.user_agent[:400] if context and context.user_agent else None),
        )
        db.add(entry)
        await db.flush()
    except Exception:  # pragma: no cover - auditing is never load-bearing
        log.exception("failed to write audit log for action=%s", action)
