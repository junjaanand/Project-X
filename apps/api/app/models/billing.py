"""Day 6 billing models: invoices, split payments, credit notes, and credit note lines."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin


class Invoice(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("store_id", "order_id", name="uq_invoices_store_order"),
        UniqueConstraint("store_id", "invoice_number", name="uq_invoices_store_num"),
        CheckConstraint(
            "char_length(invoice_number) BETWEEN 1 AND 16", name="ck_invoices_num_len"
        ),
        CheckConstraint(
            "invoice_number ~ '^[A-Za-z0-9/-]{1,16}$'", name="ck_invoices_num_chars"
        ),
        CheckConstraint(
            "document_type IN ('tax_invoice', 'bill_of_supply', 'retail_receipt')",
            name="ck_invoices_document_type",
        ),
        CheckConstraint("status IN ('issued', 'voided')", name="ck_invoices_status"),
        CheckConstraint("paid_total >= 0", name="ck_invoices_paid_nonneg"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_number: Mapped[str] = mapped_column(String(16), nullable=False)
    financial_year: Mapped[str] = mapped_column(String(8), nullable=False)
    series_code: Mapped[str] = mapped_column(String(12), nullable=False, server_default="MAIN")
    document_type: Mapped[str] = mapped_column(String(24), nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    buyer_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    buyer_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    buyer_gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    place_of_supply_state: Mapped[str] = mapped_column(String(4), nullable=False)
    taxable_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    service_charge: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    cgst_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    sgst_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    igst_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    tax_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    round_off: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    paid_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="issued")
    is_provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    has_tax_drift: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    sync_metadata: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    void_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    voided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class Payment(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint(
            "method IN ('cash', 'upi', 'card', 'udhaar', 'hostel_wallet')",
            name="ck_payments_method",
        ),
        CheckConstraint("amount > 0", name="ck_payments_amount_pos"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="RESTRICT"),
        nullable=False,
    )
    method: Mapped[str] = mapped_column(String(24), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reference_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    received_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    paid_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CreditNote(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "credit_notes"
    __table_args__ = (
        UniqueConstraint("store_id", "credit_note_number", name="uq_credit_notes_store_num"),
        CheckConstraint(
            "char_length(credit_note_number) BETWEEN 1 AND 16", name="ck_credit_notes_num_len"
        ),
        CheckConstraint(
            "credit_note_number ~ '^[A-Za-z0-9/-]{1,16}$'", name="ck_credit_notes_num_chars"
        ),
        CheckConstraint(
            "refund_method IN ('cash', 'upi', 'card', 'udhaar_adjust', 'hostel_wallet')",
            name="ck_credit_notes_refund_method",
        ),
        CheckConstraint("refund_total >= 0", name="ck_credit_notes_refund_nonneg"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    original_invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    credit_note_number: Mapped[str] = mapped_column(String(16), nullable=False)
    financial_year: Mapped[str] = mapped_column(String(8), nullable=False)
    series_code: Mapped[str] = mapped_column(String(12), nullable=False, server_default="MAIN")
    reason: Mapped[str] = mapped_column(String(240), nullable=False)
    taxable_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    cgst_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    sgst_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    igst_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    tax_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    round_off: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    refund_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    refund_method: Mapped[str] = mapped_column(String(24), nullable=False, server_default="cash")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class CreditNoteLine(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "credit_note_lines"
    __table_args__ = (
        CheckConstraint("qty_returned > 0", name="ck_credit_note_lines_qty_ret_pos"),
        CheckConstraint("qty_base > 0", name="ck_credit_note_lines_qty_base_pos"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    credit_note_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("credit_notes.id", ondelete="CASCADE"),
        nullable=False,
    )
    order_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order_lines.id", ondelete="RESTRICT"),
        nullable=False,
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
    )
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    hsn_sac_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    qty_returned: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    qty_base: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    restock: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    taxable_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    cgst_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    sgst_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    igst_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    line_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )


class InvoiceBlock(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "invoice_blocks"
    __table_args__ = (
        UniqueConstraint(
            "store_id",
            "financial_year",
            "doc_type",
            "series_code",
            "start_number",
            name="uq_invoice_blocks_range",
        ),
        CheckConstraint(
            "doc_type IN ('tax_invoice', 'bill_of_supply', 'receipt')",
            name="ck_invoice_blocks_doc_type",
        ),
        CheckConstraint(
            "start_number >= 1 AND end_number >= start_number",
            name="ck_invoice_blocks_bounds",
        ),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    device_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("devices.id", ondelete="CASCADE"),
        nullable=False,
    )
    financial_year: Mapped[str] = mapped_column(String(8), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)
    series_code: Mapped[str] = mapped_column(String(12), nullable=False)
    prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    start_number: Mapped[int] = mapped_column(Integer, nullable=False)
    end_number: Mapped[int] = mapped_column(Integer, nullable=False)
    next_unused_number: Mapped[int] = mapped_column(Integer, nullable=False)
    leased_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
