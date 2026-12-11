"""Password hashing (argon2id) and JWT issuing/verification for local dashboard accounts."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings

_hasher = PasswordHasher()  # argon2id with library defaults (RFC 9106 low-memory profile)
_ALGORITHM = "HS256"
MIN_PASSWORD_LENGTH = 12

TokenType = Literal["access", "refresh"]


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


# A real hash used to equalise timing when the username does not exist.
DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")


@dataclass(frozen=True)
class TokenClaims:
    user_id: int
    role: str
    token_type: TokenType
    token_version: int


class InvalidTokenError(Exception):
    pass


def check_jwt_secret(settings: Settings) -> None:
    """Fail fast at API startup instead of returning 500 on the first login."""
    _secret(settings)


def _secret(settings: Settings) -> str:
    secret = settings.jwt_secret.get_secret_value()
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET must be set and at least 32 characters long")
    return secret


def create_token(
    settings: Settings, *, user_id: int, role: str, token_type: TokenType, token_version: int
) -> tuple[str, int]:
    """Return (encoded_token, ttl_seconds)."""
    if token_type == "access":
        ttl = timedelta(minutes=settings.jwt_access_ttl_min)
    else:
        ttl = timedelta(days=settings.jwt_refresh_ttl_days)
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "role": role,
        "typ": token_type,
        "ver": token_version,
        "iat": now,
        "exp": now + ttl,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, _secret(settings), algorithm=_ALGORITHM), int(ttl.total_seconds())


def decode_token(settings: Settings, token: str, expected_type: TokenType) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            _secret(settings),
            algorithms=[_ALGORITHM],
            options={"require": ["exp", "iat", "sub", "typ"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError(str(exc)) from exc
    if payload.get("typ") != expected_type:
        raise InvalidTokenError("wrong token type")
    try:
        return TokenClaims(
            user_id=int(payload["sub"]),
            role=str(payload.get("role", "viewer")),
            token_type=expected_type,
            token_version=int(payload.get("ver", 0)),
        )
    except (TypeError, ValueError) as exc:
        raise InvalidTokenError("malformed claims") from exc
