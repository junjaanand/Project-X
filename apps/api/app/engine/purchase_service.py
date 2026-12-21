"""Day 11 purchase entry service: atomic stock-in, unit conversion, avg_cost, supplier khata."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.errors import DomainError
from app.engine.inventory_ledger import record_movement
from app.engine.order_lifecycle import resolve_qty_base
from app.engine.outbox import enqueue_outbox_event
from app.models.catalog import Product
from app.models.foundation import AuditLog, Store
from app.models.inventory_orders import Batch
from app.models.onboarding_seed import Unit
from app.models.parties_purchases import CreditLedger, Purchase, PurchaseLine, Supplier

QTY_SCALE = Decimal("0.0001")
MONEY_SCALE = Decimal("0.01")


@dataclass(frozen=True)
class PurchaseLineSpec:
    product_id: UUID
    qty_purchased: Decimal
    unit_cost: Decimal
    purchase_unit_id: UUID | None = None
    tax_rate: Decimal = Decimal("0.00")
    batch_number: str | None = None
    expiry_date: date | None = None


async def record_purchase_entry(
    session: AsyncSession,
    *,
    store_id: UUID,
    user_id: UUID | None,
    supplier_id: UUID,
    lines_spec: list[PurchaseLineSpec],
    supplier_invoice_no: str | None = None,
    invoice_date: date | None = None,
    payment_status: str = "paid",
    paid_amount: Decimal = Decimal("0.00"),
    notes: str | None = None,
    source: str = "manual",
) -> tuple[Purchase, list[PurchaseLine], Supplier]:
    """Create a supplier purchase bill and append PURCHASE rows to stock_ledger atomically."""
    if not lines_spec:
        raise DomainError("EMPTY_PURCHASE", "Purchase requires at least one item line.")

    # Serialize purchase numbering per store alongside locking supplier
    await session.execute(select(Store.id).where(Store.id == store_id).with_for_update())
    supplier = (
        await session.execute(
            select(Supplier).where(Supplier.id == supplier_id, Supplier.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if supplier is None:
        raise DomainError(
            "SUPPLIER_NOT_FOUND", "Active supplier not found in store.", status_code=404
        )

    existing_cnt = (await session.execute(select(func.count(Purchase.id)))).scalar_one()
    purchase_number = f"PUR-{int(existing_cnt) + 1:04d}"

    prod_ids = list({ln.product_id for ln in lines_spec})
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

    subtotal = Decimal("0.00")
    tax_total = Decimal("0.00")
    grand_total = Decimal("0.00")

    prepared: list[
        tuple[PurchaseLineSpec, Product, Unit, Decimal, Decimal, Decimal, Decimal, Decimal, Decimal]
    ] = []
    # Validate & compute totals deterministically sorted by product_id to match stock lock ordering
    for spec in sorted(lines_spec, key=lambda x: str(x.product_id)):
        prod = products_map.get(spec.product_id)
        if prod is None:
            raise DomainError("PRODUCT_NOT_FOUND", "Active product not found.", status_code=404)

        p_unit_id = spec.purchase_unit_id or prod.base_unit_id
        p_unit = units_map.get(p_unit_id)
        if p_unit is None:
            raise DomainError("UNIT_NOT_FOUND", "Purchase unit not found.", status_code=404)

        qty_purchased = spec.qty_purchased.quantize(QTY_SCALE, rounding=ROUND_HALF_UP)
        if qty_purchased <= Decimal("0.0000"):
            raise DomainError("INVALID_QTY", "Purchase quantity must be positive.")

        qty_base = await resolve_qty_base(
            session, product=prod, sale_unit_id=p_unit_id, qty_sold=qty_purchased
        )
        unit_cost = spec.unit_cost.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
        tax_rate = spec.tax_rate.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)

        line_sub = (qty_purchased * unit_cost).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
        line_tax = ((line_sub * tax_rate) / Decimal("100")).quantize(
            MONEY_SCALE, rounding=ROUND_HALF_UP
        )
        line_tot = (line_sub + line_tax).quantize(MONEY_SCALE)
        base_unit_cost = (line_sub / qty_base).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)

        subtotal = (subtotal + line_sub).quantize(MONEY_SCALE)
        tax_total = (tax_total + line_tax).quantize(MONEY_SCALE)
        grand_total = (grand_total + line_tot).quantize(MONEY_SCALE)

        prepared.append(
            (
                spec,
                prod,
                p_unit,
                qty_purchased,
                qty_base,
                unit_cost,
                base_unit_cost,
                line_tax,
                line_tot,
            )
        )

    if payment_status == "paid":
        effective_paid = grand_total
    elif payment_status == "credit":
        effective_paid = Decimal("0.00")
    else:
        effective_paid = paid_amount.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
        if effective_paid > grand_total:
            raise DomainError(
                "OVERPAYMENT_NOT_ALLOWED",
                f"Paid amount ₹{effective_paid:.2f} exceeds purchase total ₹{grand_total:.2f}.",
                status_code=422,
            )

    purchase = Purchase(
        store_id=store_id,
        supplier_id=supplier.id,
        purchase_number=purchase_number,
        supplier_invoice_no=supplier_invoice_no.strip()[:64] if supplier_invoice_no else None,
        invoice_date=invoice_date or datetime.now(UTC).date(),
        payment_status=payment_status,
        paid_amount=effective_paid,
        subtotal=subtotal,
        tax_total=tax_total,
        grand_total=grand_total,
        source=source,
        notes=notes.strip()[:240] if notes and notes.strip() else None,
        created_by=user_id,
    )
    session.add(purchase)
    await session.flush()

    created_lines: list[PurchaseLine] = []
    for (
        spec,
        prod,
        p_unit,
        qty_purchased,
        qty_base,
        unit_cost,
        base_unit_cost,
        line_tax,
        line_tot,
    ) in prepared:
        batch_id: UUID | None = None
        clean_batch = (
            spec.batch_number.strip()[:64]
            if spec.batch_number and spec.batch_number.strip()
            else None
        )
        if clean_batch:
            existing_batch = (
                await session.execute(
                    select(Batch)
                    .where(Batch.product_id == prod.id, Batch.batch_number == clean_batch)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if existing_batch is not None:
                batch_id = existing_batch.id
                if spec.expiry_date is not None:
                    existing_batch.expiry_date = spec.expiry_date
                existing_batch.purchase_price = base_unit_cost
            else:
                new_batch = Batch(
                    store_id=store_id,
                    product_id=prod.id,
                    batch_number=clean_batch,
                    expiry_date=spec.expiry_date,
                    purchase_price=base_unit_cost,
                    mrp=prod.mrp,
                    qty_remaining_base=Decimal("0.0000"),
                )
                session.add(new_batch)
                await session.flush()
                batch_id = new_batch.id

        p_line = PurchaseLine(
            store_id=store_id,
            purchase_id=purchase.id,
            product_id=prod.id,
            product_name=prod.name,
            unit_code=p_unit.code,
            purchase_unit_id=p_unit.id,
            qty_purchased=qty_purchased,
            qty_base=qty_base,
            unit_cost=unit_cost,
            tax_rate=spec.tax_rate.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP),
            tax_amount=line_tax,
            line_total=line_tot,
            batch_id=batch_id,
            batch_number=clean_batch,
            expiry_date=spec.expiry_date,
        )
        session.add(p_line)
        created_lines.append(p_line)

        if prod.track_inventory:
            await record_movement(
                session,
                store_id=store_id,
                product_id=prod.id,
                movement_type="PURCHASE",
                qty_delta_base=qty_base,
                unit_cost=base_unit_cost,
                reference_type="purchase",
                reference_id=purchase.id,
                batch_id=batch_id,
                notes=f"Purchase {purchase_number} · {supplier.name}"[:240],
                created_by=user_id,
                allow_negative_stock=True,
            )

    unpaid = (grand_total - effective_paid).quantize(MONEY_SCALE)
    if unpaid > Decimal("0.00"):
        session.add(
            CreditLedger(
                store_id=store_id,
                party_type="supplier",
                party_id=supplier.id,
                entry_type="credit",
                payment_mode="credit",
                amount=unpaid,
                reference_type="purchase",
                reference_id=purchase.id,
                receipt_number=purchase_number,
                notes=f"Supplier credit · {purchase_number}"[:240],
                created_by=user_id,
            )
        )

    session.add(
        AuditLog(
            store_id=store_id,
            actor_user_id=user_id,
            action="purchase.recorded",
            entity_type="purchase",
            entity_id=str(purchase.id),
            metadata_json={
                "purchase_number": purchase_number,
                "supplier_id": str(supplier.id),
                "supplier_name": supplier.name,
                "grand_total": str(grand_total),
                "payment_status": payment_status,
                "lines_count": len(created_lines),
            },
        )
    )
    await enqueue_outbox_event(
        session,
        store_id=store_id,
        event_type="purchase.recorded",
        payload={
            "purchase_id": str(purchase.id),
            "purchase_number": purchase_number,
            "supplier_id": str(supplier.id),
            "grand_total": str(grand_total),
        },
    )
    await session.flush()
    return purchase, created_lines, supplier
