from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from app.audit import service as audit
from app.auth import service
from app.auth.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    TokenResponse,
    UserOut,
)
from app.core.config import settings
from app.core.deps import Context, CurrentUser, DbSession
from app.core.enums import AuditAction

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=token,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
        max_age=settings.refresh_token_ttl_days * 24 * 3600,
        path=f"{settings.api_prefix}/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name, path=f"{settings.api_prefix}/auth"
    )


@router.post("/login", response_model=TokenResponse, summary="Sign in")
async def login(
    payload: LoginRequest, response: Response, db: DbSession, context: Context
) -> TokenResponse:
    user = await service.authenticate(
        db, email=payload.email, password=payload.password, context=context
    )
    access_token, expires_at, refresh_token = await service.issue_tokens(
        db, user, context=context
    )
    await db.commit()
    _set_refresh_cookie(response, refresh_token)
    return TokenResponse(
        access_token=access_token,
        expires_at=expires_at,
        user=UserOut.model_validate(user),
    )


@router.post("/refresh", response_model=TokenResponse, summary="Rotate the session")
async def refresh(
    request: Request, response: Response, db: DbSession, context: Context
) -> TokenResponse:
    raw = request.cookies.get(settings.refresh_cookie_name)
    if not raw:
        from app.core.errors import AuthenticationError

        raise AuthenticationError("No active session")

    user, access_token, expires_at, new_refresh = await service.rotate_refresh_token(
        db, raw, context=context
    )
    await db.commit()
    _set_refresh_cookie(response, new_refresh)
    return TokenResponse(
        access_token=access_token,
        expires_at=expires_at,
        user=UserOut.model_validate(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out")
async def logout(
    request: Request, response: Response, db: DbSession, user: CurrentUser, context: Context
) -> Response:
    await service.revoke_refresh_token(db, request.cookies.get(settings.refresh_cookie_name))
    await audit.record(
        db,
        action=AuditAction.LOGOUT,
        user=user,
        entity_type="user",
        entity_id=user.id,
        context=context,
    )
    await db.commit()
    _clear_refresh_cookie(response)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut, summary="Current user")
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post(
    "/password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change your own password",
)
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    db: DbSession,
    user: CurrentUser,
    context: Context,
) -> Response:
    await service.change_password(
        db,
        user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        context=context,
    )
    await db.commit()
    _clear_refresh_cookie(response)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
