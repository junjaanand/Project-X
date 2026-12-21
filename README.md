# Project X — One Engine, Many Store Skins

**Multi-tenant, offline-first POS & Retail OS for Indian Kirana Stores, Restaurants (Tables + KDS), and Pharmacies (FEFO + Strip Splitting).**

Instead of maintaining separate vertical applications, Project X runs every business type on a **single immutable financial & inventory core** in PostgreSQL (with Row-Level Security), swapping layouts and domain modules cleanly via `store_configs`.

---

## Live Preview Showcase (3 Store Skins on 1 Engine)

| Kirana Quick-Tap Counter (`counter_grid`) | Restaurant Floor + Live KDS (`table_floor`) | Medical `F2` Search + FEFO & Analytics (`counter_search`) |
| :---: | :---: | :---: |
| ![Kirana Counter](docs/demo/screenshots/01_kirana_counter.png) | ![Restaurant Tables and KDS](docs/demo/screenshots/02_restaurant_tables_kds.png) | ![Medical FEFO and Dashboard](docs/demo/screenshots/03_medical_fefo_dashboard.png) |

---

## Core Architecture Highlights

- **Universal Ledger Core:** Append-only `stock_ledger`, atomic invoice counters (`FOR UPDATE` per FY & series), Postgres trigger `trg_invoices_immutable` preventing post-issue edits, and partial/full GST Credit Notes (`/returns`).
- **True Multi-Tenant Isolation:** Every business table enforces `store_id` via PostgreSQL Row-Level Security (`NOBYPASSRLS` runtime role `app_user` + `SET LOCAL app.current_store_id`), pooled safely over Neon.
- **Exact Money & Tax Math (`0` Floats):** Backend uses `Decimal` + `NUMERIC(12,2)/(12,4)`; frontend uses `decimal.js` + `BigInt` paise — guarded in CI by [`scripts/check_no_float_money.py`](scripts/check_no_float_money.py).
- **Offline-First PWA (`@serwist/turbopack` + Dexie IndexedDB):** Queues counter bills offline with device-allocated invoice blocks (`client_temp_id` + idempotency key) and replays safely when connectivity returns.
- **3 Complete Vertical Skins Out of the Box:**
  - **Kirana (`counter_grid`):** Quick grid buttons, loose `kg`/`g` unit conversion, barcode flow, customer Udhaar/Khata ledger.
  - **Restaurant (`table_floor`):** Live floor table map, multi-round KOT dispatch by station (`main_kitchen`, `tandoor`, `beverages`), `/kds` kitchen board over WebSockets, and BOM recipe raw-material deduction.
  - **Medical (`counter_search`):** `F2` salt/composition search, Schedule `H`/`H1` doctor & patient metadata capture, automatic FEFO lot selection with expiry alerts, and strip-to-tablet splitting.

---

## Quick Start (Local Development)

### 1. Prerequisites
- Python `3.11+` & [`uv`](https://docs.astral.sh/uv/)
- Node.js `20+` & `pnpm`
- Two PostgreSQL databases (e.g. Neon `dev` and `test` branches) configured in `.env` (copied from `.env.example`).

### 2. Migrate & Start API + Web

```bash
# Backend migrations + dev API (port 8001)
cd apps/api
uv sync
uv run python -m alembic upgrade head
uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload

# Frontend dependencies + Next.js dev server (port 3000)
cd ../..
pnpm install
pnpm --filter @project-x/web dev --port 3000
```

### 3. One-Click Demo Store Suite (`3 Stores + Stock + KOTs + FEFO`)
1. Open `http://localhost:3000/register` and create an owner account.
2. On `/onboarding` (or `/workspace`), click **Load Demo Store Data**.
3. Project X automatically seeds:
   - **Demo Kirana Store** (SKU catalog, initial stock, cash/UPI bill & Udhaar khata bill)
   - **Demo Spice Kitchen** (pantry ingredient stock, settled dine-in bill on `T1`, active multi-station KOT on `T2`)
   - **Demo MedPlus Pharmacy** (FEFO batches `DL-FEFO-14D`, `AU-WARN-20D`, `DL-SAFE-180D`, and Schedule H split-strip Rx invoice)
4. Switch between all three stores using the top-bar store switcher.

---

## Verification & Quality Gates

```bash
# Guard: Zero floating-point money operations across Python & TS
uv run --directory apps/api python ../../scripts/check_no_float_money.py

# Backend lint, unit/integration suite, and security audit
cd apps/api
uv run python -m ruff check app alembic scripts
uv run python -m pytest -v
uvx pip-audit

# Frontend checks, production build, and Playwright E2E
cd ../..
pnpm --filter @project-x/web exec tsc --noEmit
pnpm --filter @project-x/web exec eslint src
pnpm --filter @project-x/web test
pnpm --filter @project-x/web build
pnpm --filter @project-x/web test:e2e

# Live end-to-end smoke check (local or deployed HTTPS URL)
uv run --directory apps/api python ../../scripts/smoke_live.py --base-url http://localhost:3000
```

---

## Documentation Index

- **Architecture Overview:** [docs/architecture/overview.md](docs/architecture/overview.md)
- **GST 2.0 & Rounding Specification:** [docs/architecture/gst_and_rounding.md](docs/architecture/gst_and_rounding.md)
- **5-Minute Live Demo Script:** [docs/demo/five_minute_demo_script.md](docs/demo/five_minute_demo_script.md)
- **Production Deployment Guide (Neon + Railway/Render + Vercel):** [docs/ops/deployment.md](docs/ops/deployment.md)
- **Backups & Restore Drill Runbook:** [docs/ops/backups_and_recovery.md](docs/ops/backups_and_recovery.md)
- **Pilot Shop Tablet Checklist:** [docs/ops/pilot_shop_checklist.md](docs/ops/pilot_shop_checklist.md)
- **CA & Compliance Validation Questions:** [docs/validation/ca_questions.md](docs/validation/ca_questions.md)
