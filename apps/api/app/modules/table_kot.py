"""Table Floor & Kitchen Order Ticket (KOT / KDS) lifecycle module."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.errors import DomainError
from app.engine.hooks import HookBus, HookContext
from app.engine.outbox import enqueue_outbox_event
from app.models.catalog import Category, Product
from app.models.foundation import Store, StoreConfig
from app.models.inventory_orders import Kot, KotItem, Order, OrderLine
from app.models.onboarding_seed import FloorTable
from app.schemas.restaurant import KotItemOut, KotOut

KOT_ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"preparing", "ready", "cancelled"},
    "preparing": {"ready", "served", "cancelled"},
    "ready": {"served"},
    "served": set(),
    "cancelled": set(),
}

BEVERAGE_CAT_HINTS = ("beverage", "drink", "tea", "coffee", "juice", "bar", "shake", "lassi")
TANDOOR_CAT_HINTS = ("bread", "naan", "roti", "tandoor", "paratha", "kebab", "grill")


def resolve_kitchen_station(
    product: Product,
    category_name: str | None,
    configured_stations: list[str],
) -> str:
    """Route a menu item to its kitchen station (explicit field -> category hint -> default)."""
    if product.kitchen_station and product.kitchen_station.strip():
        return product.kitchen_station.strip().lower()[:32]

    stations = [s.strip().lower() for s in configured_stations if s and s.strip()]
    if not stations:
        stations = ["main_kitchen"]

    cat = (category_name or "").strip().lower()
    if any(tok in cat for tok in BEVERAGE_CAT_HINTS):
        if "beverages" in stations:
            return "beverages"
        if "bar" in stations:
            return "bar"
    if any(tok in cat for tok in TANDOOR_CAT_HINTS):
        if "tandoor" in stations:
            return "tandoor"
    return stations[0][:32]


async def _load_store_config(session: AsyncSession, store_id: UUID) -> dict[str, Any]:
    row = (
        await session.execute(select(StoreConfig).where(StoreConfig.store_id == store_id))
    ).scalar_one_or_none()
    return row.config if row and isinstance(row.config, dict) else {}


async def _serialize_kots(session: AsyncSession, kots: list[Kot]) -> list[KotOut]:
    if not kots:
        return []
    kot_ids = [k.id for k in kots]
    order_ids = list({k.order_id for k in kots})

    items = (
        (
            await session.execute(
                select(KotItem)
                .where(KotItem.kot_id.in_(kot_ids))
                .order_by(KotItem.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    items_by_kot: dict[UUID, list[KotItemOut]] = {}
    for it in items:
        items_by_kot.setdefault(it.kot_id, []).append(
            KotItemOut(
                id=it.id,
                kot_id=it.kot_id,
                order_line_id=it.order_line_id,
                product_id=it.product_id,
                product_name=it.product_name,
                qty_sold=it.qty_sold,
                unit_code=it.unit_code,
                station=it.station,
                notes=it.notes,
                status=it.status,  # type: ignore[arg-type]
                created_at=it.created_at,
            )
        )

    orders = {
        o.id: o
        for o in (
            await session.execute(select(Order).where(Order.id.in_(order_ids)))
        )
        .scalars()
        .all()
    }
    table_ids = list({o.table_id for o in orders.values() if o.table_id is not None})
    tables = (
        {
            t.id: t
            for t in (
                await session.execute(select(FloorTable).where(FloorTable.id.in_(table_ids)))
            )
            .scalars()
            .all()
        }
        if table_ids
        else {}
    )

    out: list[KotOut] = []
    for k in kots:
        ord_obj = orders.get(k.order_id)
        tbl = tables.get(ord_obj.table_id) if ord_obj and ord_obj.table_id else None
        out.append(
            KotOut(
                id=k.id,
                order_id=k.order_id,
                table_id=tbl.id if tbl else (ord_obj.table_id if ord_obj else None),
                table_number=tbl.table_number if tbl else None,
                kot_number=k.kot_number,
                round_number=k.round_number,
                station=k.station,
                status=k.status,  # type: ignore[arg-type]
                notes=k.notes,
                started_at=k.started_at,
                ready_at=k.ready_at,
                served_at=k.served_at,
                printed_at=k.printed_at,
                created_at=k.created_at,
                updated_at=k.updated_at,
                items=items_by_kot.get(k.id, []),
            )
        )
    return out


async def attach_draft_table_on_create(session: AsyncSession, *, order: Order) -> None:
    """Link a newly created dine-in draft order to its FloorTable cleanly."""
    if order.table_id is None:
        return

    table = (
        await session.execute(
            select(FloorTable).where(FloorTable.id == order.table_id).with_for_update()
        )
    ).scalar_one_or_none()
    if table is None:
        raise DomainError("TABLE_NOT_FOUND", "Referenced floor table not found.", status_code=404)
    if table.active_order_id is not None and table.active_order_id != order.id:
        raise DomainError(
            "TABLE_OCCUPIED",
            f"Table {table.table_number} already has an active running order.",
            status_code=409,
        )

    table.active_order_id = order.id
    if table.status == "available":
        table.status = "occupied"

    await enqueue_outbox_event(
        session,
        store_id=order.store_id,
        event_type="table.status",
        payload={
            "table_id": str(table.id),
            "table_number": table.table_number,
            "status": table.status,
            "active_order_id": str(order.id),
        },
    )


async def release_table_on_discard(session: AsyncSession, *, order: Order) -> None:
    """Release a FloorTable when an unsent dine-in draft is discarded."""
    if order.table_id is None:
        return
    table = (
        await session.execute(
            select(FloorTable).where(FloorTable.id == order.table_id).with_for_update()
        )
    ).scalar_one_or_none()
    if table is None or table.active_order_id != order.id:
        return
    table.active_order_id = None
    table.status = "available"
    await enqueue_outbox_event(
        session,
        store_id=order.store_id,
        event_type="table.status",
        payload={
            "table_id": str(table.id),
            "table_number": table.table_number,
            "status": "available",
            "active_order_id": None,
        },
    )


async def open_table_order(
    session: AsyncSession,
    *,
    store_id: UUID,
    table_id: UUID,
    user_id: UUID,
    metadata: dict[str, Any] | None = None,
) -> tuple[Order, bool]:
    """Atomically open a new dine-in order on a FloorTable or resume its existing open order."""
    table = (
        await session.execute(select(FloorTable).where(FloorTable.id == table_id).with_for_update())
    ).scalar_one_or_none()
    if table is None:
        raise DomainError("TABLE_NOT_FOUND", "Floor table not found.", status_code=404)

    if table.active_order_id is not None:
        existing = (
            await session.execute(select(Order).where(Order.id == table.active_order_id))
        ).scalar_one_or_none()
        if existing is not None and existing.status not in ("closed", "voided"):
            return existing, True

    order = Order(
        store_id=store_id,
        created_by=user_id,
        order_type="dine_in",
        table_id=table.id,
        status="draft",
        version=1,
        metadata_json={**(metadata or {}), "table_number": table.table_number},
    )
    session.add(order)
    await session.flush()

    table.active_order_id = order.id
    table.status = "occupied"
    await enqueue_outbox_event(
        session,
        store_id=store_id,
        event_type="table.status",
        payload={
            "table_id": str(table.id),
            "table_number": table.table_number,
            "status": "occupied",
            "active_order_id": str(order.id),
        },
    )
    return order, False


async def hook_table_kot_on_confirm(ctx: HookContext) -> None:
    """Update FloorTable to kot_active and emit committed KOT + table outbox events."""
    order: Order = ctx.order
    table: FloorTable | None = None
    if order.table_id is not None:
        table = (
            await ctx.session.execute(
                select(FloorTable).where(FloorTable.id == order.table_id).with_for_update()
            )
        ).scalar_one_or_none()
        if table is not None:
            table.active_order_id = order.id
            table.status = "kot_active"
            ctx.data["table_number"] = table.table_number

    if table is not None:
        await enqueue_outbox_event(
            ctx.session,
            store_id=ctx.store_id,
            event_type="table.status",
            payload={
                "table_id": str(table.id),
                "table_number": table.table_number,
                "status": "kot_active",
                "active_order_id": str(order.id),
                "round_number": ctx.data.get("round_number"),
                "grand_total": str(order.grand_total),
            },
        )


async def hook_table_kot_emit_confirm_events(ctx: HookContext) -> None:
    """Emit station-routed kot.created outbox events (runs after recipe_deduction preview)."""
    order: Order = ctx.order
    created_kots: list[KotOut] = ctx.data.get("created_kots_out") or []
    preview: list[dict[str, str]] = ctx.data.get("recipe_consumption_preview") or []
    table_number: str | None = ctx.data.get("table_number")

    for kot in created_kots:
        await enqueue_outbox_event(
            ctx.session,
            store_id=ctx.store_id,
            event_type="kot.created",
            payload={
                "kot_id": str(kot.id),
                "kot_number": kot.kot_number,
                "round_number": kot.round_number,
                "station": kot.station,
                "status": kot.status,
                "order_id": str(order.id),
                "table_id": str(order.table_id) if order.table_id else None,
                "table_number": table_number,
                "items": [
                    {
                        "id": str(it.id),
                        "product_name": it.product_name,
                        "qty_sold": str(it.qty_sold),
                        "unit_code": it.unit_code,
                        "notes": it.notes,
                    }
                    for it in kot.items
                ],
                "recipe_consumption_preview": preview,
            },
        )


async def hook_table_kot_on_bill(ctx: HookContext) -> None:
    """Mark occupied FloorTable as bill_printed when its order is billed."""
    order: Order = ctx.order
    if order.table_id is None:
        return
    table = (
        await ctx.session.execute(
            select(FloorTable).where(FloorTable.id == order.table_id).with_for_update()
        )
    ).scalar_one_or_none()
    if table is None:
        return

    table.status = "bill_printed"
    table.active_order_id = order.id
    invoice = ctx.data.get("invoice")
    await enqueue_outbox_event(
        ctx.session,
        store_id=ctx.store_id,
        event_type="table.status",
        payload={
            "table_id": str(table.id),
            "table_number": table.table_number,
            "status": "bill_printed",
            "active_order_id": str(order.id),
            "invoice_id": str(invoice.id) if invoice else None,
            "invoice_number": invoice.invoice_number if invoice else None,
            "grand_total": str(order.grand_total),
        },
    )


async def hook_table_kot_on_payment(ctx: HookContext) -> None:
    """Close settled table order and free its FloorTable back to available."""
    order: Order = ctx.order
    if not ctx.data.get("fully_paid") or order.table_id is None:
        return

    table = (
        await session_lock_table(ctx.session, table_id=order.table_id)
    )
    if order.status == "paid":
        order.status = "closed"
        order.version += 1
        order.updated_at = datetime.now(UTC)

    if table is not None and (table.active_order_id is None or table.active_order_id == order.id):
        table.active_order_id = None
        table.status = "available"
        await enqueue_outbox_event(
            ctx.session,
            store_id=ctx.store_id,
            event_type="table.status",
            payload={
                "table_id": str(table.id),
                "table_number": table.table_number,
                "status": "available",
                "active_order_id": None,
                "freed_from_order_id": str(order.id),
            },
        )


async def hook_table_kot_on_void(ctx: HookContext) -> None:
    """Free table if an unpaid restaurant invoice is voided."""
    order: Order = ctx.order
    if ctx.data.get("mode") != "void" or order.table_id is None:
        return
    table = await session_lock_table(ctx.session, table_id=order.table_id)
    if table is not None and table.active_order_id == order.id:
        table.active_order_id = None
        table.status = "available"
        await enqueue_outbox_event(
            ctx.session,
            store_id=ctx.store_id,
            event_type="table.status",
            payload={
                "table_id": str(table.id),
                "table_number": table.table_number,
                "status": "available",
                "active_order_id": None,
            },
        )


async def session_lock_table(session: AsyncSession, *, table_id: UUID) -> FloorTable | None:
    return (
        await session.execute(select(FloorTable).where(FloorTable.id == table_id).with_for_update())
    ).scalar_one_or_none()


async def send_kot_for_order(
    session: AsyncSession,
    *,
    store_id: UUID,
    order_id: UUID,
    user_id: UUID,
    expected_version: int | None = None,
    line_ids: list[UUID] | None = None,
    notes: str | None = None,
    hook_bus: HookBus,
) -> tuple[Order, list[KotOut], int, list[dict[str, str]]]:
    """Send pending order lines to kitchen, split by station into a new KOT round."""
    cfg = await _load_store_config(session, store_id)
    modules = cfg.get("modules", {}) if isinstance(cfg.get("modules"), dict) else {}
    if not modules.get("table_kot", False):
        raise DomainError(
            "MODULE_DISABLED",
            "Module 'table_kot' must be enabled to dispatch kitchen KOTs.",
            status_code=422,
        )

    order = (
        await session.execute(select(Order).where(Order.id == order_id).with_for_update())
    ).scalar_one_or_none()
    if order is None:
        raise DomainError("ORDER_NOT_FOUND", "Order not found.", status_code=404)
    if expected_version is not None and order.version != expected_version:
        raise DomainError(
            "VERSION_CONFLICT",
            f"Order was updated (expected v{expected_version}, current v{order.version}).",
            status_code=409,
            details={"expected_version": expected_version, "current_version": order.version},
        )
    if order.status not in ("draft", "confirmed_kot", "ready"):
        raise DomainError(
            "INVALID_TRANSITION",
            f"Cannot send KOT when order status is '{order.status}'.",
            status_code=422,
        )

    pending_stmt = (
        select(OrderLine)
        .where(OrderLine.order_id == order.id, OrderLine.kot_status == "pending")
        .order_by(OrderLine.created_at.asc())
    )
    if line_ids:
        pending_stmt = pending_stmt.where(OrderLine.id.in_(line_ids))
    pending_lines = list((await session.execute(pending_stmt)).scalars().all())
    if not pending_lines:
        raise DomainError(
            "NO_PENDING_KOT_ITEMS",
            "No pending items found to send to kitchen.",
            status_code=422,
        )

    # Lock store row for gap-free store-level KOT numbering, then determine round & sequence
    await session.execute(select(Store.id).where(Store.id == store_id).with_for_update())
    existing_count = (
        await session.execute(select(func.count(Kot.id)).where(Kot.store_id == store_id))
    ).scalar_one()
    max_round = (
        await session.execute(
            select(func.coalesce(func.max(Kot.round_number), 0)).where(Kot.order_id == order.id)
        )
    ).scalar_one()
    next_round = int(max_round) + 1

    prod_ids = list({line.product_id for line in pending_lines})
    products_map = {
        p.id: p
        for p in (await session.execute(select(Product).where(Product.id.in_(prod_ids))))
        .scalars()
        .all()
    }
    cat_ids = list({p.category_id for p in products_map.values() if p.category_id is not None})
    cats_map = (
        {
            c.id: c.name
            for c in (await session.execute(select(Category).where(Category.id.in_(cat_ids))))
            .scalars()
            .all()
        }
        if cat_ids
        else {}
    )

    ui_cfg = cfg.get("ui", {}) if isinstance(cfg.get("ui"), dict) else {}
    configured_stations = (
        ui_cfg.get("kitchen_stations") if isinstance(ui_cfg.get("kitchen_stations"), list) else []
    )

    grouped_by_station: dict[str, list[OrderLine]] = {}
    for line in pending_lines:
        prod = products_map[line.product_id]
        cat_name = cats_map.get(prod.category_id) if prod.category_id else None
        station = resolve_kitchen_station(prod, cat_name, configured_stations)
        grouped_by_station.setdefault(station, []).append(line)

    now = datetime.now(UTC)
    created_kots: list[Kot] = []
    seq = int(existing_count)
    clean_notes = notes.strip()[:240] if notes and notes.strip() else None

    for station in sorted(grouped_by_station.keys()):
        seq += 1
        kot_number = f"KOT-{seq:04d}"
        kot = Kot(
            store_id=store_id,
            order_id=order.id,
            kot_number=kot_number,
            round_number=next_round,
            station=station,
            status="queued",
            notes=clean_notes,
            printed_at=now,
            created_by=user_id,
            updated_at=now,
        )
        session.add(kot)
        await session.flush()

        for line in grouped_by_station[station]:
            session.add(
                KotItem(
                    store_id=store_id,
                    kot_id=kot.id,
                    order_line_id=line.id,
                    product_id=line.product_id,
                    product_name=line.product_name,
                    qty_sold=line.qty_sold,
                    unit_code=line.unit_code,
                    station=station,
                    notes=line.notes,
                    status="queued",
                )
            )
            line.kot_status = "queued"
        created_kots.append(kot)

    order.status = "confirmed_kot"
    order.version += 1
    order.updated_at = now
    await session.flush()

    created_kots_out = await _serialize_kots(session, created_kots)

    hook_ctx = HookContext(
        session=session,
        store_id=store_id,
        user_id=user_id,
        order=order,
        data={
            "store_config": cfg,
            "confirmed_lines": pending_lines,
            "lines": pending_lines,
            "products_map": products_map,
            "round_number": next_round,
            "created_kots": created_kots,
            "created_kots_out": created_kots_out,
        },
    )
    await hook_bus.emit("on_confirm", hook_ctx)
    preview: list[dict[str, str]] = hook_ctx.data.get("recipe_consumption_preview") or []
    return order, created_kots_out, next_round, preview


async def list_kots(
    session: AsyncSession,
    *,
    order_id: UUID | None = None,
    station: str | None = None,
    status_filter: str | None = None,
    active_only: bool = True,
    limit: int = 100,
) -> list[KotOut]:
    stmt = select(Kot)
    if order_id is not None:
        stmt = stmt.where(Kot.order_id == order_id)
    if station:
        stmt = stmt.where(Kot.station == station.strip().lower())
    if status_filter:
        stmt = stmt.where(Kot.status == status_filter)
    elif active_only and order_id is None:
        stmt = stmt.where(Kot.status.in_(("queued", "preparing", "ready")))

    rows = list(
        (await session.execute(stmt.order_by(Kot.created_at.asc()).limit(limit))).scalars().all()
    )
    return await _serialize_kots(session, rows)


async def update_kot_status(
    session: AsyncSession,
    *,
    store_id: UUID,
    kot_id: UUID,
    target_status: str,
    user_id: UUID,
) -> KotOut:
    kot = (
        await session.execute(select(Kot).where(Kot.id == kot_id).with_for_update())
    ).scalar_one_or_none()
    if kot is None:
        raise DomainError("KOT_NOT_FOUND", "KOT not found in store.", status_code=404)

    allowed = KOT_ALLOWED_TRANSITIONS.get(kot.status, set())
    if target_status not in allowed:
        raise DomainError(
            "INVALID_KOT_TRANSITION",
            f"Cannot move KOT from '{kot.status}' to '{target_status}'.",
            status_code=422,
        )

    order = (
        await session.execute(select(Order).where(Order.id == kot.order_id).with_for_update())
    ).scalar_one()

    now = datetime.now(UTC)
    kot.status = target_status
    kot.updated_at = now
    if target_status == "preparing" and kot.started_at is None:
        kot.started_at = now
    elif target_status == "ready" and kot.ready_at is None:
        kot.ready_at = now
    elif target_status == "served" and kot.served_at is None:
        if kot.ready_at is None:
            kot.ready_at = now
        kot.served_at = now

    kot_items = list(
        (await session.execute(select(KotItem).where(KotItem.kot_id == kot.id))).scalars().all()
    )
    line_ids = [ki.order_line_id for ki in kot_items]
    for ki in kot_items:
        ki.status = target_status

    if line_ids:
        order_lines = (
            (await session.execute(select(OrderLine).where(OrderLine.id.in_(line_ids))))
            .scalars()
            .all()
        )
        for ol in order_lines:
            ol.kot_status = target_status

    await session.flush()

    order_kots = list(
        (
            await session.execute(
                select(Kot).where(Kot.order_id == order.id, Kot.status != "cancelled")
            )
        )
        .scalars()
        .all()
    )
    pending_count = (
        await session.execute(
            select(func.count(OrderLine.id)).where(
                OrderLine.order_id == order.id, OrderLine.kot_status == "pending"
            )
        )
    ).scalar_one()

    order_became_ready = False
    if (
        order.status == "confirmed_kot"
        and pending_count == 0
        and order_kots
        and all(k.status in ("ready", "served") for k in order_kots)
    ):
        order.status = "ready"
        order.version += 1
        order.updated_at = now
        order_became_ready = True

    table: FloorTable | None = None
    if order.table_id is not None:
        table = (
            await session.execute(select(FloorTable).where(FloorTable.id == order.table_id))
        ).scalar_one_or_none()

    await enqueue_outbox_event(
        session,
        store_id=store_id,
        event_type="kot.status",
        payload={
            "kot_id": str(kot.id),
            "kot_number": kot.kot_number,
            "round_number": kot.round_number,
            "station": kot.station,
            "status": kot.status,
            "order_id": str(order.id),
            "order_status": order.status,
            "table_id": str(order.table_id) if order.table_id else None,
            "table_number": table.table_number if table else None,
            "updated_by": str(user_id),
        },
    )

    if order_became_ready:
        await enqueue_outbox_event(
            session,
            store_id=store_id,
            event_type="order.ready",
            payload={
                "order_id": str(order.id),
                "table_id": str(order.table_id) if order.table_id else None,
                "table_number": table.table_number if table else None,
                "status": "ready",
            },
        )

    return (await _serialize_kots(session, [kot]))[0]
