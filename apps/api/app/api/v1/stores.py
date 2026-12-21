"""Store onboarding, config inspection, staff management, and RBAC-guarded endpoints."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.deps import (
    StoreContext,
    _require_session_factory,
    get_current_claims,
    get_store_context,
    get_user_db,
    require_roles,
)
from app.core.module_rules import MODULE_MANIFEST
from app.core.security import TokenClaims, create_access_token, hash_password, hash_pin
from app.models.foundation import (
    AuditLog,
    Store,
    StoreConfig,
    StoreMembership,
    User,
)
from app.models.onboarding_seed import FloorTable, InvoiceCounter, TaxSlab, Unit
from app.schemas.auth import (
    CreateStaffRequest,
    StaffMemberResponse,
    StoreMembershipSummary,
    UpdateStaffRequest,
)
from app.schemas.reports import AuditLogEntryOut, ModuleRuleOut
from app.schemas.stores import (
    ActiveStoreDetailsResponse,
    OnboardStoreRequest,
    OnboardStoreResponse,
    SeedDemoSuiteResponse,
    SeededSummary,
    StoreConfigPayload,
    UpdateStoreConfigRequest,
)
from app.services.catalog_demo import seed_demo_catalog
from app.services.demo_suite import seed_demo_store_suite_isolated
from app.services.onboarding import current_indian_financial_year, onboard_store

router = APIRouter(prefix="/stores", tags=["stores"])


async def _fetch_user_store_memberships(
    session: AsyncSession, user_id: UUID
) -> list[StoreMembershipSummary]:
    """Return active store memberships for a user across tenant boundaries."""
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


@router.get("", response_model=list[StoreMembershipSummary])
async def list_my_stores(
    user_db: Annotated[tuple[AsyncSession, TokenClaims], Depends(get_user_db)],
) -> list[StoreMembershipSummary]:
    session, claims = user_db
    return await _fetch_user_store_memberships(session, claims.user_id)


@router.post("/onboard", response_model=OnboardStoreResponse, status_code=status.HTTP_201_CREATED)
async def onboard_new_store(
    req: OnboardStoreRequest,
    user_db: Annotated[tuple[AsyncSession, TokenClaims], Depends(get_user_db)],
) -> OnboardStoreResponse:
    session, claims = user_db
    store, config_payload, device, seeded = await onboard_store(
        session, owner_user_id=claims.user_id, req=req
    )
    access_token, expires_in = create_access_token(
        user_id=claims.user_id,
        store_id=store.id,
        role="owner",
        device_id=device.id,
    )
    return OnboardStoreResponse(
        store_id=store.id,
        store_name=store.name,
        registration_type=store.registration_type,
        device_id=device.id,
        device_code=device.device_code,
        access_token=access_token,
        expires_in=expires_in,
        config=config_payload,
        seeded=seeded,
    )


@router.post(
    "/seed-demo-suite",
    response_model=SeedDemoSuiteResponse,
    status_code=status.HTTP_201_CREATED,
)
async def seed_demo_suite_endpoint(
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
) -> SeedDemoSuiteResponse:
    """Provision the 3-store demo showcase (Kirana, Spice Kitchen, MedPlus) in one click."""
    session_factory = _require_session_factory()
    async with session_factory() as check_session:
        async with check_session.begin():
            await set_tenant_context(check_session, store_id=None, user_id=claims.user_id)
            user_active = (
                await check_session.execute(
                    select(User.is_active).where(User.id == claims.user_id)
                )
            ).scalar_one_or_none()
            if not user_active:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User account is inactive or missing.",
                )

    primary_store, primary_device, summaries = await seed_demo_store_suite_isolated(
        session_factory, owner_user_id=claims.user_id
    )
    access_token, expires_in = create_access_token(
        user_id=claims.user_id,
        store_id=primary_store.id,
        role="owner",
        device_id=primary_device.id,
    )
    async with session_factory() as list_session:
        async with list_session.begin():
            all_stores = await _fetch_user_store_memberships(list_session, claims.user_id)
    return SeedDemoSuiteResponse(
        active_store_id=primary_store.id,
        access_token=access_token,
        expires_in=expires_in,
        stores_seeded=summaries,
        all_stores=[s.model_dump(mode="json") for s in all_stores],
    )


async def _build_active_store_details(
    ctx: StoreContext,
    config_override: StoreConfigPayload | None = None,
) -> ActiveStoreDetailsResponse:
    store = (await ctx.session.execute(select(Store).where(Store.id == ctx.store_id))).scalar_one()
    if config_override is not None:
        config_payload = config_override
    else:
        cfg_row = (
            await ctx.session.execute(
                select(StoreConfig).where(StoreConfig.store_id == ctx.store_id)
            )
        ).scalar_one()
        config_payload = StoreConfigPayload.model_validate(cfg_row.config)

    units_count = (await ctx.session.execute(select(func.count()).select_from(Unit))).scalar_one()
    slabs_count = (
        await ctx.session.execute(select(func.count()).select_from(TaxSlab))
    ).scalar_one()
    counters_count = (
        await ctx.session.execute(select(func.count()).select_from(InvoiceCounter))
    ).scalar_one()
    tables_count = (
        await ctx.session.execute(select(func.count()).select_from(FloorTable))
    ).scalar_one()

    primary_doc_type = (
        "tax_invoice"
        if store.registration_type == "regular"
        else ("bill_of_supply" if store.registration_type == "composition" else "receipt")
    )

    return ActiveStoreDetailsResponse(
        store_id=store.id,
        name=store.name,
        legal_name=store.legal_name,
        registration_type=store.registration_type,
        gstin=store.gstin,
        state_code=store.state_code,
        upi_vpa=store.upi_vpa,
        role=ctx.role,
        device_id=ctx.device_id,
        config=config_payload,
        seeded=SeededSummary(
            units_count=units_count,
            tax_slabs_count=slabs_count,
            invoice_counters_count=counters_count,
            floor_tables_count=tables_count,
            financial_year=current_indian_financial_year(),
            primary_doc_type=primary_doc_type,
        ),
    )


@router.get("/current/module-rules", response_model=list[ModuleRuleOut])
async def list_module_rules(
    _ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> list[ModuleRuleOut]:
    return [
        ModuleRuleOut(
            id=spec.id,
            label=spec.label,
            description=spec.description,
            category=spec.category,
            requires_modules=list(spec.requires_modules),
            conflicts_modules=list(spec.conflicts_modules),
            requires_layouts=list(spec.requires_layouts),
            recommended_presets=list(spec.recommended_presets),
        )
        for spec in MODULE_MANIFEST
    ]


@router.get("/current", response_model=ActiveStoreDetailsResponse)
async def get_current_store(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> ActiveStoreDetailsResponse:
    return await _build_active_store_details(ctx)


@router.patch("/current/config", response_model=ActiveStoreDetailsResponse)
async def update_current_store_config(
    req: UpdateStoreConfigRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> ActiveStoreDetailsResponse:
    cfg_row = (
        await ctx.session.execute(
            select(StoreConfig).where(StoreConfig.store_id == ctx.store_id).with_for_update()
        )
    ).scalar_one()

    cfg_row.config = req.config.model_dump(mode="json")
    cfg_row.schema_version += 1
    cfg_row.updated_at = datetime.now(UTC)

    existing_tables = (
        await ctx.session.execute(select(func.count()).select_from(FloorTable))
    ).scalar_one()
    if req.config.modules.table_kot and existing_tables == 0 and req.seed_tables_if_empty > 0:
        for i in range(1, req.seed_tables_if_empty + 1):
            ctx.session.add(
                FloorTable(
                    store_id=ctx.store_id,
                    zone_name="Main Hall",
                    table_number=f"T{i}",
                    capacity=4,
                    status="available",
                )
            )
    await ctx.session.flush()

    if req.load_demo_catalog:
        await seed_demo_catalog(ctx.session, store_id=ctx.store_id, preset=req.config.store_type)

    ctx.session.add(
        AuditLog(
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            action="store.config_updated",
            entity_type="store_config",
            entity_id=str(ctx.store_id),
            metadata_json={
                "store_type": req.config.store_type,
                "layout": req.config.layout,
                "table_kot": req.config.modules.table_kot,
                "recipe_deduction": req.config.modules.recipe_deduction,
                "service_charge_percent": req.config.billing.service_charge_percent,
            },
        )
    )
    return await _build_active_store_details(ctx, config_override=req.config)


@router.get("/staff", response_model=list[StaffMemberResponse])
async def list_store_staff(
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> list[StaffMemberResponse]:
    now = datetime.now(UTC)
    rows = (
        await ctx.session.execute(
            select(StoreMembership, User)
            .join(User, User.id == StoreMembership.user_id)
            .where(StoreMembership.store_id == ctx.store_id)
            .order_by(StoreMembership.created_at.asc())
        )
    ).all()
    return [
        StaffMemberResponse(
            membership_id=m.id,
            user_id=u.id,
            full_name=u.full_name,
            email=u.email,
            phone=u.phone,
            role=m.role,
            has_pin=bool(m.pin_hash),
            is_locked=bool(m.pin_locked_until and m.pin_locked_until > now),
            is_active=m.is_active,
        )
        for m, u in rows
    ]


@router.post("/staff", response_model=StaffMemberResponse, status_code=status.HTTP_201_CREATED)
async def add_store_staff(
    req: CreateStaffRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner"))],
) -> StaffMemberResponse:
    filters = []
    if req.email:
        filters.append(func.lower(User.email) == req.email.lower())
    if req.phone:
        filters.append(User.phone == req.phone)
    user = (await ctx.session.execute(select(User).where(or_(*filters)))).scalar_one_or_none()
    if user is None:
        user = User(
            full_name=req.full_name.strip(),
            email=req.email,
            phone=req.phone,
            password_hash=hash_password(req.password),
        )
        ctx.session.add(user)
        await ctx.session.flush()

    existing_mem = (
        await ctx.session.execute(
            select(StoreMembership).where(
                StoreMembership.store_id == ctx.store_id,
                StoreMembership.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if existing_mem is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This user is already a member of this store.",
        )

    membership = StoreMembership(
        store_id=ctx.store_id,
        user_id=user.id,
        role=req.role,
        pin_hash=hash_pin(req.pin, user.id) if req.pin else None,
    )
    ctx.session.add(membership)
    await ctx.session.flush()

    ctx.session.add(
        AuditLog(
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            action="store.staff_added",
            entity_type="store_membership",
            entity_id=str(membership.id),
            metadata_json={"role": req.role, "target_user_id": str(user.id)},
        )
    )
    return StaffMemberResponse(
        membership_id=membership.id,
        user_id=user.id,
        full_name=user.full_name,
        email=user.email,
        phone=user.phone,
        role=membership.role,
        has_pin=bool(membership.pin_hash),
        is_locked=False,
        is_active=membership.is_active,
    )


@router.patch("/staff/{membership_id}", response_model=StaffMemberResponse)
async def update_store_staff(
    membership_id: UUID,
    req: UpdateStaffRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner"))],
) -> StaffMemberResponse:
    now = datetime.now(UTC)
    row = (
        await ctx.session.execute(
            select(StoreMembership, User)
            .join(User, User.id == StoreMembership.user_id)
            .where(
                StoreMembership.id == membership_id,
                StoreMembership.store_id == ctx.store_id,
            )
            .with_for_update(of=StoreMembership)
        )
    ).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Staff membership not found in this store.",
        )

    membership: StoreMembership = row[0]
    user: User = row[1]

    losing_owner = membership.role == "owner" and (
        (req.role is not None and req.role != "owner") or req.is_active is False
    )
    if losing_owner:
        active_owner_count = (
            await ctx.session.execute(
                select(func.count())
                .select_from(StoreMembership)
                .where(
                    StoreMembership.store_id == ctx.store_id,
                    StoreMembership.role == "owner",
                    StoreMembership.is_active.is_(True),
                )
            )
        ).scalar_one()
        if active_owner_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="At least one active owner must remain assigned to this store.",
            )

    changed_fields: list[str] = []
    if req.role is not None and req.role != membership.role:
        membership.role = req.role
        changed_fields.append(f"role={req.role}")
    if req.is_active is not None and req.is_active != membership.is_active:
        membership.is_active = req.is_active
        changed_fields.append(f"is_active={req.is_active}")
    if req.pin is not None:
        membership.pin_hash = hash_pin(req.pin, user.id)
        membership.pin_failed_attempts = 0
        membership.pin_locked_until = None
        changed_fields.append("pin_set")
    elif req.unlock_pin:
        membership.pin_failed_attempts = 0
        membership.pin_locked_until = None
        changed_fields.append("pin_unlocked")

    if changed_fields:
        ctx.session.add(
            AuditLog(
                store_id=ctx.store_id,
                actor_user_id=ctx.user_id,
                action="store.staff_updated",
                entity_type="store_membership",
                entity_id=str(membership.id),
                metadata_json={
                    "target_user_id": str(user.id),
                    "target_name": user.full_name,
                    "changes": changed_fields,
                },
            )
        )

    return StaffMemberResponse(
        membership_id=membership.id,
        user_id=user.id,
        full_name=user.full_name,
        email=user.email,
        phone=user.phone,
        role=membership.role,
        has_pin=bool(membership.pin_hash),
        is_locked=bool(membership.pin_locked_until and membership.pin_locked_until > now),
        is_active=membership.is_active,
    )


@router.get("/audit-logs", response_model=list[AuditLogEntryOut])
async def list_audit_logs(
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
    action: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[AuditLogEntryOut]:
    stmt = (
        select(AuditLog, User.full_name)
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .where(AuditLog.store_id == ctx.store_id)
    )
    if action and action.strip():
        stmt = stmt.where(AuditLog.action.ilike(f"%{action.strip()}%"))
    if entity_type and entity_type.strip():
        stmt = stmt.where(AuditLog.entity_type == entity_type.strip())
    rows = (
        await ctx.session.execute(stmt.order_by(AuditLog.created_at.desc()).limit(limit))
    ).all()
    return [
        AuditLogEntryOut(
            id=str(log.id),
            action=log.action,
            entity_type=log.entity_type,
            entity_id=log.entity_id,
            actor_user_id=str(log.actor_user_id) if log.actor_user_id else None,
            actor_name=actor_name,
            metadata=log.metadata_json,
            created_at=log.created_at,
        )
        for log, actor_name in rows
    ]
