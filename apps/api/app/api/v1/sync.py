"""Offline sync endpoints: per-device invoice block leasing and idempotent POST /sync/orders."""

from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import select

from app.core.deps import StoreContext, require_roles
from app.engine.order_lifecycle import OrderLifecycleEngine, default_hook_bus
from app.engine.outbox import dispatch_store_outbox
from app.engine.sync_service import (
    lease_device_invoice_block,
    resolve_store_device,
    sync_offline_orders,
)
from app.models.billing import InvoiceBlock
from app.models.foundation import Device
from app.schemas.sync import (
    InvoiceBlockOut,
    LeaseBlockRequest,
    NegativeStockAlertOut,
    SyncOrdersRequest,
    SyncOrdersResponse,
)

router = APIRouter(prefix="/sync", tags=["sync"])
_order_engine = OrderLifecycleEngine()


def _serialize_block(block: InvoiceBlock, device_code: str) -> InvoiceBlockOut:
    remaining = max(0, block.end_number - block.next_unused_number + 1)
    return InvoiceBlockOut(
        id=block.id,
        device_id=block.device_id,
        device_code=device_code,
        financial_year=block.financial_year,
        doc_type=block.doc_type,
        series_code=block.series_code,
        prefix=block.prefix,
        start_number=block.start_number,
        end_number=block.end_number,
        next_unused_number=block.next_unused_number,
        remaining=remaining,
        leased_at=block.leased_at,
    )


@router.get("/invoice-blocks", response_model=list[InvoiceBlockOut])
async def list_device_invoice_blocks(
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier"))],
) -> list[InvoiceBlockOut]:
    dev = await resolve_store_device(
        ctx.session,
        store_id=ctx.store_id,
        requested_device_id=None,
        token_device_id=ctx.device_id,
    )
    rows = (
        (
            await ctx.session.execute(
                select(InvoiceBlock)
                .where(InvoiceBlock.device_id == dev.id)
                .order_by(InvoiceBlock.leased_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [_serialize_block(b, dev.device_code) for b in rows]


@router.post(
    "/invoice-blocks/lease",
    response_model=InvoiceBlockOut,
    status_code=status.HTTP_201_CREATED,
)
async def lease_invoice_block_endpoint(
    req: LeaseBlockRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier"))],
) -> InvoiceBlockOut:
    dev = await resolve_store_device(
        ctx.session,
        store_id=ctx.store_id,
        requested_device_id=req.device_id,
        token_device_id=ctx.device_id,
    )
    block = await lease_device_invoice_block(
        ctx.session,
        store_id=ctx.store_id,
        device=dev,
        user_id=ctx.user_id,
        block_size=req.block_size,
        min_remaining=req.min_remaining,
    )
    return _serialize_block(block, dev.device_code)


@router.post("/orders", response_model=SyncOrdersResponse)
async def sync_orders_endpoint(
    req: SyncOrdersRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier"))],
) -> SyncOrdersResponse:
    dev: Device = await resolve_store_device(
        ctx.session,
        store_id=ctx.store_id,
        requested_device_id=req.device_id,
        token_device_id=ctx.device_id,
    )
    results = await sync_offline_orders(
        ctx.session,
        store_id=ctx.store_id,
        user_id=ctx.user_id,
        device=dev,
        orders=req.orders,
        order_engine=_order_engine,
        hook_bus=default_hook_bus,
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))

    synced_count = sum(1 for r in results if not r.idempotent_replay)
    replayed_count = sum(1 for r in results if r.idempotent_replay)
    tax_drift_count = sum(1 for r in results if r.tax_drift)

    seen_alerts: dict[str, NegativeStockAlertOut] = {}
    for res in results:
        for alert in res.negative_stock_alerts:
            seen_alerts[str(alert.product_id)] = alert

    return SyncOrdersResponse(
        synced_count=synced_count,
        replayed_count=replayed_count,
        results=results,
        tax_drift_count=tax_drift_count,
        negative_stock_alerts=list(seen_alerts.values()),
    )
