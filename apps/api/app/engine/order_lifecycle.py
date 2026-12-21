"""Unified Order Lifecycle Engine: state machine, snapshots, optimistic locking, and hooks."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.errors import DomainError
from app.engine.gst_calculator import (
    DocumentType,
    InvoiceInput,
    InvoiceResult,
    LineInput,
    calculate_invoice,
)
from app.engine.hooks import HookBus, HookContext
from app.engine.inventory_ledger import prepare_locked_balances, record_movement
from app.engine.outbox import enqueue_outbox_event
from app.models.catalog import Product, UnitConversion
from app.models.foundation import Store, StoreConfig
from app.models.inventory_orders import Batch, Order, OrderLine
from app.models.onboarding_seed import TaxSlab, Unit
from app.models.parties_purchases import Customer

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"confirmed_kot", "billed", "voided"},
    "confirmed_kot": {"confirmed_kot", "ready", "billed"},
    "ready": {"confirmed_kot", "billed"},
    "billed": {"paid", "voided"},
    "paid": {"closed"},
    "closed": set(),
    "voided": set(),
}

QTY_SCALE = Decimal("0.0001")
MONEY_SCALE = Decimal("0.01")


@dataclass(frozen=True)
class AddLineSpec:
    product_id: UUID
    qty_sold: Decimal
    sale_unit_id: UUID | None = None
    line_discount: Decimal = Decimal("0.00")
    batch_id: UUID | None = None
    notes: str | None = None
    unit_price_override: Decimal | None = None


async def resolve_qty_base(
    session: AsyncSession,
    *,
    product: Product,
    sale_unit_id: UUID,
    qty_sold: Decimal,
    prefetched_convs: list[UnitConversion] | None = None,
) -> Decimal:
    """Convert sale_unit quantity into product base_unit using unit_conversions."""
    if sale_unit_id == product.base_unit_id:
        return qty_sold.quantize(QTY_SCALE, rounding=ROUND_HALF_UP)

    if prefetched_convs is not None:
        convs = [
            c
            for c in prefetched_convs
            if c.product_id == product.id or c.product_id is None
        ]
    else:
        convs = (
            (
                await session.execute(
                    select(UnitConversion).where(
                        or_(
                            UnitConversion.product_id == product.id,
                            UnitConversion.product_id.is_(None),
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
    # Prefer product-specific conversions over store-global ones
    ordered = sorted(convs, key=lambda c: 0 if c.product_id == product.id else 1)

    for c in ordered:
        if c.from_unit_id == sale_unit_id and c.to_unit_id == product.base_unit_id:
            return (qty_sold * c.multiplier).quantize(QTY_SCALE, rounding=ROUND_HALF_UP)
        if c.from_unit_id == product.base_unit_id and c.to_unit_id == sale_unit_id:
            return (qty_sold / c.multiplier).quantize(QTY_SCALE, rounding=ROUND_HALF_UP)

    raise DomainError(
        "MISSING_UNIT_CONVERSION",
        f"No unit conversion defined between sale unit and base unit for '{product.name}'.",
    )


async def _hook_unit_splitting(ctx: HookContext) -> None:
    product: Product = ctx.data["product"]
    sale_unit_id: UUID = ctx.data["sale_unit_id"]
    qty_sold: Decimal = ctx.data["qty_sold"]
    ctx.data["qty_base"] = await resolve_qty_base(
        ctx.session,
        product=product,
        sale_unit_id=sale_unit_id,
        qty_sold=qty_sold,
        prefetched_convs=ctx.data.get("prefetched_convs"),
    )


async def _hook_gst_recompute(ctx: HookContext) -> None:
    order: Order = ctx.order
    _, calc, store, billing_cfg = await recompute_order_with_calc(
        ctx.session,
        order=order,
        lines=ctx.data.get("lines"),
        store=ctx.data.get("store"),
        billing_cfg=ctx.data.get("billing_cfg"),
    )
    if calc is not None:
        ctx.data["invoice_calc"] = calc
    if store is not None:
        ctx.data["store"] = store
    if billing_cfg is not None:
        ctx.data["billing_cfg"] = billing_cfg


async def _hook_inventory_deduct(ctx: HookContext) -> None:
    order: Order = ctx.order
    lines: list[OrderLine] = ctx.data["lines"]
    products_map: dict[UUID, Product] = ctx.data["products_map"]
    allow_negative: bool = ctx.data.get("allow_negative_stock", False)
    neg_alerts: list[dict[str, str]] = ctx.data.setdefault("negative_stock_alerts", [])

    batch_ids = list({ln.batch_id for ln in lines if ln.batch_id is not None})
    batch_costs: dict[UUID, Decimal] = {}
    if batch_ids:
        for b_id, b_price in (
            await ctx.session.execute(
                select(Batch.id, Batch.purchase_price).where(Batch.id.in_(batch_ids))
            )
        ).all():
            batch_costs[b_id] = b_price

    deduct_lines = [
        line
        for line in sorted(lines, key=lambda row: str(row.product_id))
        if products_map[line.product_id].track_inventory
        and not products_map[line.product_id].is_composite_recipe
    ]
    if not deduct_lines:
        return

    locked_balances = await prepare_locked_balances(
        ctx.session,
        store_id=ctx.store_id,
        product_ids=[line.product_id for line in deduct_lines],
    )
    for line in deduct_lines:
        prod = products_map[line.product_id]
        batch_cost = (
            batch_costs.get(line.batch_id, Decimal("0.00"))
            if line.batch_id
            else Decimal("0.00")
        )
        _, bal = await record_movement(
            ctx.session,
            store_id=ctx.store_id,
            product_id=prod.id,
            movement_type="SALE",
            qty_delta_base=-line.qty_base,
            unit_cost=batch_cost,
            fallback_unit_cost=prod.purchase_price,
            reference_type="order",
            reference_id=order.id,
            batch_id=line.batch_id,
            created_by=ctx.user_id,
            allow_negative_stock=allow_negative,
            prefetched_balance=locked_balances[prod.id],
            defer_flush=True,
        )
        if bal.qty_on_hand_base < Decimal("0.0000"):
            neg_alerts.append(
                {
                    "product_id": str(prod.id),
                    "product_name": prod.name,
                    "qty_on_hand_base": str(bal.qty_on_hand_base),
                }
            )
    await ctx.session.flush()


async def _hook_issue_invoice(ctx: HookContext) -> None:
    from app.engine.billing_service import issue_invoice_for_order

    sync_opts = ctx.data.get("sync_invoice_opts") or {}
    meta_sync = dict(sync_opts.get("sync_metadata") or {})
    if ctx.data.get("negative_stock_alerts"):
        meta_sync["negative_stock_alerts"] = ctx.data["negative_stock_alerts"]

    invoice = await issue_invoice_for_order(
        ctx.session,
        order=ctx.order,
        lines=ctx.data["lines"],
        calc=ctx.data.get("invoice_calc"),
        user_id=ctx.user_id,
        store=ctx.data.get("store"),
        billing_cfg=ctx.data.get("billing_cfg"),
        forced_invoice_number=sync_opts.get("forced_invoice_number"),
        forced_series_code=sync_opts.get("forced_series_code"),
        forced_fy=sync_opts.get("forced_fy"),
        is_provisional=bool(sync_opts.get("is_provisional", False)),
        has_tax_drift=bool(sync_opts.get("has_tax_drift", False)),
        sync_metadata=meta_sync,
    )
    ctx.data["invoice"] = invoice


async def _hook_emit_billed_outbox(ctx: HookContext) -> None:
    order: Order = ctx.order
    invoice = ctx.data.get("invoice")
    payload: dict[str, Any] = {
        "order_id": str(order.id),
        "order_type": order.order_type,
        "grand_total": str(order.grand_total),
    }
    if invoice is not None:
        payload["invoice_id"] = str(invoice.id)
        payload["invoice_number"] = invoice.invoice_number
    await enqueue_outbox_event(
        ctx.session,
        store_id=ctx.store_id,
        event_type="order.billed",
        payload=payload,
    )


def create_default_hook_bus() -> HookBus:
    from app.modules.batch_expiry import (
        hook_batch_expiry_before_add_line,
        hook_batch_expiry_before_bill,
    )
    from app.modules.recipe_deduction import (
        hook_recipe_deduct_on_bill,
        hook_recipe_preview_on_confirm,
        hook_recipe_restore_on_void,
    )
    from app.modules.table_kot import (
        hook_table_kot_emit_confirm_events,
        hook_table_kot_on_bill,
        hook_table_kot_on_confirm,
        hook_table_kot_on_payment,
        hook_table_kot_on_void,
    )
    from app.modules.udhaar_credit import (
        hook_udhaar_on_payment,
        hook_udhaar_on_void,
    )

    bus = HookBus()
    bus.register(
        "before_add_line", priority=10, name="core.unit_splitting", fn=_hook_unit_splitting
    )
    bus.register(
        "before_add_line",
        priority=20,
        name="module.batch_expiry.before_add_line",
        fn=hook_batch_expiry_before_add_line,
    )
    bus.register(
        "on_confirm", priority=10, name="module.table_kot.on_confirm", fn=hook_table_kot_on_confirm
    )
    bus.register(
        "on_confirm",
        priority=30,
        name="module.recipe_deduction.preview",
        fn=hook_recipe_preview_on_confirm,
    )
    bus.register(
        "on_confirm",
        priority=90,
        name="module.table_kot.emit_confirm_events",
        fn=hook_table_kot_emit_confirm_events,
    )
    bus.register(
        "before_bill",
        priority=5,
        name="module.batch_expiry.before_bill",
        fn=hook_batch_expiry_before_bill,
    )
    bus.register("before_bill", priority=10, name="core.gst_recompute", fn=_hook_gst_recompute)
    bus.register("on_bill", priority=20, name="core.inventory_deduct", fn=_hook_inventory_deduct)
    bus.register(
        "on_bill",
        priority=25,
        name="module.recipe_deduction.deduct",
        fn=hook_recipe_deduct_on_bill,
    )
    bus.register("on_bill", priority=80, name="core.issue_invoice", fn=_hook_issue_invoice)
    bus.register("on_bill", priority=85, name="module.table_kot.on_bill", fn=hook_table_kot_on_bill)
    bus.register(
        "on_bill", priority=90, name="core.emit_billed_outbox", fn=_hook_emit_billed_outbox
    )
    bus.register(
        "on_payment", priority=20, name="module.udhaar_credit.on_payment", fn=hook_udhaar_on_payment
    )
    bus.register(
        "on_payment", priority=30, name="module.table_kot.on_payment", fn=hook_table_kot_on_payment
    )
    bus.register(
        "on_void", priority=20, name="module.udhaar_credit.on_void", fn=hook_udhaar_on_void
    )
    bus.register(
        "on_void",
        priority=25,
        name="module.recipe_deduction.restore",
        fn=hook_recipe_restore_on_void,
    )
    bus.register("on_void", priority=30, name="module.table_kot.on_void", fn=hook_table_kot_on_void)
    return bus


default_hook_bus = create_default_hook_bus()


def _doc_type_for_store(store: Store, billing_cfg: dict[str, Any]) -> DocumentType:
    if store.registration_type == "regular" and billing_cfg.get("gst_enabled", True):
        return "tax_invoice"
    if store.registration_type == "composition":
        return "bill_of_supply"
    return "retail_receipt"


async def recompute_order_with_calc(
    session: AsyncSession,
    *,
    order: Order,
    lines: list[OrderLine] | None = None,
    store: Store | None = None,
    billing_cfg: dict[str, Any] | None = None,
) -> tuple[list[OrderLine], InvoiceResult | None, Store | None, dict[str, Any]]:
    if lines is None:
        lines = list(
            (
                await session.execute(
                    select(OrderLine)
                    .where(OrderLine.order_id == order.id)
                    .order_by(OrderLine.created_at.asc())
                )
            )
            .scalars()
            .all()
        )

    if not lines:
        order.subtotal = Decimal("0.00")
        order.discount_total = Decimal("0.00")
        order.service_charge = Decimal("0.00")
        order.tax_total = Decimal("0.00")
        order.round_off = Decimal("0.00")
        order.grand_total = Decimal("0.00")
        return lines, None, store, billing_cfg or {}

    if store is None:
        store = (
            await session.execute(select(Store).where(Store.id == order.store_id))
        ).scalar_one()
    if billing_cfg is None:
        cfg_row = (
            await session.execute(select(StoreConfig).where(StoreConfig.store_id == order.store_id))
        ).scalar_one_or_none()
        cfg = cfg_row.config if cfg_row and isinstance(cfg_row.config, dict) else {}
        billing_cfg = cfg.get("billing", {}) if isinstance(cfg.get("billing"), dict) else {}

    doc_type = _doc_type_for_store(store, billing_cfg)
    supply_type = (
        "inter_state"
        if order.metadata_json.get("place_of_supply_state", store.state_code) != store.state_code
        else "intra_state"
    )
    if order.order_type == "takeaway" or order.metadata_json.get("waive_service_charge"):
        sc_percent = "0.00"
    else:
        sc_percent = str(billing_cfg.get("service_charge_percent", "0.00"))
    sc_tax_rate = str(billing_cfg.get("service_charge_tax_rate_percent", "5.00"))
    round_off_enabled = bool(billing_cfg.get("round_off_enabled", True))

    calc = calculate_invoice(
        InvoiceInput(
            document_type=doc_type,
            supply_type=supply_type,  # type: ignore[arg-type]
            bill_discount=order.bill_discount,
            service_charge_percent=sc_percent,
            service_charge_tax_rate_percent=sc_tax_rate,
            round_off_enabled=round_off_enabled,
            lines=[
                LineInput(
                    qty=line.qty_sold,
                    unit_price=line.unit_price,
                    line_discount=line.line_discount,
                    tax_rate_percent=line.tax_rate,
                    tax_inclusive=line.tax_inclusive,
                )
                for line in lines
            ],
        )
    )

    for db_line, res_line in zip(lines, calc.lines, strict=True):
        db_line.discount_amount = res_line.discount_total
        db_line.cgst_amount = res_line.cgst
        db_line.sgst_amount = res_line.sgst
        db_line.igst_amount = res_line.igst
        db_line.line_total = res_line.line_total

    order.subtotal = calc.subtotal_taxable
    order.discount_total = calc.discount_total
    order.service_charge = calc.service_charge
    order.tax_total = calc.tax_total
    order.round_off = calc.round_off
    order.grand_total = calc.grand_total
    return lines, calc, store, billing_cfg


async def recompute_order_totals(
    session: AsyncSession,
    *,
    order: Order,
    lines: list[OrderLine] | None = None,
) -> list[OrderLine]:
    updated_lines, _, _, _ = await recompute_order_with_calc(session, order=order, lines=lines)
    return updated_lines


class OrderLifecycleEngine:
    """Executes order state transitions inside single transactions with hooks & locks."""

    def __init__(self, hook_bus: HookBus | None = None) -> None:
        self.hook_bus = hook_bus or default_hook_bus

    async def _lock_order(
        self, session: AsyncSession, *, order_id: UUID, expected_version: int | None = None
    ) -> Order:
        order = (
            await session.execute(select(Order).where(Order.id == order_id).with_for_update())
        ).scalar_one_or_none()
        if order is None:
            raise DomainError("ORDER_NOT_FOUND", "Order not found.", status_code=404)
        if expected_version is not None and order.version != expected_version:
            raise DomainError(
                "VERSION_CONFLICT",
                f"Order was updated by another terminal (expected v{expected_version}, "
                f"current v{order.version}). Refresh and retry.",
                status_code=409,
                details={"expected_version": expected_version, "current_version": order.version},
            )
        return order

    def _assert_transition(self, current_status: str, target_status: str) -> None:
        if target_status not in ALLOWED_TRANSITIONS.get(current_status, set()):
            raise DomainError(
                "INVALID_TRANSITION",
                f"Cannot transition order from '{current_status}' to '{target_status}'.",
                status_code=422,
            )

    async def create_draft(
        self,
        session: AsyncSession,
        *,
        store_id: UUID,
        user_id: UUID,
        order_type: str = "counter",
        table_id: UUID | None = None,
        customer_id: UUID | None = None,
        client_temp_id: UUID | None = None,
        idempotency_key: str | None = None,
        bill_discount: Decimal = Decimal("0.00"),
        metadata: dict[str, Any] | None = None,
    ) -> tuple[Order, bool]:
        if idempotency_key:
            existing = (
                await session.execute(select(Order).where(Order.idempotency_key == idempotency_key))
            ).scalar_one_or_none()
            if existing is not None:
                return existing, True
        if client_temp_id:
            existing = (
                await session.execute(select(Order).where(Order.client_temp_id == client_temp_id))
            ).scalar_one_or_none()
            if existing is not None:
                return existing, True

        if customer_id is not None:
            cust = (
                await session.execute(
                    select(Customer).where(Customer.id == customer_id, Customer.is_active.is_(True))
                )
            ).scalar_one_or_none()
            if cust is None:
                raise DomainError(
                    "CUSTOMER_NOT_FOUND", "Customer not found in store.", status_code=404
                )

        order = Order(
            store_id=store_id,
            created_by=user_id,
            order_type=order_type,
            table_id=table_id,
            customer_id=customer_id,
            client_temp_id=client_temp_id,
            idempotency_key=idempotency_key,
            bill_discount=bill_discount.quantize(MONEY_SCALE),
            metadata_json=metadata or {},
            status="draft",
            version=1,
        )
        session.add(order)
        await session.flush()
        if order.table_id is not None:
            from app.modules.table_kot import attach_draft_table_on_create

            await attach_draft_table_on_create(session, order=order)
        return order, False

    async def _append_line_internal(
        self,
        session: AsyncSession,
        *,
        order: Order,
        user_id: UUID | None,
        spec: AddLineSpec,
        prefetched_products: dict[UUID, Product] | None = None,
        prefetched_units: dict[UUID, Unit] | None = None,
        prefetched_slabs: dict[UUID, TaxSlab] | None = None,
        prefetched_convs: list[UnitConversion] | None = None,
        prefetched_cfg: dict[str, Any] | None = None,
        defer_flush: bool = False,
    ) -> OrderLine:
        if prefetched_products is not None:
            prod = prefetched_products.get(spec.product_id)
        else:
            prod = (
                await session.execute(
                    select(Product).where(
                        Product.id == spec.product_id, Product.is_active.is_(True)
                    )
                )
            ).scalar_one_or_none()
        if prod is None:
            raise DomainError("PRODUCT_NOT_FOUND", "Active product not found.", status_code=404)

        sale_unit_id = spec.sale_unit_id or prod.sale_unit_id
        if prefetched_units is not None:
            sale_unit = prefetched_units.get(sale_unit_id)
        else:
            sale_unit = (
                await session.execute(select(Unit).where(Unit.id == sale_unit_id))
            ).scalar_one_or_none()
        if sale_unit is None:
            raise DomainError("UNIT_NOT_FOUND", "Sale unit not found.", status_code=404)

        if prefetched_slabs is not None:
            slab = prefetched_slabs[prod.tax_slab_id]
        else:
            slab = (
                await session.execute(select(TaxSlab).where(TaxSlab.id == prod.tax_slab_id))
            ).scalar_one()

        hook_data: dict[str, Any] = {
            "product": prod,
            "sale_unit_id": sale_unit_id,
            "qty_sold": spec.qty_sold,
            "batch_id": spec.batch_id,
        }
        if prefetched_convs is not None:
            hook_data["prefetched_convs"] = prefetched_convs
        if prefetched_cfg is not None:
            hook_data["store_config"] = prefetched_cfg

        hook_ctx = HookContext(
            session=session,
            store_id=order.store_id,
            user_id=user_id,
            order=order,
            data=hook_data,
        )
        await self.hook_bus.emit("before_add_line", hook_ctx)
        qty_base: Decimal = hook_ctx.data["qty_base"]

        # Adjust unit price if sold in base_unit when product price is defined in sale_unit
        if spec.unit_price_override is not None:
            unit_price = spec.unit_price_override.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
        else:
            unit_price = prod.selling_price
            if sale_unit_id != prod.sale_unit_id and prod.sale_unit_id != prod.base_unit_id:
                one_sale_base = await resolve_qty_base(
                    session,
                    product=prod,
                    sale_unit_id=prod.sale_unit_id,
                    qty_sold=Decimal("1.0000"),
                    prefetched_convs=prefetched_convs,
                )
                if one_sale_base > Decimal("0") and sale_unit_id == prod.base_unit_id:
                    unit_price = (prod.selling_price / one_sale_base).quantize(
                        MONEY_SCALE, rounding=ROUND_HALF_UP
                    )

        order_line = OrderLine(
            store_id=order.store_id,
            order_id=order.id,
            product_id=prod.id,
            product_name=prod.name,
            hsn_sac_code=prod.hsn_sac_code,
            unit_code=sale_unit.code,
            tax_inclusive=prod.tax_inclusive,
            batch_id=hook_ctx.data.get("batch_id"),
            sale_unit_id=sale_unit_id,
            qty_sold=spec.qty_sold.quantize(QTY_SCALE),
            qty_base=qty_base.quantize(QTY_SCALE),
            unit_price=unit_price,
            line_discount=spec.line_discount.quantize(MONEY_SCALE),
            tax_rate=slab.rate_percent,
            notes=spec.notes,
        )
        session.add(order_line)
        if not defer_flush or self.hook_bus.list_hooks("after_add_line"):
            await session.flush()

        near_warn = hook_ctx.data.get("near_expiry_warning")
        if isinstance(near_warn, dict):
            meta = dict(order.metadata_json or {})
            existing_warns = list(meta.get("near_expiry_warnings") or [])
            if not any(
                isinstance(w, dict) and w.get("batch_id") == near_warn.get("batch_id")
                for w in existing_warns
            ):
                existing_warns.append(near_warn)
                meta["near_expiry_warnings"] = existing_warns
                order.metadata_json = meta

        hook_ctx.data["order_line"] = order_line
        await self.hook_bus.emit("after_add_line", hook_ctx)
        return order_line

    async def add_line(
        self,
        session: AsyncSession,
        *,
        order_id: UUID,
        expected_version: int,
        user_id: UUID,
        spec: AddLineSpec,
    ) -> Order:
        order = await self._lock_order(
            session, order_id=order_id, expected_version=expected_version
        )
        if order.status not in ("draft", "confirmed_kot", "ready"):
            raise DomainError(
                "ORDER_LOCKED",
                f"Cannot modify lines when order status is '{order.status}'.",
                status_code=422,
            )
        await self._append_line_internal(session, order=order, user_id=user_id, spec=spec)
        await recompute_order_totals(session, order=order)
        order.version += 1
        order.updated_at = datetime.now(UTC)
        await session.flush()
        return order

    async def update_line(
        self,
        session: AsyncSession,
        *,
        order_id: UUID,
        line_id: UUID,
        expected_version: int,
        qty_sold: Decimal | None = None,
        line_discount: Decimal | None = None,
    ) -> Order:
        order = await self._lock_order(
            session, order_id=order_id, expected_version=expected_version
        )
        if order.status not in ("draft", "confirmed_kot", "ready"):
            raise DomainError(
                "ORDER_LOCKED",
                f"Cannot modify lines when order status is '{order.status}'.",
                status_code=422,
            )
        line = (
            await session.execute(
                select(OrderLine).where(OrderLine.id == line_id, OrderLine.order_id == order.id)
            )
        ).scalar_one_or_none()
        if line is None:
            raise DomainError("LINE_NOT_FOUND", "Order line not found.", status_code=404)
        if line.kot_status != "pending":
            raise DomainError(
                "KOT_LINE_LOCKED",
                "Cannot modify or remove an item already sent to kitchen.",
                status_code=422,
            )

        if qty_sold is not None and qty_sold <= Decimal("0"):
            await session.delete(line)
            await session.flush()
        else:
            if qty_sold is not None:
                prod = (
                    await session.execute(select(Product).where(Product.id == line.product_id))
                ).scalar_one()
                line.qty_sold = qty_sold.quantize(QTY_SCALE)
                line.qty_base = await resolve_qty_base(
                    session, product=prod, sale_unit_id=line.sale_unit_id, qty_sold=line.qty_sold
                )
            if line_discount is not None:
                line.line_discount = line_discount.quantize(MONEY_SCALE)
            await session.flush()

        await recompute_order_totals(session, order=order)
        order.version += 1
        order.updated_at = datetime.now(UTC)
        await session.flush()
        return order

    async def bill_order(
        self,
        session: AsyncSession,
        *,
        order_id: UUID,
        expected_version: int | None,
        user_id: UUID | None,
        allow_negative_stock: bool | None = None,
        bill_discount: Decimal | None = None,
        customer_id: UUID | None = None,
        buyer_name: str | None = None,
        buyer_phone: str | None = None,
        buyer_gstin: str | None = None,
        place_of_supply_state: str | None = None,
        series_code: str | None = None,
        waive_service_charge: bool | None = None,
        metadata: dict[str, Any] | None = None,
        sync_invoice_opts: dict[str, Any] | None = None,
        prefetched_order: Order | None = None,
        prefetched_lines: list[OrderLine] | None = None,
        prefetched_products: dict[UUID, Product] | None = None,
        prefetched_store: Store | None = None,
        prefetched_cfg: dict[str, Any] | None = None,
    ) -> Order:
        order = (
            prefetched_order
            if prefetched_order is not None
            else await self._lock_order(
                session, order_id=order_id, expected_version=expected_version
            )
        )
        self._assert_transition(order.status, "billed")

        if customer_id is not None:
            order.customer_id = customer_id

        linked_customer: Customer | None = None
        if order.customer_id is not None:
            linked_customer = (
                await session.execute(
                    select(Customer).where(
                        Customer.id == order.customer_id, Customer.is_active.is_(True)
                    )
                )
            ).scalar_one_or_none()
            if linked_customer is None:
                raise DomainError(
                    "CUSTOMER_NOT_FOUND", "Customer not found in store.", status_code=404
                )

        if bill_discount is not None:
            order.bill_discount = bill_discount.quantize(MONEY_SCALE)

        meta_updates: dict[str, Any] = {
            key: val
            for key, val in {
                "buyer_name": buyer_name or (linked_customer.name if linked_customer else None),
                "buyer_phone": buyer_phone or (linked_customer.phone if linked_customer else None),
                "buyer_gstin": buyer_gstin or (linked_customer.gstin if linked_customer else None),
                "place_of_supply_state": place_of_supply_state,
                "series_code": series_code,
            }.items()
            if val is not None
        }
        if waive_service_charge is not None:
            meta_updates["waive_service_charge"] = waive_service_charge
        if metadata:
            for k, v in metadata.items():
                if v is not None:
                    meta_updates[k] = v
        if meta_updates:
            order.metadata_json = {**(order.metadata_json or {}), **meta_updates}

        lines = (
            prefetched_lines
            if prefetched_lines is not None
            else list(
                (
                    await session.execute(
                        select(OrderLine)
                        .where(OrderLine.order_id == order.id)
                        .order_by(OrderLine.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
        )
        if not lines:
            raise DomainError("EMPTY_ORDER", "Cannot bill an order with zero lines.")

        if prefetched_products is not None:
            products_map = prefetched_products
        else:
            prod_ids = list({line.product_id for line in lines})
            products_map = {
                p.id: p
                for p in (await session.execute(select(Product).where(Product.id.in_(prod_ids))))
                .scalars()
                .all()
            }

        store = (
            prefetched_store
            if prefetched_store is not None
            else (
                await session.execute(select(Store).where(Store.id == order.store_id))
            ).scalar_one()
        )
        if prefetched_cfg is not None:
            cfg = prefetched_cfg
        else:
            cfg_row = (
                await session.execute(
                    select(StoreConfig).where(StoreConfig.store_id == order.store_id)
                )
            ).scalar_one_or_none()
            cfg = cfg_row.config if cfg_row and isinstance(cfg_row.config, dict) else {}
        billing_cfg = cfg.get("billing", {}) if isinstance(cfg.get("billing"), dict) else {}

        if allow_negative_stock is None:
            allow_negative_stock = bool(billing_cfg.get("allow_negative_stock", False))

        hook_ctx = HookContext(
            session=session,
            store_id=order.store_id,
            user_id=user_id,
            order=order,
            data={
                "lines": lines,
                "products_map": products_map,
                "allow_negative_stock": allow_negative_stock,
                "store": store,
                "store_config": cfg,
                "billing_cfg": billing_cfg,
                "sync_invoice_opts": sync_invoice_opts,
            },
        )
        await self.hook_bus.emit("before_bill", hook_ctx)
        if sync_invoice_opts and sync_invoice_opts.get("has_tax_drift"):
            # Never silently alter an offline bill that was already printed to the customer
            order.tax_total = Decimal(str(sync_invoice_opts["client_tax_total"]))
            order.grand_total = Decimal(str(sync_invoice_opts["client_grand_total"]))
        order.status = "billed"
        order.version += 1
        order.updated_at = datetime.now(UTC)
        await self.hook_bus.emit("on_bill", hook_ctx)
        await session.flush()
        return order

    async def checkout_counter_order(
        self,
        session: AsyncSession,
        *,
        store_id: UUID,
        user_id: UUID,
        lines_spec: list[AddLineSpec],
        order_type: str = "counter",
        customer_id: UUID | None = None,
        client_temp_id: UUID | None = None,
        idempotency_key: str | None = None,
        bill_discount: Decimal = Decimal("0.00"),
        allow_negative_stock: bool | None = None,
        buyer_name: str | None = None,
        buyer_phone: str | None = None,
        buyer_gstin: str | None = None,
        place_of_supply_state: str | None = None,
        series_code: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> tuple[Order, bool]:
        """Atomically create draft, add frozen lines, compute GST, issue invoice, deduct stock."""
        order, already_existed = await self.create_draft(
            session,
            store_id=store_id,
            user_id=user_id,
            order_type=order_type,
            customer_id=customer_id,
            client_temp_id=client_temp_id,
            idempotency_key=idempotency_key,
            bill_discount=bill_discount,
            metadata=metadata,
        )
        if already_existed:
            return order, True

        if not lines_spec:
            raise DomainError("EMPTY_ORDER", "Checkout requires at least one item line.")

        prod_ids = list({spec.product_id for spec in lines_spec})
        products_map = {
            p.id: p
            for p in (
                await session.execute(
                    select(Product).where(Product.id.in_(prod_ids), Product.is_active.is_(True))
                )
            )
            .scalars()
            .all()
        }
        units_map = {u.id: u for u in (await session.execute(select(Unit))).scalars().all()}
        slabs_map = {s.id: s for s in (await session.execute(select(TaxSlab))).scalars().all()}
        convs_list = list((await session.execute(select(UnitConversion))).scalars().all())
        store = (await session.execute(select(Store).where(Store.id == store_id))).scalar_one()
        cfg_row = (
            await session.execute(select(StoreConfig).where(StoreConfig.store_id == store_id))
        ).scalar_one_or_none()
        cfg = cfg_row.config if cfg_row and isinstance(cfg_row.config, dict) else {}

        created_lines: list[OrderLine] = []
        for spec in lines_spec:
            created_lines.append(
                await self._append_line_internal(
                    session,
                    order=order,
                    user_id=user_id,
                    spec=spec,
                    prefetched_products=products_map,
                    prefetched_units=units_map,
                    prefetched_slabs=slabs_map,
                    prefetched_convs=convs_list,
                    prefetched_cfg=cfg,
                    defer_flush=True,
                )
            )
        await session.flush()

        await self.bill_order(
            session,
            order_id=order.id,
            expected_version=order.version,
            user_id=user_id,
            allow_negative_stock=allow_negative_stock,
            buyer_name=buyer_name,
            buyer_phone=buyer_phone,
            buyer_gstin=buyer_gstin,
            place_of_supply_state=place_of_supply_state,
            series_code=series_code,
            prefetched_order=order,
            prefetched_lines=created_lines,
            prefetched_products=products_map,
            prefetched_store=store,
            prefetched_cfg=cfg,
        )
        return order, False

    async def discard_draft(
        self,
        session: AsyncSession,
        *,
        order_id: UUID,
        expected_version: int | None = None,
    ) -> Order:
        """Discard a draft order before billing (zero stock impact)."""
        order = await self._lock_order(
            session, order_id=order_id, expected_version=expected_version
        )
        if order.status != "draft":
            raise DomainError(
                "ONLY_DRAFT_DISCARDABLE",
                f"Cannot discard order with status '{order.status}'.",
                status_code=422,
            )
        order.status = "voided"
        order.version += 1
        order.updated_at = datetime.now(UTC)
        if order.table_id is not None:
            from app.modules.table_kot import release_table_on_discard

            await release_table_on_discard(session, order=order)
        await session.flush()
        return order
