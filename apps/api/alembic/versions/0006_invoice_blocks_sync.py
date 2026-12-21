"""Day 8 invoice_blocks leasing and offline sync metadata on invoices + FORCE RLS.

Revision ID: 0006_invoice_blocks_sync
Revises: 0005_invoices_payments_returns
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.config import get_settings

revision: str = "0006_invoice_blocks_sync"
down_revision: str | Sequence[str] | None = "0005_invoices_payments_returns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _sql_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def upgrade() -> None:
    app_role = _sql_ident(get_settings().app_db_role)

    op.add_column(
        "invoices",
        sa.Column(
            "is_provisional",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "invoices",
        sa.Column(
            "has_tax_drift",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "invoices",
        sa.Column(
            "sync_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )

    op.create_table(
        "invoice_blocks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("financial_year", sa.String(length=8), nullable=False),
        sa.Column("doc_type", sa.String(length=24), nullable=False),
        sa.Column("series_code", sa.String(length=12), nullable=False),
        sa.Column("prefix", sa.String(length=8), nullable=False),
        sa.Column("start_number", sa.Integer(), nullable=False),
        sa.Column("end_number", sa.Integer(), nullable=False),
        sa.Column("next_unused_number", sa.Integer(), nullable=False),
        sa.Column(
            "leased_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "doc_type IN ('tax_invoice', 'bill_of_supply', 'receipt')",
            name="ck_invoice_blocks_doc_type",
        ),
        sa.CheckConstraint(
            "start_number >= 1 AND end_number >= start_number",
            name="ck_invoice_blocks_bounds",
        ),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "store_id",
            "financial_year",
            "doc_type",
            "series_code",
            "start_number",
            name="uq_invoice_blocks_range",
        ),
    )
    op.create_index("ix_invoice_blocks_store_device", "invoice_blocks", ["store_id", "device_id"])

    op.execute(f"REVOKE DELETE ON TABLE invoice_blocks FROM {app_role};")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON TABLE invoice_blocks TO {app_role};")
    op.execute("ALTER TABLE invoice_blocks ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE invoice_blocks FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY p_tenant_invoice_blocks ON invoice_blocks
        USING (store_id = public.current_store_uuid())
        WITH CHECK (store_id = public.current_store_uuid());
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS p_tenant_invoice_blocks ON invoice_blocks;")
    op.execute("ALTER TABLE invoice_blocks DISABLE ROW LEVEL SECURITY;")
    op.drop_table("invoice_blocks")
    op.drop_column("invoices", "sync_metadata")
    op.drop_column("invoices", "has_tax_drift")
    op.drop_column("invoices", "is_provisional")
