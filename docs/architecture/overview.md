# Architecture Overview — One Engine, Many Store Skins

Project X separates **immutable core commerce primitives** from **composable store skins and hook-driven domain modules**. No business logic hardcodes `if store_type == ...` branches.

---

## 1. Three-Layer System Diagram

```text
+-------------------------------------------------------------------------+
|                    DYNAMIC SKIN & WORKSPACE LAYER                       |
|   Kirana (counter_grid) | Restaurant (table_floor+KDS) | Medical (F2)   |
|   Module Registry + Same-Origin Proxy + IndexedDB Outbox + Serwist PWA  |
+-------------------------------------------------------------------------+
                                    |
                    StoreConfig JSONB + Module Manifest
                                    |
+-------------------------------------------------------------------------+
|                      PLUGGABLE HOOK & MODULE LAYER                      |
|  [table_kot]       [recipe_deduction]  [batch_expiry]  [unit_splitting] |
|  [udhaar_credit]   [hostel_wallet*]    [vision*]       [bill_scan*]     |
+-------------------------------------------------------------------------+
                                    |
        OrderLifecycleEngine + HookBus (Transaction-Scoped DB Context)
                                    |
+-------------------------------------------------------------------------+
|                       UNIVERSAL POSTGRESQL CORE                         |
|  Tenancy & RBAC (RLS NOBYPASSRLS) | Catalog, HSN & GST 2.0 Slabs        |
|  Append-Only Stock Ledger         | Immutable Invoices & Credit Notes   |
|  Parties, Purchases & Udhaar      | Transactional Outbox + WS Bridge    |
+-------------------------------------------------------------------------+
* Schema/flag placeholders prepared cleanly in MODULE_MANIFEST for v0.2.
```

---

## 2. Database & Migration Evolution (`alembic/versions/`)

| Revision | Scope |
| --- | --- |
| `0001_foundation_auth_tenancy_rls` | `stores`, `users`, `store_memberships`, `devices`, `refresh_tokens`, `store_configs`, `audit_logs`, `app_user` (`NOBYPASSRLS`) + RLS policies |
| `0002_onboarding_seed_tables` | `units`, `unit_conversions`, `tax_slabs` (effective-dated GST 2.0), `invoice_counters`, `floor_tables` |
| `0003_catalog_recipes_hsn` | `categories`, `products`, `hsn_masters`, `product_recipes` |
| `0004_inventory_orders_outbox` | `product_batches`, `stock_ledger`, `stock_balances`, `orders`, `order_lines`, `outbox_events` |
| `0005_invoices_payments_returns` | `invoices`, `payments`, `credit_notes`, `credit_note_lines` |
| `0006_invoice_blocks_sync` | Offline device `invoice_number_blocks` allocation & idempotent `sync/orders` |
| `0007_restaurant_kots_realtime` | `kots`, `kot_items`, station routing, KDS ticket workflow |
| `0008_purchases_suppliers_udhaar` | `customers`, `suppliers`, `credit_ledger`, `purchases`, `purchase_lines` |
| `0009_day14_hardening_immutability_and_indexes` | DB trigger `trg_invoices_immutable` + 4 composite query indexes |

---

## 3. Unified Order Lifecycle & Hook Bus

Every sale — whether a 2-second Kirana cash tap, a 45-minute Restaurant running table with 3 KOT rounds, or a Pharmacy split-strip Schedule H bill — runs through `OrderLifecycleEngine`:

1. **`draft` -> `kot_sent` / `confirmed`:** Waiter opens table, adds modifiers/dishes, sends station-split KOTs (`send_kot_for_order`) -> `outbox_events` -> WebSocket push to `/kds`.
2. **`before_add_line` / `on_bill` hooks:**
   - `unit_splitting`: converts `500 g` -> `0.5000 kg` or `5 tab` -> `0.5000 strip`.
   - `batch_expiry`: auto-selects non-expired FEFO lot (earliest `expiry_date` first) and snapshots `batch_id` onto `order_lines`.
   - `recipe_deduction`: expands composite dish recipes into raw ingredient `SALE` rows in `stock_ledger`.
3. **`billed` -> `paid` -> `closed`:** Atomic `SELECT ... FOR UPDATE` on `invoice_counters` prevents gaps/duplicates under concurrency; `invoices` freezes buyer/GST/HSN/line totals cleanly; `record_split_payments` supports `cash`, `upi` (with QR), `card`, and customer `udhaar` (`credit_ledger`).

---

## 4. Security, Multi-Tenancy & Reliability Controls

- **Transaction-Local Tenant Context:** Every authenticated request calls `SET LOCAL app.current_store_id` inside its DB transaction, making pooled Postgres (Neon `-pooler`) tenant-safe without session state leaks.
- **Same-Domain API Proxy (`apps/web/src/app/api/[...path]/route.ts`):** Prevents cross-origin cookie rejection by proxying `/api/v1/*` and `Set-Cookie` on the web origin, paired with SSRF path-segment filtering.
- **Single-Flight Token Refresh:** `refreshAccessToken()` in `apps/web/src/core/auth/client.ts` deduplicates concurrent `401` retries so strict refresh-token rotation never triggers false reuse revocations.
- **Config Fail-Closed Guard:** Production boots fail fast if `JWT_SECRET_KEY`, `APP_DB_PASSWORD`, `ALLOWED_ORIGINS=*`, or insecure cookies are misconfigured.
