"""Exact Decimal business-day analytics computed from invoices, payments, and stock_ledger."""

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import CreditNote, CreditNoteLine, Invoice, Payment
from app.models.catalog import Product
from app.models.inventory_orders import Batch, OrderLine, StockBalance, StockLedger
from app.models.onboarding_seed import Unit
from app.models.parties_purchases import CreditLedger, Purchase
from app.schemas.reports import (
    DashboardReportResponse,
    ExpiringBatchDashboardItem,
    LowStockDashboardItem,
    PaymentSplitItem,
    TopSkuStat,
)

MONEY_SCALE = Decimal("0.01")
QTY_SCALE = Decimal("0.0001")
HUNDRED = Decimal("100")


def _q_money(val: Decimal) -> Decimal:
    return val.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)


async def compute_dashboard_report(
    session: AsyncSession,
    *,
    store_id: UUID,
    viewer_role: str,
    target_date: date | None = None,
) -> DashboardReportResponse:
    """Compute today's sales, returns, net sales, COGS/profit (owner-only), payment split, SKUs."""
    biz_date = target_date or datetime.now(UTC).date()
    day_start = datetime.combine(biz_date, time.min, tzinfo=UTC)
    day_end = day_start + timedelta(days=1)

    can_see_cost = viewer_role == "owner"

    all_day_invoices = (
        (
            await session.execute(
                select(Invoice).where(
                    Invoice.store_id == store_id,
                    Invoice.invoice_date == biz_date,
                )
            )
        )
        .scalars()
        .all()
    )
    issued_invoices = [inv for inv in all_day_invoices if inv.status == "issued"]
    voided_count = sum(1 for inv in all_day_invoices if inv.status == "voided")

    gross_sales = _q_money(sum((inv.grand_total for inv in issued_invoices), Decimal("0.00")))
    gross_taxable = _q_money(
        sum((inv.taxable_total + inv.service_charge for inv in issued_invoices), Decimal("0.00"))
    )
    gross_tax = _q_money(sum((inv.tax_total for inv in issued_invoices), Decimal("0.00")))

    credit_notes = (
        (
            await session.execute(
                select(CreditNote).where(
                    CreditNote.store_id == store_id,
                    CreditNote.created_at >= day_start,
                    CreditNote.created_at < day_end,
                )
            )
        )
        .scalars()
        .all()
    )
    returns_total = _q_money(sum((cn.refund_total for cn in credit_notes), Decimal("0.00")))
    returns_taxable = _q_money(sum((cn.taxable_total for cn in credit_notes), Decimal("0.00")))
    returns_tax = _q_money(sum((cn.tax_total for cn in credit_notes), Decimal("0.00")))

    net_sales = _q_money(gross_sales - returns_total)
    taxable_revenue = _q_money(gross_taxable - returns_taxable)
    tax_collected = _q_money(gross_tax - returns_tax)

    # Customer Udhaar collections received during the business day
    collection_rows = (
        (
            await session.execute(
                select(CreditLedger.amount).where(
                    CreditLedger.store_id == store_id,
                    CreditLedger.party_type == "customer",
                    CreditLedger.entry_type == "credit",
                    CreditLedger.reference_type == "collection",
                    CreditLedger.created_at >= day_start,
                    CreditLedger.created_at < day_end,
                )
            )
        )
        .scalars()
        .all()
    )
    udhaar_collected_today = _q_money(sum(collection_rows, Decimal("0.00")))

    # Payment mode breakdown on issued invoices paid on target_date
    issued_inv_ids = [inv.id for inv in issued_invoices]
    payment_split: list[PaymentSplitItem] = []
    if issued_inv_ids:
        payments = (
            (
                await session.execute(
                    select(Payment).where(
                        Payment.store_id == store_id,
                        Payment.invoice_id.in_(issued_inv_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        by_method_amt: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        by_method_cnt: dict[str, int] = defaultdict(int)
        for p in payments:
            by_method_amt[p.method] += p.amount
            by_method_cnt[p.method] += 1
        total_paid_modes = _q_money(sum(by_method_amt.values(), Decimal("0.00")))
        for method, amt in sorted(by_method_amt.items(), key=lambda kv: kv[1], reverse=True):
            q_amt = _q_money(amt)
            share = (
                ((q_amt / total_paid_modes) * HUNDRED).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
                if total_paid_modes > Decimal("0.00")
                else Decimal("0.00")
            )
            payment_split.append(
                PaymentSplitItem(
                    method=method,
                    amount=q_amt,
                    count=by_method_cnt[method],
                    share_percent=share,
                )
            )

    # Top SKUs (OrderLines from issued invoices less same-day CreditNoteLines)
    issued_order_ids = [inv.order_id for inv in issued_invoices]
    cn_ids = [cn.id for cn in credit_notes]
    sku_buckets: dict[tuple[UUID, str, str], dict[str, object]] = {}

    if issued_order_ids:
        order_lines = (
            (
                await session.execute(
                    select(OrderLine).where(
                        OrderLine.store_id == store_id,
                        OrderLine.order_id.in_(issued_order_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        for ol in order_lines:
            key = (ol.product_id, ol.product_name, ol.unit_code)
            bucket = sku_buckets.setdefault(
                key,
                {"qty": Decimal("0.0000"), "rev": Decimal("0.00"), "orders": set()},
            )
            bucket["qty"] = bucket["qty"] + ol.qty_sold  # type: ignore[operator]
            bucket["rev"] = bucket["rev"] + ol.line_total  # type: ignore[operator]
            bucket["orders"].add(ol.order_id)  # type: ignore[attr-defined]

        if cn_ids:
            ret_lines = (
                (
                    await session.execute(
                        select(CreditNoteLine).where(
                            CreditNoteLine.store_id == store_id,
                            CreditNoteLine.credit_note_id.in_(cn_ids),
                        )
                    )
                )
                .scalars()
                .all()
            )
            ol_by_id = {ol.id: ol for ol in order_lines}
            for rl in ret_lines:
                orig_ol = ol_by_id.get(rl.order_line_id)
                if orig_ol is None:
                    continue
                key = (orig_ol.product_id, orig_ol.product_name, orig_ol.unit_code)
                if key in sku_buckets:
                    sku_buckets[key]["qty"] = max(
                        Decimal("0.0000"),
                        sku_buckets[key]["qty"] - rl.qty_returned,  # type: ignore[operator]
                    )
                    sku_buckets[key]["rev"] = max(
                        Decimal("0.00"),
                        sku_buckets[key]["rev"] - rl.line_total,  # type: ignore[operator]
                    )

    top_skus: list[TopSkuStat] = []
    for (prod_id, name, ucode), stats in sku_buckets.items():
        qty_sold = stats["qty"]
        rev = stats["rev"]
        assert isinstance(qty_sold, Decimal)
        assert isinstance(rev, Decimal)
        if qty_sold <= Decimal("0.0000") and rev <= Decimal("0.00"):
            continue
        orders_set = stats["orders"]
        assert isinstance(orders_set, set)
        top_skus.append(
            TopSkuStat(
                product_id=prod_id,
                product_name=name,
                unit_code=ucode,
                qty_sold=qty_sold.quantize(QTY_SCALE, rounding=ROUND_HALF_UP),
                revenue=_q_money(rev),
                invoice_count=len(orders_set),
            )
        )
    top_skus.sort(key=lambda item: (item.revenue, item.qty_sold), reverse=True)
    top_skus = top_skus[:10]

    # Exact COGS, Gross Profit, Purchases (strictly OWNER ONLY)
    cogs: Decimal | None = None
    gross_profit: Decimal | None = None
    gross_margin_percent: Decimal | None = None
    purchases_today: Decimal | None = None

    if can_see_cost:
        outgoing_cogs = Decimal("0.0000")
        if issued_order_ids:
            sale_rows = (
                (
                    await session.execute(
                        select(StockLedger).where(
                            StockLedger.store_id == store_id,
                            StockLedger.reference_type == "order",
                            StockLedger.reference_id.in_(issued_order_ids),
                            StockLedger.movement_type.in_(["SALE", "RECIPE_CONSUME"]),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for row in sale_rows:
                outgoing_qty = max(Decimal("0.0000"), -row.qty_delta_base)
                outgoing_cogs += outgoing_qty * row.unit_cost

        returned_cogs = Decimal("0.0000")
        if cn_ids:
            ret_rows = (
                (
                    await session.execute(
                        select(StockLedger).where(
                            StockLedger.store_id == store_id,
                            StockLedger.reference_type == "credit_note",
                            StockLedger.reference_id.in_(cn_ids),
                            StockLedger.movement_type == "RETURN",
                        )
                    )
                )
                .scalars()
                .all()
            )
            for row in ret_rows:
                ret_qty = max(Decimal("0.0000"), row.qty_delta_base)
                returned_cogs += ret_qty * row.unit_cost

        cogs = _q_money(max(Decimal("0.00"), outgoing_cogs - returned_cogs))
        gross_profit = _q_money(taxable_revenue - cogs)
        gross_margin_percent = (
            ((gross_profit / taxable_revenue) * HUNDRED).quantize(
                MONEY_SCALE, rounding=ROUND_HALF_UP
            )
            if taxable_revenue > Decimal("0.00")
            else Decimal("0.00")
        )

        purchase_rows = (
            (
                await session.execute(
                    select(Purchase.grand_total).where(
                        Purchase.store_id == store_id,
                        Purchase.created_at >= day_start,
                        Purchase.created_at < day_end,
                    )
                )
            )
            .scalars()
            .all()
        )
        purchases_today = _q_money(sum(purchase_rows, Decimal("0.00")))

    # Low-stock products list
    units = {u.id: u.code for u in (await session.execute(select(Unit))).scalars().all()}
    stock_rows = (
        await session.execute(
            select(Product, StockBalance)
            .outerjoin(StockBalance, StockBalance.product_id == Product.id)
            .where(
                Product.store_id == store_id,
                Product.is_active.is_(True),
                Product.track_inventory.is_(True),
            )
            .order_by(Product.name.asc())
        )
    ).all()

    low_items: list[tuple[Decimal, LowStockDashboardItem]] = []
    for prod, bal in stock_rows:
        qty = bal.qty_on_hand_base if bal else Decimal("0.0000")
        if qty <= prod.low_stock_threshold:
            avg_c = (bal.avg_cost if bal else prod.purchase_price) if can_see_cost else None
            deficit = qty - prod.low_stock_threshold
            low_items.append(
                (
                    deficit,
                    LowStockDashboardItem(
                        product_id=prod.id,
                        sku=prod.sku,
                        product_name=prod.name,
                        base_unit_code=units.get(prod.base_unit_id, "pcs"),
                        qty_on_hand_base=qty,
                        low_stock_threshold=prod.low_stock_threshold,
                        avg_cost=avg_c,
                    ),
                )
            )

    low_items.sort(key=lambda pair: (pair[0], pair[1].product_name))
    low_stock_count = len(low_items)
    low_stock_items = [pair[1] for pair in low_items[:20]]

    # Expiring-soon batches (expiry <= target_date + 30 days, positive stock, FEFO ordered)
    exp_cutoff = biz_date + timedelta(days=30)
    exp_rows = (
        await session.execute(
            select(Batch, Product)
            .join(Product, Product.id == Batch.product_id)
            .where(
                Batch.store_id == store_id,
                Product.is_active.is_(True),
                Batch.qty_remaining_base > Decimal("0.0000"),
                Batch.expiry_date.is_not(None),
                Batch.expiry_date <= exp_cutoff,
            )
            .order_by(Batch.expiry_date.asc(), Product.name.asc())
        )
    ).all()
    expiring_batches: list[ExpiringBatchDashboardItem] = []
    for batch, prod in exp_rows:
        assert batch.expiry_date is not None
        days_left = (batch.expiry_date - biz_date).days
        expiring_batches.append(
            ExpiringBatchDashboardItem(
                batch_id=batch.id,
                product_id=prod.id,
                sku=prod.sku,
                product_name=prod.name,
                batch_number=batch.batch_number,
                expiry_date=batch.expiry_date,
                days_to_expiry=days_left,
                qty_remaining_base=batch.qty_remaining_base,
                base_unit_code=units.get(prod.base_unit_id, "pcs"),
                is_expired=days_left < 0,
            )
        )

    return DashboardReportResponse(
        business_date=biz_date,
        viewer_role=viewer_role,
        cost_hidden=not can_see_cost,
        gross_sales=gross_sales,
        taxable_revenue=taxable_revenue,
        tax_collected=tax_collected,
        returns_total=returns_total,
        net_sales=net_sales,
        invoice_count=len(issued_invoices),
        credit_note_count=len(credit_notes),
        voided_count=voided_count,
        udhaar_collected_today=udhaar_collected_today,
        cogs=cogs,
        gross_profit=gross_profit,
        gross_margin_percent=gross_margin_percent,
        purchases_today=purchases_today,
        top_skus=top_skus,
        payment_split=payment_split,
        low_stock_count=low_stock_count,
        low_stock_items=low_stock_items,
        expiring_soon_count=len(expiring_batches),
        expiring_soon_batches=expiring_batches[:25],
    )
