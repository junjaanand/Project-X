# Pilot Shop Onboarding & Tablet Setup Checklist

Use this checklist before handing Project X (`v0.1`) to a pilot shopkeeper (Kirana, Restaurant/Canteen, or Pharmacy) on an Android tablet or counter PC.

---

## 1. Shop Discovery & Compliance Sign-Off (15 Minutes)
- [ ] Confirm **Registration Type**: `Regular` (full 15-char GSTIN + Tax Invoice), `Composition` (Bill of Supply, 0% GST charged), or `Unregistered` (Retail Receipt).
- [ ] Verify invoice prefix & current Financial Year sequence (avoid colliding with existing paper/Vyapar invoice numbers).
- [ ] Verify merchant **UPI VPA** (`merchant@bank`) by scanning the test receipt QR with a personal UPI app (₹1 test check).
- [ ] Review local Chartered Accountant answers in [`docs/validation/ca_questions.md`](../validation/ca_questions.md) for any store-specific HSN rates or restaurant service charge policy.

---

## 2. Counter Device & Android PWA Install
- [ ] Open `https://<your-vercel-domain>` in **Chrome for Android** (or Edge/Chrome on counter PC).
- [ ] Tap **Menu -> Add to Home screen / Install app** -> confirm **Project X** launches standalone without browser URL bar.
- [ ] Register or sign in on the shop's **Device 1 (`Counter 1`)**; confirm top-bar Online/Offline badge shows green (`Online`) and syncs an offline invoice-number block (`GET /api/v1/sync/invoice-blocks`).
- [ ] Set a **4-digit Staff PIN** for cashiers/waiters (`/staff`) so owner passwords never need to be shared on the counter tablet.
- [ ] Keep **Allow Negative Stock** configured appropriately:
  - *Kirana/Canteen rush hour:* usually `ON` (so checkout never stalls on unentered morning deliveries).
  - *Medical FEFO:* keep `OFF` where strict batch traceability is required.

---

## 3. Thermal Printer & Hardware Check
- [ ] Set Receipt Format in `/settings` to match shop hardware (`58mm` for handheld/kirana Bluetooth printers, `80mm` for restaurant/medical counters).
- [ ] Connect thermal printer over USB or Android Bluetooth print service -> run `window.print()` on 1 test invoice -> verify margins, GST breakup table, and UPI QR legibility.

---

## 4. Offline & Recovery Drill at the Counter
- [ ] Turn tablet Wi-Fi **OFF** -> complete 1 ₹10 test sale -> confirm **"Queued Offline"** count increments and thermal preview still opens cleanly.
- [ ] Turn Wi-Fi **ON** -> confirm queued sale syncs automatically within 15 seconds with zero duplicate invoice numbers.
- [ ] Verify daily cash tally in `/dashboard` matches cash drawer + UPI app statement at end of pilot Day 1.
