"""Day 3 catalog models: HSN rate master, categories, products, conversions, recipes."""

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
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin


class HsnRateMaster(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "hsn_rate_master"
    __table_args__ = (
        UniqueConstraint("hsn_code", "effective_from", name="uq_hsn_rate_master_code_date"),
    )

    hsn_code: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    category_hint: Mapped[str] = mapped_column(String(64), nullable=False, server_default="general")
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)


class Category(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("store_id", "name", name="uq_categories_store_name"),)

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class Product(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("purchase_price >= 0", name="ck_products_purchase_price_nonneg"),
        CheckConstraint("selling_price >= 0", name="ck_products_selling_price_nonneg"),
        CheckConstraint("low_stock_threshold >= 0", name="ck_products_low_stock_nonneg"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    sku: Mapped[str | None] = mapped_column(String(64), nullable=True)
    barcode: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    hsn_sac_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    salt_composition: Mapped[str | None] = mapped_column(String(240), nullable=True)
    drug_schedule: Mapped[str | None] = mapped_column(String(16), nullable=True)
    kitchen_station: Mapped[str | None] = mapped_column(String(32), nullable=True)
    base_unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("units.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sale_unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("units.id", ondelete="RESTRICT"),
        nullable=False,
    )
    purchase_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    mrp: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    selling_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    wholesale_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    tax_slab_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tax_slabs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tax_inclusive: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    track_inventory: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    has_batches: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    is_composite_recipe: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    low_stock_threshold: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default="5.000"
    )
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UnitConversion(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "unit_conversions"
    __table_args__ = (
        CheckConstraint("multiplier > 0", name="ck_unit_conversions_multiplier_pos"),
        CheckConstraint("from_unit_id <> to_unit_id", name="ck_unit_conversions_distinct_units"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=True,
    )
    from_unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("units.id", ondelete="RESTRICT"),
        nullable=False,
    )
    to_unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("units.id", ondelete="RESTRICT"),
        nullable=False,
    )
    multiplier: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)


class Recipe(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "recipes"
    __table_args__ = (
        UniqueConstraint("store_id", "finished_product_id", name="uq_recipes_store_finished"),
        CheckConstraint("yield_qty_base > 0", name="ck_recipes_yield_pos"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    finished_product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
    )
    yield_qty_base: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), nullable=False, server_default="1.0000"
    )
    notes: Mapped[str | None] = mapped_column(String(240), nullable=True)


class RecipeItem(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "recipe_items"
    __table_args__ = (
        UniqueConstraint("recipe_id", "ingredient_product_id", name="uq_recipe_items_ingredient"),
        CheckConstraint("qty_in_base_unit > 0", name="ck_recipe_items_qty_pos"),
    )

    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
    )
    recipe_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("recipes.id", ondelete="CASCADE"),
        nullable=False,
    )
    ingredient_product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
    )
    qty_in_base_unit: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
