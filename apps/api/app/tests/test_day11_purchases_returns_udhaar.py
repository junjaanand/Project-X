"""Day 11 tests: Suppliers, Purchase stock-in, Wastage/Adjustments, Udhaar Khata & Returns."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import create_engine_from_url, dispose_engine
from app.core.rate_limit import rate_limiter
from app.engine.outbox import outbox_dispatcher
from app.main import app


@pytest.fixture(autouse=True)
async def _isolated_test_db() -> None:
    rate_limiter.reset()
    outbox_dispatcher.clear_subscribers()
    settings = get_settings()
    prev_db_url = settings.database_url
    runtime_url = settings.get_test_runtime_database_url()
    if runtime_url:
        await dispose_engine()
        settings.database_url = runtime_url
    yield
    outbox_dispatcher.clear_subscribers()
    await dispose_engine()
    settings.database_url = prev_db_url


def _require_test_db() -> str:
    settings = get_settings()
    owner_url = settings.get_test_owner_database_url()
    runtime_url = settings.get_test_runtime_database_url()
    if not owner_url or not runtime_url:
        pytest.skip("TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL not configured in apps/api/.env")
    return owner_url


async def _cleanup(owner_url: str, emails: list[str], store_ids: list[str]) -> None:
    await dispose_engine()
    engine = create_engine_from_url(owner_url)
    try:
        async with engine.begin() as conn:
            for sid in store_ids:
                await conn.execute(
                    text("DELETE FROM stores WHERE id = :sid"), {"sid": uuid.UUID(sid)}
                )
            for email in emails:
                await conn.execute(text("DELETE FROM users WHERE email = :em"), {"em": email})
    finally:
        await engine.dispose()


async def test_day11_purchases_wastage_udhaar_khata_collection_returns_and_offline() -> None:
    owner_url = _require_test_db()
    tag = uuid.uuid4().hex[:10]
    email = f"day11-{tag}@example.com"
    store_ids: list[str] = []

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Register & onboard Kirana store (udhaar_credit & unit_splitting enabled)
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Day11 Kirana Owner",
                    "email": email,
                    "password": "Password123!",
                    "device_name": "Kirana Counter",
                },
            )
            assert reg.status_code == 201
            onb = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {reg.json()['access_token']}"},
                json={
                    "name": f"Mahalaxmi Kirana {tag}",
                    "registration_type": "regular",
                    "state_code": "27",
                    "gstin": "27AABCM1234F1Z5",
                    "upi_vpa": "mahalaxmi@okicici",
                    "preset": "kirana",
                    "load_demo_catalog": True,
                },
            )
            assert onb.status_code == 201, onb.text
            store_ids.append(onb.json()["store_id"])
            hdrs = {"Authorization": f"Bearer {onb.json()['access_token']}"}
            device_id = onb.json()["device_id"]

            prods = (await client.get("/api/v1/catalog/products", headers=hdrs)).json()
            units = (await client.get("/api/v1/catalog/units", headers=hdrs)).json()
            unit_by_code = {u["code"]: u for u in units}
            by_sku = {p["sku"]: p for p in prods}

            sugar = by_sku["KIR-005"]  # Refined Sugar Loose: base_unit=g, sale_unit=kg, ₹48/kg
            parle = by_sku["KIR-009"]  # Parle-G Gold 100g: base_unit=pcs, ₹10/pcs

            # Initially all tracked items have 0 qty -> low_stock_only lists Sugar & Parle-G
            low_before = (
                await client.get("/api/v1/inventory/balances?low_stock_only=true", headers=hdrs)
            ).json()
            assert any(r["product_id"] == sugar["id"] for r in low_before)

            # 2. Supplier + Partial-Credit Purchase Stock-In (5 kg Sugar + 50 pcs Parle-G)
            sup_res = await client.post(
                "/api/v1/suppliers",
                headers=hdrs,
                json={
                    "name": "Shree Ganesh Traders",
                    "phone": "9822001122",
                    "address": "Market Yard, Pune",
                },
            )
            assert sup_res.status_code == 201, sup_res.text
            supplier_id = sup_res.json()["id"]

            kg_unit_id = unit_by_code["kg"]["id"]
            pcs_unit_id = unit_by_code["pcs"]["id"]

            pur_res = await client.post(
                "/api/v1/purchases",
                headers=hdrs,
                json={
                    "supplier_id": supplier_id,
                    "supplier_invoice_no": "SGT-2026-88",
                    "payment_status": "partial",
                    "paid_amount": "500.00",
                    "notes": "Morning wholesale delivery",
                    "lines": [
                        {
                            "product_id": sugar["id"],
                            "purchase_unit_id": kg_unit_id,
                            "qty_purchased": "5.0000",
                            "unit_cost": "42.00",
                            "tax_rate": "0.00",
                        },
                        {
                            "product_id": parle["id"],
                            "purchase_unit_id": pcs_unit_id,
                            "qty_purchased": "50.0000",
                            "unit_cost": "8.00",
                            "tax_rate": "5.00",
                        },
                    ],
                },
            )
            assert pur_res.status_code == 201, pur_res.text
            pur_data = pur_res.json()
            assert pur_data["purchase_number"] == "PUR-0001"
            assert Decimal(pur_data["subtotal"]) == Decimal("610.00")  # 210 + 400
            assert Decimal(pur_data["tax_total"]) == Decimal("20.00")  # 5% of 400
            assert Decimal(pur_data["grand_total"]) == Decimal("630.00")

            # Verify Sugar raised by 5000 g & Parle-G raised by 50 pcs + supplier payable = 130.00
            bals = {
                b["product_id"]: b
                for b in (await client.get("/api/v1/inventory/balances", headers=hdrs)).json()
            }
            assert Decimal(bals[sugar["id"]]["qty_on_hand_base"]) == Decimal("5000.0000")
            assert Decimal(bals[parle["id"]]["qty_on_hand_base"]) == Decimal("50.0000")

            sups = (await client.get("/api/v1/suppliers", headers=hdrs)).json()
            assert len(sups) == 1
            assert Decimal(sups[0]["balance_payable"]) == Decimal("130.00")
            assert sups[0]["purchase_count"] == 1

            # 3. Record Wastage (250g spoiled sugar) & verify balance + audit entry
            wastage_res = await client.post(
                "/api/v1/inventory/adjust",
                headers=hdrs,
                json={
                    "product_id": sugar["id"],
                    "movement_type": "WASTAGE",
                    "qty_delta_base": "-250.0000",
                    "unit_cost": "0.04",
                    "notes": "Torn outer sack moisture damage",
                    "allow_negative_stock": False,
                },
            )
            assert wastage_res.status_code == 201, wastage_res.text
            assert wastage_res.json()["movement_type"] == "WASTAGE"

            # 4. Create Customer (Ramesh Deshmukh, credit_limit = 500.00) & test Udhaar Khata
            cust_res = await client.post(
                "/api/v1/customers",
                headers=hdrs,
                json={
                    "name": "Ramesh Deshmukh",
                    "phone": "9811223344",
                    "credit_limit": "500.00",
                    "notes": "Regular monthly khata",
                },
            )
            assert cust_res.status_code == 201, cust_res.text
            cust_id = cust_res.json()["id"]
            assert Decimal(cust_res.json()["balance_due"]) == Decimal("0.00")

            # 4a. Anonymous Udhaar without customer_id or buyer info MUST be rejected cleanly
            anon_co = await client.post(
                "/api/v1/orders/checkout",
                headers=hdrs,
                json={
                    "order_type": "counter",
                    "lines": [{"product_id": parle["id"], "qty_sold": "5.0000"}],
                },
            )
            assert anon_co.status_code == 201
            anon_fail_pay = await client.post(
                f"/api/v1/invoices/{anon_co.json()['invoice_id']}/payments",
                headers=hdrs,
                json={"payments": [{"method": "udhaar", "amount": anon_co.json()["grand_total"]}]},
            )
            assert anon_fail_pay.status_code == 422
            assert anon_fail_pay.json()["code"] == "UDHAAR_CUSTOMER_REQUIRED"

            # 4b. Customer linked checkout: 20 Parle-G (₹200) -> ₹50 Cash + ₹150 Udhaar
            udhaar_co = await client.post(
                "/api/v1/orders/checkout",
                headers=hdrs,
                json={
                    "order_type": "counter",
                    "customer_id": cust_id,
                    "lines": [
                        {
                            "product_id": parle["id"],
                            "qty_sold": "20.0000",
                            "sale_unit_id": pcs_unit_id,
                        }
                    ],
                },
            )
            assert udhaar_co.status_code == 201, udhaar_co.text
            udhaar_inv_id = udhaar_co.json()["invoice_id"]
            udhaar_order_line_id = udhaar_co.json()["lines"][0]["id"]
            grand_tot = Decimal(udhaar_co.json()["grand_total"])
            assert grand_tot == Decimal("200.00")

            split_pay = await client.post(
                f"/api/v1/invoices/{udhaar_inv_id}/payments",
                headers=hdrs,
                json={
                    "payments": [
                        {"method": "cash", "amount": "50.00"},
                        {"method": "udhaar", "amount": "150.00", "reference_code": "Weekly Khata"},
                    ]
                },
            )
            assert split_pay.status_code == 200, split_pay.text
            assert split_pay.json()["buyer_name"] == "Ramesh Deshmukh"

            # 4c. Exceeding credit_limit (limit 500) MUST veto and roll back cleanly
            big_co = await client.post(
                "/api/v1/orders/checkout",
                headers=hdrs,
                json={
                    "order_type": "counter",
                    "customer_id": cust_id,
                    "lines": [{"product_id": parle["id"], "qty_sold": "25.0000"}],
                    "allow_negative_stock": True,
                },
            )
            assert big_co.status_code == 201
            # 150 + 250 = 400 <= 500 (succeeds!), THEN another 150 = 550 > 500 (fails!)
            ok_second = await client.post(
                f"/api/v1/invoices/{big_co.json()['invoice_id']}/payments",
                headers=hdrs,
                json={"payments": [{"method": "udhaar", "amount": "250.00"}]},
            )
            assert ok_second.status_code == 200

            over_limit_co = await client.post(
                "/api/v1/orders/checkout",
                headers=hdrs,
                json={
                    "order_type": "counter",
                    "customer_id": cust_id,
                    "allow_negative_stock": True,
                    "lines": [{"product_id": parle["id"], "qty_sold": "15.0000"}],
                },
            )
            assert over_limit_co.status_code == 201
            over_limit_pay = await client.post(
                f"/api/v1/invoices/{over_limit_co.json()['invoice_id']}/payments",
                headers=hdrs,
                json={"payments": [{"method": "udhaar", "amount": "150.00"}]},
            )
            assert over_limit_pay.status_code == 422
            assert over_limit_pay.json()["code"] == "CREDIT_LIMIT_EXCEEDED"

            # Verify customer ledger now shows ₹400.00 due (150 + 250), WhatsApp + UPI links
            ledger_res = await client.get(f"/api/v1/customers/{cust_id}/ledger", headers=hdrs)
            assert ledger_res.status_code == 200
            cust_info = ledger_res.json()["customer"]
            assert Decimal(cust_info["balance_due"]) == Decimal("400.00")
            assert cust_info["upi_pay_uri"].startswith("upi://pay?pa=mahalaxmi@okicici")
            assert "am=400.00" in cust_info["upi_pay_uri"]
            assert cust_info["whatsapp_reminder_url"].startswith(
                "https://wa.me/919811223344?text="
            )

            # 5. Collect ₹180.00 UPI payment against Udhaar -> COL-0001 receipt (due ₹220.00)
            col_res = await client.post(
                f"/api/v1/customers/{cust_id}/collections",
                headers=hdrs,
                json={
                    "amount": "180.00",
                    "payment_mode": "upi",
                    "reference_code": "UTR778899",
                    "notes": "Part settlement",
                },
            )
            assert col_res.status_code == 201, col_res.text
            col_data = col_res.json()
            assert col_data["receipt_number"] == "COL-0001"
            assert Decimal(col_data["previous_balance"]) == Decimal("400.00")
            assert Decimal(col_data["amount_collected"]) == Decimal("180.00")
            assert Decimal(col_data["new_balance"]) == Decimal("220.00")
            assert col_data["whatsapp_url"].startswith("https://wa.me/919811223344?text=")

            over_col = await client.post(
                f"/api/v1/customers/{cust_id}/collections",
                headers=hdrs,
                json={"amount": "300.00", "payment_mode": "cash"},
            )
            assert over_col.status_code == 422
            assert over_col.json()["code"] == "EXCEEDS_OUTSTANDING_UDHAAR"

            # 6. Partial Return via Credit Note (2 Parle-G, restock=True, udhaar_adjust)
            cn_res = await client.post(
                f"/api/v1/invoices/{udhaar_inv_id}/credit-notes",
                headers=hdrs,
                json={
                    "reason": "Customer returned 2 unopened packs",
                    "refund_method": "udhaar_adjust",
                    "lines": [
                        {
                            "order_line_id": udhaar_order_line_id,
                            "qty_returned": "2.0000",
                            "restock": True,
                        }
                    ],
                },
            )
            assert cn_res.status_code == 201, cn_res.text
            assert Decimal(cn_res.json()["refund_total"]) == Decimal("20.00")

            # Customer khata due drops ₹220.00 -> ₹200.00!
            ledger_after_ret = (
                await client.get(f"/api/v1/customers/{cust_id}/ledger", headers=hdrs)
            ).json()
            assert Decimal(ledger_after_ret["customer"]["balance_due"]) == Decimal("200.00")
            assert len(ledger_after_ret["entries"]) == 4

            # 7. Offline sync order with customer_id + udhaar payment (+ idempotent replay!)
            sync_payload = {
                "device_id": device_id,
                "orders": [
                    {
                        "client_temp_id": str(uuid.uuid4()),
                        "idempotency_key": f"off-udhaar-{tag}",
                        "client_created_at": datetime.now(UTC).isoformat(),
                        "order_type": "counter",
                        "customer_id": cust_id,
                        "client_grand_total": "48.00",
                        "client_tax_total": "2.29",
                        "lines": [
                            {
                                "product_id": sugar["id"],
                                "qty_sold": "1.0000",
                                "sale_unit_id": kg_unit_id,
                                "unit_price": sugar["selling_price"],
                            }
                        ],
                        "payments": [{"method": "udhaar", "amount": "48.00"}],
                    }
                ],
            }
            sync1 = await client.post("/api/v1/sync/orders", headers=hdrs, json=sync_payload)
            assert sync1.status_code == 200, sync1.text
            sync2 = await client.post("/api/v1/sync/orders", headers=hdrs, json=sync_payload)
            assert sync2.status_code == 200
            assert sync2.json()["results"][0]["idempotent_replay"] is True

            ledger_after_sync = (
                await client.get(f"/api/v1/customers/{cust_id}/ledger", headers=hdrs)
            ).json()
            # 200 + 48 = 248 (only once, NOT 296 on replay!)
            assert Decimal(ledger_after_sync["customer"]["balance_due"]) == Decimal("248.00")

            # 8. Final Stock Verification & Reconcile Clean!
            bals_final = {
                b["product_id"]: b
                for b in (await client.get("/api/v1/inventory/balances", headers=hdrs)).json()
            }
            # Sugar: +5000g (purchase) -250g (wastage) -1000g (sync sale) = 3750.0000g
            assert Decimal(bals_final[sugar["id"]]["qty_on_hand_base"]) == Decimal("3750.0000")

            reconcile = (await client.post("/api/v1/inventory/reconcile", headers=hdrs)).json()
            assert reconcile["is_clean"] is True
            assert reconcile["balance_drifts"] == []
            assert reconcile["batch_drifts"] == []
    finally:
        await _cleanup(owner_url, [email], store_ids)
