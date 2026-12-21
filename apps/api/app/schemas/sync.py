"""Schemas for offline invoice-number block leasing and idempotent POST /sync/orders."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class LeaseBlockRequest(BaseModel):
    device_id: UUID | None = None
    block_size: int = Field(default=50, ge=1, le=200)
    min_remaining: int | None = Field(default=None, ge=1, le=200)


class InvoiceBlockOut(BaseModel):
    id: UUID
    device_id: UUID
    device_code: str
    financial_year: str
    doc_type: str
    series_code: str
    prefix: str
    start_number: int
    end_number: int
    next_unused_number: int
    remaining: int
    leased_at: datetime


class SyncOrderLineIn(BaseModel):
    product_id: UUID
    qty_sold: Decimal = Field(gt=Decimal("0"))
    sale_unit_id: UUID | None = None
    unit_price: Decimal = Field(ge=Decimal("0"))
    line_discount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    client_tax_rate_percent: Decimal | None = Field(default=None, ge=Decimal("0"))
    tax_inclusive: bool | None = None
    batch_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=240)


class SyncPaymentIn(BaseModel):
    method: Literal["cash", "upi", "card", "udhaar", "hostel_wallet"]
    amount: Decimal = Field(gt=Decimal("0"))
    reference_code: str | None = Field(default=None, max_length=100)


class SyncOrderIn(BaseModel):
    client_temp_id: UUID
    idempotency_key: str = Field(min_length=1, max_length=100)
    client_created_at: datetime
    order_type: Literal["counter", "dine_in", "takeaway"] = "counter"
    customer_id: UUID | None = None
    bill_discount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    buyer_name: str | None = Field(default=None, max_length=200)
    buyer_phone: str | None = Field(default=None, max_length=32)
    buyer_gstin: str | None = Field(default=None, max_length=15)
    place_of_supply_state: str | None = Field(default=None, min_length=2, max_length=4)
    client_tax_total: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    client_grand_total: Decimal = Field(ge=Decimal("0"))
    offline_invoice_number: str | None = Field(default=None, max_length=16)
    invoice_block_id: UUID | None = None
    is_provisional: bool = False
    lines: list[SyncOrderLineIn] = Field(min_length=1)
    payments: list[SyncPaymentIn] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SyncOrdersRequest(BaseModel):
    device_id: UUID | None = None
    orders: list[SyncOrderIn] = Field(min_length=1, max_length=100)


class NegativeStockAlertOut(BaseModel):
    product_id: UUID
    product_name: str
    qty_on_hand_base: Decimal


class SyncOrderResultOut(BaseModel):
    client_temp_id: UUID
    idempotency_key: str
    order_id: UUID
    invoice_id: UUID
    invoice_number: str
    provisional_number: str | None = None
    is_provisional: bool = False
    status: str
    grand_total: Decimal
    server_grand_total: Decimal
    tax_drift: bool = False
    negative_stock_alerts: list[NegativeStockAlertOut] = Field(default_factory=list)
    idempotent_replay: bool = False


class SyncOrdersResponse(BaseModel):
    synced_count: int
    replayed_count: int
    results: list[SyncOrderResultOut]
    tax_drift_count: int
    negative_stock_alerts: list[NegativeStockAlertOut]
