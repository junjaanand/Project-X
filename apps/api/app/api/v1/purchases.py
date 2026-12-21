"""Purchase invoice & stock-in endpoints."""

from functools import partial
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import StoreContext, get_store_context, require_roles
from app.engine.outbox import dispatch_store_outbox
from app.engine.purchase_service import PurchaseLineSpec, record_purchase_entry
from app.models.parties_purchases import Purchase, PurchaseLine, Supplier
from app.schemas.parties_purchases import (
    CreatePurchaseRequest,
    PurchaseLineOut,
    PurchaseOut,
)

router = APIRouter(prefix="/purchases", tags=["purchases"])


async def _serialize_purchase(
    session: AsyncSession, purchase: Purchase, supplier_name: str | None = None
) -> PurchaseOut:
    if supplier_name is None:
        sup = (
            await session.execute(select(Supplier).where(Supplier.id == purchase.supplier_id))
        ).scalar_one_or_none()
        supplier_name = sup.name if sup else "Unknown Supplier"

    lines = list(
        (
            await session.execute(
                select(PurchaseLine)
                .where(PurchaseLine.purchase_id == purchase.id)
                .order_by(PurchaseLine.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return PurchaseOut(
        id=purchase.id,
        supplier_id=purchase.supplier_id,
        supplier_name=supplier_name,
        purchase_number=purchase.purchase_number,
        supplier_invoice_no=purchase.supplier_invoice_no,
        invoice_date=purchase.invoice_date,
        payment_status=purchase.payment_status,
        paid_amount=purchase.paid_amount,
        subtotal=purchase.subtotal,
        tax_total=purchase.tax_total,
        grand_total=purchase.grand_total,
        source=purchase.source,
        notes=purchase.notes,
        lines=[
            PurchaseLineOut(
                id=ln.id,
                product_id=ln.product_id,
                product_name=ln.product_name,
                unit_code=ln.unit_code,
                purchase_unit_id=ln.purchase_unit_id,
                qty_purchased=ln.qty_purchased,
                qty_base=ln.qty_base,
                unit_cost=ln.unit_cost,
                tax_rate=ln.tax_rate,
                tax_amount=ln.tax_amount,
                line_total=ln.line_total,
                batch_id=ln.batch_id,
                batch_number=ln.batch_number,
                expiry_date=ln.expiry_date,
            )
            for ln in lines
        ],
        created_at=purchase.created_at,
    )


@router.get("", response_model=list[PurchaseOut])
async def list_purchases(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    limit: int = Query(default=50, ge=1, le=200),
) -> list[PurchaseOut]:
    rows = list(
        (
            await ctx.session.execute(
                select(Purchase).order_by(Purchase.created_at.desc()).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    sup_ids = list({p.supplier_id for p in rows})
    sup_map = (
        {
            s.id: s.name
            for s in (await ctx.session.execute(select(Supplier).where(Supplier.id.in_(sup_ids))))
            .scalars()
            .all()
        }
        if sup_ids
        else {}
    )
    return [await _serialize_purchase(ctx.session, p, sup_map.get(p.supplier_id)) for p in rows]


@router.get("/{purchase_id}", response_model=PurchaseOut)
async def get_purchase(
    purchase_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> PurchaseOut:
    purchase = (
        await ctx.session.execute(select(Purchase).where(Purchase.id == purchase_id))
    ).scalar_one_or_none()
    if purchase is None:
        raise HTTPException(status_code=404, detail="Purchase not found.")
    return await _serialize_purchase(ctx.session, purchase)


@router.post("", response_model=PurchaseOut, status_code=status.HTTP_201_CREATED)
async def create_purchase(
    req: CreatePurchaseRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> PurchaseOut:
    purchase, _, supplier = await record_purchase_entry(
        ctx.session,
        store_id=ctx.store_id,
        user_id=ctx.user_id,
        supplier_id=req.supplier_id,
        supplier_invoice_no=req.supplier_invoice_no,
        invoice_date=req.invoice_date,
        payment_status=req.payment_status,
        paid_amount=req.paid_amount,
        notes=req.notes,
        lines_spec=[
            PurchaseLineSpec(
                product_id=ln.product_id,
                purchase_unit_id=ln.purchase_unit_id,
                qty_purchased=ln.qty_purchased,
                unit_cost=ln.unit_cost,
                tax_rate=ln.tax_rate,
                batch_number=ln.batch_number,
                expiry_date=ln.expiry_date,
            )
            for ln in req.lines
        ],
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_purchase(ctx.session, purchase, supplier.name)
