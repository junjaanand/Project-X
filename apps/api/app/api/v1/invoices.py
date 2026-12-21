"""Invoices, split payments, unpaid voiding, credit notes, A4 PDF, and WhatsApp share endpoints."""

from decimal import Decimal
from functools import partial
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import StoreContext, get_store_context, require_roles
from app.engine.billing_service import (
    ReturnLineInput,
    build_upi_uri,
    build_whatsapp_share_url,
    create_credit_note,
    record_split_payments,
    void_unpaid_invoice,
)
from app.engine.hooks import HookBus
from app.engine.invoice_pdf import render_credit_note_pdf, render_invoice_pdf
from app.engine.order_lifecycle import OrderLifecycleEngine, default_hook_bus
from app.engine.outbox import dispatch_store_outbox
from app.models.billing import CreditNote, CreditNoteLine, Invoice, Payment
from app.models.foundation import Store, StoreConfig
from app.models.inventory_orders import Batch, Order, OrderLine
from app.schemas.billing import (
    CreateCreditNoteRequest,
    CreateInvoiceFromOrderRequest,
    CreditNoteLineOut,
    CreditNoteOut,
    InvoiceLineOut,
    InvoiceOut,
    PaymentOut,
    RecordPaymentsRequest,
    StoreHeaderOut,
    VoidInvoiceRequest,
)

invoices_router = APIRouter(prefix="/invoices", tags=["invoices"])
credit_notes_router = APIRouter(prefix="/credit-notes", tags=["credit-notes"])
_order_engine = OrderLifecycleEngine()
_hook_bus: HookBus = default_hook_bus


async def _load_store_header(
    session: AsyncSession, store_id: UUID
) -> tuple[Store, StoreHeaderOut]:
    store = (await session.execute(select(Store).where(Store.id == store_id))).scalar_one()
    cfg_row = (
        await session.execute(select(StoreConfig).where(StoreConfig.store_id == store_id))
    ).scalar_one_or_none()
    cfg = cfg_row.config if cfg_row and isinstance(cfg_row.config, dict) else {}
    billing_cfg = cfg.get("billing", {}) if isinstance(cfg.get("billing"), dict) else {}
    receipt_fmt = str(billing_cfg.get("receipt_format") or "thermal_80mm")
    return store, StoreHeaderOut(
        id=store.id,
        name=store.name,
        legal_name=store.legal_name,
        gstin=store.gstin,
        registration_type=store.registration_type,
        state_code=store.state_code,
        phone=store.phone,
        address=store.address,
        upi_vpa=store.upi_vpa,
        receipt_format=receipt_fmt,
    )


