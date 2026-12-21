"""Authentication, rotating refresh cookies, RBAC store selection, and hardened Staff PIN API."""

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.deps import (
    StoreContext,
    get_client_ip,
    get_store_context,
    get_unscoped_db,
    get_user_db,
    require_roles,
)
from app.core.rate_limit import enforce_rate_limit
from app.core.security import (
    TokenClaims,
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_pin,
    hash_refresh_token,
    verify_password,
    verify_pin,
)
from app.models.foundation import (
    AuditLog,
    Device,
    RefreshToken,
    Store,
    StoreMembership,
    User,
)
from app.schemas.auth import (
    AuthTokenResponse,
    LoginRequest,
    PinContextResponse,
    PinStaffOption,
    PinSwitchRequest,
    RegisterRequest,
    SelectStoreRequest,
    SetStaffPinRequest,
    StoreMembershipSummary,
    UserSummary,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_refresh_cookie(response: Response, raw_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.is_cookie_secure,
        samesite=settings.cookie_samesite,
        path="/api/v1/auth",
        max_age=settings.refresh_token_expire_days * 86400,
    )


def _clear_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path="/api/v1/auth",
        httponly=True,
        secure=settings.is_cookie_secure,
        samesite=settings.cookie_samesite,
    )


async def _load_user_stores(session: AsyncSession, user_id: UUID) -> list[StoreMembershipSummary]:
    await set_tenant_context(session, store_id=None, user_id=user_id)
    rows = (
        await session.execute(
            select(Store, StoreMembership.role)
            .join(StoreMembership, StoreMembership.store_id == Store.id)
            .where(StoreMembership.user_id == user_id, StoreMembership.is_active.is_(True))
            .order_by(Store.created_at.asc())
        )
    ).all()
    return [
        StoreMembershipSummary(
            store_id=store.id,
            store_name=store.name,
            registration_type=store.registration_type,
            role=role,
        )
        for store, role in rows
    ]


async def _resolve_store_device(
    session: AsyncSession,
    *,
    store_id: UUID,
    user_id: UUID,
    device_code: str | None = None,
) -> Device | None:
    await set_tenant_context(session, store_id=store_id, user_id=user_id)
    query = select(Device).where(Device.store_id == store_id, Device.is_active.is_(True))
    if device_code:
        device = (
            await session.execute(query.where(Device.device_code == device_code))
        ).scalar_one_or_none()
        if device is not None:
            return device
    return (await session.execute(query.order_by(Device.created_at.asc()))).scalars().first()


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    req: RegisterRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_unscoped_db)],
) -> AuthTokenResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    enforce_rate_limit(
        f"register_ip:{ip}",
        limit=settings.register_rate_limit_max,
        window_seconds=settings.rate_limit_window_seconds,
    )
    filters = []
    if req.email:
        filters.append(func.lower(User.email) == req.email.lower())
    if req.phone:
        filters.append(User.phone == req.phone)
    existing = (await session.execute(select(User).where(or_(*filters)))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email or phone already exists.",
        )

    user = User(
        full_name=req.full_name.strip(),
        email=req.email,
        phone=req.phone,
        password_hash=hash_password(req.password),
    )
    session.add(user)
    await session.flush()

    raw_refresh, refresh_hash = generate_refresh_token()
    settings = get_settings()
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            device_name=req.device_name,
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    _set_refresh_cookie(response, raw_refresh)

    access_token, expires_in = create_access_token(user_id=user.id)
    return AuthTokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserSummary(id=user.id, full_name=user.full_name, email=user.email, phone=user.phone),
        stores=[],
    )


