"""Day 6 end-to-end tests: gap-free numbering, split payments, A4 PDF, UPI QR, void, returns."""

import asyncio
import uuid
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import create_engine_from_url, dispose_engine
from app.core.rate_limit import rate_limiter
from app.engine.invoice_numbering import DOC_NUMBER_RE, format_doc_number
from app.engine.outbox import outbox_dispatcher
from app.main import app


def _require_test_urls() -> tuple[str, str]:
    settings = get_settings()
    owner_url = settings.get_test_owner_database_url()
    runtime_url = settings.get_test_runtime_database_url()
    if not owner_url or not runtime_url:
        pytest.skip("TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL not configured in apps/api/.env")
    return owner_url, runtime_url


def test_format_doc_number_enforces_16_char_gst_limit() -> None:
    samples = [
        format_doc_number("INV", "26-27", 1),
        format_doc_number("CN", "26-27", 42),
        format_doc_number("D1", "26-27", 99),
        format_doc_number("SHOP", "26-27", 12),
        format_doc_number("STORE1", "26-27", 7),
    ]
    assert samples[0] == "INV/26-27/000001"
    assert samples[1] == "CN/26-27/000042"
    assert samples[2] == "D1/26-27/000099"
    for num in samples:
        assert len(num) <= 16
        assert DOC_NUMBER_RE.fullmatch(num)


