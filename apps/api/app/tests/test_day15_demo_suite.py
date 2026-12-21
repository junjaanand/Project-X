"""Day 15 tests: 1-click 3-store demo suite seeder, idempotency, FEFO/KOT/Udhaar, & reconcile."""

import uuid
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import create_engine_from_url, dispose_engine
from app.core.rate_limit import rate_limiter
from app.main import app


def _require_test_urls() -> tuple[str, str]:
    settings = get_settings()
    owner_url = settings.get_test_owner_database_url()
    runtime_url = settings.get_test_runtime_database_url()
    if not owner_url or not runtime_url:
        pytest.skip("TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL not configured in apps/api/.env")
    return owner_url, runtime_url


async def test_day15_seed_demo_suite_three_skins_and_idempotency() -> None:
    owner_url, runtime_url = _require_test_urls()
    settings = get_settings()
    rate_limiter.reset()

    created_store_ids: list[uuid.UUID] = []
    created_user_ids: list[uuid.UUID] = []
    orig_db_url = settings.database_url
    settings.database_url = runtime_url
    await dispose_engine()

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            email = f"day15-demo-{uuid.uuid4()}@example.com"
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Day 15 Demo Presenter",
                    "email": email,
                    "password": "StrongPassword#15",
                },
            )
            assert reg.status_code == 201, reg.text
            owner_id = uuid.UUID(reg.json()["user"]["id"])
            created_user_ids.append(owner_id)
            hdrs = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            # 1. Seed 3-store demo showcase in one click
            seed_res = await client.post("/api/v1/stores/seed-demo-suite", headers=hdrs)
            assert seed_res.status_code == 201, seed_res.text
            payload = seed_res.json()
            assert len(payload["stores_seeded"]) == 3
            assert len(payload["all_stores"]) == 3

            by_preset = {item["preset"]: item for item in payload["stores_seeded"]}
            for item in payload["stores_seeded"]:
                created_store_ids.append(uuid.UUID(item["store_id"]))
                assert item["created_fresh"] is True
                assert item["invoices_created"] >= 1

            assert by_preset["kirana"]["layout"] == "counter_grid"
            assert by_preset["restaurant"]["layout"] == "table_floor"
            assert by_preset["restaurant"]["kots_created"] >= 2
            assert by_preset["medical"]["layout"] == "counter_search"

            # 2. Verify Kirana store invoices, Udhaar receivable & stock reconciliation
            kir_sel = await client.post(
                "/api/v1/auth/select-store",
                headers=hdrs,
                json={"store_id": by_preset["kirana"]["store_id"]},
            )
            assert kir_sel.status_code == 200, kir_sel.text
            kir_hdrs = {
                "Authorization": f"Bearer {kir_sel.json()['access_token']}",
                "X-Store-ID": by_preset["kirana"]["store_id"],
            }
            kir_invs = (await client.get("/api/v1/invoices", headers=kir_hdrs)).json()
            assert len(kir_invs) == 2
            kir_custs = (await client.get("/api/v1/customers", headers=kir_hdrs)).json()
            assert any(Decimal(c["balance_due"]) > Decimal("0.00") for c in kir_custs)
            kir_rec = (await client.post("/api/v1/inventory/reconcile", headers=kir_hdrs)).json()
            assert kir_rec["is_clean"] is True

            # 3. Verify Restaurant store active Table T2 KOT + station routing & clean reconcile
            rst_sel = await client.post(
                "/api/v1/auth/select-store",
                headers=hdrs,
                json={"store_id": by_preset["restaurant"]["store_id"]},
            )
            assert rst_sel.status_code == 200, rst_sel.text
            rst_hdrs = {
                "Authorization": f"Bearer {rst_sel.json()['access_token']}",
                "X-Store-ID": by_preset["restaurant"]["store_id"],
            }
            rst_kots = (await client.get("/api/v1/kds/kots", headers=rst_hdrs)).json()
            assert any(k["status"] in ("queued", "preparing") for k in rst_kots)
            rst_tbls = (await client.get("/api/v1/tables", headers=rst_hdrs)).json()
            assert any(t["table_number"] == "T2" and t["active_kots_count"] >= 1 for t in rst_tbls)
            rst_rec = (await client.post("/api/v1/inventory/reconcile", headers=rst_hdrs)).json()
            assert rst_rec["is_clean"] is True

            # 4. Verify Medical FEFO deduction (5 tab deducted from DL-FEFO-14D only)
            med_sel = await client.post(
                "/api/v1/auth/select-store",
                headers=hdrs,
                json={"store_id": by_preset["medical"]["store_id"]},
            )
            assert med_sel.status_code == 200, med_sel.text
            med_hdrs = {
                "Authorization": f"Bearer {med_sel.json()['access_token']}",
                "X-Store-ID": by_preset["medical"]["store_id"],
            }
            med_batches = (await client.get("/api/v1/inventory/batches", headers=med_hdrs)).json()
            batches_by_no = {b["batch_number"]: b for b in med_batches}
            assert "DL-FEFO-14D" in batches_by_no
            assert "DL-SAFE-180D" in batches_by_no
            assert "AU-WARN-20D" in batches_by_no
            assert Decimal(batches_by_no["DL-FEFO-14D"]["qty_remaining_base"]) == Decimal(
                "55.0000"
            )
            assert Decimal(batches_by_no["DL-SAFE-180D"]["qty_remaining_base"]) == Decimal(
                "150.0000"
            )
            med_rec = (await client.post("/api/v1/inventory/reconcile", headers=med_hdrs)).json()
            assert med_rec["is_clean"] is True

            # 5. Calling seed-demo-suite again is idempotent (no duplicate stores/invoices)
            repeat_res = await client.post("/api/v1/stores/seed-demo-suite", headers=hdrs)
            assert repeat_res.status_code == 201, repeat_res.text
            repeat_payload = repeat_res.json()
            assert len(repeat_payload["all_stores"]) == 3
            assert all(item["created_fresh"] is False for item in repeat_payload["stores_seeded"])
            assert all(item["invoices_created"] == 0 for item in repeat_payload["stores_seeded"])
    finally:
        await dispose_engine()
        settings.database_url = orig_db_url
        owner_engine = create_engine_from_url(owner_url)
        try:
            async with owner_engine.begin() as conn:
                for sid in created_store_ids:
                    await conn.execute(text("DELETE FROM stores WHERE id = :sid"), {"sid": sid})
                for uid in created_user_ids:
                    await conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": uid})
        finally:
            await owner_engine.dispose()
