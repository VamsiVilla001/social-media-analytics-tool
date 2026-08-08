from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.audit.schemas import AuditLogOut
from app.core.deps import DbSession, RequireAdmin
from app.core.pagination import Page, PageParams, page_params
from app.models import AuditLog

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", response_model=Page[AuditLogOut], summary="List audit log entries")
async def list_audit_logs(
    db: DbSession,
    _: RequireAdmin,
    params: Annotated[PageParams, Depends(page_params)],
    action: Annotated[str | None, Query()] = None,
    entity_type: Annotated[str | None, Query()] = None,
    entity_id: Annotated[str | None, Query()] = None,
    user_id: Annotated[str | None, Query()] = None,
    start: Annotated[datetime | None, Query()] = None,
    end: Annotated[datetime | None, Query()] = None,
) -> Page[AuditLogOut]:
    filters = []
    if action:
        filters.append(AuditLog.action == action)
    if entity_type:
        filters.append(AuditLog.entity_type == entity_type)
    if entity_id:
        filters.append(AuditLog.entity_id == entity_id)
    if user_id:
        filters.append(AuditLog.user_id == user_id)
    if start:
        filters.append(AuditLog.timestamp >= start)
    if end:
        filters.append(AuditLog.timestamp <= end)

    total = await db.scalar(select(func.count(AuditLog.id)).where(*filters)) or 0
    rows = (
        await db.scalars(
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.timestamp.desc())
            .limit(params.limit)
            .offset(params.offset)
        )
    ).all()
    return Page.build([AuditLogOut.model_validate(r) for r in rows], total, params)


@router.get("/actions", response_model=list[str], summary="Distinct recorded actions")
async def list_actions(db: DbSession, _: RequireAdmin) -> list[str]:
    rows = await db.scalars(select(AuditLog.action).distinct().order_by(AuditLog.action))
    return list(rows.all())
