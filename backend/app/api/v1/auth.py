"""/auth - login, refresh (rotating httpOnly cookie), logout, me, password change."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Response, status

from app.api.deps import CurrentUser, SessionDep, SettingsDep
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.security import (
    InvalidTokenError,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models import User
from app.schemas.auth import LoginRequest, PasswordChange, TokenOut, UserOut
from app.schemas.common import Envelope
from app.services.auth import authenticate

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "refresh_token"
COOKIE_PATH = "/api/v1/auth"


def _issue(response: Response, settings: Settings, user: User) -> TokenOut:
    access, ttl = create_token(
        settings,
        user_id=user.id,
        role=user.role,
        token_type="access",
        token_version=user.token_version,
    )
    refresh, refresh_ttl = create_token(
        settings,
        user_id=user.id,
        role=user.role,
        token_type="refresh",
        token_version=user.token_version,
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=refresh_ttl,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=COOKIE_PATH,
    )
    return TokenOut(access_token=access, expires_in=ttl, user=UserOut.model_validate(user))


@router.post("/login", response_model=Envelope[TokenOut])
async def login(
    body: LoginRequest, response: Response, session: SessionDep, settings: SettingsDep
) -> Envelope[TokenOut]:
    user = await authenticate(session, settings, body.username, body.password)
    return Envelope(data=_issue(response, settings, user))


@router.post("/refresh", response_model=Envelope[TokenOut])
async def refresh(
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> Envelope[TokenOut]:
    if not refresh_token:
        raise ApiError(401, "Missing refresh token")
    try:
        claims = decode_token(settings, refresh_token, "refresh")
    except InvalidTokenError:
        raise ApiError(401, "Invalid refresh token") from None
    user = await session.get(User, claims.user_id)
    if user is None or not user.is_active or user.token_version != claims.token_version:
        raise ApiError(401, "Refresh token revoked")
    return Envelope(data=_issue(response, settings, user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> Response:
    user.token_version += 1  # revoke all refresh tokens of this user
    await session.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        REFRESH_COOKIE,
        path=COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )
    return response


@router.get("/me", response_model=Envelope[UserOut])
async def me(user: CurrentUser) -> Envelope[UserOut]:
    return Envelope(data=UserOut.model_validate(user))


@router.put("/me/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(body: PasswordChange, user: CurrentUser, session: SessionDep) -> Response:
    if not verify_password(user.password_hash, body.current_password):
        raise ApiError(400, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
