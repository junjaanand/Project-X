# Project X — Money, GST 2.0 & Rounding Policy

This document defines the canonical money and Indian GST calculation specification shared identically by:
- **Backend:** `apps/api/app/engine/gst_calculator.py` (Python `Decimal`)
- **Frontend:** `apps/web/src/core/money/gst.ts` (TypeScript integer paise / `BigInt`)
- **Golden Parity Suite:** `packages/test-vectors/gst_vectors.json` (executed in both `pytest` and `vitest` on every CI run)

---

## 1. Golden Rules

1. **Zero Floating-Point Arithmetic:** No IEEE-754 `float` / JS `number` arithmetic is permitted for prices, quantities, discounts, tax amounts, or totals.
2. **Paise Precision:** Currency values are persisted as `NUMERIC(12, 2)` in PostgreSQL and calculated at exact integer paisa (`₹1.00 = 100 paise`) or Python `Decimal` with `ROUND_HALF_UP`.
3. **Quantity Scale:** Quantities support up to 4 decimal places (`10,000` units = `1.0000`, e.g., `0.250 kg` = `2,500`, `1/3` strip rounded to 4 decimals).
4. **Rates in Basis Points:** Tax and service-charge percentages are normalized to 2 decimal places (`5.00% = 500 bps`, `18.00% = 1800 bps`, `40.00% = 4000 bps`).
5. **Rounding Mode:** `ROUND_HALF_UP` (half-up away from zero for non-negative amounts).

---

## 2. Exact Line-by-Line Calculation Formula

For each cart line $i$:

1. **Line Gross (before discounts):**
   $$\text{line\_gross\_raw}_i = \text{round\_half\_up}\left(\frac{\text{qty\_scaled}_i \times \text{unit\_price\_paise}_i}{10{,}000}\right)$$
2. **Line Discount:**
   $$\text{after\_line\_disc}_i = \text{line\_gross\_raw}_i - \text{line\_discount\_paise}_i \quad (\ge 0)$$
3. **Proportional Bill-Discount Allocation (Largest-Remainder / Hamilton Method):**
   When `bill_discount_paise > 0` across eligible lines ($S = \sum \text{after\_line\_disc}_i$):
   - Floor share per line: $\left\lfloor \frac{\text{bill\_discount} \times \text{after\_line\_disc}_i}{S} \right\rfloor$
   - Remainder paise $R = \text{bill\_discount} - \sum \text{floor\_share}_i$ are distributed 1 paisa each to the lines with the largest exact fractional remainders (tie-breaking by earliest line index $i$).
   - $\text{net\_line}_i = \text{after\_line\_disc}_i - \text{allocated\_bill\_disc}_i$.
4. **Document-Type Tax Override:**
   - If `document_type` is `bill_of_supply` (Composition) or `retail_receipt` (Unregistered):
     `taxable = net_line`, `cgst = 0`, `sgst = 0`, `igst = 0`, `line_total = net_line`.
   - If `document_type` is `tax_invoice` (Regular GST):
     - **Tax-Inclusive (`tax_inclusive = true`):**
       $$\text{taxable}_i = \text{round\_half\_up}\left(\frac{\text{net\_line}_i \times 10{,}000}{10{,}000 + \text{rate\_bps}_i}\right)$$
       $$\text{tax}_i = \text{net\_line}_i - \text{taxable}_i, \qquad \text{line\_total}_i = \text{net\_line}_i$$
     - **Tax-Exclusive (`tax_inclusive = false`):**
       $$\text{taxable}_i = \text{net\_line}_i, \qquad \text{tax}_i = \text{round\_half\_up}\left(\frac{\text{taxable}_i \times \text{rate\_bps}_i}{10{,}000}\right)$$
       $$\text{line\_total}_i = \text{taxable}_i + \text{tax}_i$$
5. **CGST / SGST vs. IGST Split:**
   - If `supply_type == "inter_state"`: `igst = tax`, `cgst = 0`, `sgst = 0`.
   - If `supply_type == "intra_state"`: `igst = 0`, `cgst = floor(tax / 2)`, `sgst = tax - cgst` (ensuring `cgst + sgst == tax` exactly even for odd-paisa totals).

---

## 3. Service Charge & Rupee Round-Off

1. **Service Charge (Restaurants):**
   - `service_charge = round_half_up(taxable_subtotal * service_charge_bps / 10000)`
   - If `document_type == "tax_invoice"` and `service_charge > 0`, tax applies at `service_charge_tax_rate_percent` (default `5.00%` for standard restaurants) and splits into CGST/SGST or IGST via the exact same rule.
2. **Invoice Round-Off (`round_off_enabled`):**
   - Let $G = \sum \text{line\_total}_i + \text{service\_charge} + \text{service\_charge\_tax}$.
   - `rounded_grand_total = ((G + 50) // 100) * 100` (rounds `.50` up to the next Rupee, `.49` down).
   - `round_off = rounded_grand_total - G` (always between `-₹0.49` and `+₹0.50`).

---

## 4. Offline Sync `TAX_DRIFT` Rule

- The client browser uses `apps/web/src/core/money/gst.ts` to calculate and print offline bills instantaneously.
- When `POST /sync/orders` replays queued offline bills, the server recomputes totals via `gst_calculator.py`.
- Because both engines pass identical golden vectors, normal sync produces `0` paisa drift; any mismatch caused by stale cached tax slabs logs an immutable `TAX_DRIFT` audit event without altering the already-issued customer bill.
