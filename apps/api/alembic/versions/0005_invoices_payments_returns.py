"""Day 6 invoices, payments, credit_notes, and credit_note_lines + FORCE RLS.

Revision ID: 0005_invoices_payments_returns
Revises: 0004_inventory_orders_outbox
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.config import get_settings

revision: str = "0005_invoices_payments_returns"
down_revision: str | Sequence[str] | None = "0004_inventory_orders_outbox"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _sql_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def upgrade() -> None:
    app_role = _sql_ident(get_settings().app_db_role)

    op.create_table(
        "invoices",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("invoice_number", sa.String(length=16), nullable=False),
        sa.Column("financial_year", sa.String(length=8), nullable=False),
        sa.Column(
            "series_code",
            sa.String(length=12),
            server_default=sa.text("'MAIN'"),
            nullable=False,
        ),
        sa.Column("document_type", sa.String(length=24), nullable=False),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("buyer_name", sa.String(length=200), nullable=True),
        sa.Column("buyer_phone", sa.String(length=32), nullable=True),
        sa.Column("buyer_gstin", sa.String(length=15), nullable=True),
        sa.Column("place_of_supply_state", sa.String(length=4), nullable=False),
        sa.Column(
            "taxable_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "service_charge",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "cgst_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "sgst_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "igst_total",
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
            "round_off",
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
            "paid_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'issued'"),
            nullable=False,
        ),
        sa.Column("void_reason", sa.String(length=240), nullable=True),
        sa.Column("voided_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(invoice_number) BETWEEN 1 AND 16", name="ck_invoices_num_len"
        ),
        sa.CheckConstraint(
            "invoice_number ~ '^[A-Za-z0-9/-]{1,16}$'", name="ck_invoices_num_chars"
        ),
        sa.CheckConstraint(
            "document_type IN ('tax_invoice', 'bill_of_supply', 'retail_receipt')",
            name="ck_invoices_document_type",
        ),
        sa.CheckConstraint("status IN ('issued', 'voided')", name="ck_invoices_status"),
        sa.CheckConstraint("paid_total >= 0", name="ck_invoices_paid_nonneg"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["voided_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "invoice_number", name="uq_invoices_store_num"),
        sa.UniqueConstraint("store_id", "order_id", name="uq_invoices_store_order"),
    )
    op.create_index("ix_invoices_store_date", "invoices", ["store_id", "invoice_date"])
    op.create_index("ix_invoices_order_id", "invoices", ["order_id"])

    op.create_table(
        "payments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("method", sa.String(length=24), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("reference_code", sa.String(length=100), nullable=True),
        sa.Column("received_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "paid_at",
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
            "method IN ('cash', 'upi', 'card', 'udhaar', 'hostel_wallet')",
            name="ck_payments_method",
        ),
        sa.CheckConstraint("amount > 0", name="ck_payments_amount_pos"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["received_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_payments_store_id", "payments", ["store_id"])
    op.create_index("ix_payments_invoice_id", "payments", ["invoice_id"])
    op.create_index("ix_payments_order_id", "payments", ["order_id"])

    op.create_table(
        "credit_notes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("original_invoice_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("credit_note_number", sa.String(length=16), nullable=False),
        sa.Column("financial_year", sa.String(length=8), nullable=False),
        sa.Column(
            "series_code",
            sa.String(length=12),
            server_default=sa.text("'MAIN'"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=240), nullable=False),
        sa.Column(
            "taxable_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "cgst_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "sgst_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "igst_total",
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
            "round_off",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "refund_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "refund_method",
            sa.String(length=24),
            server_default=sa.text("'cash'"),
            nullable=False,
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(credit_note_number) BETWEEN 1 AND 16", name="ck_credit_notes_num_len"
        ),
        sa.CheckConstraint(
            "credit_note_number ~ '^[A-Za-z0-9/-]{1,16}$'", name="ck_credit_notes_num_chars"
        ),
        sa.CheckConstraint(
            "refund_method IN ('cash', 'upi', 'card', 'udhaar_adjust', 'hostel_wallet')",
            name="ck_credit_notes_refund_method",
        ),
        sa.CheckConstraint("refund_total >= 0", name="ck_credit_notes_refund_nonneg"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["original_invoice_id"], ["invoices.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "credit_note_number", name="uq_credit_notes_store_num"),
    )
    op.create_index("ix_credit_notes_store_id", "credit_notes", ["store_id"])
    op.create_index(
        "ix_credit_notes_original_invoice", "credit_notes", ["original_invoice_id"]
    )

    op.create_table(
        "credit_note_lines",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("credit_note_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_line_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_name", sa.String(length=200), nullable=False),
        sa.Column("hsn_sac_code", sa.String(length=16), nullable=True),
        sa.Column("qty_returned", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("qty_base", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column(
            "restock",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "taxable_amount",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "cgst_amount",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "sgst_amount",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "igst_amount",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "line_total",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0.00"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("qty_returned > 0", name="ck_credit_note_lines_qty_ret_pos"),
        sa.CheckConstraint("qty_base > 0", name="ck_credit_note_lines_qty_base_pos"),
        sa.ForeignKeyConstraint(["credit_note_id"], ["credit_notes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_line_id"], ["order_lines.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_credit_note_lines_store_id", "credit_note_lines", ["store_id"])
    op.create_index("ix_credit_note_lines_cn_id", "credit_note_lines", ["credit_note_id"])
    op.create_index(
        "ix_credit_note_lines_order_line_id", "credit_note_lines", ["order_line_id"]
    )

    for tbl in ("invoices", "payments", "credit_notes", "credit_note_lines"):
        if tbl == "invoices":
            op.execute(f"REVOKE DELETE ON TABLE {tbl} FROM {app_role};")
            op.execute(f"GRANT SELECT, INSERT, UPDATE ON TABLE {tbl} TO {app_role};")
        else:
            op.execute(f"REVOKE UPDATE, DELETE ON TABLE {tbl} FROM {app_role};")
            op.execute(f"GRANT SELECT, INSERT ON TABLE {tbl} TO {app_role};")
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
    for tbl in ("credit_note_lines", "credit_notes", "payments", "invoices"):
        op.execute(f"DROP POLICY IF EXISTS p_tenant_{tbl} ON {tbl};")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")
        op.drop_table(tbl)
