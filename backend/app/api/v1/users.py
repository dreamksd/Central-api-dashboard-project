"""/users - local dashboard accounts (admin only). Never touches HPE Central."""

from __future__ import annotations

from fastapi import APIRouter, Response, status
from sqlalchemy import func, select

from app.api.deps import AdminUser, SessionDep
from app.core.errors import ApiError
from app.core.security import hash_password
from app.models import User
from app.schemas.auth import UserCreate, UserOut, UserUpdate
from app.schemas.common import Envelope, Meta

router = APIRouter(prefix="/users", tags=["users"])


async def _get(session: SessionDep, user_id: int) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise ApiError(404, "User not found")
    return user


async def _active_admins(session: SessionDep) -> int:
    return (
        await session.execute(
            select(func.count()).select_from(User).where(User.role == "admin", User.is_active)
        )
    ).scalar_one()


@router.get("", response_model=Envelope[list[UserOut]])
async def list_users(_: AdminUser, session: SessionDep) -> Envelope[list[UserOut]]:
    users = (await session.execute(select(User).order_by(User.username))).scalars().all()
    return Envelope(data=[UserOut.model_validate(u) for u in users], meta=Meta(total=len(users)))


@router.post("", response_model=Envelope[UserOut], status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, _: AdminUser, session: SessionDep) -> Envelope[UserOut]:
    exists = (
        await session.execute(select(User.id).where(User.username == body.username))
    ).scalar_one_or_none()
    if exists:
        raise ApiError(409, "Username already exists")
    user = User(
        username=body.username,
        password_hash=hash_password(body.password),
        role=body.role,
        is_active=True,
        failed_login_count=0,
        token_version=0,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return Envelope(data=UserOut.model_validate(user))


@router.patch("/{user_id}", response_model=Envelope[UserOut])
async def update_user(
    user_id: int, body: UserUpdate, admin: AdminUser, session: SessionDep
) -> Envelope[UserOut]:
    user = await _get(session, user_id)
    demoting = (body.role == "viewer" or body.is_active is False) and user.role == "admin"
    if demoting and await _active_admins(session) <= 1:
        raise ApiError(400, "Cannot demote or deactivate the last active admin")
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
        if not body.is_active:
            user.token_version += 1
    if body.password is not None:
        user.password_hash = hash_password(body.password)
        user.token_version += 1
        user.failed_login_count = 0
        user.locked_until = None
    await session.commit()
    await session.refresh(user)
    return Envelope(data=UserOut.model_validate(user))


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: int, admin: AdminUser, session: SessionDep) -> Response:
    user = await _get(session, user_id)
    if user.id == admin.id:
        raise ApiError(400, "You cannot delete your own account")
    if user.role == "admin" and user.is_active and await _active_admins(session) <= 1:
        raise ApiError(400, "Cannot delete the last active admin")
    await session.delete(user)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
