"""Local account authentication and admin seeding."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ApiError
from app.core.security import (
    DUMMY_HASH,
    MIN_PASSWORD_LENGTH,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.models import User

logger = logging.getLogger(__name__)


async def authenticate(
    session: AsyncSession, settings: Settings, username: str, password: str
) -> User:
    now = datetime.now(UTC)
    user = (
        await session.execute(select(User).where(User.username == username.strip().lower()))
    ).scalar_one_or_none()
    if user is None:
        verify_password(DUMMY_HASH, password)  # equalise timing
        raise ApiError(401, "Invalid username or password")
    if user.locked_until and user.locked_until > now:
        raise ApiError(
            423,
            "Account temporarily locked due to repeated failures",
            details={"locked_until": user.locked_until.isoformat()},
        )
    if not user.is_active or not verify_password(user.password_hash, password):
        if user.is_active:
            user.failed_login_count += 1
            if user.failed_login_count >= settings.login_max_failures:
                user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
                user.failed_login_count = 0
                logger.warning("Account locked", extra={"user_id": user.id})
            await session.commit()
        raise ApiError(401, "Invalid username or password")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    await session.commit()
    return user


async def seed_admin(session: AsyncSession, settings: Settings) -> bool:
    """Create the initial admin only when no users exist. Returns True if created."""
    count = (await session.execute(select(func.count()).select_from(User))).scalar_one()
    if count:
        return False
    password = settings.admin_password.get_secret_value()
    if len(password) < MIN_PASSWORD_LENGTH:
        logger.error(
            "No users exist and ADMIN_PASSWORD is missing or shorter than %d chars; "
            "initial admin NOT created",
            MIN_PASSWORD_LENGTH,
        )
        return False
    session.add(
        User(
            username=settings.admin_username.strip().lower(),
            password_hash=hash_password(password),
            role="admin",
        )
    )
    await session.commit()
    logger.info("Initial admin account created", extra={"username": settings.admin_username})
    return True