async def test_day6_e2e_invoice_payments_pdf_void_returns_and_parallel_numbering() -> None:
    owner_url, runtime_url = _require_test_urls()
    settings = get_settings()
    rate_limiter.reset()
    outbox_dispatcher.clear_subscribers()

    created_store_ids: list[uuid.UUID] = []
    created_user_ids: list[uuid.UUID] = []
    orig_db_url = settings.database_url
    settings.database_url = runtime_url
    await dispose_engine()

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 1. Register Owner + Onboard Regular GST Kirana Store with UPI VPA
            email = f"day6-owner-{uuid.uuid4()}@example.com"
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Day 6 Owner",
                    "email": email,
                    "password": "StrongPassword!123",
                },
            )
            assert reg.status_code == 201
            owner_id = uuid.UUID(reg.json()["user"]["id"])
            created_user_ids.append(owner_id)
            hdrs = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            onb = await client.post(
                "/api/v1/stores/onboard",
                headers=hdrs,
                json={
                    "name": "Day 6 Mart",
                    "legal_name": "Day 6 Retail Pvt Ltd",
                    "gstin": "27AABCU9603R1ZM",
                    "registration_type": "regular",
                    "state_code": "27",
                    "upi_vpa": "day6mart@okaxis",
                    "preset": "kirana",
                    "gst_mode": "inclusive",
                },
            )
            assert onb.status_code == 201
            store_id = uuid.UUID(onb.json()["store_id"])
            created_store_ids.append(store_id)
            hdrs = {"Authorization": f"Bearer {onb.json()['access_token']}"}

            units_resp = await client.get("/api/v1/catalog/units", headers=hdrs)
            units = {u["code"]: u["id"] for u in units_resp.json()}
            slabs_resp = await client.get("/api/v1/catalog/tax-slabs", headers=hdrs)
            slabs = {s["name"]: s["id"] for s in slabs_resp.json()}

            p1_res = await client.post(
                "/api/v1/catalog/products",
                headers=hdrs,
                json={
                    "name": "Basmati Rice 1kg",
                    "hsn_sac_code": "100630",
                    "base_unit_id": units["pcs"],
                    "sale_unit_id": units["pcs"],
                    "purchase_price": "80.00",
                    "selling_price": "105.00",
                    "tax_slab_id": slabs["GST 5%"],
                    "tax_inclusive": True,
                },
            )
            p2_res = await client.post(
                "/api/v1/catalog/products",
                headers=hdrs,
                json={
                    "name": "Shampoo 200ml",
                    "hsn_sac_code": "330510",
                    "base_unit_id": units["pcs"],
                    "sale_unit_id": units["pcs"],
                    "purchase_price": "140.00",
                    "selling_price": "180.00",
                    "tax_slab_id": slabs["GST 18%"],
                    "tax_inclusive": True,
                },
            )
            assert p1_res.status_code == 201 and p2_res.status_code == 201
            p1_id, p2_id = p1_res.json()["id"], p2_res.json()["id"]

            for pid, qty in [(p1_id, "200.0000"), (p2_id, "50.0000")]:
                adj = await client.post(
                    "/api/v1/inventory/adjust",
                    headers=hdrs,
                    json={
                        "product_id": pid,
                        "movement_type": "PURCHASE",
                        "qty_delta_base": qty,
                        "unit_cost": "80.00",
                    },
                )
                assert adj.status_code == 201

            # 2. API flow: create order -> add lines -> bill -> inspect invoice + UPI QR + WhatsApp
            o_res = await client.post(
                "/api/v1/orders",
                headers=hdrs,
                json={"order_type": "counter"},
            )
            assert o_res.status_code == 201
            order_id = o_res.json()["id"]
            ver = o_res.json()["version"]

            l1 = await client.post(
                f"/api/v1/orders/{order_id}/lines",
                headers=hdrs,
                json={"expected_version": ver, "product_id": p1_id, "qty_sold": "4.0000"},
            )
            assert l1.status_code == 200
            l2 = await client.post(
                f"/api/v1/orders/{order_id}/lines",
                headers=hdrs,
                json={
                    "expected_version": l1.json()["version"],
                    "product_id": p2_id,
                    "qty_sold": "2.0000",
                },
            )
            assert l2.status_code == 200
            line_ids = {ln["product_id"]: ln["id"] for ln in l2.json()["lines"]}

            billed = await client.post(
                f"/api/v1/orders/{order_id}/bill",
                headers=hdrs,
                json={
                    "expected_version": l2.json()["version"],
                    "buyer_name": "Ramesh Sharma",
                    "buyer_phone": "9876543210",
                },
            )
            assert billed.status_code == 200
            inv_id = billed.json()["invoice_id"]
            inv_num = billed.json()["invoice_number"]
            assert inv_id and inv_num.endswith("/000001")
            assert len(inv_num) <= 16

            inv_res = await client.get(f"/api/v1/invoices/{inv_id}", headers=hdrs)
            assert inv_res.status_code == 200
            inv_data = inv_res.json()
            assert inv_data["document_type"] == "tax_invoice"
            assert Decimal(inv_data["grand_total"]) == Decimal("780.00")
            assert inv_data["upi_uri"]
            assert inv_data["upi_uri"].startswith("upi://pay?pa=day6mart@okaxis")
            assert inv_data["whatsapp_share_url"].startswith("https://wa.me/919876543210?text=")

            # 3. Verify A4 GST PDF generation (ReportLab + UPI QR)
            pdf_res = await client.get(inv_data["pdf_path"], headers=hdrs)
            assert pdf_res.status_code == 200
            assert pdf_res.headers["content-type"].startswith("application/pdf")
            assert pdf_res.content.startswith(b"%PDF-")
            assert len(pdf_res.content) > 1500

            # 4. Overpayment blocked, then Split Payments settle invoice
            overpay = await client.post(
                f"/api/v1/invoices/{inv_id}/payments",
                headers=hdrs,
                json={"payments": [{"method": "cash", "amount": "800.00"}]},
            )
            assert overpay.status_code == 422
            assert overpay.json()["code"] == "OVERPAYMENT_NOT_ALLOWED"

            pay_res = await client.post(
                f"/api/v1/invoices/{inv_id}/payments",
                headers=hdrs,
                json={
                    "payments": [
                        {"method": "cash", "amount": "200.00"},
                        {"method": "upi", "amount": "300.00", "reference_code": "UTR123456"},
                        {"method": "card", "amount": "180.00"},
                        {"method": "udhaar", "amount": "100.00", "reference_code": "Khata"},
                    ]
                },
            )
            assert pay_res.status_code == 200
            assert pay_res.json()["paid_total"] == "780.00"
            assert pay_res.json()["balance_due"] == "0.00"
            assert len(pay_res.json()["payments"]) == 4

            paid_order = await client.get(f"/api/v1/orders/{order_id}", headers=hdrs)
            assert paid_order.json()["status"] == "paid"

            # Voiding a paid invoice MUST fail
            void_paid = await client.post(
                f"/api/v1/invoices/{inv_id}/void",
                headers=hdrs,
                json={"reason": "Customer changed mind"},
            )
            assert void_paid.status_code == 422
            assert void_paid.json()["code"] == "CANNOT_VOID_PAID_INVOICE"

            # 5. Partial Return / Credit Note (1 Rice restock=True, 1 Shampoo restock=False)
            cn_res = await client.post(
                f"/api/v1/invoices/{inv_id}/credit-notes",
                headers=hdrs,
                json={
                    "reason": "1 Rice returned unused, 1 Shampoo bottle leaked",
                    "refund_method": "cash",
                    "lines": [
                        {
                            "order_line_id": line_ids[p1_id],
                            "qty_returned": "1.0000",
                            "restock": True,
                        },
                        {
                            "order_line_id": line_ids[p2_id],
                            "qty_returned": "1.0000",
                            "restock": False,
                        },
                    ],
                },
            )
            assert cn_res.status_code == 201
            cn_data = cn_res.json()
            assert cn_data["credit_note_number"].startswith("CN/")
            assert len(cn_data["credit_note_number"]) <= 16
            assert Decimal(cn_data["refund_total"]) == Decimal("285.00")

            cn_pdf = await client.get(f"/api/v1/credit-notes/{cn_data['id']}/pdf", headers=hdrs)
            assert cn_pdf.status_code == 200
            assert cn_pdf.content.startswith(b"%PDF-")

            # Over-return blocked
            over_ret = await client.post(
                f"/api/v1/invoices/{inv_id}/credit-notes",
                headers=hdrs,
                json={
                    "reason": "Extra qty check",
                    "refund_method": "cash",
                    "lines": [{"order_line_id": line_ids[p2_id], "qty_returned": "2.0000"}],
                },
            )
            assert over_ret.status_code == 422
            assert over_ret.json()["code"] == "RETURN_QTY_EXCEEDED"

            # Verify restock=True (+1 for Rice) and restock=False (+0 for Shampoo)
            bal_map = {
                b["product_id"]: Decimal(b["qty_on_hand_base"])
                for b in (await client.get("/api/v1/inventory/balances", headers=hdrs)).json()
            }
            assert bal_map[p1_id] == Decimal("197.0000")  # 200 - 4 + 1
            assert bal_map[p2_id] == Decimal("48.0000")   # 50 - 2 + 0

            # 6. Cancel unpaid invoice -> restores stock & writes audit log
            unpaid_chk = await client.post(
                "/api/v1/orders/checkout",
                headers=hdrs,
                json={"lines": [{"product_id": p1_id, "qty_sold": "3.0000"}]},
            )
            assert unpaid_chk.status_code == 201
            unpaid_inv_id = unpaid_chk.json()["invoice_id"]
            assert unpaid_chk.json()["invoice_number"].endswith("/000002")

            void_ok = await client.post(
                f"/api/v1/invoices/{unpaid_inv_id}/void",
                headers=hdrs,
                json={"reason": "Wrong customer GSTIN"},
            )
            assert void_ok.status_code == 200
            assert void_ok.json()["status"] == "voided"

            bal_after_void = {
                b["product_id"]: Decimal(b["qty_on_hand_base"])
                for b in (await client.get("/api/v1/inventory/balances", headers=hdrs)).json()
            }
            assert bal_after_void[p1_id] == Decimal("197.0000")

            # 7. Composition Store -> Bill of Supply (zero GST) & Unregistered -> Retail Receipt
            comp_email = f"day6-comp-{uuid.uuid4()}@example.com"
            comp_reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Comp Owner",
                    "email": comp_email,
                    "password": "StrongPassword!123",
                },
            )
            created_user_ids.append(uuid.UUID(comp_reg.json()["user"]["id"]))
            comp_onb = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {comp_reg.json()['access_token']}"},
                json={
                    "name": "Composition Sweets",
                    "registration_type": "composition",
                    "state_code": "27",
                    "preset": "kirana",
                },
            )
            assert comp_onb.status_code == 201
            created_store_ids.append(uuid.UUID(comp_onb.json()["store_id"]))
            c_hdrs = {"Authorization": f"Bearer {comp_onb.json()['access_token']}"}
            c_units_resp = await client.get("/api/v1/catalog/units", headers=c_hdrs)
            c_units = {u["code"]: u["id"] for u in c_units_resp.json()}
            c_slabs_resp = await client.get("/api/v1/catalog/tax-slabs", headers=c_hdrs)
            c_slabs = {s["name"]: s["id"] for s in c_slabs_resp.json()}
            c_prod = await client.post(
                "/api/v1/catalog/products",
                headers=c_hdrs,
                json={
                    "name": "Jalebi",
                    "base_unit_id": c_units["pcs"],
                    "sale_unit_id": c_units["pcs"],
                    "selling_price": "100.00",
                    "tax_slab_id": c_slabs["GST 5%"],
                    "track_inventory": False,
                },
            )
            c_chk = await client.post(
                "/api/v1/orders/checkout",
                headers=c_hdrs,
                json={"lines": [{"product_id": c_prod.json()["id"], "qty_sold": "1.0000"}]},
            )
            assert c_chk.status_code == 201
            c_inv_id = c_chk.json()["invoice_id"]
            c_inv = await client.get(f"/api/v1/invoices/{c_inv_id}", headers=c_hdrs)
            assert c_inv.json()["document_type"] == "bill_of_supply"
            assert Decimal(c_inv.json()["tax_total"]) == Decimal("0.00")
            assert c_inv.json()["invoice_number"].startswith("BOS/")
            c_pdf = await client.get(c_inv.json()["pdf_path"], headers=c_hdrs)
            assert c_pdf.status_code == 200 and c_pdf.content.startswith(b"%PDF-")

            # 8. Concurrency test: 20 parallel + 5 failing checkouts -> gap-free numbering
            # First create zero-stock product to fail deterministically
            p3_res = await client.post(
                "/api/v1/catalog/products",
                headers=hdrs,
                json={
                    "name": "Zero Stock Item",
                    "base_unit_id": units["pcs"],
                    "sale_unit_id": units["pcs"],
                    "selling_price": "50.00",
                    "tax_slab_id": slabs["GST 5%"],
                },
            )
            p3_id = p3_res.json()["id"]

            async def _ok_bill(idx: int) -> str:
                r = await client.post(
                    "/api/v1/orders/checkout",
                    headers=hdrs,
                    json={"lines": [{"product_id": p1_id, "qty_sold": "1.0000"}]},
                )
                assert r.status_code == 201, f"Bill {idx} failed: {r.text}"
                return r.json()["invoice_number"]

            async def _fail_bill() -> int:
                r = await client.post(
                    "/api/v1/orders/checkout",
                    headers=hdrs,
                    json={"lines": [{"product_id": p3_id, "qty_sold": "1.0000"}]},
                )
                return r.status_code

            results = await asyncio.gather(
                *[_ok_bill(i) for i in range(20)],
                *[_fail_bill() for _ in range(5)],
            )
            issued_numbers = results[:20]
            failed_codes = results[20:]

            assert all(code == 422 for code in failed_codes)
            assert len(set(issued_numbers)) == 20
            seqs = sorted(int(num.rsplit("/", 1)[1]) for num in issued_numbers)
            # Prior sequence numbers were 1 and 2, so 20 parallel checkouts MUST be 3..22
            assert seqs == list(range(3, 23)), (
                f"Invoice numbering gap or duplicate found: {seqs}"
            )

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
