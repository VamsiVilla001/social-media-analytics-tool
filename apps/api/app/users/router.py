from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select

from app.audit import service as audit
from app.auth.schemas import UserOut
from app.core.deps import Context, DbSession, RequireAdmin
from app.core.enums import AuditAction, Role
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.pagination import Page, PageParams, page_params
from app.core.security import generate_password, hash_password
from app.models import User

router = APIRouter(prefix="/users", tags=["users"])


class UserCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    email: EmailStr
    role: Role = Role.VIEWER
    password: str | None = Field(default=None, min_length=12, max_length=256)


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    role: Role | None = None
    is_active: bool | None = None


class UserCreated(BaseModel):
    user: UserOut
    generated_password: str | None = None


@router.get("", response_model=Page[UserOut], summary="List users")
async def list_users(
    db: DbSession,
    _: RequireAdmin,
    params: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Query(description="Search name or email")] = None,
    role: Annotated[Role | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
) -> Page[UserOut]:
    filters = []
    if q:
        needle = f"%{q.lower()}%"
        filters.append(
            or_(func.lower(User.name).like(needle), func.lower(User.email).like(needle))
        )
    if role:
        filters.append(User.role == role)
    if is_active is not None:
        filters.append(User.is_active.is_(is_active))

    total = await db.scalar(select(func.count(User.id)).where(*filters)) or 0
    rows = (
        await db.scalars(
            select(User)
            .where(*filters)
            .order_by(User.created_at.desc())
            .limit(params.limit)
            .offset(params.offset)
        )
    ).all()
    return Page.build([UserOut.model_validate(r) for r in rows], total, params)


@router.post(
    "", response_model=UserCreated, status_code=status.HTTP_201_CREATED,
    summary="Create a user",
)
async def create_user(
    payload: UserCreate, db: DbSession, actor: RequireAdmin, context: Context
) -> UserCreated:
    email = payload.email.strip().lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise ConflictError("A user with that email already exists")

    generated: str | None = None
    password = payload.password
    if not password:
        generated = generate_password()
        password = generated

    user = User(
        name=payload.name.strip(),
        email=email,
        role=payload.role,
        password_hash=hash_password(password),
        is_active=True,
    )
    db.add(user)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.USER_CREATE,
        user=actor,
        entity_type="user",
        entity_id=user.id,
        new_value={"email": user.email, "role": user.role.value, "name": user.name},
        context=context,
    )
    await db.commit()
    return UserCreated(user=UserOut.model_validate(user), generated_password=generated)


@router.get("/{user_id}", response_model=UserOut, summary="Get a user")
async def get_user(user_id: str, db: DbSession, _: RequireAdmin) -> UserOut:
    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")
    return UserOut.model_validate(user)


@router.patch("/{user_id}", response_model=UserOut, summary="Update a user")
async def update_user(
    user_id: str,
    payload: UserUpdate,
    db: DbSession,
    actor: RequireAdmin,
    context: Context,
) -> UserOut:
    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")

    before = {"name": user.name, "role": user.role.value, "is_active": user.is_active}

    if payload.is_active is False and user.id == actor.id:
        raise ValidationError("You cannot deactivate your own account")
    if payload.role and payload.role != Role.ADMIN and user.id == actor.id:
        raise ValidationError("You cannot remove your own admin role")

    if payload.name is not None:
        user.name = payload.name.strip()
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active

    after = {"name": user.name, "role": user.role.value, "is_active": user.is_active}
    action = (
        AuditAction.USER_DEACTIVATE
        if payload.is_active is False
        else AuditAction.USER_UPDATE
    )
    await audit.record(
        db,
        action=action,
        user=actor,
        entity_type="user",
        entity_id=user.id,
        previous_value=before,
        new_value=after,
        context=context,
    )
    await db.commit()
    return UserOut.model_validate(user)


@router.post(
    "/{user_id}/reset-password",
    response_model=UserCreated,
    summary="Issue a new password for a user",
)
async def reset_password(
    user_id: str, db: DbSession, actor: RequireAdmin, context: Context
) -> UserCreated:
    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")

    new_password = generate_password()
    user.password_hash = hash_password(new_password)
    await audit.record(
        db,
        action=AuditAction.USER_UPDATE,
        user=actor,
        entity_type="user",
        entity_id=user.id,
        new_value={"password_reset": True},
        context=context,
    )
    await db.commit()
    return UserCreated(
        user=UserOut.model_validate(user), generated_password=new_password
    )
