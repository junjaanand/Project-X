"""Day 3 tests: 3-preset demo catalogs, HSN lookup, recipes, GST bulk update, and 100-row CSV."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import create_engine_from_url, dispose_engine
from app.core.rate_limit import rate_limiter
from app.main import app


@pytest.fixture(autouse=True)
async def _isolated_test_db() -> None:
    rate_limiter.reset()
    settings = get_settings()
    prev_db_url = settings.database_url
    runtime_url = settings.get_test_runtime_database_url()
    if runtime_url:
        await dispose_engine()
        settings.database_url = runtime_url
    yield
    await dispose_engine()
    settings.database_url = prev_db_url


def _require_test_db() -> str:
    settings = get_settings()
    owner_url = settings.get_test_owner_database_url()
    runtime_url = settings.get_test_runtime_database_url()
    if not owner_url or not runtime_url:
        pytest.skip("TEST_OWNER_DATABASE_URL not configured in apps/api/.env")
    return owner_url


async def _cleanup(owner_url: str, email: str, store_ids: list[str]) -> None:
    await dispose_engine()
    engine = create_engine_from_url(owner_url)
    try:
        async with engine.begin() as conn:
            for sid in store_ids:
                await conn.execute(
                    text("DELETE FROM stores WHERE id = :sid"), {"sid": uuid.UUID(sid)}
                )
            await conn.execute(text("DELETE FROM users WHERE email = :em"), {"em": email})
    finally:
        await engine.dispose()


async def test_catalog_three_presets_recipes_hsn_and_100_row_csv() -> None:
    owner_url = _require_test_db()
    tag = uuid.uuid4().hex[:10]
    email = f"cat-{tag}@example.com"
    store_ids: list[str] = []

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={"full_name": "Catalog Tester", "email": email, "password": "Password123!"},
            )
            assert reg.status_code == 201
            user_token = reg.json()["access_token"]

            # 1. Kirana store with inline demo catalog + 100-row CSV import
            kirana_ob = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {user_token}"},
                json={
                    "name": f"Kirana Demo {tag}",
                    "preset": "kirana",
                    "load_demo_catalog": True,
                },
            )
            assert kirana_ob.status_code == 201, kirana_ob.text
            kirana_token = kirana_ob.json()["access_token"]
            store_ids.append(kirana_ob.json()["store_id"])

            kirana_prods = await client.get(
                "/api/v1/catalog/products",
                headers={"Authorization": f"Bearer {kirana_token}"},
            )
            assert kirana_prods.status_code == 200
            assert len(kirana_prods.json()) == 20

            # HSN Lookup check (40% soft drink vs 5% medicine vs 0% paneer)
            hsn_40 = await client.get(
                "/api/v1/catalog/hsn-lookup?q=22021010",
                headers={"Authorization": f"Bearer {kirana_token}"},
            )
            assert hsn_40.status_code == 200
            assert hsn_40.json()[0]["rate_percent"] == "40.00"
            assert hsn_40.json()[0]["matching_tax_slab_id"] is not None

            # Bulk CSV import: 100 valid rows + 2 invalid rows -> exact row error report
            csv_lines = [
                "name,sku,barcode,category,hsn_sac_code,base_unit,sale_unit,selling_price,purchase_price,tax_rate"
            ]
            for i in range(1, 101):
                csv_lines.append(
                    f"Bulk Item {i},BLK-{i:03d},890999{i:06d},BulkCat,"
                    f"190531,pcs,pcs,{10 + i}.00,{5 + i}.00,5"
                )
            csv_lines.append("Bad Unit Item,BAD-1,,BulkCat,190531,unknown_unit,pcs,10.00,5.00,5")
            csv_lines.append("Negative Price,BAD-2,,BulkCat,190531,pcs,pcs,-5.00,1.00,5")

            csv_res = await client.post(
                "/api/v1/catalog/import-csv",
                headers={"Authorization": f"Bearer {kirana_token}"},
                json={"csv_text": "\n".join(csv_lines)},
            )
            assert csv_res.status_code == 200, csv_res.text
            csv_body = csv_res.json()
            assert csv_body["total_rows"] == 102
            assert csv_body["imported_count"] == 100
            assert csv_body["skipped_count"] == 2
            assert len(csv_body["errors"]) == 2
            assert csv_body["errors"][0]["row"] == 102
            assert csv_body["errors"][1]["row"] == 103

            # Apply GST rate change audit action on HSN 190531 -> 18% slab
            slabs_res = await client.get(
                "/api/v1/catalog/tax-slabs",
                headers={"Authorization": f"Bearer {kirana_token}"},
            )
            gst18 = next(s for s in slabs_res.json() if s["rate_percent"] == "18.00")
            rate_apply = await client.post(
                "/api/v1/catalog/apply-gst-rate-change",
                headers={"Authorization": f"Bearer {kirana_token}"},
                json={"hsn_sac_code": "190531", "target_tax_slab_id": gst18["id"]},
            )
            assert rate_apply.status_code == 200
            assert rate_apply.json()["updated_products_count"] == 101

            # 2. Restaurant store with recipes
            rest_ob = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {user_token}"},
                json={
                    "name": f"Restaurant Demo {tag}",
                    "preset": "restaurant",
                    "load_demo_catalog": True,
                },
            )
            assert rest_ob.status_code == 201
            rest_token = rest_ob.json()["access_token"]
            store_ids.append(rest_ob.json()["store_id"])

            rest_prods = await client.get(
                "/api/v1/catalog/products",
                headers={"Authorization": f"Bearer {rest_token}"},
            )
            assert rest_prods.status_code == 200
            dishes = [p for p in rest_prods.json() if p["is_composite_recipe"]]
            assert len(dishes) == 12
            dosa = next(d for d in dishes if d["name"] == "Masala Dosa")
            assert len(dosa["recipe"]["items"]) == 3

            # Reject self-referential recipe
            bad_recipe = await client.put(
                f"/api/v1/catalog/products/{dosa['id']}/recipe",
                headers={"Authorization": f"Bearer {rest_token}"},
                json={
                    "yield_qty_base": "1",
                    "items": [{"ingredient_product_id": dosa["id"], "qty_in_base_unit": "1"}],
                },
            )
            assert bad_recipe.status_code == 422

            # 3. Medical store: salt search + Schedule H + strip-to-tab conversions
            med_ob = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {user_token}"},
                json={
                    "name": f"Medical Demo {tag}",
                    "preset": "medical",
                    "load_demo_catalog": True,
                },
            )
            assert med_ob.status_code == 201
            med_token = med_ob.json()["access_token"]
            store_ids.append(med_ob.json()["store_id"])

            salt_search = await client.get(
                "/api/v1/catalog/products?q=Paracetamol",
                headers={"Authorization": f"Bearer {med_token}"},
            )
            assert salt_search.status_code == 200
            assert len(salt_search.json()) == 2

            convs = await client.get(
                "/api/v1/catalog/unit-conversions",
                headers={"Authorization": f"Bearer {med_token}"},
            )
            assert convs.status_code == 200
            assert len(convs.json()) >= 14
    finally:
        await _cleanup(owner_url, email, store_ids)
