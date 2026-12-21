"""Schemas for invoices, split payments, voiding, credit notes, and share links."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

PaymentMethod = Literal["cash", "upi", "card", "udhaar", "hostel_wallet"]
RefundMethod = Literal["cash", "upi", "card", "udhaar_adjust", "hostel_wallet"]


class CreateInvoiceFromOrderRequest(BaseModel):
    order_id: UUID
    expected_version: int | None = Field(default=None, ge=1)
    bill_discount: Decimal | None = Field(default=None, ge=Decimal("0"))
    allow_negative_stock: bool | None = None
    buyer_name: str | None = Field(default=None, max_length=200)
    buyer_phone: str | None = Field(default=None, max_length=32)
    buyer_gstin: str | None = Field(default=None, max_length=15)
    place_of_supply_state: str | None = Field(default=None, min_length=2, max_length=4)
    series_code: str | None = Field(default=None, min_length=1, max_length=12)


class PaymentTenderIn(BaseModel):
    method: PaymentMethod
    amount: Decimal = Field(gt=Decimal("0"))
    reference_code: str | None = Field(default=None, max_length=100)


class RecordPaymentsRequest(BaseModel):
    payments: list[PaymentTenderIn] = Field(min_length=1, max_length=20)


class VoidInvoiceRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=240)


class ReturnLineIn(BaseModel):
    order_line_id: UUID
    qty_returned: Decimal = Field(gt=Decimal("0"))
    restock: bool = True


class CreateCreditNoteRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=240)
    refund_method: RefundMethod = "cash"
    series_code: str = Field(default="MAIN", min_length=1, max_length=12)
    lines: list[ReturnLineIn] = Field(min_length=1, max_length=200)


class PaymentOut(BaseModel):
    id: UUID
    method: str
    amount: Decimal
    reference_code: str | None
    paid_at: datetime


class InvoiceLineOut(BaseModel):
    order_line_id: UUID
    product_id: UUID
    product_name: str
    hsn_sac_code: str | None
    unit_code: str
    tax_inclusive: bool
    batch_id: UUID | None = None
    batch_number: str | None = None
    expiry_date: date | None = None
    qty_sold: Decimal
    unit_price: Decimal
    discount_amount: Decimal
    tax_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    line_total: Decimal


class CreditNoteLineOut(BaseModel):
    id: UUID
    order_line_id: UUID
    product_id: UUID
    product_name: str
    hsn_sac_code: str | None
    qty_returned: Decimal
    qty_base: Decimal
    restock: bool
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    line_total: Decimal


class CreditNoteOut(BaseModel):
    id: UUID
    original_invoice_id: UUID
    credit_note_number: str
    financial_year: str
    series_code: str
    reason: str
    taxable_total: Decimal
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    tax_total: Decimal
    round_off: Decimal
    refund_total: Decimal
    refund_method: str
    lines: list[CreditNoteLineOut]
    created_at: datetime


class StoreHeaderOut(BaseModel):
    id: UUID
    name: str
    legal_name: str | None
    gstin: str | None
    registration_type: str
    state_code: str
    phone: str | None
    address: str | None
    upi_vpa: str | None
    receipt_format: str


class InvoiceOut(BaseModel):
    id: UUID
    order_id: UUID
    invoice_number: str
    financial_year: str
    series_code: str
    document_type: str
    invoice_date: date
    buyer_name: str | None
    buyer_phone: str | None
    buyer_gstin: str | None
    doctor_name: str | None = None
    patient_name: str | None = None
    near_expiry_warnings: list[dict[str, Any]] = Field(default_factory=list)
    place_of_supply_state: str
    taxable_total: Decimal
    service_charge: Decimal
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    tax_total: Decimal
    round_off: Decimal
    grand_total: Decimal
    paid_total: Decimal
    balance_due: Decimal
    status: str
    void_reason: str | None
    voided_at: datetime | None
    created_at: datetime
    upi_uri: str | None
    whatsapp_share_url: str
    pdf_path: str
    store: StoreHeaderOut
    lines: list[InvoiceLineOut]
    payments: list[PaymentOut]
    credit_notes: list[CreditNoteOut]