@router.post("/login", response_model=AuthTokenResponse)
async def login(
    req: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_unscoped_db)],
) -> AuthTokenResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    ident = req.identifier.strip()
    ident_key = ident.lower()

    enforce_rate_limit(
        f"login_ip:{ip}",
        limit=settings.login_rate_limit_max,
        window_seconds=settings.rate_limit_window_seconds,
    )
    enforce_rate_limit(
        f"login_id:{ident_key}",
        limit=settings.login_rate_limit_max,
        window_seconds=settings.rate_limit_window_seconds,
    )

    user = (
        await session.execute(
            select(User).where(or_(func.lower(User.email) == ident_key, User.phone == ident))
        )
    ).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(user.password_hash, req.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    stores = await _load_user_stores(session, user.id)
    active_store_id: UUID | None = None
    active_role: str | None = None
    active_device_id: UUID | None = None

    if req.store_id is not None:
        match = next((s for s in stores if s.store_id == req.store_id), None)
        if match is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not belong to the requested store.",
            )
        active_store_id = match.store_id
        active_role = match.role
    elif stores:
        active_store_id = stores[0].store_id
        active_role = stores[0].role

    if active_store_id is not None:
        device = await _resolve_store_device(
            session,
            store_id=active_store_id,
            user_id=user.id,
            device_code=req.device_code,
        )
        active_device_id = device.id if device else None

    raw_refresh, refresh_hash = generate_refresh_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            device_name=req.device_name,
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    _set_refresh_cookie(response, raw_refresh)

    access_token, expires_in = create_access_token(
        user_id=user.id,
        store_id=active_store_id,
        role=active_role,
        device_id=active_device_id,
    )
    return AuthTokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserSummary(id=user.id, full_name=user.full_name, email=user.email, phone=user.phone),
        active_store_id=active_store_id,
        active_role=active_role,
        active_device_id=active_device_id,
        stores=stores,
    )


@router.post("/refresh", response_model=AuthTokenResponse)
async def refresh_session(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_unscoped_db)],
    store_id: UUID | None = None,
    px_refresh_token: Annotated[str | None, Cookie()] = None,
) -> AuthTokenResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    enforce_rate_limit(
        f"refresh_ip:{ip}",
        limit=settings.refresh_rate_limit_max,
        window_seconds=settings.rate_limit_window_seconds,
    )
    if not px_refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token.",
        )

    token_hash = hash_refresh_token(px_refresh_token)
    token_row = (
        await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        )
    ).scalar_one_or_none()

    if token_row is None:
        _clear_refresh_cookie(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
        )

    now = datetime.now(UTC)
    if token_row.revoked_at is not None:
        # Reuse detected: revoke all active sessions for this user, then persist & reject.
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == token_row.user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        res = JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Refresh token reuse detected. Please log in again."},
        )
        _clear_refresh_cookie(res)
        return res  # type: ignore[return-value]

    if token_row.expires_at <= now:
        _clear_refresh_cookie(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token expired.",
        )

    user = (
        await session.execute(select(User).where(User.id == token_row.user_id))
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive.")

    token_row.revoked_at = now
    raw_refresh, new_hash = generate_refresh_token()
    settings = get_settings()
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=new_hash,
            device_name=token_row.device_name,
            expires_at=now + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    _set_refresh_cookie(response, raw_refresh)

    stores = await _load_user_stores(session, user.id)
    active_store_id: UUID | None = None
    active_role: str | None = None
    active_device_id: UUID | None = None

    if store_id is not None:
        match = next((s for s in stores if s.store_id == store_id), None)
        if match:
            active_store_id = match.store_id
            active_role = match.role
    elif stores:
        active_store_id = stores[0].store_id
        active_role = stores[0].role

    if active_store_id is not None:
        device = await _resolve_store_device(session, store_id=active_store_id, user_id=user.id)
        active_device_id = device.id if device else None

    access_token, expires_in = create_access_token(
        user_id=user.id,
        store_id=active_store_id,
        role=active_role,
        device_id=active_device_id,
    )
    return AuthTokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserSummary(id=user.id, full_name=user.full_name, email=user.email, phone=user.phone),
        active_store_id=active_store_id,
        active_role=active_role,
        active_device_id=active_device_id,
        stores=stores,
    )


