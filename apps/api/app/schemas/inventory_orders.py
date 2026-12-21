"""Schemas for inventory ledger, reconcile_stock, orders, lines, and counter checkout."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class StockBalanceOut(BaseModel):
    product_id: UUID
    product_name: str
    sku: str | None
    base_unit_code: str
    qty_on_hand_base: Decimal
    avg_cost: Decimal
    low_stock_threshold: Decimal
    is_low_stock: bool
    updated_at: datetime


class BatchOut(BaseModel):
    id: UUID
    product_id: UUID
    product_name: str
    sku: str | None
    salt_composition: str | None
    drug_schedule: str | None
    batch_number: str
    expiry_date: date | None
    purchase_price: Decimal
    mrp: Decimal | None
    qty_remaining_base: Decimal
    base_unit_code: str
    is_expired: bool
    is_expiring_soon: bool
    days_to_expiry: int | None = None


class StockLedgerOut(BaseModel):
    id: UUID
    product_id: UUID
    batch_id: UUID | None
    movement_type: str
    qty_delta_base: Decimal
    unit_cost: Decimal
    reference_type: str
    reference_id: UUID | None
    notes: str | None
    created_at: datetime


class StockAdjustmentRequest(BaseModel):
    product_id: UUID
    movement_type: Literal["PURCHASE", "ADJUSTMENT", "WASTAGE", "EXPIRED", "RETURN"] = "ADJUSTMENT"
    qty_delta_base: Decimal
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    batch_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=240)
    allow_negative_stock: bool = False


class DriftItemOut(BaseModel):
    id: UUID
    ledger_sum: Decimal
    cached_qty: Decimal
    drift: Decimal


class ReconcileReportOut(BaseModel):
    store_id: UUID
    is_clean: bool
    checked_products: int
    checked_batches: int
    balance_drifts: list[DriftItemOut]
    batch_drifts: list[DriftItemOut]


class OrderLineInput(BaseModel):
    product_id: UUID
    qty_sold: Decimal = Field(gt=Decimal("0"))
    sale_unit_id: UUID | None = None
    line_discount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    batch_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=240)


class CreateOrderRequest(BaseModel):
    order_type: Literal["counter", "dine_in", "takeaway"] = "counter"
    table_id: UUID | None = None
    customer_id: UUID | None = None
    client_temp_id: UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=100)
    bill_discount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    metadata: dict[str, Any] = Field(default_factory=dict)


class AddOrderLineRequest(OrderLineInput):
    expected_version: int = Field(ge=1)


class UpdateOrderLineRequest(BaseModel):
    expected_version: int = Field(ge=1)
    qty_sold: Decimal | None = Field(default=None, ge=Decimal("0"))
    line_discount: Decimal | None = Field(default=None, ge=Decimal("0"))


class BillOrderRequest(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)
    bill_discount: Decimal | None = Field(default=None, ge=Decimal("0"))
    allow_negative_stock: bool | None = None
    customer_id: UUID | None = None
    buyer_name: str | None = Field(default=None, max_length=200)
    buyer_phone: str | None = Field(default=None, max_length=32)
    buyer_gstin: str | None = Field(default=None, max_length=15)
    place_of_supply_state: str | None = Field(default=None, min_length=2, max_length=4)
    series_code: str | None = Field(default=None, min_length=1, max_length=12)
    waive_service_charge: bool | None = None
    metadata: dict[str, Any] | None = None


class CounterCheckoutRequest(BaseModel):
    order_type: Literal["counter", "dine_in", "takeaway"] = "counter"
    customer_id: UUID | None = None
    client_temp_id: UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=100)
    bill_discount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    allow_negative_stock: bool | None = None
    buyer_name: str | None = Field(default=None, max_length=200)
    buyer_phone: str | None = Field(default=None, max_length=32)
    buyer_gstin: str | None = Field(default=None, max_length=15)
    place_of_supply_state: str | None = Field(default=None, min_length=2, max_length=4)
    series_code: str | None = Field(default=None, min_length=1, max_length=12)
    waive_service_charge: bool | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    lines: list[OrderLineInput] = Field(min_length=1, max_length=200)


class OrderLineOut(BaseModel):
    id: UUID
    product_id: UUID
    product_name: str
    hsn_sac_code: str | None
    unit_code: str
    tax_inclusive: bool
    batch_id: UUID | None
    sale_unit_id: UUID
    qty_sold: Decimal
    qty_base: Decimal
    unit_price: Decimal
    line_discount: Decimal
    discount_amount: Decimal
    tax_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    line_total: Decimal
    notes: str | None
    kot_status: str


class OrderOut(BaseModel):
    id: UUID
    client_temp_id: UUID | None
    idempotency_key: str | None
    order_type: str
    table_id: UUID | None
    customer_id: UUID | None
    status: str
    version: int
    subtotal: Decimal
    discount_total: Decimal
    bill_discount: Decimal
    service_charge: Decimal
    tax_total: Decimal
    round_off: Decimal
    grand_total: Decimal
    metadata: dict[str, Any]
    lines: list[OrderLineOut]
    invoice_id: UUID | None = None
    invoice_number: str | None = None
    created_at: datetime
    updated_at: datetime
    idempotent_replay: bool = False
