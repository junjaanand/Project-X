"""Day 8 offline sync tests: block leasing, official numbers, replay idempotency, TAX_DRIFT."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import create_engine_from_url, dispose_engine
from app.core.rate_limit import rate_limiter
from app.engine.invoice_numbering import format_doc_number
from app.engine.outbox import outbox_dispatcher
from app.main import app


def _require_test_urls() -> tuple[str, str]:
    settings = get_settings()
    owner_url = settings.get_test_owner_database_url()
    runtime_url = settings.get_test_runtime_database_url()
    if not owner_url or not runtime_url:
        pytest.skip("TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL not configured in apps/api/.env")
    return owner_url, runtime_url


async def test_day8_block_leasing_idempotent_sync_tax_drift_and_negative_stock() -> None:
    owner_url, runtime_url = _require_test_urls()
    settings = get_settings()
    rate_limiter.reset()
    outbox_dispatcher.clear_subscribers()

    dispatched: list[tuple[str, dict]] = []

    async def _capture(ev) -> None:
        dispatched.append((ev.event_type, ev.payload))

    outbox_dispatcher.subscribe("*", _capture)

    created_store_ids: list[uuid.UUID] = []
    created_user_ids: list[uuid.UUID] = []
    orig_db_url = settings.database_url
    settings.database_url = runtime_url
    await dispose_engine()

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Day 8 Owner",
                    "email": f"day8-{uuid.uuid4()}@example.com",
                    "password": "StrongPassword!123",
                },
            )
            assert reg.status_code == 201
            created_user_ids.append(uuid.UUID(reg.json()["user"]["id"]))
            hdrs = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            onb = await client.post(
                "/api/v1/stores/onboard",
                headers=hdrs,
                json={
                    "name": "Offline Kirana Store",
                    "registration_type": "regular",
                    "state_code": "27",
                    "upi_vpa": "offline@okaxis",
                    "preset": "kirana",
                },
            )
            assert onb.status_code == 201
            created_store_ids.append(uuid.UUID(onb.json()["store_id"]))
            hdrs = {"Authorization": f"Bearer {onb.json()['access_token']}"}

            units_resp = await client.get("/api/v1/catalog/units", headers=hdrs)
            units = {u["code"]: u["id"] for u in units_resp.json()}
            slabs_resp = await client.get("/api/v1/catalog/tax-slabs", headers=hdrs)
            slabs = {s["name"]: s["id"] for s in slabs_resp.json()}

            p_res = await client.post(
                "/api/v1/catalog/products",
                headers=hdrs,
                json={
                    "name": "Tea Pack 250g",
                    "hsn_sac_code": "0902",
                    "base_unit_id": units["pcs"],
                    "sale_unit_id": units["pcs"],
                    "purchase_price": "80.00",
                    "selling_price": "105.00",
                    "tax_slab_id": slabs["GST 5%"],
                    "tax_inclusive": True,
                },
            )
            assert p_res.status_code == 201
            prod_id = p_res.json()["id"]

            # Seed only 2 units so the 3rd synced offline sale goes negative
            adj = await client.post(
                "/api/v1/inventory/adjust",
                headers=hdrs,
                json={
                    "product_id": prod_id,
                    "movement_type": "PURCHASE",
                    "qty_delta_base": "2.0000",
                    "unit_cost": "80.00",
                },
            )
            assert adj.status_code == 201

            # 1. Lease block 1..50 on device D1; verify min_remaining=10 reuses same block cleanly
            blk1 = await client.post(
                "/api/v1/sync/invoice-blocks/lease",
                headers=hdrs,
                json={"block_size": 50},
            )
            assert blk1.status_code == 201
            b1 = blk1.json()
            assert b1["series_code"] == "D1"
            assert b1["start_number"] == 1
            assert b1["end_number"] == 50
            assert b1["remaining"] == 50

            reuse = await client.post(
                "/api/v1/sync/invoice-blocks/lease",
                headers=hdrs,
                json={"block_size": 50, "min_remaining": 10},
            )
            assert reuse.status_code == 201
            assert reuse.json()["id"] == b1["id"]

            # Edit product price online to 120.00 while offline bills sold it at 105.00
            patch = await client.patch(
                f"/api/v1/catalog/products/{prod_id}",
                headers=hdrs,
                json={"selling_price": "120.00"},
            )
            assert patch.status_code == 200

            # 2. Submit 3 offline bills in non-chronological array order + 1 TAX_DRIFT bill
            #    Bill 1 & 2 use leased D1 numbers; Bill 3 uses provisional OFF-D1-0001
            t0 = datetime.now(UTC) - timedelta(minutes=10)
            fy = b1["financial_year"]
            num_1 = format_doc_number(b1["prefix"], fy, 1)
            num_2 = format_doc_number(b1["prefix"], fy, 2)

            k1 = str(uuid.uuid4())
            k2 = str(uuid.uuid4())
            k3 = str(uuid.uuid4())

            sync_payload = {
                "orders": [
                    # Deliberately placed first in payload even though created at t0 + 2 min
                    {
                        "client_temp_id": k2,
                        "idempotency_key": f"sync-{k2}",
                        "client_created_at": (t0 + timedelta(minutes=2)).isoformat(),
                        "client_tax_total": "5.00",
                        "client_grand_total": "105.00",
                        "offline_invoice_number": num_2,
                        "invoice_block_id": b1["id"],
                        "is_provisional": False,
                        "lines": [
                            {
                                "product_id": prod_id,
                                "qty_sold": "1.0000",
                                "unit_price": "105.00",
                                "client_tax_rate_percent": "5.00",
                            }
                        ],
                        "payments": [{"method": "cash", "amount": "105.00"}],
                    },
                    # Created earliest (t0), goes first in FIFO stock order
                    {
                        "client_temp_id": k1,
                        "idempotency_key": f"sync-{k1}",
                        "client_created_at": t0.isoformat(),
                        "client_tax_total": "5.00",
                        "client_grand_total": "105.00",
                        "offline_invoice_number": num_1,
                        "invoice_block_id": b1["id"],
                        "is_provisional": False,
                        "lines": [
                            {
                                "product_id": prod_id,
                                "qty_sold": "1.0000",
                                "unit_price": "105.00",
                                "client_tax_rate_percent": "5.00",
                            }
                        ],
                        "payments": [{"method": "upi", "amount": "105.00"}],
                    },
                    # Created 3rd (pushes stock to -1 AND simulates stale tax drift 99.00 vs 105.00)
                    {
                        "client_temp_id": k3,
                        "idempotency_key": f"sync-{k3}",
                        "client_created_at": (t0 + timedelta(minutes=5)).isoformat(),
                        "client_tax_total": "0.00",
                        "client_grand_total": "99.00",
                        "offline_invoice_number": "OFF-D1-0001",
                        "is_provisional": True,
                        "lines": [
                            {
                                "product_id": prod_id,
                                "qty_sold": "1.0000",
                                "unit_price": "105.00",
                                "client_tax_rate_percent": "0.00",
                            }
                        ],
                        "payments": [{"method": "cash", "amount": "99.00"}],
                    },
                ]
            }

            sync1 = await client.post("/api/v1/sync/orders", headers=hdrs, json=sync_payload)
            assert sync1.status_code == 200, sync1.text
            s1 = sync1.json()
            assert s1["synced_count"] == 3
            assert s1["replayed_count"] == 0
            assert s1["tax_drift_count"] == 1
            assert len(s1["negative_stock_alerts"]) == 1
            assert Decimal(s1["negative_stock_alerts"][0]["qty_on_hand_base"]) == Decimal(
                "-1.0000"
            )

            by_temp = {r["client_temp_id"]: r for r in s1["results"]}
            # Preserved official leased numbers & kept sold prices
            assert by_temp[k1]["invoice_number"] == num_1
            assert Decimal(by_temp[k1]["grand_total"]) == Decimal("105.00")
            assert by_temp[k1]["tax_drift"] is False
            assert by_temp[k2]["invoice_number"] == num_2
            assert Decimal(by_temp[k2]["grand_total"]) == Decimal("105.00")
            # Provisional fallback upgraded cleanly to D1/FY/000051 and never altered printed 99.00
            assert by_temp[k3]["is_provisional"] is True
            assert by_temp[k3]["provisional_number"] == "OFF-D1-0001"
            assert by_temp[k3]["invoice_number"] == format_doc_number(b1["prefix"], fy, 51)
            assert Decimal(by_temp[k3]["grand_total"]) == Decimal("99.00")
            assert Decimal(by_temp[k3]["server_grand_total"]) == Decimal("105.00")
            assert by_temp[k3]["tax_drift"] is True

            assert any(ev[0] == "TAX_DRIFT" for ev in dispatched)
            assert any(ev[0] == "NEGATIVE_STOCK" for ev in dispatched)

            # 3. Identical replay returns stored results with ZERO duplicates & extra deduction
            sync2 = await client.post("/api/v1/sync/orders", headers=hdrs, json=sync_payload)
            assert sync2.status_code == 200
            s2 = sync2.json()
            assert s2["synced_count"] == 0
            assert s2["replayed_count"] == 3
            assert all(r["idempotent_replay"] is True for r in s2["results"])
            r2_by_temp = {r["client_temp_id"]: r for r in s2["results"]}
            assert r2_by_temp[k1]["invoice_id"] == by_temp[k1]["invoice_id"]
            assert r2_by_temp[k3]["tax_drift"] is True

            invs = (await client.get("/api/v1/invoices", headers=hdrs)).json()
            assert len(invs) == 3

            rec = await client.post("/api/v1/inventory/reconcile", headers=hdrs)
            assert rec.status_code == 200
            assert rec.json()["is_clean"] is True
    finally:
        settings.database_url = orig_db_url
        await dispose_engine()
        owner_engine = create_engine_from_url(owner_url)
        owner_factory = async_sessionmaker(owner_engine, expire_on_commit=False)
        async with owner_factory() as session:
            async with session.begin():
                for sid in created_store_ids:
                    await session.execute(text("DELETE FROM stores WHERE id = :id"), {"id": sid})
                for uid in created_user_ids:
                    await session.execute(text("DELETE FROM users WHERE id = :id"), {"id": uid})
        await owner_engine.dispose()
