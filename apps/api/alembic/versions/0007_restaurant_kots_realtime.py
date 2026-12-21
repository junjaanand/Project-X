"""Day 9 restaurant tables: kots, kot_items, products.kitchen_station + FORCE RLS.

Revision ID: 0007_restaurant_kots_realtime
Revises: 0006_invoice_blocks_sync
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.config import get_settings

revision: str = "0007_restaurant_kots_realtime"
down_revision: str | Sequence[str] | None = "0006_invoice_blocks_sync"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _sql_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def upgrade() -> None:
    app_role = _sql_ident(get_settings().app_db_role)

    op.add_column(
        "products",
        sa.Column("kitchen_station", sa.String(length=32), nullable=True),
    )

    op.create_table(
        "kots",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kot_number", sa.String(length=24), nullable=False),
        sa.Column("round_number", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "station",
            sa.String(length=32),
            server_default=sa.text("'main_kitchen'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column("notes", sa.String(length=240), nullable=True),
        sa.Column("printed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("served_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.CheckConstraint("round_number >= 1", name="ck_kots_round_pos"),
        sa.CheckConstraint(
            "status IN ('queued', 'preparing', 'ready', 'served', 'cancelled')",
            name="ck_kots_status",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "kot_number", name="uq_kots_store_number"),
    )
    op.create_index("ix_kots_store_status", "kots", ["store_id", "status"])
    op.create_index("ix_kots_order_id", "kots", ["order_id"])

    op.create_table(
        "kot_items",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_line_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_name", sa.String(length=200), nullable=False),
        sa.Column("qty_sold", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit_code", sa.String(length=16), nullable=False),
        sa.Column(
            "station",
            sa.String(length=32),
            server_default=sa.text("'main_kitchen'"),
            nullable=False,
        ),
        sa.Column("notes", sa.String(length=240), nullable=True),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("qty_sold > 0", name="ck_kot_items_qty_pos"),
        sa.CheckConstraint(
            "status IN ('queued', 'preparing', 'ready', 'served', 'cancelled')",
            name="ck_kot_items_status",
        ),
        sa.ForeignKeyConstraint(["kot_id"], ["kots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_line_id"], ["order_lines.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_kot_items_store_kot", "kot_items", ["store_id", "kot_id"])
    op.create_index("ix_kot_items_order_line", "kot_items", ["order_line_id"])

    for tbl in ("kots", "kot_items"):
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


def downgrade() -> None:
    app_role = _sql_ident(get_settings().app_db_role)
    for tbl in ("kot_items", "kots"):
        op.execute(f"DROP POLICY IF EXISTS p_tenant_{tbl} ON {tbl};")
        op.execute(f"REVOKE ALL ON TABLE {tbl} FROM {app_role};")
    op.drop_index("ix_kot_items_order_line", table_name="kot_items")
    op.drop_index("ix_kot_items_store_kot", table_name="kot_items")
    op.drop_table("kot_items")
    op.drop_index("ix_kots_order_id", table_name="kots")
    op.drop_index("ix_kots_store_status", table_name="kots")
    op.drop_table("kots")
    op.drop_column("products", "kitchen_station")
