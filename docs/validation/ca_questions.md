# CA Review Checklist & Day 14 Billing Compliance Sign-Off

Day 4 open questions submitted for Chartered Accountant (CA) review and folded into Day 14 hardening:

1. **Document Types (`regular` vs. `composition` vs. `unregistered`):**
   - **Folded into code:** Regular GST stores (`registration_type = "regular"`, `gst_enabled = true`) issue `tax_invoice` (**TAX INVOICE**, CGST+SGST or IGST across `0% / 5% / 18% / 40%` slabs). Composition stores issue `bill_of_supply` (**BILL OF SUPPLY**, `0%` buyer tax, statutory declaration *"Composition taxable person, not eligible to collect tax on supplies."* printed on both A4 PDF and 58mm/80mm thermal receipts). Unregistered stores issue `retail_receipt` (**RETAIL RECEIPT**, zero GST).
   - Verified in `app/engine/billing_service.py`, `app/engine/gst_calculator.py`, `app/engine/invoice_pdf.py`, and `apps/web/src/modules/receipts/thermal-receipt.tsx`.

2. **Per-Device Offline Invoice Series (`MAIN`, `D1`, `D2`) & CGST Rule 46 (16-Char Cap & FY Rollover):**
   - **Folded into code:** `invoice_counters` + `invoice_blocks` enforce unique per-series (`MAIN`, `D1`, `D2`) sequential numbering formatted strictly `<= 16` characters (e.g., `INV/26-27/000001` or `D1/26-27/000001`, automatically dropping hyphen or adjusting width only if sequence digits grow while remaining `^[A-Za-z0-9/-]{1,16}$`). Indian Financial Year automatically rolls over on **April 1** (`25-26` on March 31 -> `26-27` on April 1 via `current_indian_financial_year`).

3. **Restaurant Service Charge & GST Treatment (SAC 996331 + CCPA Disclosure):**
   - **Folded into code:** `billing.service_charge_tax_rate_percent` is configurable in Store Settings (`5.00%` default for standalone restaurants under SAC 996331 without ITC, vs. `18.00%` for specified hotel premises, or `0.00%` when exempt/composition), and flows identically through both `gst_calculator.py` (`Decimal`) and `gst.ts` (`BigInt`).
   - Both A4 PDFs and thermal receipts print the voluntary/optional CCPA service-charge disclosure whenever `service_charge > 0`, and guests may waive service charge prior to settlement (`waive_service_charge`).

4. **Line-Level Tax Rounding & Whole-Rupee `round_off`:**
   - **Folded into code:** Line taxes round `ROUND_HALF_UP` to 2 decimals (`paise`) with odd-paisa split guaranteeing `cgst + sgst == tax_total`; optional final invoice `round_off` (`-₹0.49` to `+₹0.50`) rounds `grand_total` to nearest whole Rupee. Identical behavior enforced by `packages/test-vectors/gst_vectors.json`.

5. **Partial Sales Returns & Non-Restock Credit Notes (`credit_notes`):**
   - **Folded into code:** Original invoices are database-trigger immutable after issuance (Postgres `trg_invoices_immutable` rejects any mutation of invoice number, document type, FY, taxable/tax/round-off/grand totals, or voided invoices). Corrections and partial returns create sequential Credit Notes (`CN/26-27/000001`) reversing proportional GST and restoring stock only when `restock = true` (leaving `restock = false` intact for expired/damaged returns).
