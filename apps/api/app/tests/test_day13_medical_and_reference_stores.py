"""Day 13 Checkpoint 3 tests: Medical FEFO/expiry/strip-split/Schedule-H + 3 reference stores."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import create_engine_from_url, dispose_engine
from app.core.rate_limit import rate_limiter
from app.engine.order_lifecycle import default_hook_bus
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


async def _onboard_ref_store(
    client: AsyncClient,
    *,
    full_name: str,
    email: str,
    store_name: str,
    preset: str,
    gstin: str,
    service_charge_percent: str = "0.00",
) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "full_name": full_name,
            "email": email,
            "password": "Password123!",
            "device_name": f"{preset}-counter",
        },
    )
    assert reg.status_code == 201, reg.text
    onb = await client.post(
        "/api/v1/stores/onboard",
        headers={"Authorization": f"Bearer {reg.json()['access_token']}"},
        json={
            "name": store_name,
            "registration_type": "regular",
            "state_code": "27",
            "gstin": gstin,
            "upi_vpa": f"{preset}@okicici",
            "preset": preset,
            "service_charge_percent": service_charge_percent,
            "load_demo_catalog": True,
        },
    )
    assert onb.status_code == 201, onb.text
    data = onb.json()
    return {
        "store_id": data["store_id"],
        "token": data["access_token"],
        "device_id": data["device_id"],
    }


def test_day13_hook_priority_unit_splitting_before_batch_expiry() -> None:
    add_hooks = default_hook_bus.list_hooks("before_add_line")
    assert add_hooks.index("core.unit_splitting") < add_hooks.index(
        "module.batch_expiry.before_add_line"
    )
    bill_hooks = default_hook_bus.list_hooks("before_bill")
    assert bill_hooks.index("module.batch_expiry.before_bill") < bill_hooks.index(
        "core.gst_recompute"
    )


async def test_checkpoint3_ref_medical_and_all_three_reference_stores() -> None:
    owner_url = _require_test_db()
    tag = uuid.uuid4().hex[:10]
    emails = [
        f"ref-kirana-{tag}@example.com",
        f"ref-rest-{tag}@example.com",
        f"ref-med-{tag}@example.com",
    ]
    store_ids: list[str] = []
    today = datetime.now(UTC).date()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # --- 1. Reference Store 1: Kirana (counter_grid + loose weights + Udhaar) ---
            kir = await _onboard_ref_store(
                client,
                full_name="Ref Kirana Owner",
                email=emails[0],
                store_name=f"Ref Kirana {tag}",
                preset="kirana",
                gstin="27AABCK1111F1Z1",
            )
            store_ids.append(kir["store_id"])
            kir_hdrs = {"Authorization": f"Bearer {kir['token']}"}

            kir_prods = {
                p["sku"]: p
                for p in (await client.get("/api/v1/catalog/products", headers=kir_hdrs)).json()
            }
            kir_units = {
                u["code"]: u
                for u in (await client.get("/api/v1/catalog/units", headers=kir_hdrs)).json()
            }
            milk = kir_prods["KIR-001"]
            sugar = kir_prods["KIR-005"]

            kir_sup = (
                await client.post(
                    "/api/v1/suppliers",
                    headers=kir_hdrs,
                    json={"name": "Kirana Wholesale", "phone": "9810000001"},
                )
            ).json()
            assert (
                await client.post(
                    "/api/v1/purchases",
                    headers=kir_hdrs,
                    json={
                        "supplier_id": kir_sup["id"],
                        "payment_status": "paid",
                        "lines": [
                            {
                                "product_id": milk["id"],
                                "purchase_unit_id": kir_units["pcs"]["id"],
                                "qty_purchased": "10",
                                "unit_cost": "25.00",
                            },
                            {
                                "product_id": sugar["id"],
                                "purchase_unit_id": kir_units["kg"]["id"],
                                "qty_purchased": "5",
                                "unit_cost": "42.00",
                            },
                        ],
                    },
                )
            ).status_code == 201

            kir_co = await client.post(
                "/api/v1/orders/checkout",
                headers=kir_hdrs,
                json={
                    "order_type": "counter",
                    "lines": [
                        {
                            "product_id": milk["id"],
                            "qty_sold": "2.0000",
                            "sale_unit_id": kir_units["pcs"]["id"],
                        },
                        {
                            "product_id": sugar["id"],
                            "qty_sold": "0.2500",
                            "sale_unit_id": kir_units["kg"]["id"],
                        },
                    ],
                },
            )
            assert kir_co.status_code == 201, kir_co.text
            assert Decimal(kir_co.json()["grand_total"]) == Decimal("66.00")  # 2*27 + 0.25*48
            assert (
                await client.post(
                    f"/api/v1/invoices/{kir_co.json()['invoice_id']}/payments",
                    headers=kir_hdrs,
                    json={"payments": [{"method": "upi", "amount": "66.00"}]},
                )
            ).status_code == 200

            # --- 2. Reference Store 2: Restaurant (table_floor + KOT + recipe_deduction) ---
            rest = await _onboard_ref_store(
                client,
                full_name="Ref Rest Owner",
                email=emails[1],
                store_name=f"Ref Bistro {tag}",
                preset="restaurant",
                gstin="27AABCR2222F1Z2",
                service_charge_percent="5.00",
            )
            store_ids.append(rest["store_id"])
            rest_hdrs = {"Authorization": f"Bearer {rest['token']}"}

            rest_prods = {
                p["sku"]: p
                for p in (await client.get("/api/v1/catalog/products", headers=rest_hdrs)).json()
            }
            rest_tables = (await client.get("/api/v1/tables", headers=rest_hdrs)).json()
            rest_sup = (
                await client.post(
                    "/api/v1/suppliers",
                    headers=rest_hdrs,
                    json={"name": "Fresh Kitchen Mart", "phone": "9810000002"},
                )
            ).json()
            ing_lines = [
                {
                    "product_id": p["id"],
                    "purchase_unit_id": p["base_unit_id"],
                    "qty_purchased": "5000",
                    "unit_cost": p["purchase_price"],
                }
                for sku, p in rest_prods.items()
                if sku.startswith("ING-")
            ]
            assert (
                await client.post(
                    "/api/v1/purchases",
                    headers=rest_hdrs,
                    json={
                        "supplier_id": rest_sup["id"],
                        "payment_status": "paid",
                        "lines": ing_lines,
                    },
                )
            ).status_code == 201

            chai = rest_prods["RST-001"]
            t1 = rest_tables[0]
            draft_res = await client.post(
                "/api/v1/orders",
                headers=rest_hdrs,
                json={"order_type": "dine_in", "table_id": t1["id"]},
            )
            assert draft_res.status_code == 201
            ord_id = draft_res.json()["id"]
            add_res = await client.post(
                f"/api/v1/orders/{ord_id}/lines",
                headers=rest_hdrs,
                json={"expected_version": 1, "product_id": chai["id"], "qty_sold": "2.0000"},
            )
            assert add_res.status_code == 200
            kot_res = await client.post(
                f"/api/v1/orders/{ord_id}/kot",
                headers=rest_hdrs,
                json={"expected_version": add_res.json()["version"]},
            )
            assert kot_res.status_code == 201
            bill_res = await client.post(
                f"/api/v1/orders/{ord_id}/bill",
                headers=rest_hdrs,
                json={"expected_version": kot_res.json()["order"]["version"]},
            )
            assert bill_res.status_code == 200, bill_res.text
            assert Decimal(bill_res.json()["service_charge"]) > Decimal("0.00")
            assert (
                await client.post(
                    f"/api/v1/invoices/{bill_res.json()['invoice_id']}/payments",
                    headers=rest_hdrs,
                    json={
                        "payments": [
                            {"method": "cash", "amount": bill_res.json()["grand_total"]}
                        ]
                    },
                )
            ).status_code == 200
            t1_after = next(
                t
                for t in (await client.get("/api/v1/tables", headers=rest_hdrs)).json()
                if t["id"] == t1["id"]
            )
            assert t1_after["status"] == "available"

            # --- 3. Reference Store 3: Medical (counter_search + FEFO + Strip Split + Rx) ---
            med = await _onboard_ref_store(
                client,
                full_name="Ref Pharmacist Owner",
                email=emails[2],
                store_name=f"Ref Wellness Pharma {tag}",
                preset="medical",
                gstin="27AABCM3333F1Z3",
            )
            store_ids.append(med["store_id"])
            med_hdrs = {"Authorization": f"Bearer {med['token']}"}

            med_prods = {
                p["sku"]: p
                for p in (await client.get("/api/v1/catalog/products", headers=med_hdrs)).json()
            }
            med_units = {
                u["code"]: u
                for u in (await client.get("/api/v1/catalog/units", headers=med_hdrs)).json()
            }
            dolo = med_prods["MED-001"]  # 15 tab/strip, no schedule
            azi = med_prods["MED-003"]  # 5 tab/strip, schedule H

            # Verify search by generic salt matches Azithromycin / Paracetamol
            salt_hits = (
                await client.get("/api/v1/catalog/products?q=Azithromycin", headers=med_hdrs)
            ).json()
            assert any(p["sku"] == "MED-003" for p in salt_hits)

            med_sup = (
                await client.post(
                    "/api/v1/suppliers",
                    headers=med_hdrs,
                    json={"name": "Apollo Pharma Distributors", "phone": "9810000003"},
                )
            ).json()

            yesterday = (today - timedelta(days=1)).isoformat()
            soon_exp = (today + timedelta(days=12)).isoformat()
            later_exp = (today + timedelta(days=180)).isoformat()

            pur_batches = await client.post(
                "/api/v1/purchases",
                headers=med_hdrs,
                json={
                    "supplier_id": med_sup["id"],
                    "supplier_invoice_no": "APO-771",
                    "payment_status": "paid",
                    "lines": [
                        {
                            "product_id": dolo["id"],
                            "purchase_unit_id": med_units["strip"]["id"],
                            "qty_purchased": "1",
                            "unit_cost": "25.00",
                            "batch_number": "DOLO-EXP",
                            "expiry_date": yesterday,
                        },
                        {
                            "product_id": dolo["id"],
                            "purchase_unit_id": med_units["strip"]["id"],
                            "qty_purchased": "1",
                            "unit_cost": "25.00",
                            "batch_number": "DOLO-SOON",
                            "expiry_date": soon_exp,
                        },
                        {
                            "product_id": dolo["id"],
                            "purchase_unit_id": med_units["strip"]["id"],
                            "qty_purchased": "2",
                            "unit_cost": "25.00",
                            "batch_number": "DOLO-LATE",
                            "expiry_date": later_exp,
                        },
                        {
                            "product_id": azi["id"],
                            "purchase_unit_id": med_units["strip"]["id"],
                            "qty_purchased": "1",
                            "unit_cost": "95.00",
                            "batch_number": "AZI-EXP",
                            "expiry_date": yesterday,
                        },
                    ],
                },
            )
            assert pur_batches.status_code == 201, pur_batches.text

            batches = (await client.get("/api/v1/inventory/batches", headers=med_hdrs)).json()
            batch_by_num = {b["batch_number"]: b for b in batches}
            assert batch_by_num["DOLO-EXP"]["is_expired"] is True
            assert batch_by_num["DOLO-SOON"]["is_expiring_soon"] is True
            assert batch_by_num["DOLO-LATE"]["is_expired"] is False

            # 3a. Explicit expired batch selection MUST fail with BATCH_EXPIRED
            exp_explicit = await client.post(
                "/api/v1/orders/checkout",
                headers=med_hdrs,
                json={
                    "order_type": "counter",
                    "lines": [
                        {
                            "product_id": dolo["id"],
                            "qty_sold": "5.0000",
                            "sale_unit_id": med_units["tab"]["id"],
                            "batch_id": batch_by_num["DOLO-EXP"]["id"],
                        }
                    ],
                },
            )
            assert exp_explicit.status_code == 422
            assert exp_explicit.json()["code"] == "BATCH_EXPIRED"

            # 3b. All stocked batches expired (Azithral only has AZI-EXP) MUST fail
            all_exp = await client.post(
                "/api/v1/orders/checkout",
                headers=med_hdrs,
                json={
                    "order_type": "counter",
                    "metadata": {"doctor_name": "Dr. Rao", "patient_name": "Rohan"},
                    "lines": [
                        {
                            "product_id": azi["id"],
                            "qty_sold": "1.0000",
                            "sale_unit_id": med_units["strip"]["id"],
                        }
                    ],
                },
            )
            assert all_exp.status_code == 422
            assert all_exp.json()["code"] == "ALL_BATCHES_EXPIRED"

            # Stock fresh Azithral batch AZI-FRESH
            assert (
                await client.post(
                    "/api/v1/purchases",
                    headers=med_hdrs,
                    json={
                        "supplier_id": med_sup["id"],
                        "supplier_invoice_no": "APO-772",
                        "payment_status": "paid",
                        "lines": [
                            {
                                "product_id": azi["id"],
                                "purchase_unit_id": med_units["strip"]["id"],
                                "qty_purchased": "2",
                                "unit_cost": "95.00",
                                "batch_number": "AZI-FRESH",
                                "expiry_date": later_exp,
                            }
                        ],
                    },
                )
            ).status_code == 201

            # 3c. Schedule H drug without doctor/patient metadata MUST be rejected
            rx_missing = await client.post(
                "/api/v1/orders/checkout",
                headers=med_hdrs,
                json={
                    "order_type": "counter",
                    "lines": [
                        {
                            "product_id": azi["id"],
                            "qty_sold": "1.0000",
                            "sale_unit_id": med_units["strip"]["id"],
                        }
                    ],
                },
            )
            assert rx_missing.status_code == 422
            assert rx_missing.json()["code"] == "PRESCRIPTION_REQUIRED"

            # 3d. Full Medical Split-Strip (5 tab of 15-tab strip) + Schedule H with Doctor/Patient!
            med_co = await client.post(
                "/api/v1/orders/checkout",
                headers=med_hdrs,
                json={
                    "order_type": "counter",
                    "buyer_name": "Rohan Joshi",
                    "metadata": {
                        "doctor_name": "Dr. S. Deshpande",
                        "patient_name": "Rohan Joshi",
                    },
                    "lines": [
                        {
                            "product_id": dolo["id"],
                            "qty_sold": "5.0000",
                            "sale_unit_id": med_units["tab"]["id"],
                        },
                        {
                            "product_id": azi["id"],
                            "qty_sold": "1.0000",
                            "sale_unit_id": med_units["strip"]["id"],
                        },
                    ],
                },
            )
            assert med_co.status_code == 201, med_co.text
            med_ord = med_co.json()
            dolo_line = next(ln for ln in med_ord["lines"] if ln["product_id"] == dolo["id"])
            # 5 tabs split from 15-tab strip: qty_base = 5, unit_price = 2.25, batch = DOLO-SOON
            assert Decimal(dolo_line["qty_sold"]) == Decimal("5.0000")
            assert Decimal(dolo_line["qty_base"]) == Decimal("5.0000")
            assert dolo_line["unit_code"] == "tab"
            assert Decimal(dolo_line["unit_price"]) == Decimal("2.25")
            assert dolo_line["batch_id"] == batch_by_num["DOLO-SOON"]["id"]

            # Pay Cash and inspect Invoice + PDF + Dashboard Expiring Soon
            inv_id = med_ord["invoice_id"]
            assert (
                await client.post(
                    f"/api/v1/invoices/{inv_id}/payments",
                    headers=med_hdrs,
                    json={"payments": [{"method": "cash", "amount": med_ord["grand_total"]}]},
                )
            ).status_code == 200

            inv_detail = (await client.get(f"/api/v1/invoices/{inv_id}", headers=med_hdrs)).json()
            assert inv_detail["doctor_name"] == "Dr. S. Deshpande"
            assert inv_detail["patient_name"] == "Rohan Joshi"
            assert len(inv_detail["near_expiry_warnings"]) == 1
            assert inv_detail["near_expiry_warnings"][0]["batch_number"] == "DOLO-SOON"
            inv_dolo_line = next(
                ln for ln in inv_detail["lines"] if ln["product_id"] == dolo["id"]
            )
            assert inv_dolo_line["batch_number"] == "DOLO-SOON"
            assert inv_dolo_line["expiry_date"] == soon_exp

            pdf_res = await client.get(f"/api/v1/invoices/{inv_id}/pdf", headers=med_hdrs)
            assert pdf_res.status_code == 200
            assert pdf_res.headers["content-type"].startswith("application/pdf")
            assert pdf_res.content[:4] == b"%PDF"

            # Verify DOLO-SOON decreased cleanly from 15 tabs to 10 tabs remaining
            batches_after = {
                b["batch_number"]: b
                for b in (await client.get("/api/v1/inventory/batches", headers=med_hdrs)).json()
            }
            assert Decimal(batches_after["DOLO-SOON"]["qty_remaining_base"]) == Decimal("10.0000")

            # Verify Dashboard shows Expiring Soon batches & base-unit COGS
            med_dash = (
                await client.get("/api/v1/reports/dashboard", headers=med_hdrs)
            ).json()
            assert med_dash["expiring_soon_count"] >= 2
            exp_nums = {b["batch_number"] for b in med_dash["expiring_soon_batches"]}
            assert "DOLO-SOON" in exp_nums
            assert "DOLO-EXP" in exp_nums
            # DOLO-SOON base unit cost: 25/15 = 1.67 * 5 = 8.35; AZI-FRESH: 95.00 => 103.35 COGS
            assert Decimal(med_dash["cogs"]) == Decimal("103.35")

            # 3e. Offline sync replay for Medical split-strip resolves FEFO DOLO-SOON safely
            blk_res = await client.post(
                "/api/v1/sync/invoice-blocks/lease",
                headers=med_hdrs,
                json={"device_id": med["device_id"], "block_size": 50},
            )
            assert blk_res.status_code == 201, blk_res.text
            blk = blk_res.json()
            offline_num = f"{blk['prefix']}/{blk['financial_year']}/{blk['next_unused_number']:06d}"
            c_temp_id = str(uuid.uuid4())
            sync_res = await client.post(
                "/api/v1/sync/orders",
                headers=med_hdrs,
                json={
                    "device_id": med["device_id"],
                    "orders": [
                        {
                            "client_temp_id": c_temp_id,
                            "idempotency_key": f"med-sync-{c_temp_id}",
                            "order_type": "counter",
                            "client_created_at": datetime.now(UTC).isoformat(),
                            "invoice_block_id": blk["id"],
                            "offline_invoice_number": offline_num,
                            "is_provisional": False,
                            "client_grand_total": "6.75",
                            "client_tax_total": "0.32",
                            "lines": [
                                {
                                    "product_id": dolo["id"],
                                    "qty_sold": "3.0000",
                                    "sale_unit_id": med_units["tab"]["id"],
                                    "unit_price": "2.25",
                                    "tax_rate": "5.00",
                                    "tax_inclusive": True,
                                    "client_tax_rate_percent": "5.00",
                                }
                            ],
                            "payments": [
                                {
                                    "method": "cash",
                                    "amount": "6.75",
                                    "paid_at": datetime.now(UTC).isoformat(),
                                }
                            ],
                        }
                    ],
                },
            )
            assert sync_res.status_code == 200, sync_res.text
            assert sync_res.json()["synced_count"] == 1

            # --- 4. Reconcile all 3 reference stores together + verify zero drift ---
            for hdrs in (kir_hdrs, rest_hdrs, med_hdrs):
                rec = (await client.post("/api/v1/inventory/reconcile", headers=hdrs)).json()
                assert rec["is_clean"] is True
                assert rec["balance_drifts"] == []
                assert rec["batch_drifts"] == []

    finally:
        await asyncio.sleep(0.1)
        await _cleanup(owner_url, emails, store_ids)
