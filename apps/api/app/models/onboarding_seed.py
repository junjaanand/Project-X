"""Day 2 onboarding auto-seed models: units, tax_slabs, invoice_counters, floor_tables."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin


class Unit(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "units"
    __table_args__ = (UniqueConstraint("store_id", "code", name="uq_units_store_code"),)

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    allow_decimal: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class TaxSlab(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "tax_slabs"
    __table_args__ = (
        UniqueConstraint(
            "store_id", "name", "effective_from", name="uq_tax_slabs_store_name_effective"
        ),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)


class InvoiceCounter(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "invoice_counters"
    __table_args__ = (
        UniqueConstraint(
            "store_id",
            "financial_year",
            "doc_type",
            "series_code",
            name="uq_invoice_counters_series",
        ),
        CheckConstraint(
            "doc_type IN ('tax_invoice', 'bill_of_supply', 'credit_note', 'receipt')",
            name="ck_invoice_counters_doc_type",
        ),
        CheckConstraint(
            "char_length(prefix) BETWEEN 1 AND 6", name="ck_invoice_counters_prefix_len"
        ),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    financial_year: Mapped[str] = mapped_column(String(8), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)
    series_code: Mapped[str] = mapped_column(String(12), nullable=False, server_default="MAIN")
    prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    last_number: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class FloorTable(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "floor_tables"
    __table_args__ = (
        UniqueConstraint("store_id", "table_number", name="uq_floor_tables_store_num"),
        CheckConstraint(
            "status IN ('available', 'occupied', 'kot_active', 'bill_printed')",
            name="ck_floor_tables_status",
        ),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    zone_name: Mapped[str] = mapped_column(String(64), nullable=False, server_default="Main Hall")
    table_number: Mapped[str] = mapped_column(String(24), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, server_default="4")
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="available")
    active_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
