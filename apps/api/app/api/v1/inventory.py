"""Inventory ledger, balance inspection, adjustments, and stock reconciliation endpoints."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.core.deps import StoreContext, get_store_context, require_roles
from app.engine.inventory_ledger import reconcile_stock, record_movement
from app.engine.outbox import dispatch_store_outbox
from app.models.catalog import Product
from app.models.foundation import AuditLog
from app.models.inventory_orders import Batch, StockBalance, StockLedger
from app.models.onboarding_seed import Unit
from app.schemas.inventory_orders import (
    BatchOut,
    DriftItemOut,
    ReconcileReportOut,
    StockAdjustmentRequest,
    StockBalanceOut,
    StockLedgerOut,
)

router = APIRouter(prefix="/inventory", tags=["inventory"])


@router.get("/balances", response_model=list[StockBalanceOut])
async def list_stock_balances(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    low_stock_only: bool = Query(default=False),
) -> list[StockBalanceOut]:
    units = {u.id: u for u in (await ctx.session.execute(select(Unit))).scalars().all()}
    rows = (
        await ctx.session.execute(
            select(Product, StockBalance)
            .outerjoin(StockBalance, StockBalance.product_id == Product.id)
            .where(Product.is_active.is_(True), Product.track_inventory.is_(True))
            .order_by(Product.name.asc())
        )
    ).all()
    out: list[StockBalanceOut] = []
    for prod, bal in rows:
        qty = bal.qty_on_hand_base if bal else Decimal("0.0000")
        avg_cost = bal.avg_cost if bal else prod.purchase_price
        updated_at = bal.updated_at if bal else prod.updated_at
        is_low = qty <= prod.low_stock_threshold
        if low_stock_only and not is_low:
            continue
        out.append(
            StockBalanceOut(
                product_id=prod.id,
                product_name=prod.name,
                sku=prod.sku,
                base_unit_code=units[prod.base_unit_id].code,
                qty_on_hand_base=qty,
                avg_cost=avg_cost,
                low_stock_threshold=prod.low_stock_threshold,
                is_low_stock=is_low,
                updated_at=updated_at,
            )
        )
    return out


@router.get("/batches", response_model=list[BatchOut])
async def list_batches(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    product_id: Annotated[UUID | None, Query()] = None,
    expiring_within_days: Annotated[int | None, Query(ge=0, le=365)] = None,
    include_empty: Annotated[bool, Query()] = False,
    include_expired: Annotated[bool, Query()] = True,
) -> list[BatchOut]:
    today = datetime.now(UTC).date()
    units = {u.id: u.code for u in (await ctx.session.execute(select(Unit))).scalars().all()}
    stmt = (
        select(Batch, Product)
        .join(Product, Product.id == Batch.product_id)
        .where(Product.is_active.is_(True))
    )
    if product_id is not None:
        stmt = stmt.where(Batch.product_id == product_id)
    if not include_empty:
        stmt = stmt.where(Batch.qty_remaining_base > Decimal("0.0000"))
    if not include_expired:
        stmt = stmt.where((Batch.expiry_date.is_(None)) | (Batch.expiry_date >= today))
    if expiring_within_days is not None:
        cutoff = today + timedelta(days=expiring_within_days)
        stmt = stmt.where(Batch.expiry_date.is_not(None), Batch.expiry_date <= cutoff)

    rows = (
        await ctx.session.execute(
            stmt.order_by(Batch.expiry_date.asc().nulls_last(), Batch.created_at.asc())
        )
    ).all()

    out: list[BatchOut] = []
    for batch, prod in rows:
        days_left = (batch.expiry_date - today).days if batch.expiry_date is not None else None
        is_exp = days_left is not None and days_left < 0
        is_soon = days_left is not None and 0 <= days_left <= 30
        out.append(
            BatchOut(
                id=batch.id,
                product_id=prod.id,
                product_name=prod.name,
                sku=prod.sku,
                salt_composition=prod.salt_composition,
                drug_schedule=prod.drug_schedule,
                batch_number=batch.batch_number,
                expiry_date=batch.expiry_date,
                purchase_price=batch.purchase_price,
                mrp=batch.mrp,
                qty_remaining_base=batch.qty_remaining_base,
                base_unit_code=units.get(prod.base_unit_id, "pcs"),
                is_expired=is_exp,
                is_expiring_soon=is_soon,
                days_to_expiry=days_left,
            )
        )
    return out


@router.get("/ledger", response_model=list[StockLedgerOut])
async def list_stock_ledger(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    product_id: UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[StockLedgerOut]:
    stmt = select(StockLedger)
    if product_id is not None:
        stmt = stmt.where(StockLedger.product_id == product_id)
    rows = (
        (await ctx.session.execute(stmt.order_by(StockLedger.created_at.desc()).limit(limit)))
        .scalars()
        .all()
    )
    return [
        StockLedgerOut(
            id=r.id,
            product_id=r.product_id,
            batch_id=r.batch_id,
            movement_type=r.movement_type,
            qty_delta_base=r.qty_delta_base,
            unit_cost=r.unit_cost,
            reference_type=r.reference_type,
            reference_id=r.reference_id,
            notes=r.notes,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/adjust", response_model=StockLedgerOut, status_code=status.HTTP_201_CREATED)
async def adjust_stock(
    req: StockAdjustmentRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> StockLedgerOut:
    prod = (
        await ctx.session.execute(select(Product).where(Product.id == req.product_id))
    ).scalar_one_or_none()
    if prod is None:
        raise HTTPException(status_code=404, detail="Product not found in store.")

    ledger_row, _ = await record_movement(
        ctx.session,
        store_id=ctx.store_id,
        product_id=req.product_id,
        movement_type=req.movement_type,
        qty_delta_base=req.qty_delta_base,
        unit_cost=req.unit_cost,
        reference_type="manual_adjustment",
        batch_id=req.batch_id,
        notes=req.notes,
        created_by=ctx.user_id,
        allow_negative_stock=req.allow_negative_stock,
    )
    ctx.session.add(
        AuditLog(
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            action=f"inventory.{req.movement_type.lower()}",
            entity_type="product",
            entity_id=str(prod.id),
            metadata_json={
                "movement_type": req.movement_type,
                "qty_delta_base": str(ledger_row.qty_delta_base),
                "unit_cost": str(ledger_row.unit_cost),
                "notes": req.notes,
            },
        )
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return StockLedgerOut(
        id=ledger_row.id,
        product_id=ledger_row.product_id,
        batch_id=ledger_row.batch_id,
        movement_type=ledger_row.movement_type,
        qty_delta_base=ledger_row.qty_delta_base,
        unit_cost=ledger_row.unit_cost,
        reference_type=ledger_row.reference_type,
        reference_id=ledger_row.reference_id,
        notes=ledger_row.notes,
        created_at=ledger_row.created_at,
    )


@router.post("/reconcile", response_model=ReconcileReportOut)
async def run_reconcile_stock(
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> ReconcileReportOut:
    report = await reconcile_stock(ctx.session, store_id=ctx.store_id)
    return ReconcileReportOut(
        store_id=report.store_id,
        is_clean=report.is_clean,
        checked_products=report.checked_products,
        checked_batches=report.checked_batches,
        balance_drifts=[
            DriftItemOut(
                id=d.product_id,
                ledger_sum=d.ledger_sum,
                cached_qty=d.balance_qty,
                drift=d.drift,
            )
            for d in report.balance_drifts
        ],
        batch_drifts=[
            DriftItemOut(
                id=d.batch_id,
                ledger_sum=d.ledger_sum,
                cached_qty=d.batch_qty,
                drift=d.drift,
            )
            for d in report.batch_drifts
        ],
    )