@router.post("/logout")
async def logout(
    response: Response,
    session: Annotated[AsyncSession, Depends(get_unscoped_db)],
    px_refresh_token: Annotated[str | None, Cookie()] = None,
) -> dict[str, str]:
    if px_refresh_token:
        token_hash = hash_refresh_token(px_refresh_token)
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.token_hash == token_hash, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
    _clear_refresh_cookie(response)
    return {"status": "logged_out"}


@router.post("/select-store", response_model=AuthTokenResponse)
async def select_store(
    req: SelectStoreRequest,
    user_db: Annotated[tuple[AsyncSession, TokenClaims], Depends(get_user_db)],
) -> AuthTokenResponse:
    session, claims = user_db
    user = (await session.execute(select(User).where(User.id == claims.user_id))).scalar_one()
    stores = await _load_user_stores(session, claims.user_id)
    match = next((s for s in stores if s.store_id == req.store_id), None)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Store access denied.",
        )
    device = await _resolve_store_device(
        session, store_id=match.store_id, user_id=claims.user_id, device_code=req.device_code
    )
    access_token, expires_in = create_access_token(
        user_id=claims.user_id,
        store_id=match.store_id,
        role=match.role,
        device_id=device.id if device else None,
    )
    return AuthTokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserSummary(id=user.id, full_name=user.full_name, email=user.email, phone=user.phone),
        active_store_id=match.store_id,
        active_role=match.role,
        active_device_id=device.id if device else None,
        stores=stores,
    )


