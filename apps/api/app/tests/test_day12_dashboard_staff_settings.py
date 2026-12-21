"""Day 12 tests: Owner Dashboard analytics (COGS/profit, RBAC), Staff PIN & Settings."""

import uuid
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


async def test_day12_dashboard_staff_pin_lockout_settings_and_tenant_isolation() -> None:
    owner_url = _require_test_db()
    tag = uuid.uuid4().hex[:10]
    owner_email = f"day12-owner-{tag}@example.com"
    mgr_email = f"day12-mgr-{tag}@example.com"
    cashier_email = f"day12-cashier-{tag}@example.com"
    store_b_email = f"day12-storeb-{tag}@example.com"
    store_ids: list[str] = []

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Register & onboard Store A (Kirana, regular GST)
            reg_a = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Day12 Owner A",
                    "email": owner_email,
                    "password": "Password123!",
                    "device_name": "Counter A1",
                },
            )
            assert reg_a.status_code == 201
            onb_a = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {reg_a.json()['access_token']}"},
                json={
                    "name": f"Asha General {tag}",
                    "registration_type": "regular",
                    "state_code": "27",
                    "gstin": "27AABCA1234F1Z5",
                    "preset": "kirana",
                    "load_demo_catalog": True,
                },
            )
            assert onb_a.status_code == 201, onb_a.text
            store_a_id = onb_a.json()["store_id"]
            store_ids.append(store_a_id)
            owner_hdrs = {"Authorization": f"Bearer {onb_a.json()['access_token']}"}
            device_a_id = onb_a.json()["device_id"]

            # Register Store B separately for cross-tenant analytics & audit verification
            reg_b = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Day12 Owner B",
                    "email": store_b_email,
                    "password": "Password123!",
                    "device_name": "Counter B1",
                },
            )
            assert reg_b.status_code == 201
            onb_b = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {reg_b.json()['access_token']}"},
                json={
                    "name": f"Beta Store {tag}",
                    "registration_type": "regular",
                    "state_code": "27",
                    "gstin": "27AABCB5678F1Z9",
                    "preset": "kirana",
                    "load_demo_catalog": False,
                },
            )
            assert onb_b.status_code == 201
            store_ids.append(onb_b.json()["store_id"])
            store_b_hdrs = {"Authorization": f"Bearer {onb_b.json()['access_token']}"}

            # 2. Fetch catalog and stock in Milk & Oil
            prods = (await client.get("/api/v1/catalog/products", headers=owner_hdrs)).json()
            by_sku = {p["sku"]: p for p in prods}
            milk = by_sku["KIR-001"]  # Amul Taaza Milk (cost 25.00, sell 27.00, 0% GST)
            oil = by_sku["KIR-006"]  # Fortune Sunflower Oil 1L (cost 132.00, sell 145.00, 5% incl)

            sup = (
                await client.post(
                    "/api/v1/suppliers",
                    headers=owner_hdrs,
                    json={"name": "Nanded Distributors", "phone": "9820012345"},
                )
            ).json()
            pur_res = await client.post(
                "/api/v1/purchases",
                headers=owner_hdrs,
                json={
                    "supplier_id": sup["id"],
                    "supplier_invoice_no": "ND-100",
                    "payment_status": "paid",
                    "lines": [
                        {
                            "product_id": milk["id"],
                            "purchase_unit_id": milk["base_unit_id"],
                            "qty_purchased": "20.0000",
                            "unit_cost": milk["purchase_price"],
                            "tax_rate": "0.00",
                        },
                        {
                            "product_id": oil["id"],
                            "purchase_unit_id": oil["base_unit_id"],
                            "qty_purchased": "10.0000",
                            "unit_cost": oil["purchase_price"],
                            "tax_rate": "5.00",
                        },
                    ],
                },
            )
            assert pur_res.status_code == 201, pur_res.text

            # 3. Create Staff: Manager (with PIN 2468) + Cashier (no initial PIN, set via PATCH)
            mgr_staff = await client.post(
                "/api/v1/stores/staff",
                headers=owner_hdrs,
                json={
                    "full_name": "Priya Manager",
                    "email": mgr_email,
                    "password": "Password123!",
                    "role": "manager",
                    "pin": "2468",
                },
            )
            assert mgr_staff.status_code == 201, mgr_staff.text
            mgr_mem_id = mgr_staff.json()["membership_id"]
            assert mgr_staff.json()["has_pin"] is True

            cash_staff = await client.post(
                "/api/v1/stores/staff",
                headers=owner_hdrs,
                json={
                    "full_name": "Raju Cashier",
                    "email": cashier_email,
                    "password": "Password123!",
                    "role": "cashier",
                },
            )
            assert cash_staff.status_code == 201, cash_staff.text
            cash_mem_id = cash_staff.json()["membership_id"]
            assert cash_staff.json()["has_pin"] is False

            # Set Owner's own PIN and Cashier's PIN via PATCH /stores/staff/{membership_id}
            staff_list = (await client.get("/api/v1/stores/staff", headers=owner_hdrs)).json()
            owner_mem = next(s for s in staff_list if s["role"] == "owner")

            set_owner_pin = await client.patch(
                f"/api/v1/stores/staff/{owner_mem['membership_id']}",
                headers=owner_hdrs,
                json={"pin": "9999"},
            )
            assert set_owner_pin.status_code == 200
            assert set_owner_pin.json()["has_pin"] is True

            set_cash_pin = await client.patch(
                f"/api/v1/stores/staff/{cash_mem_id}",
                headers=owner_hdrs,
                json={"pin": "1357"},
            )
            assert set_cash_pin.status_code == 200
            assert set_cash_pin.json()["has_pin"] is True

            # Guard: cannot demote or deactivate the sole owner
            demote_fail = await client.patch(
                f"/api/v1/stores/staff/{owner_mem['membership_id']}",
                headers=owner_hdrs,
                json={"role": "manager"},
            )
            assert demote_fail.status_code == 422

            # Guard: manager cannot overwrite owner's PIN via /auth/staff-pin
            mgr_switch = await client.post(
                "/api/v1/auth/pin-switch",
                headers=owner_hdrs,
                json={"membership_id": mgr_mem_id, "pin": "2468", "device_id": device_a_id},
            )
            assert mgr_switch.status_code == 200, mgr_switch.text
            mgr_hdrs = {"Authorization": f"Bearer {mgr_switch.json()['access_token']}"}
            mgr_owner_pin_fail = await client.post(
                "/api/v1/auth/staff-pin",
                headers=mgr_hdrs,
                json={"membership_id": owner_mem["membership_id"], "pin": "0000"},
            )
            assert mgr_owner_pin_fail.status_code == 403

            # 4. PIN brute-force lockout test on Cashier (5 bad attempts -> 423, owner unlocks)
            for attempt in range(4):
                bad_pin = await client.post(
                    "/api/v1/auth/pin-switch",
                    headers=owner_hdrs,
                    json={"membership_id": cash_mem_id, "pin": "0000", "device_id": device_a_id},
                )
                assert bad_pin.status_code == 401, f"attempt {attempt}: {bad_pin.text}"

            lock_res = await client.post(
                "/api/v1/auth/pin-switch",
                headers=owner_hdrs,
                json={"membership_id": cash_mem_id, "pin": "0000", "device_id": device_a_id},
            )
            assert lock_res.status_code == 423
            assert "Retry-After" in lock_res.headers

            # Locked status visible in staff list -> Owner unlocks PIN cleanly
            staff_locked = (await client.get("/api/v1/stores/staff", headers=owner_hdrs)).json()
            cash_row = next(s for s in staff_locked if s["membership_id"] == cash_mem_id)
            assert cash_row["is_locked"] is True

            unlock_res = await client.patch(
                f"/api/v1/stores/staff/{cash_mem_id}",
                headers=owner_hdrs,
                json={"unlock_pin": True},
            )
            assert unlock_res.status_code == 200
            assert unlock_res.json()["is_locked"] is False

            # Switch terminal to Cashier via Quick-PIN (1357)
            cash_switch = await client.post(
                "/api/v1/auth/pin-switch",
                headers=owner_hdrs,
                json={"membership_id": cash_mem_id, "pin": "1357", "device_id": device_a_id},
            )
            assert cash_switch.status_code == 200
            assert cash_switch.json()["active_role"] == "cashier"
            cash_hdrs = {"Authorization": f"Bearer {cash_switch.json()['access_token']}"}

            # Cashier can fetch minimal pin-staff list to let Owner switch back cleanly
            pin_ctx = await client.get("/api/v1/auth/pin-staff", headers=cash_hdrs)
            assert pin_ctx.status_code == 200
            assert pin_ctx.json()["current_role"] == "cashier"
            assert any(s["role"] == "owner" for s in pin_ctx.json()["staff"])

            # 5. Cashier rings up 2 bills:
            # Bill 1: 4 Milk (4 * 27 = 108.00, 0% GST) paid via Cash
            # Bill 2: 2 Oil (2 * 145 = 290.00 incl 5% GST) -> ₹100 Cash + ₹190 Udhaar (Customer)
            cust = (
                await client.post(
                    "/api/v1/customers",
                    headers=cash_hdrs,
                    json={
                        "name": "Meera Kulkarni",
                        "phone": "9822334455",
                        "credit_limit": "500.00",
                    },
                )
            ).json()

            co1 = await client.post(
                "/api/v1/orders/checkout",
                headers=cash_hdrs,
                json={
                    "order_type": "counter",
                    "lines": [{"product_id": milk["id"], "qty_sold": "4.0000"}],
                },
            )
            assert co1.status_code == 201, co1.text
            assert (
                await client.post(
                    f"/api/v1/invoices/{co1.json()['invoice_id']}/payments",
                    headers=cash_hdrs,
                    json={"payments": [{"method": "cash", "amount": co1.json()["grand_total"]}]},
                )
            ).status_code == 200

            co2 = await client.post(
                "/api/v1/orders/checkout",
                headers=cash_hdrs,
                json={
                    "order_type": "counter",
                    "customer_id": cust["id"],
                    "lines": [{"product_id": oil["id"], "qty_sold": "2.0000"}],
                },
            )
            assert co2.status_code == 201, co2.text
            assert Decimal(co2.json()["grand_total"]) == Decimal("290.00")
            assert (
                await client.post(
                    f"/api/v1/invoices/{co2.json()['invoice_id']}/payments",
                    headers=cash_hdrs,
                    json={
                        "payments": [
                            {"method": "cash", "amount": "100.00"},
                            {"method": "udhaar", "amount": "190.00"},
                        ]
                    },
                )
            ).status_code == 200

            # Cashier cannot issue credit notes (403); Manager issues partial return of 1 Milk
            cn_payload = {
                "reason": "One pack returned sealed",
                "refund_method": "cash",
                "lines": [
                    {
                        "order_line_id": co1.json()["lines"][0]["id"],
                        "qty_returned": "1.0000",
                        "restock": True,
                    }
                ],
            }
            cn_cashier_fail = await client.post(
                f"/api/v1/invoices/{co1.json()['invoice_id']}/credit-notes",
                headers=cash_hdrs,
                json=cn_payload,
            )
            assert cn_cashier_fail.status_code == 403

            cn_res = await client.post(
                f"/api/v1/invoices/{co1.json()['invoice_id']}/credit-notes",
                headers=mgr_hdrs,
                json=cn_payload,
            )
            assert cn_res.status_code == 201, cn_res.text

            assert (
                await client.post(
                    f"/api/v1/customers/{cust['id']}/collections",
                    headers=cash_hdrs,
                    json={"amount": "50.00", "payment_mode": "upi", "reference_code": "U1"},
                )
            ).status_code == 201

            # Cashier is strictly blocked (403) from Dashboard & Staff & Audit Logs
            assert (
                await client.get("/api/v1/reports/dashboard", headers=cash_hdrs)
            ).status_code == 403
            assert (
                await client.get("/api/v1/stores/audit-logs", headers=cash_hdrs)
            ).status_code == 403

            # 6. Compare Owner vs Manager Dashboard Analytics (exact Decimal + RBAC cost hiding)
            owner_dash_res = await client.get("/api/v1/reports/dashboard", headers=owner_hdrs)
            assert owner_dash_res.status_code == 200, owner_dash_res.text
            od = owner_dash_res.json()

            # Gross sales: 108.00 + 290.00 = 398.00; returns: 27.00 -> net sales = 371.00
            assert od["viewer_role"] == "owner"
            assert od["cost_hidden"] is False
            assert Decimal(od["gross_sales"]) == Decimal("398.00")
            assert Decimal(od["returns_total"]) == Decimal("27.00")
            assert Decimal(od["net_sales"]) == Decimal("371.00")
            assert od["invoice_count"] == 2
            assert od["credit_note_count"] == 1
            assert Decimal(od["udhaar_collected_today"]) == Decimal("50.00")

            # COGS: Milk (4 - 1 returned) * 25.00 = 75.00 + Oil 2 * 132.00 = 264.00 => 339.00
            expected_cogs = Decimal("339.00")
            assert Decimal(od["cogs"]) == expected_cogs
            expected_net_pre_tax = Decimal(od["taxable_revenue"])
            assert Decimal(od["gross_profit"]) == expected_net_pre_tax - expected_cogs

            split_map = {p["method"]: Decimal(p["amount"]) for p in od["payment_split"]}
            assert split_map["cash"] == Decimal("208.00")
            assert split_map["udhaar"] == Decimal("190.00")
            assert len(od["top_skus"]) == 2
            assert Decimal(od["purchases_today"]) > Decimal("0.00")

            # Manager receives sales, SKUs, payment split, low-stock — NEVER COGS/profit/cost!
            mgr_dash_res = await client.get("/api/v1/reports/dashboard", headers=mgr_hdrs)
            assert mgr_dash_res.status_code == 200, mgr_dash_res.text
            md = mgr_dash_res.json()
            assert md["viewer_role"] == "manager"
            assert md["cost_hidden"] is True
            assert md["cogs"] is None
            assert md["gross_profit"] is None
            assert md["gross_margin_percent"] is None
            assert md["purchases_today"] is None
            assert Decimal(md["net_sales"]) == Decimal("371.00")
            assert all(item["avg_cost"] is None for item in md["low_stock_items"])

            # 7. Settings Module Manifest & Dependency Validation
            rules_res = await client.get("/api/v1/stores/current/module-rules", headers=owner_hdrs)
            assert rules_res.status_code == 200
            rules = {r["id"]: r for r in rules_res.json()}
            assert "table_floor" in rules["table_kot"]["requires_layouts"]
            assert "hostel_wallet" in rules["table_kot"]["conflicts_modules"]
            assert "table_kot" in rules["vision_checkout"]["conflicts_modules"]

            curr_cfg = (
                await client.get("/api/v1/stores/current", headers=owner_hdrs)
            ).json()["config"]

            # Invalid: table_kot + vision_checkout conflict even on table_floor
            bad_cfg = {
                **curr_cfg,
                "layout": "table_floor",
                "modules": {
                    **curr_cfg["modules"],
                    "table_kot": True,
                    "vision_checkout": True,
                },
            }
            bad_patch = await client.patch(
                "/api/v1/stores/current/config",
                headers=owner_hdrs,
                json={"config": bad_cfg},
            )
            assert bad_patch.status_code == 422

            # Valid: flip UI language to Hindi ('hi') & enable supplier_bill_scan
            good_cfg = {
                **curr_cfg,
                "modules": {**curr_cfg["modules"], "supplier_bill_scan": True},
                "ui": {**curr_cfg["ui"], "language": "hi"},
            }
            good_patch = await client.patch(
                "/api/v1/stores/current/config",
                headers=owner_hdrs,
                json={"config": good_cfg},
            )
            assert good_patch.status_code == 200
            assert good_patch.json()["config"]["ui"]["language"] == "hi"
            assert good_patch.json()["config"]["modules"]["supplier_bill_scan"] is True

            # 8. Filterable Audit Logs & Cross-Tenant Isolation Check
            lock_logs = await client.get(
                "/api/v1/stores/audit-logs?action=auth.pin_locked",
                headers=owner_hdrs,
            )
            assert lock_logs.status_code == 200
            assert len(lock_logs.json()) >= 1
            assert lock_logs.json()[0]["actor_name"] == "Day12 Owner A"

            # Switch back from Cashier to Owner via PIN pad completes full cycle
            back_owner = await client.post(
                "/api/v1/auth/pin-switch",
                headers=cash_hdrs,
                json={
                    "membership_id": owner_mem["membership_id"],
                    "pin": "9999",
                    "device_id": device_a_id,
                },
            )
            assert back_owner.status_code == 200
            assert back_owner.json()["active_role"] == "owner"

            # Store B cannot see any of Store A's sales, staff, or audit logs
            b_dash = (await client.get("/api/v1/reports/dashboard", headers=store_b_hdrs)).json()
            assert Decimal(b_dash["gross_sales"]) == Decimal("0.00")
            assert b_dash["invoice_count"] == 0
            b_logs = (await client.get("/api/v1/stores/audit-logs", headers=store_b_hdrs)).json()
            assert not any(
                "Asha" in str(entry) or "pin_locked" in entry["action"] for entry in b_logs
            )

    finally:
        await _cleanup(
            owner_url,
            [owner_email, mgr_email, cashier_email, store_b_email],
            store_ids,
        )
