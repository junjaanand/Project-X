# Backups & Point-in-Time Recovery (Neon PostgreSQL)

Project X uses **Neon Serverless PostgreSQL** with automated WAL history and instant branch-based Point-in-Time Recovery (PITR).

## 1. Automated Neon PITR & Console Restore Procedure

Neon automatically retains continuous write-ahead log (WAL) history (24 hours on Free plan; 7–30 days on paid plans).

To recover production or perform a cloud PITR branch restore:
1. Open the **Neon Console** -> select your Project -> **Branches**.
2. Confirm **History Retention** in **Project Settings -> Storage** covers your recovery window (upgrade/adjust retention before pilot launch if > 24h is desired).
3. Click **Create branch** -> choose **From a past point in time** -> pick the target timestamp -> select parent `main` (or `dev`).
4. Verify the restored branch's integrity:
   - Run `uv run python -m scripts.backup_restore_drill` (or `SELECT count(*), coalesce(sum(grand_total), 0) FROM invoices;`) against the branch connection URL.
   - Run `reconcile_stock` for every active store to ensure zero ledger/balance/batch drift.
5. Swap `DEV_OWNER_DATABASE_URL` / production `DATABASE_URL` (or promote the Neon branch) once verification passes.

## 2. Automated Logical Backup & Isolated Schema Restore Drill

Because Windows developer workstations may not have `pg_dump` / `pg_restore` installed locally, `apps/api/scripts/backup_restore_drill.py` provides an automated Python/asyncpg round-trip drill:

```powershell
cd "d:\project x\apps\api"
uv run python -m scripts.backup_restore_drill
```

What the drill executes against live PostgreSQL:
1. Exports a JSON logical snapshot of store financial, catalog, ledger, invoice, and payment tables plus exact `Decimal` checksums (`invoice_grand_sum`, `stock_ledger_net_sum`).
2. Creates an isolated temporary schema (`restore_drill_<hex>`), creates replica tables inside it, restores every exported row via parameterized `INSERT`, recomputes checksums inside the restored schema, asserts exact zero-paisa / zero-qty parity, and drops the temporary schema cleanly.
