"""Day 14 hardening: DB-level invoice immutability trigger and performance indexes.

Revision ID: 0009_day14_hardening_immutability
Revises: 0008_purchases_suppliers_udhaar
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_day14_hardening"
down_revision: str | Sequence[str] | None = "0008_purchases_suppliers_udhaar"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.prevent_immutable_invoice_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            IF OLD.status = 'voided' THEN
                RAISE EXCEPTION
                    'Voided invoices are strictly immutable (invoice_number=%).',
                    OLD.invoice_number;
            END IF;

            IF NEW.id IS DISTINCT FROM OLD.id
                OR NEW.store_id IS DISTINCT FROM OLD.store_id
                OR NEW.order_id IS DISTINCT FROM OLD.order_id
                OR NEW.invoice_number IS DISTINCT FROM OLD.invoice_number
                OR NEW.financial_year IS DISTINCT FROM OLD.financial_year
                OR NEW.series_code IS DISTINCT FROM OLD.series_code
                OR NEW.document_type IS DISTINCT FROM OLD.document_type
                OR NEW.invoice_date IS DISTINCT FROM OLD.invoice_date
                OR NEW.place_of_supply_state IS DISTINCT FROM OLD.place_of_supply_state
                OR NEW.taxable_total IS DISTINCT FROM OLD.taxable_total
                OR NEW.service_charge IS DISTINCT FROM OLD.service_charge
                OR NEW.cgst_total IS DISTINCT FROM OLD.cgst_total
                OR NEW.sgst_total IS DISTINCT FROM OLD.sgst_total
                OR NEW.igst_total IS DISTINCT FROM OLD.igst_total
                OR NEW.tax_total IS DISTINCT FROM OLD.tax_total
                OR NEW.round_off IS DISTINCT FROM OLD.round_off
                OR NEW.grand_total IS DISTINCT FROM OLD.grand_total
                OR NEW.created_by IS DISTINCT FROM OLD.created_by
                OR NEW.created_at IS DISTINCT FROM OLD.created_at
            THEN
                RAISE EXCEPTION
                    'Invoices are immutable after issuance; use a credit note for corrections.';
            END IF;

            IF NEW.paid_total < 0 OR NEW.paid_total > NEW.grand_total THEN
                RAISE EXCEPTION
                    'Invoice paid_total (%) must remain within 0..grand_total (%).',
                    NEW.paid_total,
                    NEW.grand_total;
            END IF;

            IF NEW.status = 'voided' AND (OLD.paid_total > 0 OR NEW.paid_total > 0) THEN
                RAISE EXCEPTION 'Paid invoices cannot be voided; issue a credit note instead.';
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    op.execute("DROP TRIGGER IF EXISTS trg_invoices_immutable ON invoices;")
    op.execute(
        """
        CREATE TRIGGER trg_invoices_immutable
            BEFORE UPDATE ON invoices
            FOR EACH ROW
            EXECUTE FUNCTION public.prevent_immutable_invoice_mutation();
        """
    )

    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_orders_store_status_updated "
        "ON orders (store_id, status, updated_at DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_invoices_store_created "
        "ON invoices (store_id, created_at DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_stock_ledger_store_created "
        "ON stock_ledger (store_id, created_at DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_audit_logs_store_created "
        "ON audit_logs (store_id, created_at DESC);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_audit_logs_store_created;")
    op.execute("DROP INDEX IF EXISTS ix_stock_ledger_store_created;")
    op.execute("DROP INDEX IF EXISTS ix_invoices_store_created;")
    op.execute("DROP INDEX IF EXISTS ix_orders_store_status_updated;")
    op.execute("DROP TRIGGER IF EXISTS trg_invoices_immutable ON invoices;")
    op.execute("DROP FUNCTION IF EXISTS public.prevent_immutable_invoice_mutation();")
