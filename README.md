# Project X — One Engine, Many Store Skins

**Multi-tenant, offline-first POS & Retail OS for Indian Kirana Stores, Restaurants (Tables + KDS), and Pharmacies (FEFO + Strip Splitting).**

Instead of maintaining separate vertical applications, Project X runs every business type on a **single immutable financial & inventory core** in PostgreSQL (with Row-Level Security), swapping layouts and domain modules cleanly via `store_configs`.

---

## Live Preview Showcase (3 Store Skins on 1 Engine)

| Kirana Quick-Tap Counter (`counter_grid`) | Restaurant Floor + Live KDS (`table_floor`) | Medical `F2` Search + FEFO (`counter_search`) |
| :---: | :---: | :---: |
| ![Kirana Counter](docs/demo/screenshots/01_kirana_counter.png) | ![Restaurant Tables and KDS](docs/demo/screenshots/02_restaurant_tables_kds.png) | ![Medical FEFO and Dashboard](docs/demo/screenshots/03_medical_fefo_dashboard.png) |

---

## Core Highlights

- **Universal Ledger Core:** Append-only `stock_ledger`, atomic invoice counters (`FOR UPDATE` per FY & series), Postgres trigger `trg_invoices_immutable` preventing post-issue edits, and partial/full GST Credit Notes (`/returns`).
- **True Multi-Tenant Isolation:** Every business table enforces `store_id` via PostgreSQL Row-Level Security (`NOBYPASSRLS` runtime role `app_user` + transaction-local `SET LOCAL app.current_store_id`), pooled safely over Neon.
- **Exact Money & Tax Math (`0` Floats):** Backend uses `Decimal` + `NUMERIC(12,2)/(12,4)`; frontend uses `decimal.js` + `BigInt` paise — guarded in CI by [`scripts/check_no_float_money.py`](scripts/check_no_float_money.py).
- **Offline-First PWA (`@serwist/turbopack` + Dexie IndexedDB):** Queues counter bills offline with device-allocated invoice blocks (`client_temp_id` + idempotency key) and replays safely when connectivity returns.
- **Retail-Grade UI & Android PWA Polish:** Cool slate canvas (`#F4F6FA`), Deep Cobalt (`#1D4ED8`) brand & Android status theme, Emerald (`#059669`) payment CTAs, Saffron (`#D97706`) kitchen dispatch, **`Plus Jakarta Sans`**, **`JetBrains Mono`** (`tabular-nums`), and **`Noto Sans Devanagari`** fallback.
- **3 Complete Vertical Skins Out of the Box:**
  - **Kirana (`counter_grid`):** Quick tap grid, `100g/250g/500g/1kg` unit splits, touch numpad, `F2`/`F4`/`F9` shortcuts, customer Udhaar/Khata ledger.
  - **Restaurant (`table_floor` + `/kds`):** Visual floor table map, multi-round KOT dispatch by station (`main_kitchen`, `tandoor`, `beverages`), WebSocket live KDS, and BOM recipe raw-material deduction.
  - **Medical (`counter_search`):** `F2` salt/composition search, Schedule `H`/`H1` mandatory doctor & patient capture, automatic FEFO batch selection with expiry alerts, and strip-to-tablet splitting.

---

## Repository Structure

```text
.
├── apps/
│   ├── api/                 # FastAPI backend, SQLAlchemy asyncpg, Alembic migrations, Dockerfile
│   └── web/                 # Next.js 16 App Router PWA, Serwist offline SW, Playwright E2E, Vercel config
├── packages/
│   └── test-vectors/        # Shared GST 2.0 golden vectors between Python & TypeScript
├── scripts/
│   ├── check_no_float_money.py
│   └── smoke_live.py        # 5-step live E2E smoke test (health, demo seed, Kirana, KOT, Medical FEFO)
├── docs/
│   ├── architecture/        # System overview & GST 2.0 rounding rules
│   ├── demo/                # 5-minute demo script & real UI screenshots
│   ├── ops/                 # Neon/Railway/Render/Vercel deployment, backups & pilot shop checklist
│   └── validation/          # CA & GST compliance checklist
├── railway.toml             # Always-on API deploy configuration for Railway
└── render.yaml              # Alternative always-on Render Starter blueprint
```

---

## Quick Start (Local Development)

### 1. Prerequisites
- Python `3.11+` & [`uv`](https://docs.astral.sh/uv/)
- Node.js `20+` & `pnpm`
- Two PostgreSQL databases (e.g. Neon `dev` and `test` branches)

### 2. Configure Local Environments

```bash
# Backend env (paste your Neon DEV_OWNER_DATABASE_URL & TEST_OWNER_DATABASE_URL)
cp apps/api/.env.example apps/api/.env

# Frontend proxy env (forwards same-origin /api/v1/* requests & cookies to FastAPI)
cp apps/web/.env.example apps/web/.env.local
```

### 3. Migrate & Start API + Web

```bash
# Backend migrations + dev API (port 8001)
cd apps/api
uv sync
uv run python -m alembic upgrade head
uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload

# Frontend dependencies + Next.js server (port 3000)
cd ../..
pnpm install
pnpm --filter @project-x/web dev --port 3000
```

### 4. One-Click Demo Store Suite (`3 Stores + Stock + KOTs + FEFO`)
1. Open `http://localhost:3000/register` and create an owner account.
2. On `/onboarding` (or `/workspace`), click **Load Demo Store Data**.
3. Project X seeds:
   - **Demo Kirana Store** (SKU catalog, initial stock, cash/UPI bill & Udhaar khata bill)
   - **Demo Spice Kitchen** (pantry ingredient stock, settled dine-in bill on `T1`, active multi-station KOT on `T2`)
   - **Demo MedPlus Pharmacy** (FEFO batches `DL-FEFO-14D`, `AU-WARN-20D`, `DL-SAFE-180D`, and Schedule H split-strip Rx invoice)
4. Switch between all three stores using the **`Switch active store`** dropdown in the top header.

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
pnpm --filter @project-x/web exec eslint src tests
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
