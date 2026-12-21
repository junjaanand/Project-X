"""ReportLab A4 GST Invoice & Credit Note PDF generator with embedded vector UPI QR."""

import io
from decimal import Decimal
from typing import Any

from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.engine.billing_service import DOCUMENT_TITLES
from app.models.billing import CreditNote, CreditNoteLine, Invoice, Payment
from app.models.foundation import Store
from app.models.inventory_orders import OrderLine


def _build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "PXTitle",
            parent=base["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=18,
            textColor=colors.HexColor("#0f172a"),
            spaceAfter=2,
        ),
        "subtitle": ParagraphStyle(
            "PXSubtitle",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#475569"),
        ),
        "normal": ParagraphStyle(
            "PXNormal",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#0f172a"),
        ),
        "bold": ParagraphStyle(
            "PXBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#0f172a"),
        ),
        "small": ParagraphStyle(
            "PXSmall",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9.5,
            textColor=colors.HexColor("#475569"),
        ),
        "void_banner": ParagraphStyle(
            "PXVoid",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=13,
            textColor=colors.HexColor("#b91c1c"),
        ),
    }


def _qr_drawing(payload: str, size_pt: float = 84.0) -> Drawing:
    widget = qr.QrCodeWidget(payload)
    bounds = widget.getBounds()
    w = max(bounds[2] - bounds[0], 1.0)
    h = max(bounds[3] - bounds[1], 1.0)
    drawing = Drawing(size_pt, size_pt, transform=[size_pt / w, 0, 0, size_pt / h, 0, 0])
    drawing.add(widget)
    return drawing


