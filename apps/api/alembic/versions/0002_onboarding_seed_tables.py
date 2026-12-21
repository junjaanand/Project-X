"""Day 2 onboarding auto-seed tables (units, tax_slabs, invoice_counters, floor_tables) + RLS.

Revision ID: 0002_onboarding_seed
Revises: 0001_foundation_rls
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.config import get_settings

revision: str = "0002_onboarding_seed"
down_revision: str | Sequence[str] | None = "0001_foundation_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _sql_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def upgrade() -> None:
    app_role = _sql_ident(get_settings().app_db_role)

    op.create_table(
        "units",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("allow_decimal", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "code", name="uq_units_store_code"),
    )
    op.create_index("ix_units_store_id", "units", ["store_id"])

    op.create_table(
        "tax_slabs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("rate_percent", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "store_id", "name", "effective_from", name="uq_tax_slabs_store_name_effective"
        ),
    )
    op.create_index("ix_tax_slabs_store_id", "tax_slabs", ["store_id"])

    op.create_table(
        "invoice_counters",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("financial_year", sa.String(length=8), nullable=False),
        sa.Column("doc_type", sa.String(length=24), nullable=False),
        sa.Column(
            "series_code",
            sa.String(length=12),
            server_default=sa.text("'MAIN'"),
            nullable=False,
        ),
        sa.Column("prefix", sa.String(length=8), nullable=False),
        sa.Column("last_number", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "doc_type IN ('tax_invoice', 'bill_of_supply', 'credit_note', 'receipt')",
            name="ck_invoice_counters_doc_type",
        ),
        sa.CheckConstraint(
            "char_length(prefix) BETWEEN 1 AND 6",
            name="ck_invoice_counters_prefix_len",
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "store_id",
            "financial_year",
            "doc_type",
            "series_code",
            name="uq_invoice_counters_series",
        ),
    )
    op.create_index("ix_invoice_counters_store_id", "invoice_counters", ["store_id"])

    op.create_table(
        "floor_tables",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "zone_name",
            sa.String(length=64),
            server_default=sa.text("'Main Hall'"),
            nullable=False,
        ),
        sa.Column("table_number", sa.String(length=24), nullable=False),
        sa.Column("capacity", sa.Integer(), server_default=sa.text("4"), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'available'"),
            nullable=False,
        ),
        sa.Column("active_order_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('available', 'occupied', 'kot_active', 'bill_printed')",
            name="ck_floor_tables_status",
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "table_number", name="uq_floor_tables_store_num"),
    )
    op.create_index("ix_floor_tables_store_id", "floor_tables", ["store_id"])

    for tbl in ("units", "tax_slabs", "invoice_counters", "floor_tables"):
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
    for tbl in ("floor_tables", "invoice_counters", "tax_slabs", "units"):
        op.execute(f"DROP POLICY IF EXISTS p_tenant_{tbl} ON {tbl};")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")
        op.drop_index(f"ix_{tbl}_store_id", table_name=tbl)
        op.drop_table(tbl)