@router.get("/pin-staff", response_model=PinContextResponse)
async def get_pin_switch_context(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> PinContextResponse:
    now = datetime.now(UTC)
    rows = (
        await ctx.session.execute(
            select(StoreMembership, User)
            .join(User, User.id == StoreMembership.user_id)
            .where(
                StoreMembership.store_id == ctx.store_id,
                StoreMembership.is_active.is_(True),
                User.is_active.is_(True),
            )
            .order_by(User.full_name.asc())
        )
    ).all()
    current_name = "Staff"
    options: list[PinStaffOption] = []
    for membership, user in rows:
        if user.id == ctx.user_id:
            current_name = user.full_name
        options.append(
            PinStaffOption(
                membership_id=membership.id,
                user_id=user.id,
                full_name=user.full_name,
                role=membership.role,
                has_pin=bool(membership.pin_hash),
                is_locked=bool(membership.pin_locked_until and membership.pin_locked_until > now),
            )
        )
    return PinContextResponse(
        current_user_id=ctx.user_id,
        current_user_name=current_name,
        current_role=ctx.role,
        device_id=ctx.device_id,
        staff=options,
    )


@router.post("/staff-pin")
async def set_staff_pin(
    req: SetStaffPinRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> dict[str, str]:
    target = (
        await ctx.session.execute(
            select(StoreMembership).where(
                StoreMembership.id == req.membership_id,
                StoreMembership.store_id == ctx.store_id,
                StoreMembership.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Staff membership not found in this store.",
        )
    if target.role == "owner" and ctx.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an owner can set or reset an owner PIN.",
        )

    target.pin_hash = hash_pin(req.pin, target.user_id)
    target.pin_failed_attempts = 0
    target.pin_locked_until = None
    ctx.session.add(
        AuditLog(
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            action="auth.pin_configured",
            entity_type="store_membership",
            entity_id=str(target.id),
            metadata_json={"target_user_id": str(target.user_id), "role": target.role},
        )
    )
    return {"status": "pin_updated"}


@router.post("/pin-switch", response_model=AuthTokenResponse)
async def pin_switch(
    req: PinSwitchRequest,
    request: Request,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> AuthTokenResponse | JSONResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    device_id = req.device_id or ctx.device_id
    if device_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="PIN switch requires a registered counter device.",
        )

    enforce_rate_limit(
        f"pin_ip:{ip}",
        limit=settings.pin_rate_limit_max,
        window_seconds=settings.rate_limit_window_seconds,
    )
    enforce_rate_limit(
        f"pin_dev:{device_id}",
        limit=settings.pin_rate_limit_max,
        window_seconds=settings.rate_limit_window_seconds,
    )

    device = (
        await ctx.session.execute(
            select(Device).where(
                Device.id == device_id,
                Device.store_id == ctx.store_id,
                Device.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if device is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Device is not registered or active for this store.",
        )

    target_row = (
        await ctx.session.execute(
            select(StoreMembership, User)
            .join(User, User.id == StoreMembership.user_id)
            .where(
                StoreMembership.id == req.membership_id,
                StoreMembership.store_id == ctx.store_id,
                StoreMembership.is_active.is_(True),
                User.is_active.is_(True),
            )
            .with_for_update(of=StoreMembership)
        )
    ).first()
    if target_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active staff member not found.",
        )

    target_membership: StoreMembership = target_row[0]
    target_user: User = target_row[1]
    now = datetime.now(UTC)

    if target_membership.pin_locked_until and target_membership.pin_locked_until > now:
        wait_seconds = max(1, int((target_membership.pin_locked_until - now).total_seconds()))
        return JSONResponse(
            status_code=status.HTTP_423_LOCKED,
            content={"detail": f"Staff PIN is locked. Retry in {wait_seconds} seconds."},
            headers={"Retry-After": str(wait_seconds)},
        )

    if not target_membership.pin_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PIN is not set for this staff member.",
        )

    if not verify_pin(target_membership.pin_hash, target_user.id, req.pin):
        attempts = target_membership.pin_failed_attempts + 1
        target_membership.pin_failed_attempts = attempts
        if attempts >= 5:
            lock_seconds = min(3600, 60 * (2 ** (attempts - 5)))
            target_membership.pin_locked_until = now + timedelta(seconds=lock_seconds)
            ctx.session.add(
                AuditLog(
                    store_id=ctx.store_id,
                    actor_user_id=ctx.user_id,
                    action="auth.pin_locked",
                    entity_type="store_membership",
                    entity_id=str(target_membership.id),
                    metadata_json={
                        "device_id": str(device.id),
                        "attempts": attempts,
                        "lock_seconds": lock_seconds,
                    },
                )
            )
            # Return JSONResponse (no exception) so lockout & audit log commit cleanly!
            return JSONResponse(
                status_code=status.HTTP_423_LOCKED,
                content={
                    "detail": (
                        f"PIN locked after {attempts} failed attempts. Retry in {lock_seconds}s."
                    )
                },
                headers={"Retry-After": str(lock_seconds)},
            )

        ctx.session.add(
            AuditLog(
                store_id=ctx.store_id,
                actor_user_id=ctx.user_id,
                action="auth.pin_failed",
                entity_type="store_membership",
                entity_id=str(target_membership.id),
                metadata_json={"device_id": str(device.id), "attempts": attempts},
            )
        )
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Invalid 4-digit PIN."},
        )

    target_membership.pin_failed_attempts = 0
    target_membership.pin_locked_until = None
    ctx.session.add(
        AuditLog(
            store_id=ctx.store_id,
            actor_user_id=target_user.id,
            action="auth.pin_switched",
            entity_type="store_membership",
            entity_id=str(target_membership.id),
            metadata_json={"device_id": str(device.id), "from_user_id": str(ctx.user_id)},
        )
    )

    access_token, expires_in = create_access_token(
        user_id=target_user.id,
        store_id=ctx.store_id,
        role=target_membership.role,
        device_id=device.id,
    )
    return AuthTokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserSummary(
            id=target_user.id,
            full_name=target_user.full_name,
            email=target_user.email,
            phone=target_user.phone,
        ),
        active_store_id=ctx.store_id,
        active_role=target_membership.role,
        active_device_id=device.id,
        stores=[],
    )