def _esc(value: Any) -> str:
    txt = str(value) if value is not None else ""
    return txt.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_invoice_pdf(
    *,
    store: Store,
    invoice: Invoice,
    lines: list[OrderLine],
    payments: list[Payment],
    upi_uri: str | None,
    order_meta: dict[str, Any] | None = None,
    batches_by_id: dict[Any, Any] | None = None,
) -> bytes:
    """Render an A4 GST Tax Invoice, Bill of Supply, or Retail Receipt PDF with UPI QR."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"{DOCUMENT_TITLES.get(invoice.document_type, 'INVOICE')} {invoice.invoice_number}",
    )
    styles = _build_styles()
    story: list[Any] = []

    doc_heading = DOCUMENT_TITLES.get(invoice.document_type, "TAX INVOICE")
    store_title = _esc(store.legal_name or store.name)
    store_lines = [f"<b>{store_title}</b>"]
    if store.legal_name and store.legal_name != store.name:
        store_lines.append(f"Trade Name: {_esc(store.name)}")
    if store.address:
        store_lines.append(_esc(store.address))
    if store.phone:
        store_lines.append(f"Phone: {_esc(store.phone)}")
    if store.gstin:
        store_lines.append(f"GSTIN: <b>{_esc(store.gstin)}</b> | State: {_esc(store.state_code)}")
    else:
        store_lines.append(
            f"Reg: {_esc(store.registration_type.title())} | State: {_esc(store.state_code)}"
        )

    meta_lines = [
        f"<b>{_esc(doc_heading)}</b>",
        f"Invoice No: <b>{_esc(invoice.invoice_number)}</b>",
        f"Date: {invoice.invoice_date.isoformat()} | FY: {_esc(invoice.financial_year)}",
        f"Place of Supply: State {_esc(invoice.place_of_supply_state)}",
        f"Status: <b>{_esc(invoice.status.upper())}</b>",
    ]
    header_table = Table(
        [
            [
                Paragraph("<br/>".join(store_lines), styles["normal"]),
                Paragraph("<br/>".join(meta_lines), styles["normal"]),
            ]
        ],
        colWidths=[112 * mm, 74 * mm],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("PADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(header_table)
    story.append(Spacer(1, 3 * mm))

    if invoice.status == "voided":
        reason = _esc(invoice.void_reason or "Cancelled unpaid invoice")
        story.append(
            Paragraph(f"VOIDED / CANCELLED INVOICE — Reason: {reason}", styles["void_banner"])
        )
        story.append(Spacer(1, 2 * mm))

    if invoice.document_type == "bill_of_supply":
        story.append(
            Paragraph(
                "Composition taxable person, not eligible to collect tax on supplies.",
                styles["small"],
            )
        )
        story.append(Spacer(1, 2 * mm))

    buyer_parts = [f"<b>Bill To:</b> {_esc(invoice.buyer_name or 'Walk-in Customer')}"]
    if invoice.buyer_phone:
        buyer_parts.append(f"Phone: {_esc(invoice.buyer_phone)}")
    if invoice.buyer_gstin:
        buyer_parts.append(f"Buyer GSTIN: {_esc(invoice.buyer_gstin)}")
    if order_meta:
        if order_meta.get("patient_name") and order_meta.get("patient_name") != invoice.buyer_name:
            buyer_parts.append(f"Patient: {_esc(order_meta['patient_name'])}")
        if order_meta.get("doctor_name"):
            buyer_parts.append(f"Prescribed by: Dr. {_esc(order_meta['doctor_name'])}")
    story.append(Paragraph(" &nbsp;|&nbsp; ".join(buyer_parts), styles["normal"]))
    story.append(Spacer(1, 3 * mm))

    is_igst = invoice.igst_total > Decimal("0.00")
    tax_col_label = "IGST" if is_igst else "CGST+SGST"
    rows: list[list[Any]] = [
        [
            Paragraph("<b>#</b>", styles["small"]),
            Paragraph("<b>Item</b>", styles["small"]),
            Paragraph("<b>HSN</b>", styles["small"]),
            Paragraph("<b>Qty</b>", styles["small"]),
            Paragraph("<b>Rate</b>", styles["small"]),
            Paragraph("<b>Disc</b>", styles["small"]),
            Paragraph("<b>GST%</b>", styles["small"]),
            Paragraph(f"<b>{tax_col_label}</b>", styles["small"]),
            Paragraph("<b>Total</b>", styles["small"]),
        ]
    ]
    for idx, line in enumerate(lines, start=1):
        tax_amt = (
            line.igst_amount if is_igst else (line.cgst_amount + line.sgst_amount)
        )
        item_label = _esc(line.product_name)
        if batches_by_id and line.batch_id and line.batch_id in batches_by_id:
            b = batches_by_id[line.batch_id]
            exp_txt = f" · Exp {b.expiry_date.isoformat()}" if b.expiry_date else ""
            item_label = (
                f"{item_label}<br/><font size='6.5' color='#475569'>"
                f"Batch {_esc(b.batch_number)}{exp_txt}</font>"
            )
        rows.append(
            [
                Paragraph(str(idx), styles["small"]),
                Paragraph(item_label, styles["small"]),
                Paragraph(_esc(line.hsn_sac_code or "-"), styles["small"]),
                Paragraph(f"{line.qty_sold.normalize():f} {line.unit_code}", styles["small"]),
                Paragraph(f"{line.unit_price:.2f}", styles["small"]),
                Paragraph(f"{line.discount_amount:.2f}", styles["small"]),
                Paragraph(f"{line.tax_rate:.1f}%", styles["small"]),
                Paragraph(f"{tax_amt:.2f}", styles["small"]),
                Paragraph(f"<b>{line.line_total:.2f}</b>", styles["small"]),
            ]
        )

    items_table = Table(
        rows,
        colWidths=[
            8 * mm,
            54 * mm,
            17 * mm,
            22 * mm,
            17 * mm,
            15 * mm,
            13 * mm,
            20 * mm,
            20 * mm,
        ],
        repeatRows=1,
    )
    items_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(items_table)
    story.append(Spacer(1, 4 * mm))

    summary_rows: list[list[Any]] = [
        ["Taxable Value", f"Rs. {invoice.taxable_total:.2f}"],
    ]
    if invoice.service_charge > Decimal("0.00"):
        summary_rows.append(["Service Charge", f"Rs. {invoice.service_charge:.2f}"])
    if invoice.document_type == "tax_invoice":
        if is_igst:
            summary_rows.append(["IGST Total", f"Rs. {invoice.igst_total:.2f}"])
        else:
            summary_rows.append(["CGST Total", f"Rs. {invoice.cgst_total:.2f}"])
            summary_rows.append(["SGST Total", f"Rs. {invoice.sgst_total:.2f}"])
    if invoice.round_off != Decimal("0.00"):
        summary_rows.append(["Round Off", f"Rs. {invoice.round_off:+.2f}"])
    summary_rows.append(["Grand Total", f"Rs. {invoice.grand_total:.2f}"])
    balance_due = max(Decimal("0.00"), invoice.grand_total - invoice.paid_total)
    summary_rows.append(["Paid", f"Rs. {invoice.paid_total:.2f}"])
    summary_rows.append(["Balance Due", f"Rs. {balance_due:.2f}"])

    totals_table = Table(summary_rows, colWidths=[48 * mm, 32 * mm])
    totals_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("FONTNAME", (0, -3), (-1, -3), "Helvetica-Bold"),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("LINEABOVE", (0, -3), (-1, -3), 0.75, colors.HexColor("#334155")),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )

    left_cells: list[Any] = []
    if payments:
        pay_text = "<br/>".join(
            [
                f"<b>{p.method.upper()}</b>: Rs. {p.amount:.2f}"
                + (f" ({_esc(p.reference_code)})" if p.reference_code else "")
                for p in payments
            ]
        )
        left_cells.append(Paragraph(f"<b>Payments Recorded:</b><br/>{pay_text}", styles["small"]))
        left_cells.append(Spacer(1, 2 * mm))

    if upi_uri and invoice.status != "voided":
        left_cells.append(
            Table(
                [
                    [
                        _qr_drawing(upi_uri, 76),
                        Paragraph(
                            f"<b>Scan to Pay via UPI</b><br/>VPA: {_esc(store.upi_vpa)}<br/>"
                            f"Amount: Rs. "
                            f"{(balance_due if balance_due > 0 else invoice.grand_total):.2f}",
                            styles["small"],
                        ),
                    ]
                ],
                colWidths=[30 * mm, 66 * mm],
            )
        )
    elif not left_cells:
        left_cells.append(Paragraph("Thank you for your business!", styles["small"]))

    bottom_table = Table([[left_cells, totals_table]], colWidths=[106 * mm, 80 * mm])
    bottom_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(bottom_table)

    if invoice.service_charge > Decimal("0.00"):
        story.append(Spacer(1, 2.5 * mm))
        story.append(
            Paragraph(
                "Restaurant Service Charge (SAC 996331) is optional/voluntary and taxed at "
                "applicable GST; guests may request waiver prior to settlement.",
                styles["small"],
            )
        )

    doc.build(story)
    return buf.getvalue()


def render_credit_note_pdf(
    *,
    store: Store,
    credit_note: CreditNote,
    original_invoice: Invoice,
    lines: list[CreditNoteLine],
) -> bytes:
    """Render an A4 GST Credit Note PDF referencing the original invoice."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"CREDIT NOTE {credit_note.credit_note_number}",
    )
    styles = _build_styles()
    story: list[Any] = []

    store_lines = [f"<b>{_esc(store.legal_name or store.name)}</b>"]
    if store.gstin:
        store_lines.append(f"GSTIN: <b>{_esc(store.gstin)}</b> | State: {_esc(store.state_code)}")
    if store.address:
        store_lines.append(_esc(store.address))

    meta_lines = [
        "<b>CREDIT NOTE (SALES RETURN)</b>",
        f"Credit Note No: <b>{_esc(credit_note.credit_note_number)}</b>",
        f"Original Invoice: <b>{_esc(original_invoice.invoice_number)}</b>",
        f"Date: {credit_note.created_at.date().isoformat()} | "
        f"Refund: {_esc(credit_note.refund_method.upper())}",
    ]
    header_table = Table(
        [
            [
                Paragraph("<br/>".join(store_lines), styles["normal"]),
                Paragraph("<br/>".join(meta_lines), styles["normal"]),
            ]
        ],
        colWidths=[112 * mm, 74 * mm],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("PADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(header_table)
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(f"<b>Reason:</b> {_esc(credit_note.reason)}", styles["normal"]))
    story.append(Spacer(1, 3 * mm))

    rows: list[list[Any]] = [
        [
            Paragraph("<b>#</b>", styles["small"]),
            Paragraph("<b>Returned Item</b>", styles["small"]),
            Paragraph("<b>HSN</b>", styles["small"]),
            Paragraph("<b>Qty Ret</b>", styles["small"]),
            Paragraph("<b>Restock</b>", styles["small"]),
            Paragraph("<b>Taxable</b>", styles["small"]),
            Paragraph("<b>GST Reversal</b>", styles["small"]),
            Paragraph("<b>Refund</b>", styles["small"]),
        ]
    ]
    for idx, line in enumerate(lines, start=1):
        gst_rev = line.cgst_amount + line.sgst_amount + line.igst_amount
        rows.append(
            [
                Paragraph(str(idx), styles["small"]),
                Paragraph(_esc(line.product_name), styles["small"]),
                Paragraph(_esc(line.hsn_sac_code or "-"), styles["small"]),
                Paragraph(f"{line.qty_returned.normalize():f}", styles["small"]),
                Paragraph("Yes" if line.restock else "No", styles["small"]),
                Paragraph(f"{line.taxable_amount:.2f}", styles["small"]),
                Paragraph(f"{gst_rev:.2f}", styles["small"]),
                Paragraph(f"<b>{line.line_total:.2f}</b>", styles["small"]),
            ]
        )

    table = Table(
        rows,
        colWidths=[8 * mm, 64 * mm, 20 * mm, 20 * mm, 16 * mm, 20 * mm, 20 * mm, 18 * mm],
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 4 * mm))

    totals = Table(
        [
            ["Taxable Reversal", f"Rs. {credit_note.taxable_total:.2f}"],
            ["Tax Reversal (CGST+SGST+IGST)", f"Rs. {credit_note.tax_total:.2f}"],
            ["Round Off", f"Rs. {credit_note.round_off:+.2f}"],
            ["Total Refund", f"Rs. {credit_note.refund_total:.2f}"],
        ],
        colWidths=[54 * mm, 32 * mm],
    )
    totals.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(totals)
    doc.build(story)
    return buf.getvalue()
