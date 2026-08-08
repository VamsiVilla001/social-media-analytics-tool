from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str | None
    user_email: str | None
    action: str
    entity_type: str | None
    entity_id: str | None
    previous_value: dict[str, Any] | None
    new_value: dict[str, Any] | None
    ip_address: str | None
    timestamp: datetime
