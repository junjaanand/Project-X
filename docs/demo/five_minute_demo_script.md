# Five-Minute Live Demo Script (`One Engine, Many Skins`)

Run this 5-minute walkthrough to demonstrate how one codebase adapts across Kirana Retail, Restaurant Dining + Kitchen Display, and Medical Pharmacy.

---

## Pre-Demo Prep (30 Seconds)
1. Start API (`http://127.0.0.1:8001`) and Web (`http://localhost:3000`).
2. Open Chrome on `http://localhost:3000/register`, create an account (e.g., `demo@projectx.in`), and on `/onboarding` click **Load Demo Store Data**.
   - **Result:** All three demo stores (`Demo Kirana Store`, `Demo Spice Kitchen`, `Demo MedPlus Pharmacy`) are seeded with stock, GST 2.0 slabs (`0/5/18/40%`), UPI QR settings, active KOTs, and FEFO lots.

---

## Minute 1 — Kirana Counter (`Demo Kirana Store` · `counter_grid`)
1. Open `/pos`:
   - Highlight the **tap-friendly Quick Grid** (`Amul Gold Milk`, `Toor Dal`, `Harvest Bread`).
2. Tap **Toor Dal**, change unit to `g`, enter `500` (`0.5000 kg` auto-computed in `BigInt` paise).
3. Click **Pay & Bill**, select a regular customer for **Udhaar**, or settle via **UPI** -> show the **UPI QR + 58mm thermal invoice preview**.
4. Mention offline readiness: switch browser network offline, ring a quick bill, and show it waiting cleanly in the **Offline Outbox Queue** (`IndexedDB`).

---

## Minute 2–3 — Restaurant Tables & Live Kitchen KDS (`Demo Spice Kitchen` · `table_floor`)
1. Use the top-bar Store Switcher -> switch to **Demo Spice Kitchen**.
2. Open `/pos` (now dynamically rendered as the **Visual Table Floor Map** — zero page reload bugs, zero Kirana clutter):
   - Show **`T2` (`KOT Active`)** alongside free tables (`T3`, `T4`, ...).
   - Open a fresh table (`T3`), add **`Paneer Tikka`** (`tandoor`) + **`Masala Chai`** (`beverages`), click **Send KOT**.
3. Open `/kds` in a second browser window side-by-side:
   - Point out automatic **station ticket splitting** (`Tandoor` vs `Beverages`), live queue progression (`Preparing` -> `Ready` -> `Served`).
4. Return to Table `T2` or `T3` and click **Generate Final Bill** (merges all KOT rounds + 5% service charge + 5% GST) -> raw kitchen ingredients automatically deduct via BOM recipes.

---

## Minute 4 — Medical Pharmacy (`Demo MedPlus Pharmacy` · `counter_search`)
1. Switch top bar to **Demo MedPlus Pharmacy**.
2. Open `/pos`: now a **keyboard-first Medical Search POS**:
   - Press **`F2`** and type **`Paracetamol`** (salt search finds `Dolo 650mg` cleanly without remembering brand spelling).
   - Notice the **FEFO Batch Picker**: `DL-FEFO-14D` (expiring soon) is automatically pre-selected ahead of `DL-SAFE-180D`.
   - Change unit to **`tab`** and enter `5` tablets (`0.5000 strip` priced cleanly).
3. Add a **Schedule H** item (`Azithral 500`), verify Doctor/Patient fields appear automatically, and print/view the Rx Tax Invoice (`/invoices/[id]`).

---

## Minute 5 — Unified Owner Analytics, Settings & Proof of Engine (`/dashboard`, `/settings`, `/workspace`)
1. Open `/dashboard`: view today's sales summary, tender split (`Cash`/`UPI`/`Card`/`Udhaar`), low-stock & near-expiry cards, and CSV export (`GSTR` / sales ledger).
2. Open `/settings`: show how toggles (`table_kot`, `batch_expiry`, `unit_splitting`, `recipe_deduction`) govern the UI declaratively via `store_configs`.
3. Open `/workspace`: click **Switch Skin Live** if asked how fast one tenant changes capabilities without deploying a second app.
