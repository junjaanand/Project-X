"""FastAPI dependencies for auth, pooler-safe RLS tenant sessions, and RBAC."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session_factory, set_tenant_context
from app.core.logging import store_id_var
from app.core.security import TokenClaims, decode_access_token
from app.models.foundation import StoreMembership, User

logger = logging.getLogger(__name__)
_bearer_scheme = HTTPBearer(auto_error=False)

ALL_ROLES = ("owner", "manager", "cashier", "captain", "kitchen_chef", "inventory_clerk")


@dataclass(frozen=True)
class StoreContext:
    session: AsyncSession
    user_id: UUID
    store_id: UUID
    role: str
    membership_id: UUID
    device_id: UUID | None
    _post_commit: list[Callable[[], Awaitable[None]]] = field(default_factory=list, repr=False)

    def on_commit(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Schedule an async callback to run strictly after the DB transaction commits."""
        self._post_commit.append(callback)


def get_client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            candidate = forwarded.split(",")[0].strip()
            if candidate:
                return candidate[:64]
    return (request.client.host if request.client else "unknown")[:64]


def _require_session_factory():
    factory = get_session_factory()
    if factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured.",
        )
    return factory


async def get_unscoped_db() -> AsyncIterator[AsyncSession]:
    """Transaction without store context (only for global auth tables: users, refresh_tokens)."""
    factory = _require_session_factory()
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, store_id=None, user_id=None)
            yield session


def get_current_claims(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> TokenClaims:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return decode_access_token(credentials.credentials)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_user_db(
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
) -> AsyncIterator[tuple[AsyncSession, TokenClaims]]:
    """Pre-store transaction bound to current user_id (for /stores and /stores/onboard)."""
    factory = _require_session_factory()
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, store_id=None, user_id=claims.user_id)
            user_active = (
                await session.execute(select(User.is_active).where(User.id == claims.user_id))
            ).scalar_one_or_none()
            if not user_active:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User account is inactive or missing.",
                )
            yield session, claims


async def get_store_context(
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    x_store_id: Annotated[str | None, Header(alias="X-Store-ID")] = None,
) -> AsyncIterator[StoreContext]:
    """Tenant-isolated transaction binding store_id & verifying active RBAC membership."""
    if claims.store_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active store selected in token. Complete onboarding or select a store.",
        )

    if x_store_id:
        try:
            header_store = UUID(x_store_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid X-Store-ID header.",
            ) from exc
        if header_store != claims.store_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Store header does not match active session.",
            )

    factory = _require_session_factory()
    token = store_id_var.set(str(claims.store_id))
    post_commit: list[Callable[[], Awaitable[None]]] = []
    committed = False
    try:
        async with factory() as session:
            async with session.begin():
                await set_tenant_context(session, store_id=claims.store_id, user_id=claims.user_id)
                row = (
                    await session.execute(
                        select(StoreMembership, User.is_active)
                        .join(User, User.id == StoreMembership.user_id)
                        .where(
                            StoreMembership.store_id == claims.store_id,
                            StoreMembership.user_id == claims.user_id,
                            StoreMembership.is_active.is_(True),
                        )
                    )
                ).first()
                if row is None or not row[1]:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Active store membership required.",
                    )
                membership: StoreMembership = row[0]
                yield StoreContext(
                    session=session,
                    user_id=claims.user_id,
                    store_id=claims.store_id,
                    role=membership.role,
                    membership_id=membership.id,
                    device_id=claims.device_id,
                    _post_commit=post_commit,
                )
            committed = True
        if committed and post_commit:
            for callback in post_commit:
                try:
                    await callback()
                except Exception:
                    logger.exception("Post-commit callback failed")
    finally:
        store_id_var.reset(token)


def require_roles(*allowed_roles: str) -> Callable[..., StoreContext]:
    """Dependency factory enforcing store-scoped RBAC roles."""

    async def _guard(ctx: Annotated[StoreContext, Depends(get_store_context)]) -> StoreContext:
        if ctx.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{ctx.role}' is not permitted for this action.",
            )
        return ctx

    return _guard