async def _serialize_credit_note(
    session: AsyncSession, cn: CreditNote
) -> CreditNoteOut:
    cn_lines = (
        (
            await session.execute(
                select(CreditNoteLine)
                .where(CreditNoteLine.credit_note_id == cn.id)
                .order_by(CreditNoteLine.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return CreditNoteOut(
        id=cn.id,
        original_invoice_id=cn.original_invoice_id,
        credit_note_number=cn.credit_note_number,
        financial_year=cn.financial_year,
        series_code=cn.series_code,
        reason=cn.reason,
        taxable_total=cn.taxable_total,
        cgst_total=cn.cgst_total,
        sgst_total=cn.sgst_total,
        igst_total=cn.igst_total,
        tax_total=cn.tax_total,
        round_off=cn.round_off,
        refund_total=cn.refund_total,
        refund_method=cn.refund_method,
        lines=[
            CreditNoteLineOut(
                id=line.id,
                order_line_id=line.order_line_id,
                product_id=line.product_id,
                product_name=line.product_name,
                hsn_sac_code=line.hsn_sac_code,
                qty_returned=line.qty_returned,
                qty_base=line.qty_base,
                restock=line.restock,
                taxable_amount=line.taxable_amount,
                cgst_amount=line.cgst_amount,
                sgst_amount=line.sgst_amount,
                igst_amount=line.igst_amount,
                line_total=line.line_total,
            )
            for line in cn_lines
        ],
        created_at=cn.created_at,
    )


def _invoice_upi_uri(store: Store, invoice: Invoice) -> tuple[Decimal, str | None]:
    balance_due = max(
        Decimal("0.00"), (invoice.grand_total - invoice.paid_total).quantize(Decimal("0.01"))
    )
    if invoice.status == "voided":
        return balance_due, None
    collectible = balance_due if balance_due > Decimal("0.00") else invoice.grand_total
    upi_uri = build_upi_uri(
        store, amount=collectible, invoice_number=invoice.invoice_number
    )
    return balance_due, upi_uri


async def _load_lines_and_payments(
    session: AsyncSession, invoice: Invoice
) -> tuple[list[OrderLine], list[Payment]]:
    lines = list(
        (
            await session.execute(
                select(OrderLine)
                .where(OrderLine.order_id == invoice.order_id)
                .order_by(OrderLine.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    payments = list(
        (
            await session.execute(
                select(Payment)
                .where(Payment.invoice_id == invoice.id)
                .order_by(Payment.paid_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return lines, payments


async def _serialize_invoice(session: AsyncSession, invoice: Invoice) -> InvoiceOut:
    store, store_out = await _load_store_header(session, invoice.store_id)
    lines, payments = await _load_lines_and_payments(session, invoice)
    order_meta = (
        await session.execute(select(Order.metadata_json).where(Order.id == invoice.order_id))
    ).scalar_one_or_none() or {}
    batch_ids = list({ln.batch_id for ln in lines if ln.batch_id is not None})
    batches_by_id: dict[UUID, Batch] = {}
    if batch_ids:
        batches_by_id = {
            b.id: b
            for b in (await session.execute(select(Batch).where(Batch.id.in_(batch_ids))))
            .scalars()
            .all()
        }
    cns = (
        (
            await session.execute(
                select(CreditNote)
                .where(CreditNote.original_invoice_id == invoice.id)
                .order_by(CreditNote.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    cn_outs = [await _serialize_credit_note(session, cn) for cn in cns]

    balance_due, upi_uri = _invoice_upi_uri(store, invoice)
    wa_url = build_whatsapp_share_url(store, invoice, upi_uri=upi_uri)
    raw_warns = order_meta.get("near_expiry_warnings")
    warnings_list = raw_warns if isinstance(raw_warns, list) else []

    return InvoiceOut(
        id=invoice.id,
        order_id=invoice.order_id,
        invoice_number=invoice.invoice_number,
        financial_year=invoice.financial_year,
        series_code=invoice.series_code,
        document_type=invoice.document_type,
        invoice_date=invoice.invoice_date,
        buyer_name=invoice.buyer_name,
        buyer_phone=invoice.buyer_phone,
        buyer_gstin=invoice.buyer_gstin,
        doctor_name=str(order_meta["doctor_name"]) if order_meta.get("doctor_name") else None,
        patient_name=str(order_meta["patient_name"]) if order_meta.get("patient_name") else None,
        near_expiry_warnings=warnings_list,
        place_of_supply_state=invoice.place_of_supply_state,
        taxable_total=invoice.taxable_total,
        service_charge=invoice.service_charge,
        cgst_total=invoice.cgst_total,
        sgst_total=invoice.sgst_total,
        igst_total=invoice.igst_total,
        tax_total=invoice.tax_total,
        round_off=invoice.round_off,
        grand_total=invoice.grand_total,
        paid_total=invoice.paid_total,
        balance_due=balance_due,
        status=invoice.status,
        void_reason=invoice.void_reason,
        voided_at=invoice.voided_at,
        created_at=invoice.created_at,
        upi_uri=upi_uri,
        whatsapp_share_url=wa_url,
        pdf_path=f"/api/v1/invoices/{invoice.id}/pdf",
        store=store_out,
        lines=[
            InvoiceLineOut(
                order_line_id=line.id,
                product_id=line.product_id,
                product_name=line.product_name,
                hsn_sac_code=line.hsn_sac_code,
                unit_code=line.unit_code,
                tax_inclusive=line.tax_inclusive,
                batch_id=line.batch_id,
                batch_number=(
                    batches_by_id[line.batch_id].batch_number
                    if line.batch_id and line.batch_id in batches_by_id
                    else None
                ),
                expiry_date=(
                    batches_by_id[line.batch_id].expiry_date
                    if line.batch_id and line.batch_id in batches_by_id
                    else None
                ),
                qty_sold=line.qty_sold,
                unit_price=line.unit_price,
                discount_amount=line.discount_amount,
                tax_rate=line.tax_rate,
                cgst_amount=line.cgst_amount,
                sgst_amount=line.sgst_amount,
                igst_amount=line.igst_amount,
                line_total=line.line_total,
            )
            for line in lines
        ],
        payments=[
            PaymentOut(
                id=p.id,
                method=p.method,
                amount=p.amount,
                reference_code=p.reference_code,
                paid_at=p.paid_at,
            )
            for p in payments
        ],
        credit_notes=cn_outs,
    )


@invoices_router.get("", response_model=list[InvoiceOut])
async def list_invoices(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[InvoiceOut]:
    stmt = select(Invoice)
    if status_filter:
        stmt = stmt.where(Invoice.status == status_filter)
    rows = (
        (await ctx.session.execute(stmt.order_by(Invoice.created_at.desc()).limit(limit)))
        .scalars()
        .all()
    )
    return [await _serialize_invoice(ctx.session, inv) for inv in rows]


@invoices_router.post("", response_model=InvoiceOut, status_code=status.HTTP_201_CREATED)
async def create_invoice_from_order(
    req: CreateInvoiceFromOrderRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier"))],
) -> InvoiceOut:
    existing = (
        await ctx.session.execute(select(Invoice).where(Invoice.order_id == req.order_id))
    ).scalar_one_or_none()
    if existing is not None:
        return await _serialize_invoice(ctx.session, existing)

    await _order_engine.bill_order(
        ctx.session,
        order_id=req.order_id,
        expected_version=req.expected_version,
        user_id=ctx.user_id,
        allow_negative_stock=req.allow_negative_stock,
        bill_discount=req.bill_discount,
        buyer_name=req.buyer_name,
        buyer_phone=req.buyer_phone,
        buyer_gstin=req.buyer_gstin,
        place_of_supply_state=req.place_of_supply_state,
        series_code=req.series_code,
    )
    invoice = (
        await ctx.session.execute(select(Invoice).where(Invoice.order_id == req.order_id))
    ).scalar_one()
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_invoice(ctx.session, invoice)


@invoices_router.get("/by-order/{order_id}", response_model=InvoiceOut)
async def get_invoice_by_order(
    order_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> InvoiceOut:
    invoice = (
        await ctx.session.execute(select(Invoice).where(Invoice.order_id == order_id))
    ).scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found for order.")
    return await _serialize_invoice(ctx.session, invoice)


@invoices_router.get("/{invoice_id}", response_model=InvoiceOut)
async def get_invoice(
    invoice_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> InvoiceOut:
    invoice = (
        await ctx.session.execute(select(Invoice).where(Invoice.id == invoice_id))
    ).scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return await _serialize_invoice(ctx.session, invoice)


@invoices_router.post("/{invoice_id}/payments", response_model=InvoiceOut)
async def record_payments_endpoint(
    invoice_id: UUID,
    req: RecordPaymentsRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier"))],
) -> InvoiceOut:
    tenders = [(p.method, p.amount, p.reference_code) for p in req.payments]
    invoice, _, _ = await record_split_payments(
        ctx.session,
        store_id=ctx.store_id,
        invoice_id=invoice_id,
        tenders=tenders,
        user_id=ctx.user_id,
        hook_bus=_hook_bus,
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_invoice(ctx.session, invoice)


@invoices_router.post("/{invoice_id}/void", response_model=InvoiceOut)
async def void_invoice_endpoint(
    invoice_id: UUID,
    req: VoidInvoiceRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> InvoiceOut:
    invoice, _ = await void_unpaid_invoice(
        ctx.session,
        store_id=ctx.store_id,
        invoice_id=invoice_id,
        reason=req.reason,
        user_id=ctx.user_id,
        hook_bus=_hook_bus,
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_invoice(ctx.session, invoice)


@invoices_router.post(
    "/{invoice_id}/credit-notes",
    response_model=CreditNoteOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_credit_note_endpoint(
    invoice_id: UUID,
    req: CreateCreditNoteRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> CreditNoteOut:
    cn, _ = await create_credit_note(
        ctx.session,
        store_id=ctx.store_id,
        invoice_id=invoice_id,
        reason=req.reason,
        refund_method=req.refund_method,
        return_items=[
            ReturnLineInput(
                order_line_id=item.order_line_id,
                qty_returned=item.qty_returned,
                restock=item.restock,
            )
            for item in req.lines
        ],
        user_id=ctx.user_id,
        hook_bus=_hook_bus,
        series_code=req.series_code,
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return await _serialize_credit_note(ctx.session, cn)


@invoices_router.get("/{invoice_id}/pdf")
async def get_invoice_pdf(
    invoice_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> Response:
    invoice = (
        await ctx.session.execute(select(Invoice).where(Invoice.id == invoice_id))
    ).scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    store = (await ctx.session.execute(select(Store).where(Store.id == ctx.store_id))).scalar_one()
    lines, payments = await _load_lines_and_payments(ctx.session, invoice)
    order_meta = (
        await ctx.session.execute(select(Order.metadata_json).where(Order.id == invoice.order_id))
    ).scalar_one_or_none() or {}
    batch_ids = list({ln.batch_id for ln in lines if ln.batch_id is not None})
    batches_by_id: dict[UUID, Batch] = {}
    if batch_ids:
        batches_by_id = {
            b.id: b
            for b in (await ctx.session.execute(select(Batch).where(Batch.id.in_(batch_ids))))
            .scalars()
            .all()
        }
    _, upi_uri = _invoice_upi_uri(store, invoice)
    pdf_bytes = render_invoice_pdf(
        store=store,
        invoice=invoice,
        lines=lines,
        payments=payments,
        upi_uri=upi_uri,
        order_meta=order_meta,
        batches_by_id=batches_by_id,
    )
    safe_name = invoice.invoice_number.replace("/", "-")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe_name}.pdf"'},
    )


@credit_notes_router.get("/{credit_note_id}", response_model=CreditNoteOut)
async def get_credit_note(
    credit_note_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> CreditNoteOut:
    cn = (
        await ctx.session.execute(select(CreditNote).where(CreditNote.id == credit_note_id))
    ).scalar_one_or_none()
    if cn is None:
        raise HTTPException(status_code=404, detail="Credit note not found.")
    return await _serialize_credit_note(ctx.session, cn)


@credit_notes_router.get("/{credit_note_id}/pdf")
async def get_credit_note_pdf(
    credit_note_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> Response:
    cn = (
        await ctx.session.execute(select(CreditNote).where(CreditNote.id == credit_note_id))
    ).scalar_one_or_none()
    if cn is None:
        raise HTTPException(status_code=404, detail="Credit note not found.")
    orig_inv = (
        await ctx.session.execute(select(Invoice).where(Invoice.id == cn.original_invoice_id))
    ).scalar_one()
    store = (await ctx.session.execute(select(Store).where(Store.id == ctx.store_id))).scalar_one()
    cn_lines = list(
        (
            await ctx.session.execute(
                select(CreditNoteLine)
                .where(CreditNoteLine.credit_note_id == cn.id)
                .order_by(CreditNoteLine.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    pdf_bytes = render_credit_note_pdf(
        store=store,
        credit_note=cn,
        original_invoice=orig_inv,
        lines=cn_lines,
    )
    safe_name = cn.credit_note_number.replace("/", "-")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe_name}.pdf"'},
    )
