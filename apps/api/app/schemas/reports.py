"""Pydantic schemas for Day 12 Owner Dashboard analytics, audit viewer, and module rules."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class TopSkuStat(BaseModel):
    product_id: UUID
    product_name: str
    unit_code: str
    qty_sold: Decimal
    revenue: Decimal
    invoice_count: int


class PaymentSplitItem(BaseModel):
    method: str
    amount: Decimal
    count: int
    share_percent: Decimal


class LowStockDashboardItem(BaseModel):
    product_id: UUID
    sku: str | None
    product_name: str
    base_unit_code: str
    qty_on_hand_base: Decimal
    low_stock_threshold: Decimal
    avg_cost: Decimal | None = None


class ExpiringBatchDashboardItem(BaseModel):
    batch_id: UUID
    product_id: UUID
    sku: str | None
    product_name: str
    batch_number: str
    expiry_date: date
    days_to_expiry: int
    qty_remaining_base: Decimal
    base_unit_code: str
    is_expired: bool


class DashboardReportResponse(BaseModel):
    business_date: date
    viewer_role: str
    cost_hidden: bool
    gross_sales: Decimal
    taxable_revenue: Decimal
    tax_collected: Decimal
    returns_total: Decimal
    net_sales: Decimal
    invoice_count: int
    credit_note_count: int
    voided_count: int
    udhaar_collected_today: Decimal
    cogs: Decimal | None = None
    gross_profit: Decimal | None = None
    gross_margin_percent: Decimal | None = None
    purchases_today: Decimal | None = None
    top_skus: list[TopSkuStat]
    payment_split: list[PaymentSplitItem]
    low_stock_count: int
    low_stock_items: list[LowStockDashboardItem]
    expiring_soon_count: int = 0
    expiring_soon_batches: list[ExpiringBatchDashboardItem] = []


class AuditLogEntryOut(BaseModel):
    id: str
    action: str
    entity_type: str
    entity_id: str | None
    actor_user_id: str | None
    actor_name: str | None
    metadata: dict[str, Any]
    created_at: datetime


class ModuleRuleOut(BaseModel):
    id: str
    label: str
    description: str
    category: str
    requires_modules: list[str]
    conflicts_modules: list[str]
    requires_layouts: list[str]
    recommended_presets: list[str]
