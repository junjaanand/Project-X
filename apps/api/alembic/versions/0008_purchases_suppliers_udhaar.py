"""Day 11 tables: customers, suppliers, purchases, purchase_lines, credit_ledger + FORCE RLS.

Revision ID: 0008_purchases_suppliers_udhaar
Revises: 0007_restaurant_kots_realtime
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.config import get_settings

revision: str = "0008_purchases_suppliers_udhaar"
down_revision: str | Sequence[str] | None = "0007_restaurant_kots_realtime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _sql_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def upgrade() -> None:
    app_role = _sql_ident(get_settings().app_db_role)

    op.create_table(
        "customers",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("gstin", sa.String(length=15), nullable=True),
        sa.Column("room_number", sa.String(length=32), nullable=True),
        sa.Column("roll_number", sa.String(length=64), nullable=True),
        sa.Column("credit_limit", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("notes", sa.String(length=240), nullable=True),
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
        sa.CheckConstraint(
            "credit_limit IS NULL OR credit_limit >= 0",
            name="ck_customers_credit_limit_nonneg",
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_customers_store_name", "customers", ["store_id", "name"])
    op.create_index(
        "ix_customers_store_phone_unique",
        "customers",
        ["store_id", "phone"],
        unique=True,
        postgresql_where=sa.text("phone IS NOT NULL"),
    )

    op.create_foreign_key(
        "fk_orders_customer_id",
        "orders",
        "customers",
        ["customer_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_orders_customer_id", "orders", ["customer_id"])

    op.create_table(
        "suppliers",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("gstin", sa.String(length=15), nullable=True),
        sa.Column("address", sa.String(length=500), nullable=True),
        sa.Column("notes", sa.String(length=240), nullable=True),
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
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_suppliers_store_name", "suppliers", ["store_id", "name"])

    op.create_table(
        "purchases",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("purchase_number", sa.String(length=24), nullable=False),
        sa.Column("supplier_invoice_no", sa.String(length=64), nullable=True),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column(
            "payment_status",
            sa.String(length=16),
            server_default=sa.text("'paid'"),
            nullable=False,
        ),
        sa.Column(
            "paid_amount",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "subtotal",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "tax_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "grand_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "source",
            sa.String(length=24),
            server_default=sa.text("'manual'"),
            nullable=False,
        ),
        sa.Column("raw_bill_image_url", sa.String(length=500), nullable=True),
        sa.Column("notes", sa.String(length=240), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "payment_status IN ('paid', 'credit', 'partial')",
            name="ck_purchases_payment_status",
        ),
        sa.CheckConstraint("paid_amount >= 0", name="ck_purchases_paid_nonneg"),
        sa.CheckConstraint("subtotal >= 0", name="ck_purchases_subtotal_nonneg"),
        sa.CheckConstraint("tax_total >= 0", name="ck_purchases_tax_nonneg"),
        sa.CheckConstraint("grand_total >= 0", name="ck_purchases_grand_nonneg"),
        sa.CheckConstraint("source IN ('manual', 'ai_bill_scan')", name="ck_purchases_source"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"], ondelete="NO ACTION"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "purchase_number", name="uq_purchases_store_num"),
    )
    op.create_index("ix_purchases_store_created", "purchases", ["store_id", "created_at"])

    op.create_table(
        "purchase_lines",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("purchase_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_name", sa.String(length=200), nullable=False),
        sa.Column("unit_code", sa.String(length=16), nullable=False),
        sa.Column("purchase_unit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("qty_purchased", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("qty_base", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit_cost", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "tax_rate",
            sa.Numeric(precision=5, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "tax_amount",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column("line_total", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("batch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("batch_number", sa.String(length=64), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("qty_purchased > 0", name="ck_purchase_lines_qty_pos"),
        sa.CheckConstraint("qty_base > 0", name="ck_purchase_lines_qty_base_pos"),
        sa.CheckConstraint("unit_cost >= 0", name="ck_purchase_lines_cost_nonneg"),
        sa.CheckConstraint("tax_rate >= 0", name="ck_purchase_lines_tax_rate_nonneg"),
        sa.CheckConstraint("tax_amount >= 0", name="ck_purchase_lines_tax_nonneg"),
        sa.CheckConstraint("line_total >= 0", name="ck_purchase_lines_total_nonneg"),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="NO ACTION"),
        sa.ForeignKeyConstraint(["purchase_id"], ["purchases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["purchase_unit_id"], ["units.id"], ondelete="NO ACTION"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_purchase_lines_store_purchase", "purchase_lines", ["store_id", "purchase_id"]
    )
    op.create_index(
        "ix_purchase_lines_store_product", "purchase_lines", ["store_id", "product_id"]
    )

    op.create_table(
        "credit_ledger",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("party_type", sa.String(length=16), nullable=False),
        sa.Column("party_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entry_type", sa.String(length=16), nullable=False),
        sa.Column("payment_mode", sa.String(length=24), nullable=True),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("reference_type", sa.String(length=32), nullable=False),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("receipt_number", sa.String(length=24), nullable=True),
        sa.Column("notes", sa.String(length=240), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("party_type IN ('customer', 'supplier')", name="ck_credit_ledger_party"),
        sa.CheckConstraint("entry_type IN ('debit', 'credit')", name="ck_credit_ledger_entry"),
        sa.CheckConstraint("amount > 0", name="ck_credit_ledger_amount_pos"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_credit_ledger_party",
        "credit_ledger",
        ["store_id", "party_type", "party_id", "created_at"],
    )
    op.create_index(
        "ix_credit_ledger_ref",
        "credit_ledger",
        ["store_id", "reference_type", "reference_id"],
    )

    for tbl in ("customers", "suppliers"):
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

    for tbl in ("purchases", "purchase_lines"):
        op.execute(f"REVOKE DELETE ON TABLE {tbl} FROM {app_role};")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON TABLE {tbl} TO {app_role};")
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY p_tenant_{tbl} ON {tbl}
            USING (store_id = public.current_store_uuid())
            WITH CHECK (store_id = public.current_store_uuid());
            """
        )

    # credit_ledger is strictly append-only like stock_ledger
    op.execute(f"REVOKE UPDATE, DELETE ON TABLE credit_ledger FROM {app_role};")
    op.execute(f"GRANT SELECT, INSERT ON TABLE credit_ledger TO {app_role};")
    op.execute("ALTER TABLE credit_ledger ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE credit_ledger FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY p_tenant_credit_ledger ON credit_ledger
        USING (store_id = public.current_store_uuid())
        WITH CHECK (store_id = public.current_store_uuid());
        """
    )


def downgrade() -> None:
    app_role = _sql_ident(get_settings().app_db_role)
    for tbl in ("credit_ledger", "purchase_lines", "purchases", "suppliers", "customers"):
        op.execute(f"DROP POLICY IF EXISTS p_tenant_{tbl} ON {tbl};")
        op.execute(f"REVOKE ALL ON TABLE {tbl} FROM {app_role};")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_credit_ledger_ref", table_name="credit_ledger")
    op.drop_index("ix_credit_ledger_party", table_name="credit_ledger")
    op.drop_table("credit_ledger")

    op.drop_index("ix_purchase_lines_store_product", table_name="purchase_lines")
    op.drop_index("ix_purchase_lines_store_purchase", table_name="purchase_lines")
    op.drop_table("purchase_lines")

    op.drop_index("ix_purchases_store_created", table_name="purchases")
    op.drop_table("purchases")

    op.drop_index("ix_suppliers_store_name", table_name="suppliers")
    op.drop_table("suppliers")

    op.drop_index("ix_orders_customer_id", table_name="orders")
    op.drop_constraint("fk_orders_customer_id", "orders", type_="foreignkey")

    op.drop_index("ix_customers_store_phone_unique", table_name="customers")
    op.drop_index("ix_customers_store_name", table_name="customers")
    op.drop_table("customers")
