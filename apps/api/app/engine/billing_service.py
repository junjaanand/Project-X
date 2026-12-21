"""Day 6 billing service: invoice issuance, split payments, voiding, credit notes, share URLs."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from urllib.parse import quote
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.errors import DomainError
from app.engine.gst_calculator import InvoiceResult
from app.engine.hooks import HookBus, HookContext
from app.engine.inventory_ledger import record_movement
from app.engine.invoice_numbering import acquire_next_doc_number
from app.engine.outbox import enqueue_outbox_event
from app.models.billing import CreditNote, CreditNoteLine, Invoice, Payment
from app.models.catalog import Product
from app.models.foundation import AuditLog, Store, StoreConfig
from app.models.inventory_orders import Order, OrderLine

MONEY_SCALE = Decimal("0.01")
ONE_RUPEE = Decimal("1")
QTY_SCALE = Decimal("0.0001")

DOCUMENT_TITLES = {
    "tax_invoice": "TAX INVOICE",
    "bill_of_supply": "BILL OF SUPPLY",
    "retail_receipt": "RETAIL RECEIPT",
}


@dataclass(frozen=True)
class ReturnLineInput:
    order_line_id: UUID
    qty_returned: Decimal
    restock: bool = True


def derive_document_type(store: Store, billing_cfg: dict[str, Any]) -> tuple[str, str]:
    """Return (invoices.document_type, invoice_counters.doc_type) from registration & config."""
    if store.registration_type == "regular" and billing_cfg.get("gst_enabled", True):
        return "tax_invoice", "tax_invoice"
    if store.registration_type == "composition":
        return "bill_of_supply", "bill_of_supply"
    return "retail_receipt", "receipt"


def _default_prefix(store: Store, billing_cfg: dict[str, Any]) -> str:
    configured = str(billing_cfg.get("invoice_prefix") or "").strip().upper()
    if configured:
        return configured[:6]
    if store.registration_type == "regular" and billing_cfg.get("gst_enabled", True):
        return "INV"
    if store.registration_type == "composition":
        return "BOS"
    return "RCP"


def build_upi_uri(store: Store, *, amount: Decimal, invoice_number: str) -> str | None:
    """Construct standard NPCI UPI deep-link URI when store upi_vpa is configured."""
    if not store.upi_vpa or amount <= Decimal("0.00"):
        return None
    vpa = store.upi_vpa.strip()
    payee_name = quote((store.legal_name or store.name).strip(), safe="")
    tr = quote(invoice_number, safe="")
    tn = quote(f"Invoice {invoice_number}", safe="")
    am = f"{amount.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP):.2f}"
    return f"upi://pay?pa={quote(vpa, safe='@._-')}&pn={payee_name}&tr={tr}&tn={tn}&am={am}&cu=INR"


def _format_whatsapp_digits(phone: str | None) -> str:
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 10:
        return f"91{digits}"
    return digits


def build_whatsapp_share_url(
    store: Store,
    invoice: Invoice,
    *,
    buyer_phone: str | None = None,
    upi_uri: str | None = None,
) -> str:
    """Generate a prefilled WhatsApp click-to-chat URL for sharing an invoice & UPI link."""
    doc_label = DOCUMENT_TITLES.get(invoice.document_type, "INVOICE").title()
    balance_due = max(
        Decimal("0.00"), (invoice.grand_total - invoice.paid_total).quantize(MONEY_SCALE)
    )
    lines = [
        f"*{store.name}*",
        f"{doc_label}: {invoice.invoice_number}",
        f"Date: {invoice.invoice_date.isoformat()}",
        f"Total: Rs. {invoice.grand_total:.2f}",
    ]
    if invoice.status == "voided":
        lines.append("Status: VOIDED")
    elif balance_due > Decimal("0.00"):
        lines.append(f"Balance Due: Rs. {balance_due:.2f}")
        if upi_uri:
            lines.append(f"Pay via UPI: {upi_uri}")
    else:
        lines.append("Status: PAID")

    text_param = quote("\n".join(lines), safe="")
    digits = _format_whatsapp_digits(buyer_phone or invoice.buyer_phone)
    if digits:
        return f"https://wa.me/{digits}?text={text_param}"
    return f"https://wa.me/?text={text_param}"


async def issue_invoice_for_order(
    session: AsyncSession,
    *,
    order: Order,
    lines: list[OrderLine],
    calc: InvoiceResult | None = None,
    user_id: UUID | None = None,
    series_code: str = "MAIN",
    store: Store | None = None,
    billing_cfg: dict[str, Any] | None = None,
    forced_invoice_number: str | None = None,
    forced_series_code: str | None = None,
    forced_fy: str | None = None,
    is_provisional: bool = False,
    has_tax_drift: bool = False,
    sync_metadata: dict[str, Any] | None = None,
) -> Invoice:
    """Create an immutable GST Invoice / Bill of Supply / Retail Receipt inside the billing tx."""
    existing = (
        await session.execute(select(Invoice).where(Invoice.order_id == order.id))
    ).scalar_one_or_none()
    if existing is not None:
        return existing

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

    doc_type, counter_doc_type = derive_document_type(store, billing_cfg)
    meta = order.metadata_json or {}
    effective_series = str(meta.get("series_code") or series_code or "MAIN").strip().upper()[:12]
    inv_date = datetime.now(UTC).date()
    if forced_invoice_number:
        invoice_number = forced_invoice_number
        fy = forced_fy or str(meta.get("financial_year") or "").strip()
        if not fy:
            from app.services.onboarding import current_indian_financial_year

            fy = current_indian_financial_year(inv_date)
        clean_series = (forced_series_code or effective_series)[:12]
    else:
        invoice_number, fy, clean_series = await acquire_next_doc_number(
            session,
            store_id=order.store_id,
            doc_type=counter_doc_type,
            series_code=effective_series,
            default_prefix=_default_prefix(store, billing_cfg),
            doc_date=inv_date,
        )

    if calc is not None and not has_tax_drift:
        taxable_total = calc.subtotal_taxable
        service_charge = calc.service_charge
        cgst_total = calc.cgst_total
        sgst_total = calc.sgst_total
        igst_total = calc.igst_total
        tax_total = calc.tax_total
        round_off = calc.round_off
        grand_total = calc.grand_total
    else:
        cgst_total = sum(
            (line.cgst_amount for line in lines), Decimal("0.00")
        ).quantize(MONEY_SCALE)
        sgst_total = sum(
            (line.sgst_amount for line in lines), Decimal("0.00")
        ).quantize(MONEY_SCALE)
        igst_total = sum(
            (line.igst_amount for line in lines), Decimal("0.00")
        ).quantize(MONEY_SCALE)
        taxable_total = order.subtotal
        service_charge = order.service_charge
        tax_total = order.tax_total
        round_off = order.round_off
        grand_total = order.grand_total

    pos_state = str(meta.get("place_of_supply_state") or store.state_code).strip()[:4]
    buyer_name = str(meta["buyer_name"]).strip()[:200] if meta.get("buyer_name") else None
    buyer_phone = str(meta["buyer_phone"]).strip()[:32] if meta.get("buyer_phone") else None
    buyer_gstin = (
        str(meta["buyer_gstin"]).strip().upper()[:15] if meta.get("buyer_gstin") else None
    )

    invoice = Invoice(
        store_id=order.store_id,
        order_id=order.id,
        invoice_number=invoice_number,
        financial_year=fy,
        series_code=clean_series,
        document_type=doc_type,
        invoice_date=inv_date,
        buyer_name=buyer_name,
        buyer_phone=buyer_phone,
        buyer_gstin=buyer_gstin,
        place_of_supply_state=pos_state,
        taxable_total=taxable_total,
        service_charge=service_charge,
        cgst_total=cgst_total,
        sgst_total=sgst_total,
        igst_total=igst_total,
        tax_total=tax_total,
        round_off=round_off,
        grand_total=grand_total,
        paid_total=Decimal("0.00"),
        status="issued",
        is_provisional=is_provisional,
        has_tax_drift=has_tax_drift,
        sync_metadata=sync_metadata or {},
        created_by=user_id,
    )
    session.add(invoice)
    await session.flush()

    session.add(
        AuditLog(
            store_id=order.store_id,
            actor_user_id=user_id,
            action="invoice.issued",
            entity_type="invoice",
            entity_id=str(invoice.id),
            metadata_json={
                "invoice_number": invoice.invoice_number,
                "document_type": invoice.document_type,
                "order_id": str(order.id),
                "grand_total": str(invoice.grand_total),
            },
        )
    )
    return invoice


async def record_split_payments(
    session: AsyncSession,
    *,
    store_id: UUID,
    invoice_id: UUID,
    tenders: list[tuple[str, Decimal, str | None]],
    user_id: UUID | None,
    hook_bus: HookBus,
) -> tuple[Invoice, Order, list[Payment]]:
    """Record 1+ split payment tenders atomically and mark order paid when settled."""
    if not tenders:
        raise DomainError("EMPTY_PAYMENT", "At least one payment tender is required.")

    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None:
        raise DomainError("INVOICE_NOT_FOUND", "Invoice not found in store.", status_code=404)
    if invoice.status == "voided":
        raise DomainError(
            "INVOICE_VOIDED",
            f"Cannot record payment on voided invoice {invoice.invoice_number}.",
            status_code=422,
        )

    order = (
        await session.execute(select(Order).where(Order.id == invoice.order_id).with_for_update())
    ).scalar_one()

    remaining_due = (invoice.grand_total - invoice.paid_total).quantize(MONEY_SCALE)
    if remaining_due <= Decimal("0.00"):
        raise DomainError(
            "ALREADY_PAID",
            f"Invoice {invoice.invoice_number} is already fully paid.",
            status_code=422,
        )

    normalized_tenders: list[tuple[str, Decimal, str | None]] = []
    batch_total = Decimal("0.00")
    for method, raw_amt, ref_code in tenders:
        amt = raw_amt.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
        if amt <= Decimal("0.00"):
            raise DomainError("INVALID_PAYMENT_AMOUNT", "Payment amount must be greater than zero.")
        batch_total = (batch_total + amt).quantize(MONEY_SCALE)
        normalized_tenders.append((method, amt, ref_code.strip()[:100] if ref_code else None))

    if batch_total > remaining_due:
        raise DomainError(
            "OVERPAYMENT_NOT_ALLOWED",
            f"Payment total ({batch_total:.2f}) exceeds remaining balance ({remaining_due:.2f}).",
            status_code=422,
            details={"remaining_due": str(remaining_due), "attempted": str(batch_total)},
        )

    now = datetime.now(UTC)
    created_payments: list[Payment] = []
    for method, amt, ref_code in normalized_tenders:
        p = Payment(
            store_id=store_id,
            invoice_id=invoice.id,
            order_id=order.id,
            method=method,
            amount=amt,
            reference_code=ref_code,
            received_by=user_id,
            paid_at=now,
        )
        session.add(p)
        created_payments.append(p)

    invoice.paid_total = (invoice.paid_total + batch_total).quantize(MONEY_SCALE)
    fully_paid = invoice.paid_total == invoice.grand_total
    if fully_paid and order.status == "billed":
        order.status = "paid"
        order.version += 1
        order.updated_at = now

    await session.flush()

    hook_ctx = HookContext(
        session=session,
        store_id=store_id,
        user_id=user_id,
        order=order,
        data={
            "invoice": invoice,
            "payments": created_payments,
            "fully_paid": fully_paid,
        },
    )
    await hook_bus.emit("on_payment", hook_ctx)

    session.add(
        AuditLog(
            store_id=store_id,
            actor_user_id=user_id,
            action="payment.recorded",
            entity_type="invoice",
            entity_id=str(invoice.id),
            metadata_json={
                "invoice_number": invoice.invoice_number,
                "methods": [
                    {"method": p.method, "amount": str(p.amount)} for p in created_payments
                ],
                "paid_total": str(invoice.paid_total),
                "fully_paid": fully_paid,
            },
        )
    )
    await enqueue_outbox_event(
        session,
        store_id=store_id,
        event_type="invoice.paid" if fully_paid else "payment.recorded",
        payload={
            "invoice_id": str(invoice.id),
            "invoice_number": invoice.invoice_number,
            "order_id": str(order.id),
            "paid_total": str(invoice.paid_total),
            "grand_total": str(invoice.grand_total),
            "fully_paid": fully_paid,
        },
    )
    return invoice, order, created_payments


async def void_unpaid_invoice(
    session: AsyncSession,
    *,
    store_id: UUID,
    invoice_id: UUID,
    reason: str,
    user_id: UUID | None,
    hook_bus: HookBus,
) -> tuple[Invoice, Order]:
    """Cancel an unpaid invoice with audit log and compensating RETURN stock entries."""
    clean_reason = reason.strip()
    if len(clean_reason) < 3:
        raise DomainError("INVALID_VOID_REASON", "A clear cancellation reason is required.")

    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None:
        raise DomainError("INVOICE_NOT_FOUND", "Invoice not found in store.", status_code=404)
    if invoice.status == "voided":
        raise DomainError(
            "ALREADY_VOIDED",
            f"Invoice {invoice.invoice_number} is already voided.",
            status_code=409,
        )

    existing_payment = (
        await session.execute(select(Payment.id).where(Payment.invoice_id == invoice.id).limit(1))
    ).scalar_one_or_none()
    if invoice.paid_total > Decimal("0.00") or existing_payment is not None:
        raise DomainError(
            "CANNOT_VOID_PAID_INVOICE",
            "Cannot void an invoice with recorded payments. Issue a credit note instead.",
            status_code=422,
        )

    order = (
        await session.execute(select(Order).where(Order.id == invoice.order_id).with_for_update())
    ).scalar_one()

    now = datetime.now(UTC)
    invoice.status = "voided"
    invoice.void_reason = clean_reason[:240]
    invoice.voided_by = user_id
    invoice.voided_at = now

    if order.status != "voided":
        order.status = "voided"
        order.version += 1
        order.updated_at = now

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
    prod_ids = list({line.product_id for line in lines})
    products_map = (
        {
            p.id: p
            for p in (await session.execute(select(Product).where(Product.id.in_(prod_ids))))
            .scalars()
            .all()
        }
        if prod_ids
        else {}
    )

    for line in sorted(lines, key=lambda r: str(r.product_id)):
        prod = products_map.get(line.product_id)
        if prod is None or not prod.track_inventory or prod.is_composite_recipe:
            continue
        await record_movement(
            session,
            store_id=store_id,
            product_id=prod.id,
            movement_type="RETURN",
            qty_delta_base=line.qty_base,
            unit_cost=prod.purchase_price,
            reference_type="invoice_void",
            reference_id=invoice.id,
            batch_id=line.batch_id,
            notes=f"Void {invoice.invoice_number}: {clean_reason[:120]}",
            created_by=user_id,
            allow_negative_stock=True,
        )

    await session.flush()

    await hook_bus.emit(
        "on_void",
        HookContext(
            session=session,
            store_id=store_id,
            user_id=user_id,
            order=order,
            data={
                "mode": "void",
                "invoice": invoice,
                "reason": invoice.void_reason,
                "lines": lines,
                "products_map": products_map,
            },
        ),
    )

    session.add(
        AuditLog(
            store_id=store_id,
            actor_user_id=user_id,
            action="invoice.voided",
            entity_type="invoice",
            entity_id=str(invoice.id),
            metadata_json={
                "invoice_number": invoice.invoice_number,
                "order_id": str(order.id),
                "reason": invoice.void_reason,
            },
        )
    )
    await enqueue_outbox_event(
        session,
        store_id=store_id,
        event_type="invoice.voided",
        payload={
            "invoice_id": str(invoice.id),
            "invoice_number": invoice.invoice_number,
            "order_id": str(order.id),
            "reason": invoice.void_reason,
        },
    )
    return invoice, order


async def create_credit_note(
    session: AsyncSession,
    *,
    store_id: UUID,
    invoice_id: UUID,
    reason: str,
    refund_method: str,
    return_items: list[ReturnLineInput],
    user_id: UUID | None,
    hook_bus: HookBus,
    series_code: str = "MAIN",
) -> tuple[CreditNote, list[CreditNoteLine]]:
    """Issue a partial/full credit note against an issued invoice with optional restock."""
    clean_reason = reason.strip()
    if len(clean_reason) < 3:
        raise DomainError("INVALID_RETURN_REASON", "A return reason is required.")
    if not return_items:
        raise DomainError("EMPTY_RETURN", "Select at least one item line to return.")

    seen_lines: set[UUID] = set()
    for item in return_items:
        if item.order_line_id in seen_lines:
            raise DomainError(
                "DUPLICATE_RETURN_LINE",
                "Each order line may appear only once per credit note request.",
            )
        seen_lines.add(item.order_line_id)

    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None:
        raise DomainError("INVOICE_NOT_FOUND", "Invoice not found in store.", status_code=404)
    if invoice.status == "voided":
        raise DomainError(
            "INVOICE_VOIDED",
            f"Cannot issue credit note on voided invoice {invoice.invoice_number}.",
            status_code=422,
        )

    order = (
        await session.execute(select(Order).where(Order.id == invoice.order_id))
    ).scalar_one()
    order_lines = {
        line.id: line
        for line in (
            await session.execute(select(OrderLine).where(OrderLine.order_id == order.id))
        )
        .scalars()
        .all()
    }
    prev_cn_lines = (
        (
            await session.execute(
                select(CreditNoteLine).where(CreditNoteLine.order_line_id.in_(order_lines.keys()))
            )
        )
        .scalars()
        .all()
        if order_lines
        else []
    )

    prev_qty_by_line: dict[UUID, Decimal] = {}
    prev_base_by_line: dict[UUID, Decimal] = {}
    prev_taxable_by_line: dict[UUID, Decimal] = {}
    prev_cgst_by_line: dict[UUID, Decimal] = {}
    prev_sgst_by_line: dict[UUID, Decimal] = {}
    prev_igst_by_line: dict[UUID, Decimal] = {}
    prev_total_by_line: dict[UUID, Decimal] = {}

    for prev in prev_cn_lines:
        pid = prev.order_line_id
        prev_qty_by_line[pid] = prev_qty_by_line.get(pid, Decimal("0.0000")) + prev.qty_returned
        prev_base_by_line[pid] = prev_base_by_line.get(pid, Decimal("0.0000")) + prev.qty_base
        prev_taxable_by_line[pid] = (
            prev_taxable_by_line.get(pid, Decimal("0.00")) + prev.taxable_amount
        )
        prev_cgst_by_line[pid] = prev_cgst_by_line.get(pid, Decimal("0.00")) + prev.cgst_amount
        prev_sgst_by_line[pid] = prev_sgst_by_line.get(pid, Decimal("0.00")) + prev.sgst_amount
        prev_igst_by_line[pid] = prev_igst_by_line.get(pid, Decimal("0.00")) + prev.igst_amount
        prev_total_by_line[pid] = prev_total_by_line.get(pid, Decimal("0.00")) + prev.line_total

    cfg_row = (
        await session.execute(select(StoreConfig).where(StoreConfig.store_id == store_id))
    ).scalar_one_or_none()
    cfg = cfg_row.config if cfg_row and isinstance(cfg_row.config, dict) else {}
    billing_cfg = cfg.get("billing", {}) if isinstance(cfg.get("billing"), dict) else {}
    round_off_enabled = bool(billing_cfg.get("round_off_enabled", True))

    prod_ids = list({ol.product_id for ol in order_lines.values()})
    products_map = (
        {
            p.id: p
            for p in (await session.execute(select(Product).where(Product.id.in_(prod_ids))))
            .scalars()
            .all()
        }
        if prod_ids
        else {}
    )

    taxable_sum = Decimal("0.00")
    cgst_sum = Decimal("0.00")
    sgst_sum = Decimal("0.00")
    igst_sum = Decimal("0.00")
    pre_round_refund = Decimal("0.00")
    prepared_lines: list[
        tuple[OrderLine, Decimal, Decimal, bool, Decimal, Decimal, Decimal, Decimal, Decimal]
    ] = []

    for item in return_items:
        ol = order_lines.get(item.order_line_id)
        if ol is None:
            raise DomainError(
                "RETURN_LINE_NOT_IN_INVOICE",
                "Order line does not belong to this invoice.",
                status_code=404,
            )

        qty_ret = item.qty_returned.quantize(QTY_SCALE, rounding=ROUND_HALF_UP)
        if qty_ret <= Decimal("0.0000"):
            raise DomainError("INVALID_RETURN_QTY", "Return quantity must be positive.")

        already_qty = prev_qty_by_line.get(ol.id, Decimal("0.0000"))
        remaining_qty = (ol.qty_sold - already_qty).quantize(QTY_SCALE)
        if qty_ret > remaining_qty:
            raise DomainError(
                "RETURN_QTY_EXCEEDED",
                f"Cannot return {qty_ret} of '{ol.product_name}'; only {remaining_qty} remaining.",
                status_code=422,
                details={
                    "order_line_id": str(ol.id),
                    "remaining_qty": str(remaining_qty),
                    "requested_qty": str(qty_ret),
                },
            )

        orig_line_tax = (ol.cgst_amount + ol.sgst_amount + ol.igst_amount).quantize(MONEY_SCALE)
        orig_taxable = (ol.line_total - orig_line_tax).quantize(MONEY_SCALE)

        if qty_ret == remaining_qty:
            qty_base = (ol.qty_base - prev_base_by_line.get(ol.id, Decimal("0.0000"))).quantize(
                QTY_SCALE
            )
            ret_cgst = (ol.cgst_amount - prev_cgst_by_line.get(ol.id, Decimal("0.00"))).quantize(
                MONEY_SCALE
            )
            ret_sgst = (ol.sgst_amount - prev_sgst_by_line.get(ol.id, Decimal("0.00"))).quantize(
                MONEY_SCALE
            )
            ret_igst = (ol.igst_amount - prev_igst_by_line.get(ol.id, Decimal("0.00"))).quantize(
                MONEY_SCALE
            )
            ret_total = (ol.line_total - prev_total_by_line.get(ol.id, Decimal("0.00"))).quantize(
                MONEY_SCALE
            )
            ret_taxable = (ret_total - ret_cgst - ret_sgst - ret_igst).quantize(MONEY_SCALE)
        else:
            ratio = qty_ret / ol.qty_sold
            qty_base = (ol.qty_base * ratio).quantize(QTY_SCALE, rounding=ROUND_HALF_UP)
            ret_cgst = (ol.cgst_amount * ratio).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
            ret_sgst = (ol.sgst_amount * ratio).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
            ret_igst = (ol.igst_amount * ratio).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
            ret_total = (ol.line_total * ratio).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
            ret_taxable = (ret_total - ret_cgst - ret_sgst - ret_igst).quantize(MONEY_SCALE)
            if ret_taxable < Decimal("0.00") or ret_taxable > orig_taxable:
                ret_taxable = (orig_taxable * ratio).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)

        prepared_lines.append(
            (
                ol,
                qty_ret,
                qty_base,
                item.restock,
                ret_taxable,
                ret_cgst,
                ret_sgst,
                ret_igst,
                ret_total,
            )
        )
        taxable_sum = (taxable_sum + ret_taxable).quantize(MONEY_SCALE)
        cgst_sum = (cgst_sum + ret_cgst).quantize(MONEY_SCALE)
        sgst_sum = (sgst_sum + ret_sgst).quantize(MONEY_SCALE)
        igst_sum = (igst_sum + ret_igst).quantize(MONEY_SCALE)
        pre_round_refund = (pre_round_refund + ret_total).quantize(MONEY_SCALE)

    tax_sum = (cgst_sum + sgst_sum + igst_sum).quantize(MONEY_SCALE)
    if round_off_enabled:
        refund_total = pre_round_refund.quantize(ONE_RUPEE, rounding=ROUND_HALF_UP).quantize(
            MONEY_SCALE
        )
        round_off = (refund_total - pre_round_refund).quantize(MONEY_SCALE)
    else:
        refund_total = pre_round_refund
        round_off = Decimal("0.00")

    cn_number, fy, clean_series = await acquire_next_doc_number(
        session,
        store_id=store_id,
        doc_type="credit_note",
        series_code=series_code,
        default_prefix="CN",
        doc_date=datetime.now(UTC).date(),
    )

    # Single immutable INSERT with final totals (app_user is INSERT-only on credit_notes)
    cn = CreditNote(
        store_id=store_id,
        original_invoice_id=invoice.id,
        credit_note_number=cn_number,
        financial_year=fy,
        series_code=clean_series,
        reason=clean_reason[:240],
        taxable_total=taxable_sum,
        cgst_total=cgst_sum,
        sgst_total=sgst_sum,
        igst_total=igst_sum,
        tax_total=tax_sum,
        round_off=round_off,
        refund_total=refund_total,
        refund_method=refund_method,
        created_by=user_id,
    )
    session.add(cn)
    await session.flush()

    created_lines: list[CreditNoteLine] = []
    restock_entries: list[tuple[Product, OrderLine, Decimal]] = []
    for (
        ol,
        qty_ret,
        qty_base,
        restock,
        ret_taxable,
        ret_cgst,
        ret_sgst,
        ret_igst,
        ret_total,
    ) in prepared_lines:
        cn_line = CreditNoteLine(
            store_id=store_id,
            credit_note_id=cn.id,
            order_line_id=ol.id,
            product_id=ol.product_id,
            product_name=ol.product_name,
            hsn_sac_code=ol.hsn_sac_code,
            qty_returned=qty_ret,
            qty_base=qty_base,
            restock=restock,
            taxable_amount=ret_taxable,
            cgst_amount=ret_cgst,
            sgst_amount=ret_sgst,
            igst_amount=ret_igst,
            line_total=ret_total,
        )
        session.add(cn_line)
        created_lines.append(cn_line)

        prod = products_map.get(ol.product_id)
        if restock and prod is not None and prod.track_inventory and not prod.is_composite_recipe:
            restock_entries.append((prod, ol, qty_base))

    for prod, ol, qty_base in sorted(restock_entries, key=lambda row: str(row[0].id)):
        await record_movement(
            session,
            store_id=store_id,
            product_id=prod.id,
            movement_type="RETURN",
            qty_delta_base=qty_base,
            unit_cost=prod.purchase_price,
            reference_type="credit_note",
            reference_id=cn.id,
            batch_id=ol.batch_id,
            notes=f"Return {cn.credit_note_number}",
            created_by=user_id,
            allow_negative_stock=True,
        )

    await session.flush()

    await hook_bus.emit(
        "on_void",
        HookContext(
            session=session,
            store_id=store_id,
            user_id=user_id,
            order=order,
            data={"mode": "credit_note", "invoice": invoice, "credit_note": cn},
        ),
    )

    session.add(
        AuditLog(
            store_id=store_id,
            actor_user_id=user_id,
            action="credit_note.issued",
            entity_type="credit_note",
            entity_id=str(cn.id),
            metadata_json={
                "credit_note_number": cn.credit_note_number,
                "original_invoice_id": str(invoice.id),
                "original_invoice_number": invoice.invoice_number,
                "refund_total": str(cn.refund_total),
                "refund_method": cn.refund_method,
            },
        )
    )
    await enqueue_outbox_event(
        session,
        store_id=store_id,
        event_type="credit_note.issued",
        payload={
            "credit_note_id": str(cn.id),
            "credit_note_number": cn.credit_note_number,
            "original_invoice_id": str(invoice.id),
            "refund_total": str(cn.refund_total),
        },
    )
    return cn, created_lines
