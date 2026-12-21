"""Day 14 hardening tests: production safety, DB immutability, rate limits, CA rules, & restore."""

import base64
import importlib.util
import re
import time
import uuid
import zlib
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import (
    DEFAULT_DEV_DB_PASSWORD,
    DEFAULT_DEV_JWT_SECRET,
    Settings,
    get_settings,
)
from app.core.db import create_engine_from_url, dispose_engine, get_engine, tenant_transaction
from app.core.rate_limit import SlidingWindowRateLimiter, rate_limiter
from app.engine.invoice_numbering import DOC_NUMBER_RE, format_doc_number
from app.main import app, create_app
from app.services.onboarding import current_indian_financial_year
from scripts.backup_restore_drill import run_backup_restore_drill

REPO_ROOT = Path(__file__).resolve().parents[4]


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Decompress ReportLab ASCII85/FlateDecode PDF streams for compliance assertions."""
    chunks: list[str] = [pdf_bytes.decode("latin-1", errors="ignore")]
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, re.DOTALL):
        raw = match.group(1).strip()
        if raw.endswith(b"~>"):
            raw = raw[:-2]
        if raw.startswith(b"<~"):
            raw = raw[2:]
        try:
            unpacked = base64.a85decode(raw, adobe=False)
            chunks.append(zlib.decompress(unpacked).decode("latin-1", errors="ignore"))
        except Exception:
            try:
                chunks.append(zlib.decompress(raw).decode("latin-1", errors="ignore"))
            except zlib.error:
                pass
    return "\n".join(chunks).replace("\\(", "(").replace("\\)", ")")


def _require_test_urls() -> tuple[str, str]:
    settings = get_settings()
    owner_url = settings.get_test_owner_database_url()
    runtime_url = settings.get_test_runtime_database_url()
    if not owner_url or not runtime_url:
        pytest.skip("TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL not configured in apps/api/.env")
    return owner_url, runtime_url


def test_production_safety_validation_fails_closed() -> None:
    strong_secret = "x9K!mQ7#pL2$vR8@zN4&wB6*yT1^cF5!"
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        Settings(
            app_env="production",
            jwt_secret_key=DEFAULT_DEV_JWT_SECRET,
            app_db_password="StrongProdDbPassword#2026",
            cookie_secure=True,
            allowed_origins="https://pos.example.com",
        ).validate_production_safety()

    with pytest.raises(RuntimeError, match="APP_DB_PASSWORD"):
        Settings(
            app_env="production",
            jwt_secret_key=strong_secret,
            app_db_password=DEFAULT_DEV_DB_PASSWORD,
            cookie_secure=True,
            allowed_origins="https://pos.example.com",
        ).validate_production_safety()

    with pytest.raises(RuntimeError, match="ALLOWED_ORIGINS"):
        Settings(
            app_env="production",
            jwt_secret_key=strong_secret,
            app_db_password="StrongProdDbPassword#2026",
            cookie_secure=True,
            allowed_origins="https://pos.example.com,*",
        ).validate_production_safety()

    with pytest.raises(RuntimeError, match="COOKIE_SECURE"):
        Settings(
            app_env="production",
            jwt_secret_key=strong_secret,
            app_db_password="StrongProdDbPassword#2026",
            cookie_secure=False,
            allowed_origins="https://pos.example.com",
        ).validate_production_safety()

    Settings(
        app_env="production",
        jwt_secret_key=strong_secret,
        app_db_password="StrongProdDbPassword#2026",
        cookie_secure=True,
        allowed_origins="https://pos.example.com",
    ).validate_production_safety()


def test_no_floating_point_money_guard_passes() -> None:
    script_path = REPO_ROOT / "scripts" / "check_no_float_money.py"
    spec = importlib.util.spec_from_file_location("check_no_float_money", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    violations = mod.scan_python() + mod.scan_typescript()
    assert violations == []


def test_rate_limiter_bounds_keys() -> None:
    limiter = SlidingWindowRateLimiter(max_tracked_keys=6)
    for idx in range(25):
        allowed, _ = limiter.check(f"ip:{idx}", limit=5, window_seconds=60)
        assert allowed is True
    assert len(limiter._hits) <= 6


def test_ca_fy_rollover_and_device_series_16_char_cap() -> None:
    assert current_indian_financial_year(date(2026, 3, 31)) == "25-26"
    assert current_indian_financial_year(date(2026, 4, 1)) == "26-27"
    d1_num = format_doc_number("D1", "26-27", 1)
    assert d1_num == "D1/26-27/000001"
    assert len(d1_num) <= 16
    assert DOC_NUMBER_RE.fullmatch(d1_num)


async def test_security_headers_cors_and_auth_rate_limits() -> None:
    rate_limiter.reset()
    test_app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://testserver"
    ) as client:
        res = await client.get(
            "/api/v1/health",
            headers={"Origin": "http://localhost:3000"},
        )
        assert res.status_code in (200, 503)
        assert res.headers.get("X-Content-Type-Options") == "nosniff"
        assert res.headers.get("X-Frame-Options") == "DENY"
        assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        assert res.headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
        assert res.headers.get("X-XSS-Protection") == "0"
        assert res.headers.get("X-Request-ID")
        assert res.headers.get("access-control-allow-origin") == "http://localhost:3000"

        bad_origin = await client.get(
            "/api/v1/health",
            headers={"Origin": "https://attacker.example.com"},
        )
        assert "access-control-allow-origin" not in bad_origin.headers

        # Verify /refresh endpoint enforces IP rate limit with 429 + Retry-After
        settings = get_settings()
        orig_refresh_max = settings.refresh_rate_limit_max
        settings.refresh_rate_limit_max = 3
        try:
            for _ in range(3):
                r = await client.post(
                    "/api/v1/auth/refresh", headers={"X-Forwarded-For": "10.0.0.9"}
                )
                assert r.status_code == 401
            limited = await client.post(
                "/api/v1/auth/refresh", headers={"X-Forwarded-For": "10.0.0.9"}
            )
            assert limited.status_code == 429
            assert int(limited.headers["Retry-After"]) >= 1
        finally:
            settings.refresh_rate_limit_max = orig_refresh_max
            await dispose_engine()


async def test_day14_db_immutability_ca_rules_perf_and_backup_restore() -> None:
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
            # Register owner
            email = f"day14-owner-{uuid.uuid4()}@example.com"
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Day 14 Hardening Owner",
                    "email": email,
                    "password": "StrongPassword#14",
                },
            )
            assert reg.status_code == 201, reg.text
            owner_id = uuid.UUID(reg.json()["user"]["id"])
            created_user_ids.append(owner_id)
            hdrs = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            # 1. Composition Restaurant -> Bill of Supply + zero GST
            comp_onboard = await client.post(
                "/api/v1/stores/onboard",
                headers=hdrs,
                json={
                    "name": f"Comp Cafe {uuid.uuid4().hex[:6]}",
                    "registration_type": "composition",
                    "state_code": "27",
                    "preset": "kirana",
                    "load_demo_catalog": True,
                },
            )
            assert comp_onboard.status_code == 201, comp_onboard.text
            comp_store_id = uuid.UUID(comp_onboard.json()["store_id"])
            created_store_ids.append(comp_store_id)
            comp_hdrs = {
                "Authorization": f"Bearer {comp_onboard.json()['access_token']}",
                "X-Store-ID": str(comp_store_id),
            }
            comp_prods = (await client.get("/api/v1/catalog/products", headers=comp_hdrs)).json()
            comp_chk = await client.post(
                "/api/v1/orders/checkout",
                headers=comp_hdrs,
                json={
                    "allow_negative_stock": True,
                    "lines": [{"product_id": comp_prods[0]["id"], "qty_sold": "1.0000"}],
                },
            )
            assert comp_chk.status_code == 201, comp_chk.text
            comp_inv_id = comp_chk.json()["invoice_id"]
            comp_inv = (
                await client.get(f"/api/v1/invoices/{comp_inv_id}", headers=comp_hdrs)
            ).json()
            assert comp_inv["document_type"] == "bill_of_supply"
            assert comp_inv["invoice_number"].startswith("BOS/")
            assert Decimal(comp_inv["tax_total"]) == Decimal("0.00")
            comp_pdf = await client.get(f"/api/v1/invoices/{comp_inv_id}/pdf", headers=comp_hdrs)
            assert comp_pdf.status_code == 200
            comp_pdf_txt = _extract_pdf_text(comp_pdf.content)
            assert (
                "Composition taxable person, not eligible to collect tax on supplies"
                in comp_pdf_txt
            )

            # 2. Regular Hotel with 10% Service Charge taxed at 18% GST + CCPA disclosure
            hotel_onboard = await client.post(
                "/api/v1/stores/onboard",
                headers=hdrs,
                json={
                    "name": f"Hotel Hardening {uuid.uuid4().hex[:6]}",
                    "registration_type": "regular",
                    "gstin": "27AABCU9603R1ZM",
                    "state_code": "27",
                    "preset": "restaurant",
                    "gst_mode": "exclusive",
                    "service_charge_percent": "10.00",
                    "service_charge_tax_rate_percent": "18.00",
                    "upi_vpa": "hotel@upi",
                    "load_demo_catalog": True,
                },
            )
            assert hotel_onboard.status_code == 201, hotel_onboard.text
            hotel_store_id = uuid.UUID(hotel_onboard.json()["store_id"])
            created_store_ids.append(hotel_store_id)
            hotel_hdrs = {
                "Authorization": f"Bearer {hotel_onboard.json()['access_token']}",
                "X-Store-ID": str(hotel_store_id),
            }
            hotel_prods = (
                await client.get("/api/v1/catalog/products", headers=hotel_hdrs)
            ).json()
            # Filter finished goods / sellable items cleanly
            sellable = [p for p in hotel_prods if Decimal(p["selling_price"]) > Decimal("0")][:5]
            assert len(sellable) >= 2

            # Measure 5-item checkout query count & warm timing + service charge 18% math
            engine = get_engine()
            assert engine is not None
            sql_queries: list[str] = []

            def _count_sql(_conn, _cursor, statement, _params, _ctx, _many) -> None:  # noqa: ANN001
                sql_queries.append(statement)

            event.listen(engine.sync_engine, "before_cursor_execute", _count_sql)
            t0 = time.perf_counter()
            try:
                hotel_chk = await client.post(
                    "/api/v1/orders/checkout",
                    headers=hotel_hdrs,
                    json={
                        "order_type": "dine_in",
                        "allow_negative_stock": True,
                        "lines": [
                            {"product_id": p["id"], "qty_sold": "1.0000"} for p in sellable[:5]
                        ],
                    },
                )
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", _count_sql)
            checkout_ms = (time.perf_counter() - t0) * 1000
            assert hotel_chk.status_code == 201, hotel_chk.text
            # Query batching should avoid N+1 loops even on multi-dish negative-stock recipe bills
            hotel_selects = [q for q in sql_queries if q.lstrip().upper().startswith("SELECT")]
            assert len(hotel_selects) <= 18, (
                f"Excessive SELECT queries during 5-dish recipe checkout: {len(hotel_selects)}"
            )
            assert checkout_ms < 10000.0, f"Checkout took unexpectedly long: {checkout_ms:.1f}ms"

            # Verify a 5-item non-recipe checkout avoids N+1 product/unit/slab/balance reads
            comp_5_lines = [{"product_id": p["id"], "qty_sold": "1.0000"} for p in comp_prods[:5]]
            assert len(comp_5_lines) == 5
            comp_sql: list[str] = []

            def _count_comp_sql(_c, _cur, stmt, _p, _ctx, _m) -> None:  # noqa: ANN001
                comp_sql.append(stmt)

            event.listen(engine.sync_engine, "before_cursor_execute", _count_comp_sql)
            try:
                comp_5_chk = await client.post(
                    "/api/v1/orders/checkout",
                    headers=comp_hdrs,
                    json={"allow_negative_stock": True, "lines": comp_5_lines},
                )
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", _count_comp_sql)
            assert comp_5_chk.status_code == 201, comp_5_chk.text
            comp_selects = [q for q in comp_sql if q.lstrip().upper().startswith("SELECT")]
            assert len(comp_selects) <= 16, (
                f"Excessive SELECT queries during 5-item retail checkout: {len(comp_selects)}"
            )

            hotel_order = hotel_chk.json()
            hotel_inv_id = hotel_order["invoice_id"]
            hotel_inv = (
                await client.get(f"/api/v1/invoices/{hotel_inv_id}", headers=hotel_hdrs)
            ).json()
            assert Decimal(hotel_inv["service_charge"]) > Decimal("0.00")
            # Confirm service charge GST added 18% (above 5% food slab tax!)
            lines_tax = sum(
                Decimal(ln["cgst_amount"]) + Decimal(ln["sgst_amount"]) + Decimal(ln["igst_amount"])
                for ln in hotel_inv["lines"]
            )
            sc_tax = Decimal(hotel_inv["tax_total"]) - lines_tax
            expected_sc_tax = (Decimal(hotel_inv["service_charge"]) * Decimal("0.18")).quantize(
                Decimal("0.01")
            )
            assert sc_tax == expected_sc_tax

            hotel_pdf = await client.get(f"/api/v1/invoices/{hotel_inv_id}/pdf", headers=hotel_hdrs)
            assert hotel_pdf.status_code == 200
            hotel_pdf_txt = _extract_pdf_text(hotel_pdf.content)
            assert "Restaurant Service Charge (SAC 996331)" in hotel_pdf_txt

            # Also verify batch order list serialization works cleanly
            orders_list = await client.get("/api/v1/orders?limit=10", headers=hotel_hdrs)
            assert orders_list.status_code == 200
            assert any(o["id"] == hotel_order["id"] for o in orders_list.json())

            # Partial non-restock return (Credit Note)
            pay_res = await client.post(
                f"/api/v1/invoices/{hotel_inv_id}/payments",
                headers=hotel_hdrs,
                json={"payments": [{"method": "cash", "amount": hotel_inv["grand_total"]}]},
            )
            assert pay_res.status_code == 200, pay_res.text

            first_line = hotel_inv["lines"][0]
            cn_res = await client.post(
                f"/api/v1/invoices/{hotel_inv_id}/credit-notes",
                headers=hotel_hdrs,
                json={
                    "reason": "Damaged dish refund without restock",
                    "refund_method": "cash",
                    "lines": [
                        {
                            "order_line_id": first_line["order_line_id"],
                            "qty_returned": "1.0000",
                            "restock": False,
                        }
                    ],
                },
            )
            assert cn_res.status_code == 201, cn_res.text
            assert cn_res.json()["credit_note_number"].startswith("CN/")

        # 3. Verify DB Trigger trg_invoices_immutable blocks any mutation of frozen columns/voids
        app_engine = create_engine_from_url(runtime_url)
        app_factory = async_sessionmaker(app_engine, expire_on_commit=False)
        try:
            for bad_sql in [
                "UPDATE invoices SET grand_total = grand_total + 1.00 WHERE id = :iid",
                "UPDATE invoices SET invoice_number = 'TAMPERED/01' WHERE id = :iid",
                "UPDATE invoices SET paid_total = grand_total + 5.00 WHERE id = :iid",
            ]:
                with pytest.raises(DBAPIError):
                    async with tenant_transaction(
                        app_factory, store_id=hotel_store_id, user_id=owner_id
                    ) as sess:
                        await sess.execute(text(bad_sql), {"iid": uuid.UUID(hotel_inv_id)})
        finally:
            await app_engine.dispose()

        # 4. Run real Postgres backup + isolated schema restore parity drill
        drill_report = await run_backup_restore_drill(owner_url, store_id=hotel_store_id)
        assert drill_report.verified is True
        assert drill_report.row_counts["invoices"] == 1
        assert drill_report.invoice_grand_sum == Decimal(hotel_inv["grand_total"])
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
