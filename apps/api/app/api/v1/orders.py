"""Order lifecycle, optimistic line edits, atomic counter checkout, and post-commit outbox."""

from functools import partial
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import StoreContext, get_store_context, require_roles
from app.engine.order_lifecycle import AddLineSpec, OrderLifecycleEngine
from app.engine.outbox import dispatch_store_outbox
from app.models.billing import Invoice
from app.models.inventory_orders import Order, OrderLine
from app.modules.table_kot import list_kots, send_kot_for_order
from app.schemas.inventory_orders import (
    AddOrderLineRequest,
    BillOrderRequest,
    CounterCheckoutRequest,
    CreateOrderRequest,
    OrderLineOut,
    OrderOut,
    UpdateOrderLineRequest,
)
from app.schemas.restaurant import KotOut, SendKotRequest, SendKotResponse

router = APIRouter(prefix="/orders", tags=["orders"])
engine = OrderLifecycleEngine()


async def _serialize_orders_batch(
    session: AsyncSession,
    orders: list[Order],
    *,
    replayed_ids: set[UUID] | None = None,
) -> list[OrderOut]:
    if not orders:
        return []
    order_ids = [o.id for o in orders]
    all_lines = (
        (
            await session.execute(
                select(OrderLine)
                .where(OrderLine.order_id.in_(order_ids))
                .order_by(OrderLine.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    lines_by_order: dict[UUID, list[OrderLine]] = {}
    for ln in all_lines:
        lines_by_order.setdefault(ln.order_id, []).append(ln)

    inv_rows = (
        await session.execute(
            select(Invoice.order_id, Invoice.id, Invoice.invoice_number).where(
                Invoice.order_id.in_(order_ids)
            )
        )
    ).all()
    inv_by_order = {row[0]: (row[1], row[2]) for row in inv_rows}

    out: list[OrderOut] = []
    for order in orders:
        inv_pair = inv_by_order.get(order.id)
        out.append(
            OrderOut(
                id=order.id,
                client_temp_id=order.client_temp_id,
                idempotency_key=order.idempotency_key,
                order_type=order.order_type,
                table_id=order.table_id,
                customer_id=order.customer_id,
                status=order.status,
                version=order.version,
                subtotal=order.subtotal,
                discount_total=order.discount_total,
                bill_discount=order.bill_discount,
                service_charge=order.service_charge,
                tax_total=order.tax_total,
                round_off=order.round_off,
                grand_total=order.grand_total,
                metadata=order.metadata_json,
                lines=[
                    OrderLineOut(
                        id=line.id,
                        product_id=line.product_id,
                        product_name=line.product_name,
                        hsn_sac_code=line.hsn_sac_code,
                        unit_code=line.unit_code,
                        tax_inclusive=line.tax_inclusive,
                        batch_id=line.batch_id,
                        sale_unit_id=line.sale_unit_id,
                        qty_sold=line.qty_sold,
                        qty_base=line.qty_base,
                        unit_price=line.unit_price,
                        line_discount=line.line_discount,
                        discount_amount=line.discount_amount,
                        tax_rate=line.tax_rate,
                        cgst_amount=line.cgst_amount,
                        sgst_amount=line.sgst_amount,
                        igst_amount=line.igst_amount,
                        line_total=line.line_total,
                        notes=line.notes,
                        kot_status=line.kot_status,
                    )
                    for line in lines_by_order.get(order.id, [])
                ],
                invoice_id=inv_pair[0] if inv_pair else None,
                invoice_number=inv_pair[1] if inv_pair else None,
                created_at=order.created_at,
                updated_at=order.updated_at,
                idempotent_replay=bool(replayed_ids and order.id in replayed_ids),
            )
        )
    return out


async def _serialize_order(
    session: AsyncSession, order: Order, *, idempotent_replay: bool = False
) -> OrderOut:
    replayed_ids = {order.id} if idempotent_replay else None
    return (await _serialize_orders_batch(session, [order], replayed_ids=replayed_ids))[0]


@router.get("", response_model=list[OrderOut])
async def list_orders(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[OrderOut]:
    stmt = select(Order)
    if status_filter:
        stmt = stmt.where(Order.status == status_filter)
    orders = (
        (await ctx.session.execute(stmt.order_by(Order.created_at.desc()).limit(limit)))
        .scalars()
        .all()
    )
    return await _serialize_orders_batch(ctx.session, list(orders))


@router.get("/{order_id}", response_model=OrderOut)
async def get_order(
    order_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> OrderOut:
    order = (
        await ctx.session.execute(select(Order).where(Order.id == order_id))
    ).scalar_one_or_none()
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return await _serialize_order(ctx.session, order)


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def create_order(
    req: CreateOrderRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier", "captain"))],
) -> OrderOut:
    order, replayed = await engine.create_draft(
        ctx.session,
        store_id=ctx.store_id,
        user_id=ctx.user_id,
        order_type=req.order_type,
        table_id=req.table_id,
        customer_id=req.customer_id,
        client_temp_id=req.client_temp_id,
        idempotency_key=req.idempotency_key,
        bill_discount=req.bill_discount,
        metadata=req.metadata,
    )
    if not replayed and order.table_id is not None:
        ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_order(ctx.session, order, idempotent_replay=replayed)


@router.post("/{order_id}/lines", response_model=OrderOut)
async def add_order_line(
    order_id: UUID,
    req: AddOrderLineRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier", "captain"))],
) -> OrderOut:
    order = await engine.add_line(
        ctx.session,
        order_id=order_id,
        expected_version=req.expected_version,
        user_id=ctx.user_id,
        spec=AddLineSpec(
            product_id=req.product_id,
            qty_sold=req.qty_sold,
            sale_unit_id=req.sale_unit_id,
            line_discount=req.line_discount,
            batch_id=req.batch_id,
            notes=req.notes,
        ),
    )
    return await _serialize_order(ctx.session, order)


@router.patch("/{order_id}/lines/{line_id}", response_model=OrderOut)
async def update_order_line(
    order_id: UUID,
    line_id: UUID,
    req: UpdateOrderLineRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier", "captain"))],
) -> OrderOut:
    order = await engine.update_line(
        ctx.session,
        order_id=order_id,
        line_id=line_id,
        expected_version=req.expected_version,
        qty_sold=req.qty_sold,
        line_discount=req.line_discount,
    )
    return await _serialize_order(ctx.session, order)


@router.post("/{order_id}/bill", response_model=OrderOut)
async def bill_order_endpoint(
    order_id: UUID,
    req: BillOrderRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier"))],
) -> OrderOut:
    order = await engine.bill_order(
        ctx.session,
        order_id=order_id,
        expected_version=req.expected_version,
        user_id=ctx.user_id,
        allow_negative_stock=req.allow_negative_stock,
        bill_discount=req.bill_discount,
        customer_id=req.customer_id,
        buyer_name=req.buyer_name,
        buyer_phone=req.buyer_phone,
        buyer_gstin=req.buyer_gstin,
        place_of_supply_state=req.place_of_supply_state,
        series_code=req.series_code,
        waive_service_charge=req.waive_service_charge,
        metadata=req.metadata,
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_order(ctx.session, order)


@router.post("/checkout", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def checkout_order_endpoint(
    req: CounterCheckoutRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier"))],
) -> OrderOut:
    order, replayed = await engine.checkout_counter_order(
        ctx.session,
        store_id=ctx.store_id,
        user_id=ctx.user_id,
        order_type=req.order_type,
        customer_id=req.customer_id,
        client_temp_id=req.client_temp_id,
        idempotency_key=req.idempotency_key,
        bill_discount=req.bill_discount,
        allow_negative_stock=req.allow_negative_stock,
        buyer_name=req.buyer_name,
        buyer_phone=req.buyer_phone,
        buyer_gstin=req.buyer_gstin,
        place_of_supply_state=req.place_of_supply_state,
        series_code=req.series_code,
        metadata=req.metadata,
        lines_spec=[
            AddLineSpec(
                product_id=line.product_id,
                qty_sold=line.qty_sold,
                sale_unit_id=line.sale_unit_id,
                line_discount=line.line_discount,
                batch_id=line.batch_id,
                notes=line.notes,
            )
            for line in req.lines
        ],
    )
    if not replayed:
        ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_order(ctx.session, order, idempotent_replay=replayed)


@router.post("/{order_id}/kot", response_model=SendKotResponse, status_code=status.HTTP_201_CREATED)
async def send_kot_endpoint(
    order_id: UUID,
    req: SendKotRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier", "captain"))],
) -> SendKotResponse:
    order, created_kots, round_num, preview = await send_kot_for_order(
        ctx.session,
        store_id=ctx.store_id,
        order_id=order_id,
        user_id=ctx.user_id,
        expected_version=req.expected_version,
        line_ids=req.line_ids,
        notes=req.notes,
        hook_bus=engine.hook_bus,
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return SendKotResponse(
        order=await _serialize_order(ctx.session, order),
        kots=created_kots,
        round_number=round_num,
        recipe_consumption_preview=preview,
    )


@router.get("/{order_id}/kots", response_model=list[KotOut])
async def get_order_kots_endpoint(
    order_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> list[KotOut]:
    return await list_kots(ctx.session, order_id=order_id, active_only=False)


@router.post("/{order_id}/discard", response_model=OrderOut)
async def discard_draft_endpoint(
    order_id: UUID,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier", "captain"))],
    expected_version: int | None = Query(default=None, ge=1),
) -> OrderOut:
    order = await engine.discard_draft(
        ctx.session,
        order_id=order_id,
        expected_version=expected_version,
    )
    if order.table_id is not None:
        ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_order(ctx.session, order)
