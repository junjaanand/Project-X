"""Day 11 Pydantic schemas for customers, Udhaar khata collections, suppliers, and purchases."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class CustomerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    gstin: str | None = Field(default=None, max_length=15)
    room_number: str | None = Field(default=None, max_length=32)
    roll_number: str | None = Field(default=None, max_length=64)
    credit_limit: Decimal | None = Field(default=None, ge=Decimal("0"))
    notes: str | None = Field(default=None, max_length=240)


class CustomerUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    gstin: str | None = Field(default=None, max_length=15)
    room_number: str | None = Field(default=None, max_length=32)
    roll_number: str | None = Field(default=None, max_length=64)
    credit_limit: Decimal | None = Field(default=None, ge=Decimal("0"))
    notes: str | None = Field(default=None, max_length=240)
    is_active: bool | None = None


class CustomerOut(BaseModel):
    id: UUID
    name: str
    phone: str | None
    gstin: str | None
    room_number: str | None
    roll_number: str | None
    credit_limit: Decimal | None
    notes: str | None
    is_active: bool
    total_debited: Decimal
    total_credited: Decimal
    balance_due: Decimal
    upi_pay_uri: str | None
    whatsapp_reminder_url: str | None
    created_at: datetime
    updated_at: datetime


class CreditLedgerEntryOut(BaseModel):
    id: UUID
    party_type: str
    party_id: UUID
    entry_type: str
    payment_mode: str | None
    amount: Decimal
    reference_type: str
    reference_id: UUID | None
    receipt_number: str | None
    notes: str | None
    created_at: datetime


class CustomerLedgerDetailOut(BaseModel):
    customer: CustomerOut
    entries: list[CreditLedgerEntryOut]


class CollectUdhaarRequest(BaseModel):
    amount: Decimal = Field(gt=Decimal("0"))
    payment_mode: Literal["cash", "upi", "card"] = "cash"
    reference_code: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=240)


class CollectionReceiptOut(BaseModel):
    ledger_entry_id: UUID
    receipt_number: str
    customer_id: UUID
    customer_name: str
    customer_phone: str | None
    payment_mode: str
    amount_collected: Decimal
    previous_balance: Decimal
    new_balance: Decimal
    notes: str | None
    store_name: str
    upi_pay_uri: str | None
    whatsapp_url: str | None
    collected_at: datetime


class SupplierCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    gstin: str | None = Field(default=None, max_length=15)
    address: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=240)


class SupplierUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    gstin: str | None = Field(default=None, max_length=15)
    address: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=240)
    is_active: bool | None = None


class SupplierOut(BaseModel):
    id: UUID
    name: str
    phone: str | None
    gstin: str | None
    address: str | None
    notes: str | None
    is_active: bool
    purchase_count: int
    total_purchased: Decimal
    balance_payable: Decimal
    created_at: datetime
    updated_at: datetime


class PurchaseLineIn(BaseModel):
    product_id: UUID
    purchase_unit_id: UUID | None = None
    qty_purchased: Decimal = Field(gt=Decimal("0"))
    unit_cost: Decimal = Field(ge=Decimal("0"))
    tax_rate: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    batch_number: str | None = Field(default=None, max_length=64)
    expiry_date: date | None = None


class CreatePurchaseRequest(BaseModel):
    supplier_id: UUID
    supplier_invoice_no: str | None = Field(default=None, max_length=64)
    invoice_date: date | None = None
    payment_status: Literal["paid", "credit", "partial"] = "paid"
    paid_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    notes: str | None = Field(default=None, max_length=240)
    lines: list[PurchaseLineIn] = Field(min_length=1)


class PurchaseLineOut(BaseModel):
    id: UUID
    product_id: UUID
    product_name: str
    unit_code: str
    purchase_unit_id: UUID
    qty_purchased: Decimal
    qty_base: Decimal
    unit_cost: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    line_total: Decimal
    batch_id: UUID | None
    batch_number: str | None
    expiry_date: date | None


class PurchaseOut(BaseModel):
    id: UUID
    supplier_id: UUID
    supplier_name: str
    purchase_number: str
    supplier_invoice_no: str | None
    invoice_date: date
    payment_status: str
    paid_amount: Decimal
    subtotal: Decimal
    tax_total: Decimal
    grand_total: Decimal
    source: str
    notes: str | None
    lines: list[PurchaseLineOut]
    created_at: datetime


class CollectSupplierPayableRequest(BaseModel):
    amount: Decimal = Field(gt=Decimal("0"))
    payment_mode: Literal["cash", "upi", "card", "bank"] = "cash"
    notes: str | None = Field(default=None, max_length=240)
