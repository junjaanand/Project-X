"""Day 11 models: customers, suppliers, purchases, purchase_lines, and append-only credit_ledger."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin


class Customer(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint(
            "credit_limit IS NULL OR credit_limit >= 0",
            name="ck_customers_credit_limit_nonneg",
        ),
        Index(
            "ix_customers_store_phone_unique",
            "store_id",
            "phone",
            unique=True,
            postgresql_where=text("phone IS NOT NULL"),
        ),
        Index("ix_customers_store_name", "store_id", "name"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    room_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    roll_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    credit_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(240), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Supplier(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "suppliers"
    __table_args__ = (Index("ix_suppliers_store_name", "store_id", "name"),)

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(240), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Purchase(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "purchases"
    __table_args__ = (
        UniqueConstraint("store_id", "purchase_number", name="uq_purchases_store_num"),
        CheckConstraint(
            "payment_status IN ('paid', 'credit', 'partial')",
            name="ck_purchases_payment_status",
        ),
        CheckConstraint("paid_amount >= 0", name="ck_purchases_paid_nonneg"),
        CheckConstraint("subtotal >= 0", name="ck_purchases_subtotal_nonneg"),
        CheckConstraint("tax_total >= 0", name="ck_purchases_tax_nonneg"),
        CheckConstraint("grand_total >= 0", name="ck_purchases_grand_nonneg"),
        CheckConstraint("source IN ('manual', 'ai_bill_scan')", name="ck_purchases_source"),
        Index("ix_purchases_store_created", "store_id", "created_at"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("suppliers.id", ondelete="NO ACTION"),
        nullable=False,
    )
    purchase_number: Mapped[str] = mapped_column(String(24), nullable=False)
    supplier_invoice_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="paid")
    paid_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default="0.00")
    tax_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    source: Mapped[str] = mapped_column(String(24), nullable=False, server_default="manual")
    raw_bill_image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class PurchaseLine(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "purchase_lines"
    __table_args__ = (
        CheckConstraint("qty_purchased > 0", name="ck_purchase_lines_qty_pos"),
        CheckConstraint("qty_base > 0", name="ck_purchase_lines_qty_base_pos"),
        CheckConstraint("unit_cost >= 0", name="ck_purchase_lines_cost_nonneg"),
        CheckConstraint("tax_rate >= 0", name="ck_purchase_lines_tax_rate_nonneg"),
        CheckConstraint("tax_amount >= 0", name="ck_purchase_lines_tax_nonneg"),
        CheckConstraint("line_total >= 0", name="ck_purchase_lines_total_nonneg"),
        Index("ix_purchase_lines_store_purchase", "store_id", "purchase_id"),
        Index("ix_purchase_lines_store_product", "store_id", "product_id"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    purchase_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("purchases.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="NO ACTION"),
        nullable=False,
    )
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_code: Mapped[str] = mapped_column(String(16), nullable=False)
    purchase_unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("units.id", ondelete="NO ACTION"),
        nullable=False,
    )
    qty_purchased: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    qty_base: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, server_default="0.00")
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("batches.id", ondelete="SET NULL"),
        nullable=True,
    )
    batch_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class CreditLedger(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "credit_ledger"
    __table_args__ = (
        CheckConstraint("party_type IN ('customer', 'supplier')", name="ck_credit_ledger_party"),
        CheckConstraint("entry_type IN ('debit', 'credit')", name="ck_credit_ledger_entry"),
        CheckConstraint("amount > 0", name="ck_credit_ledger_amount_pos"),
        Index("ix_credit_ledger_party", "store_id", "party_type", "party_id", "created_at"),
        Index("ix_credit_ledger_ref", "store_id", "reference_type", "reference_id"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    party_type: Mapped[str] = mapped_column(String(16), nullable=False)
    party_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False)
    payment_mode: Mapped[str | None] = mapped_column(String(24), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    receipt_number: Mapped[str | None] = mapped_column(String(24), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
