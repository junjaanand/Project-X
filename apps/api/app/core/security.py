"""Argon2 password/PIN hashing, JWT access tokens, and opaque refresh token helpers."""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import get_settings

_password_hasher = PasswordHasher()


@dataclass(frozen=True)
class TokenClaims:
    user_id: UUID
    store_id: UUID | None
    role: str | None
    device_id: UUID | None
    jti: str


def hash_password(plain_password: str) -> str:
    return _password_hasher.hash(plain_password)


def verify_password(password_hash: str, plain_password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def hash_pin(pin: str, user_id: UUID) -> str:
    """Hash a 4-digit staff PIN with Argon2id domain-separated by user_id."""
    return _password_hasher.hash(f"{user_id}:{pin}")


def verify_pin(pin_hash: str, user_id: UUID, pin: str) -> bool:
    try:
        return _password_hasher.verify(pin_hash, f"{user_id}:{pin}")
    except (VerifyMismatchError, InvalidHashError):
        return False


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_refresh_token() -> tuple[str, str]:
    """Return (raw_cookie_token, sha256_db_hash)."""
    raw = secrets.token_urlsafe(48)
    return raw, hash_refresh_token(raw)


def create_access_token(
    *,
    user_id: UUID,
    store_id: UUID | None = None,
    role: str | None = None,
    device_id: UUID | None = None,
) -> tuple[str, int]:
    """Mint a short-lived JWT access token and return (token, expires_in_seconds)."""
    settings = get_settings()
    ttl_seconds = settings.access_token_expire_minutes * 60
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "store_id": str(store_id) if store_id else None,
        "role": role,
        "device_id": str(device_id) if device_id else None,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, ttl_seconds


def decode_access_token(token: str) -> TokenClaims:
    """Validate JWT signature, expiry, and token type."""
    settings = get_settings()
    decoded = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "exp", "type", "jti"]},
    )
    if decoded.get("type") != "access":
        raise jwt.InvalidTokenError("Unexpected token type")
    store_raw = decoded.get("store_id")
    device_raw = decoded.get("device_id")
    return TokenClaims(
        user_id=UUID(decoded["sub"]),
        store_id=UUID(store_raw) if store_raw else None,
        role=decoded.get("role"),
        device_id=UUID(device_raw) if device_raw else None,
        jti=str(decoded["jti"]),
    )
