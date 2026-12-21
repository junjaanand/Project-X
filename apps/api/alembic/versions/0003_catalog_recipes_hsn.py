"""Day 3 catalog, unit conversions, recipes, and global hsn_rate_master + RLS.

Revision ID: 0003_catalog_recipes_hsn
Revises: 0002_onboarding_seed
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.config import get_settings
from app.services.hsn_seed import GST_2_0_DATE, HSN_RATE_SEED

revision: str = "0003_catalog_recipes_hsn"
down_revision: str | Sequence[str] | None = "0002_onboarding_seed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _sql_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def upgrade() -> None:
    app_role = _sql_ident(get_settings().app_db_role)

    hsn_table = op.create_table(
        "hsn_rate_master",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hsn_code", sa.String(length=16), nullable=False),
        sa.Column("description", sa.String(length=240), nullable=False),
        sa.Column("rate_percent", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column(
            "category_hint",
            sa.String(length=64),
            server_default=sa.text("'general'"),
            nullable=False,
        ),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("hsn_code", "effective_from", name="uq_hsn_rate_master_code_date"),
    )
    op.create_index("ix_hsn_rate_master_code", "hsn_rate_master", ["hsn_code"])

    op.bulk_insert(
        hsn_table,
        [
            {
                "hsn_code": code,
                "description": desc,
                "rate_percent": rate,
                "category_hint": hint,
                "effective_from": GST_2_0_DATE,
                "effective_to": None,
            }
            for code, desc, rate, hint in HSN_RATE_SEED
        ],
    )
    op.execute(f"REVOKE INSERT, UPDATE, DELETE ON TABLE hsn_rate_master FROM {app_role};")
    op.execute(f"GRANT SELECT ON TABLE hsn_rate_master TO {app_role};")

    op.create_table(
        "categories",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "name", name="uq_categories_store_name"),
    )
    op.create_index("ix_categories_store_id", "categories", ["store_id"])

    op.create_table(
        "products",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("sku", sa.String(length=64), nullable=True),
        sa.Column("barcode", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("hsn_sac_code", sa.String(length=16), nullable=True),
        sa.Column("salt_composition", sa.String(length=240), nullable=True),
        sa.Column("drug_schedule", sa.String(length=16), nullable=True),
        sa.Column("base_unit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sale_unit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "purchase_price",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column("mrp", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("selling_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("wholesale_price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("tax_slab_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tax_inclusive", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("track_inventory", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("has_batches", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "is_composite_recipe", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "low_stock_threshold",
            sa.Numeric(precision=12, scale=3),
            server_default=sa.text("5.000"),
            nullable=False,
        ),
        sa.Column("image_url", sa.String(length=500), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("purchase_price >= 0", name="ck_products_purchase_price_nonneg"),
        sa.CheckConstraint("selling_price >= 0", name="ck_products_selling_price_nonneg"),
        sa.CheckConstraint("low_stock_threshold >= 0", name="ck_products_low_stock_nonneg"),
        sa.ForeignKeyConstraint(["base_unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sale_unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tax_slab_id"], ["tax_slabs.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_products_store_id", "products", ["store_id"])
    op.create_index("ix_products_store_name", "products", ["store_id", "name"])
    op.create_index("ix_products_store_hsn", "products", ["store_id", "hsn_sac_code"])
    op.create_index(
        "uq_products_store_sku",
        "products",
        ["store_id", "sku"],
        unique=True,
        postgresql_where=sa.text("sku IS NOT NULL"),
    )
    op.create_index(
        "uq_products_store_barcode",
        "products",
        ["store_id", "barcode"],
        unique=True,
        postgresql_where=sa.text("barcode IS NOT NULL"),
    )

    op.create_table(
        "unit_conversions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("from_unit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("to_unit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("multiplier", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("multiplier > 0", name="ck_unit_conversions_multiplier_pos"),
        sa.CheckConstraint("from_unit_id <> to_unit_id", name="ck_unit_conversions_distinct_units"),
        sa.ForeignKeyConstraint(["from_unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["to_unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_unit_conversions_store_id", "unit_conversions", ["store_id"])
    op.create_index(
        "uq_unit_conversions_global",
        "unit_conversions",
        ["store_id", "from_unit_id", "to_unit_id"],
        unique=True,
        postgresql_where=sa.text("product_id IS NULL"),
    )
    op.create_index(
        "uq_unit_conversions_product",
        "unit_conversions",
        ["store_id", "product_id", "from_unit_id", "to_unit_id"],
        unique=True,
        postgresql_where=sa.text("product_id IS NOT NULL"),
    )

    op.create_table(
        "recipes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("finished_product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "yield_qty_base",
            sa.Numeric(precision=12, scale=4),
            server_default=sa.text("1.0000"),
            nullable=False,
        ),
        sa.Column("notes", sa.String(length=240), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("yield_qty_base > 0", name="ck_recipes_yield_pos"),
        sa.ForeignKeyConstraint(["finished_product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "finished_product_id", name="uq_recipes_store_finished"),
    )
    op.create_index("ix_recipes_store_id", "recipes", ["store_id"])

    op.create_table(
        "recipe_items",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recipe_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ingredient_product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("qty_in_base_unit", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("qty_in_base_unit > 0", name="ck_recipe_items_qty_pos"),
        sa.ForeignKeyConstraint(["ingredient_product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["recipe_id"], ["recipes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "recipe_id", "ingredient_product_id", name="uq_recipe_items_ingredient"
        ),
    )
    op.create_index("ix_recipe_items_store_id", "recipe_items", ["store_id"])

    for tbl in ("categories", "products", "unit_conversions", "recipes", "recipe_items"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {tbl} TO {app_role};")
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY p_tenant_{tbl} ON {tbl}
            USING (store_id = public.current_store_uuid())
            WITH CHECK (store_id = public.current_store_uuid());
            """
        )


def downgrade() -> None:
    for tbl in ("recipe_items", "recipes", "unit_conversions", "products", "categories"):
        op.execute(f"DROP POLICY IF EXISTS p_tenant_{tbl} ON {tbl};")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")
        op.drop_index(f"ix_{tbl}_store_id", table_name=tbl)
        op.drop_table(tbl)

    op.drop_index("ix_hsn_rate_master_code", table_name="hsn_rate_master")
    op.drop_table("hsn_rate_master")
