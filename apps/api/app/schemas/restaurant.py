"""Schemas for Day 9 floor_tables, multi-round KOTs, station routing, and KDS."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.inventory_orders import OrderOut

FloorTableStatus = Literal["available", "occupied", "kot_active", "bill_printed"]
KotStatus = Literal["queued", "preparing", "ready", "served", "cancelled"]


class FloorTableCreate(BaseModel):
    table_number: str = Field(min_length=1, max_length=24)
    zone_name: str = Field(default="Main Hall", min_length=1, max_length=64)
    capacity: int = Field(default=4, ge=1, le=32)


class FloorTableUpdate(BaseModel):
    zone_name: str | None = Field(default=None, min_length=1, max_length=64)
    table_number: str | None = Field(default=None, min_length=1, max_length=24)
    capacity: int | None = Field(default=None, ge=1, le=32)
    status: Literal["available", "occupied"] | None = None


class FloorTableOut(BaseModel):
    id: UUID
    zone_name: str
    table_number: str
    capacity: int
    status: FloorTableStatus
    active_order_id: UUID | None = None
    active_order_status: str | None = None
    active_order_version: int | None = None
    active_order_grand_total: Decimal | None = None
    kot_rounds_count: int = 0
    active_kots_count: int = 0
    pending_lines_count: int = 0
    created_at: datetime


class OpenTableOrderRequest(BaseModel):
    guest_count: int | None = Field(default=None, ge=1, le=50)
    notes: str | None = Field(default=None, max_length=240)
    metadata: dict[str, Any] = Field(default_factory=dict)


class KotItemOut(BaseModel):
    id: UUID
    kot_id: UUID
    order_line_id: UUID
    product_id: UUID
    product_name: str
    qty_sold: Decimal
    unit_code: str
    station: str
    notes: str | None
    status: KotStatus
    created_at: datetime


class KotOut(BaseModel):
    id: UUID
    order_id: UUID
    table_id: UUID | None = None
    table_number: str | None = None
    kot_number: str
    round_number: int
    station: str
    status: KotStatus
    notes: str | None = None
    started_at: datetime | None = None
    ready_at: datetime | None = None
    served_at: datetime | None = None
    printed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    items: list[KotItemOut]


class SendKotRequest(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)
    notes: str | None = Field(default=None, max_length=240)
    line_ids: list[UUID] | None = None


class SendKotResponse(BaseModel):
    order: OrderOut
    kots: list[KotOut]
    round_number: int
    recipe_consumption_preview: list[dict[str, str]] = Field(default_factory=list)


class UpdateKotStatusRequest(BaseModel):
    status: Literal["preparing", "ready", "served", "cancelled"]
