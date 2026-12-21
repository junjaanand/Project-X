"""Floor tables API endpoints: list map, create/edit tables, open/resume table order, KOTs."""

import re
from functools import partial
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.v1.orders import _serialize_order
from app.core.deps import StoreContext, get_store_context, require_roles
from app.engine.outbox import dispatch_store_outbox
from app.models.inventory_orders import Kot, Order, OrderLine
from app.models.onboarding_seed import FloorTable
from app.modules.table_kot import list_kots, open_table_order
from app.schemas.inventory_orders import OrderOut
from app.schemas.restaurant import (
    FloorTableCreate,
    FloorTableOut,
    FloorTableUpdate,
    KotOut,
    OpenTableOrderRequest,
)

router = APIRouter(prefix="/tables", tags=["tables"])


def _natural_table_sort_key(tbl: FloorTable) -> tuple[str, int, str]:
    m = re.search(r"(\d+)$", tbl.table_number)
    num = int(m.group(1)) if m else 999999
    return (tbl.zone_name.lower(), num, tbl.table_number.lower())


@router.get("", response_model=list[FloorTableOut])
async def list_floor_tables(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> list[FloorTableOut]:
    tables = list((await ctx.session.execute(select(FloorTable))).scalars().all())
    tables.sort(key=_natural_table_sort_key)

    active_order_ids = [t.active_order_id for t in tables if t.active_order_id is not None]
    orders_map: dict[UUID, Order] = {}
    kot_rounds_map: dict[UUID, int] = {}
    active_kots_map: dict[UUID, int] = {}
    pending_lines_map: dict[UUID, int] = {}

    if active_order_ids:
        orders = (
            (await ctx.session.execute(select(Order).where(Order.id.in_(active_order_ids))))
            .scalars()
            .all()
        )
        orders_map = {o.id: o for o in orders}

        kot_rows = (
            await ctx.session.execute(
                select(
                    Kot.order_id,
                    func.coalesce(func.max(Kot.round_number), 0),
                    func.count(Kot.id).filter(Kot.status.in_(("queued", "preparing"))),
                )
                .where(Kot.order_id.in_(active_order_ids), Kot.status != "cancelled")
                .group_by(Kot.order_id)
            )
        ).all()
        for oid, max_round, active_cnt in kot_rows:
            kot_rounds_map[oid] = int(max_round or 0)
            active_kots_map[oid] = int(active_cnt or 0)

        pend_rows = (
            await ctx.session.execute(
                select(OrderLine.order_id, func.count(OrderLine.id))
                .where(
                    OrderLine.order_id.in_(active_order_ids), OrderLine.kot_status == "pending"
                )
                .group_by(OrderLine.order_id)
            )
        ).all()
        for oid, cnt in pend_rows:
            pending_lines_map[oid] = int(cnt or 0)

    out: list[FloorTableOut] = []
    for t in tables:
        ord_obj = orders_map.get(t.active_order_id) if t.active_order_id else None
        out.append(
            FloorTableOut(
                id=t.id,
                zone_name=t.zone_name,
                table_number=t.table_number,
                capacity=t.capacity,
                status=t.status,  # type: ignore[arg-type]
                active_order_id=t.active_order_id,
                active_order_status=ord_obj.status if ord_obj else None,
                active_order_version=ord_obj.version if ord_obj else None,
                active_order_grand_total=ord_obj.grand_total if ord_obj else None,
                kot_rounds_count=kot_rounds_map.get(t.active_order_id, 0)
                if t.active_order_id
                else 0,
                active_kots_count=active_kots_map.get(t.active_order_id, 0)
                if t.active_order_id
                else 0,
                pending_lines_count=pending_lines_map.get(t.active_order_id, 0)
                if t.active_order_id
                else 0,
                created_at=t.created_at,
            )
        )
    return out


@router.post("", response_model=FloorTableOut, status_code=status.HTTP_201_CREATED)
async def create_floor_table(
    req: FloorTableCreate,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> FloorTableOut:
    tbl = FloorTable(
        store_id=ctx.store_id,
        zone_name=req.zone_name.strip(),
        table_number=req.table_number.strip(),
        capacity=req.capacity,
        status="available",
    )
    ctx.session.add(tbl)
    try:
        await ctx.session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Table '{req.table_number}' already exists in store.",
        ) from exc

    return FloorTableOut(
        id=tbl.id,
        zone_name=tbl.zone_name,
        table_number=tbl.table_number,
        capacity=tbl.capacity,
        status="available",
        active_order_id=None,
        created_at=tbl.created_at,
    )


@router.patch("/{table_id}", response_model=FloorTableOut)
async def update_floor_table(
    table_id: UUID,
    req: FloorTableUpdate,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "captain"))],
) -> FloorTableOut:
    tbl = (
        await ctx.session.execute(
            select(FloorTable).where(FloorTable.id == table_id).with_for_update()
        )
    ).scalar_one_or_none()
    if tbl is None:
        raise HTTPException(status_code=404, detail="Floor table not found.")

    data = req.model_dump(exclude_unset=True)
    if "status" in data and tbl.active_order_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot manually override table status while an active order is attached.",
        )
    for k, v in data.items():
        if isinstance(v, str):
            v = v.strip()
        setattr(tbl, k, v)
    try:
        await ctx.session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Table number already exists in store.",
        ) from exc

    return FloorTableOut(
        id=tbl.id,
        zone_name=tbl.zone_name,
        table_number=tbl.table_number,
        capacity=tbl.capacity,
        status=tbl.status,  # type: ignore[arg-type]
        active_order_id=tbl.active_order_id,
        created_at=tbl.created_at,
    )


@router.post("/{table_id}/open", response_model=OrderOut)
async def open_or_resume_table_order(
    table_id: UUID,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier", "captain"))],
    req: OpenTableOrderRequest | None = None,
) -> OrderOut:
    meta: dict[str, object] = dict(req.metadata) if req else {}
    if req and req.guest_count is not None:
        meta["guest_count"] = req.guest_count
    if req and req.notes:
        meta["notes"] = req.notes

    order, resumed = await open_table_order(
        ctx.session,
        store_id=ctx.store_id,
        table_id=table_id,
        user_id=ctx.user_id,
        metadata=meta,
    )
    if not resumed:
        ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_order(ctx.session, order, idempotent_replay=resumed)


@router.get("/{table_id}/kots", response_model=list[KotOut])
async def get_table_kots(
    table_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> list[KotOut]:
    tbl = (
        await ctx.session.execute(select(FloorTable).where(FloorTable.id == table_id))
    ).scalar_one_or_none()
    if tbl is None:
        raise HTTPException(status_code=404, detail="Floor table not found.")
    if tbl.active_order_id is None:
        return []
    return await list_kots(ctx.session, order_id=tbl.active_order_id, active_only=False)
