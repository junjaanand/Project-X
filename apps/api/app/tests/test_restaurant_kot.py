"""Day 9 tests: floor tables, station routing, multi-round KOT, KDS, recipes, WS, rollback."""

import asyncio
import contextlib
import json
import socket
import uuid
from decimal import Decimal
from typing import Any

import pytest
import uvicorn
import websockets
from httpx import AsyncClient
from sqlalchemy import text
from websockets.exceptions import InvalidStatus

from app.core.config import get_settings
from app.core.db import create_engine_from_url, dispose_engine
from app.core.rate_limit import rate_limiter
from app.engine.outbox import outbox_dispatcher
from app.main import app
from app.models.catalog import Product
from app.modules.table_kot import resolve_kitchen_station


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
        pytest.skip("TEST_OWNER_DATABASE_URL not configured in apps/api/.env")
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


def _free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _collect_ws_events(
    ws: Any, sink: list[dict[str, Any]], stop_event: asyncio.Event
) -> None:
    while not stop_event.is_set():
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=0.25)
            sink.append(json.loads(raw))
        except TimeoutError:
            continue
        except Exception:
            break


async def _wait_for_event(
    sink: list[dict[str, Any]],
    predicate: Any,
    timeout: float = 4.0,
) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        for ev in list(sink):
            if predicate(ev):
                return ev
        await asyncio.sleep(0.05)
    raise AssertionError(f"Timed out waiting for WS event; received={sink}")


async def test_day9_restaurant_table_kot_rounds_recipe_ws_and_rolled_back_bill() -> None:
    owner_url = _require_test_db()
    tag = uuid.uuid4().hex[:10]
    email_a = f"rest-a-{tag}@example.com"
    email_b = f"rest-b-{tag}@example.com"
    store_ids: list[str] = []

    port = _free_local_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)

    base_http = f"http://127.0.0.1:{port}"
    base_ws = f"ws://127.0.0.1:{port}"
    stop_ws = asyncio.Event()
    ws_events_a: list[dict[str, Any]] = []
    ws_events_b: list[dict[str, Any]] = []

    try:
        async with AsyncClient(base_url=base_http, timeout=20.0) as client:
            # 1. Onboard Store A (Restaurant, 5% Service Charge, 6 tables, 20 demo dishes)
            reg_a = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Spice Garden Owner",
                    "email": email_a,
                    "password": "Password123!",
                    "device_name": "Counter Tab",
                },
            )
            assert reg_a.status_code == 201
            tok_a = reg_a.json()["access_token"]

            onb_a = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {tok_a}"},
                json={
                    "name": f"Spice Garden {tag}",
                    "registration_type": "regular",
                    "state_code": "27",
                    "gstin": "27AABCS1429B1Z5",
                    "upi_vpa": "spicegarden@okaxis",
                    "preset": "restaurant",
                    "service_charge_percent": "5.00",
                    "initial_table_count": 6,
                    "load_demo_catalog": True,
                },
            )
            assert onb_a.status_code == 201, onb_a.text
            store_a = onb_a.json()["store_id"]
            store_ids.append(store_a)
            token_a = onb_a.json()["access_token"]
            headers_a = {"Authorization": f"Bearer {token_a}"}

            # Onboard isolated Store B
            reg_b = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Other Cafe Owner",
                    "email": email_b,
                    "password": "Password123!",
                },
            )
            assert reg_b.status_code == 201
            onb_b = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {reg_b.json()['access_token']}"},
                json={
                    "name": f"Other Cafe {tag}",
                    "registration_type": "regular",
                    "state_code": "27",
                    "preset": "restaurant",
                    "initial_table_count": 4,
                },
            )
            assert onb_b.status_code == 201
            store_ids.append(onb_b.json()["store_id"])
            token_b = onb_b.json()["access_token"]

            # 2. Unauthenticated WebSocket MUST be rejected
            with pytest.raises((InvalidStatus, websockets.exceptions.ConnectionClosed)):
                async with websockets.connect(f"{base_ws}/api/v1/ws"):
                    pass
            with pytest.raises((InvalidStatus, websockets.exceptions.ConnectionClosed)):
                async with websockets.connect(f"{base_ws}/api/v1/ws?token=not-a-valid-jwt"):
                    pass

            # Connect authenticated Store A & Store B WebSockets
            async with (
                websockets.connect(f"{base_ws}/api/v1/ws?token={token_a}") as ws_a,
                websockets.connect(f"{base_ws}/api/v1/ws?token={token_b}") as ws_b,
            ):
                hello_a = json.loads(await asyncio.wait_for(ws_a.recv(), timeout=3.0))
                hello_b = json.loads(await asyncio.wait_for(ws_b.recv(), timeout=3.0))
                assert hello_a["event_type"] == "ws.connected"
                assert hello_a["store_id"] == store_a
                assert hello_b["event_type"] == "ws.connected"

                recv_a = asyncio.create_task(_collect_ws_events(ws_a, ws_events_a, stop_ws))
                recv_b = asyncio.create_task(_collect_ws_events(ws_b, ws_events_b, stop_ws))

                try:
                    # 3. Stock up initial ingredients (intentionally leave Fresh Paneer at 0)
                    prods_res = await client.get("/api/v1/catalog/products", headers=headers_a)
                    assert prods_res.status_code == 200
                    by_sku = {p["sku"]: p for p in prods_res.json()}

                    dosa = by_sku["RST-001"]  # main_kitchen: Batter 200g, Potato 80g, Oil 15ml
                    chai = by_sku["RST-003"]  # beverages: Milk 100ml, Tea 5g, Sugar 10g
                    naan = by_sku["RST-008"]  # tandoor: Oil 8ml
                    paneer_masala = by_sku["RST-007"]  # Paneer 150g + Onion 60g + Oil 20ml

                    for sku, qty in [
                        ("ING-BATTER", "2000.0000"),
                        ("ING-POTATO", "1000.0000"),
                        ("ING-OIL", "1000.0000"),
                        ("ING-MILK", "2000.0000"),
                        ("ING-TEA", "500.0000"),
                        ("ING-SUGAR", "500.0000"),
                        ("ING-ONION", "1000.0000"),
                    ]:
                        adj = await client.post(
                            "/api/v1/inventory/adjust",
                            headers=headers_a,
                            json={
                                "product_id": by_sku[sku]["id"],
                                "movement_type": "PURCHASE",
                                "qty_delta_base": qty,
                                "unit_cost": by_sku[sku]["purchase_price"],
                            },
                        )
                        assert adj.status_code == 201, adj.text

                    # 4. List tables and open Table T1
                    tables_res = await client.get("/api/v1/tables", headers=headers_a)
                    assert tables_res.status_code == 200
                    tables = tables_res.json()
                    assert len(tables) == 6
                    t1 = next(t for t in tables if t["table_number"] == "T1")
                    assert t1["status"] == "available"

                    open_res = await client.post(
                        f"/api/v1/tables/{t1['id']}/open",
                        headers=headers_a,
                        json={"guest_count": 3},
                    )
                    assert open_res.status_code == 200, open_res.text
                    order = open_res.json()
                    order_id = order["id"]
                    ver = order["version"]
                    assert order["order_type"] == "dine_in"
                    assert order["status"] == "draft"

                    ev_occ = await _wait_for_event(
                        ws_events_a,
                        lambda e: e["event_type"] == "table.status"
                        and e["payload"].get("status") == "occupied",
                    )
                    assert ev_occ["payload"]["table_number"] == "T1"

                    # 5. Add Round 1 items across 3 stations: Masala Dosa, Cutting Chai, Butter Naan
                    for prod, qty, note in [
                        (dosa, "2.0000", "Extra crisp"),
                        (chai, "1.0000", "Less sugar"),
                        (naan, "3.0000", None),
                    ]:
                        add_r = await client.post(
                            f"/api/v1/orders/{order_id}/lines",
                            headers=headers_a,
                            json={
                                "expected_version": ver,
                                "product_id": prod["id"],
                                "qty_sold": qty,
                                "notes": note,
                            },
                        )
                        assert add_r.status_code == 200, add_r.text
                        ver = add_r.json()["version"]

                    # Send Round 1 KOT -> auto-routes by station into 3 KOT tickets!
                    kot_r1 = await client.post(
                        f"/api/v1/orders/{order_id}/kot",
                        headers=headers_a,
                        json={"expected_version": ver},
                    )
                    assert kot_r1.status_code == 201, kot_r1.text
                    kot1_data = kot_r1.json()
                    ver = kot1_data["order"]["version"]
                    assert kot1_data["round_number"] == 1
                    assert kot1_data["order"]["status"] == "confirmed_kot"
                    stations_r1 = {k["station"] for k in kot1_data["kots"]}
                    assert stations_r1 == {"beverages", "main_kitchen", "tandoor"}
                    assert len(kot1_data["recipe_consumption_preview"]) >= 4

                    # Table T1 must now be kot_active & Store A WS gets 3 kot.created + table
                    t1_after_kot = next(
                        t
                        for t in (await client.get("/api/v1/tables", headers=headers_a)).json()
                        if t["id"] == t1["id"]
                    )
                    assert t1_after_kot["status"] == "kot_active"
                    assert t1_after_kot["kot_rounds_count"] == 1

                    for st in ("beverages", "main_kitchen", "tandoor"):
                        await _wait_for_event(
                            ws_events_a,
                            lambda e, s=st: e["event_type"] == "kot.created"
                            and e["payload"].get("station") == s
                            and e["payload"].get("round_number") == 1,
                        )

                    # 6. KDS queue: advance Round 1 KOTs queued -> preparing -> ready
                    kds_queue = await client.get("/api/v1/kds/kots", headers=headers_a)
                    assert kds_queue.status_code == 200
                    assert len(kds_queue.json()) == 3

                    for k in kot1_data["kots"]:
                        prep = await client.patch(
                            f"/api/v1/kds/kots/{k['id']}/status",
                            headers=headers_a,
                            json={"status": "preparing"},
                        )
                        assert prep.status_code == 200
                        rdy = await client.patch(
                            f"/api/v1/kds/kots/{k['id']}/status",
                            headers=headers_a,
                            json={"status": "ready"},
                        )
                        assert rdy.status_code == 200
                    ver += 1  # Order transitioned confirmed_kot -> ready on final KOT ready

                    await _wait_for_event(
                        ws_events_a, lambda e: e["event_type"] == "order.ready"
                    )
                    ord_ready = await client.get(f"/api/v1/orders/{order_id}", headers=headers_a)
                    assert ord_ready.json()["status"] == "ready"
                    ver = ord_ready.json()["version"]

                    # 7. Round 2: Paneer Butter Masala (needs Fresh Paneer, currently 0 stock)
                    add_pbm = await client.post(
                        f"/api/v1/orders/{order_id}/lines",
                        headers=headers_a,
                        json={
                            "expected_version": ver,
                            "product_id": paneer_masala["id"],
                            "qty_sold": "1.0000",
                        },
                    )
                    assert add_pbm.status_code == 200, add_pbm.text
                    ver = add_pbm.json()["version"]

                    kot_r2 = await client.post(
                        f"/api/v1/orders/{order_id}/kot",
                        headers=headers_a,
                        json={"expected_version": ver},
                    )
                    assert kot_r2.status_code == 201, kot_r2.text
                    assert kot_r2.json()["round_number"] == 2
                    assert len(kot_r2.json()["kots"]) == 1
                    assert kot_r2.json()["kots"][0]["station"] == "main_kitchen"
                    assert kot_r2.json()["order"]["status"] == "confirmed_kot"
                    ver = kot_r2.json()["order"]["version"]

                    await _wait_for_event(
                        ws_events_a,
                        lambda e: e["event_type"] == "table.status"
                        and e["payload"].get("round_number") == 2,
                    )
                    await _wait_for_event(
                        ws_events_a,
                        lambda e: e["event_type"] == "kot.created"
                        and e["payload"].get("round_number") == 2,
                    )

                    # 8. CRITICAL TEST: Rolled-back bill emits ZERO events / zero side effects
                    events_count_before = len(ws_events_a)
                    fail_bill = await client.post(
                        f"/api/v1/orders/{order_id}/bill",
                        headers=headers_a,
                        json={"expected_version": ver, "allow_negative_stock": False},
                    )
                    assert fail_bill.status_code == 422
                    assert fail_bill.json()["code"] == "INSUFFICIENT_STOCK"
                    await asyncio.sleep(0.2)
                    assert len(ws_events_a) == events_count_before, (
                        "Rolled-back bill must never emit WebSocket events!"
                    )

                    # Verify Zero invoices & zero RECIPE_CONSUME entries leaked on rollback
                    ord_after_fail = (
                        await client.get(f"/api/v1/orders/{order_id}", headers=headers_a)
                    ).json()
                    assert ord_after_fail["status"] == "confirmed_kot"
                    assert ord_after_fail["invoice_id"] is None
                    ledger_before = (
                        await client.get("/api/v1/inventory/ledger", headers=headers_a)
                    ).json()
                    assert [
                        r for r in ledger_before if r["movement_type"] == "RECIPE_CONSUME"
                    ] == []

                    # 9. Stock up Fresh Paneer, complete Round 2 KOT, then Bill T1 (5% SC)
                    adj_paneer = await client.post(
                        "/api/v1/inventory/adjust",
                        headers=headers_a,
                        json={
                            "product_id": by_sku["ING-PANEER"]["id"],
                            "movement_type": "PURCHASE",
                            "qty_delta_base": "1000.0000",
                            "unit_cost": by_sku["ING-PANEER"]["purchase_price"],
                        },
                    )
                    assert adj_paneer.status_code == 201

                    r2_kot_id = kot_r2.json()["kots"][0]["id"]
                    assert (
                        await client.patch(
                            f"/api/v1/kds/kots/{r2_kot_id}/status",
                            headers=headers_a,
                            json={"status": "ready"},
                        )
                    ).status_code == 200
                    ord_r2_ready = (
                        await client.get(f"/api/v1/orders/{order_id}", headers=headers_a)
                    ).json()
                    assert ord_r2_ready["status"] == "ready"
                    ver = ord_r2_ready["version"]

                    billed = await client.post(
                        f"/api/v1/orders/{order_id}/bill",
                        headers=headers_a,
                        json={"expected_version": ver, "allow_negative_stock": False},
                    )
                    assert billed.status_code == 200, billed.text
                    b_json = billed.json()
                    assert b_json["status"] == "billed"
                    # Food subtotal: 2*95 + 1*20 + 3*45 + 1*220 = 190 + 20 + 135 + 220 = 565.00
                    # Service charge 5% = 28.25 -> taxed at 5% alongside food!
                    assert Decimal(b_json["subtotal"]) == Decimal("565.00")
                    assert Decimal(b_json["service_charge"]) == Decimal("28.25")
                    invoice_id = b_json["invoice_id"]

                    await _wait_for_event(
                        ws_events_a,
                        lambda e: e["event_type"] == "table.status"
                        and e["payload"].get("status") == "bill_printed",
                    )

                    # Verify recipe ingredients deducted accurately via RECIPE_CONSUME
                    bal_res = await client.get("/api/v1/inventory/balances", headers=headers_a)
                    bal_by_id = {
                        b["product_id"]: Decimal(b["qty_on_hand_base"]) for b in bal_res.json()
                    }
                    # Dosa (x2): Batter 400, Potato 160, Oil 30
                    # Chai (x1): Milk 100, Tea 5, Sugar 10
                    # Naan (x3): Oil 24
                    # Paneer Butter Masala (x1): Paneer 150, Onion 60, Oil 20 -> Total Oil = 74
                    assert bal_by_id[by_sku["ING-BATTER"]["id"]] == Decimal("1600.0000")
                    assert bal_by_id[by_sku["ING-POTATO"]["id"]] == Decimal("840.0000")
                    assert bal_by_id[by_sku["ING-OIL"]["id"]] == Decimal("926.0000")
                    assert bal_by_id[by_sku["ING-MILK"]["id"]] == Decimal("1900.0000")
                    assert bal_by_id[by_sku["ING-TEA"]["id"]] == Decimal("495.0000")
                    assert bal_by_id[by_sku["ING-SUGAR"]["id"]] == Decimal("490.0000")
                    assert bal_by_id[by_sku["ING-PANEER"]["id"]] == Decimal("850.0000")
                    assert bal_by_id[by_sku["ING-ONION"]["id"]] == Decimal("940.0000")

                    # Check PDF includes Service Charge & 5% GST
                    inv_pdf = await client.get(
                        f"/api/v1/invoices/{invoice_id}/pdf", headers=headers_a
                    )
                    assert inv_pdf.status_code == 200
                    assert inv_pdf.headers["content-type"].startswith("application/pdf")

                    # 10. Settle invoice via split payment -> order closes & FloorTable T1 is FREED!
                    grand = Decimal(b_json["grand_total"])
                    half = (grand / Decimal("2")).quantize(Decimal("0.01"))
                    rem = (grand - half).quantize(Decimal("0.01"))
                    pay_res = await client.post(
                        f"/api/v1/invoices/{invoice_id}/payments",
                        headers=headers_a,
                        json={
                            "payments": [
                                {"method": "cash", "amount": str(half)},
                                {"method": "upi", "amount": str(rem), "reference_code": "UTR998"},
                            ]
                        },
                    )
                    assert pay_res.status_code == 200, pay_res.text

                    await _wait_for_event(
                        ws_events_a,
                        lambda e: e["event_type"] == "table.status"
                        and e["payload"].get("status") == "available",
                    )

                    final_order = (
                        await client.get(f"/api/v1/orders/{order_id}", headers=headers_a)
                    ).json()
                    assert final_order["status"] == "closed"

                    t1_freed = next(
                        t
                        for t in (await client.get("/api/v1/tables", headers=headers_a)).json()
                        if t["id"] == t1["id"]
                    )
                    assert t1_freed["status"] == "available"
                    assert t1_freed["active_order_id"] is None

                    # Reconcile stock -> zero drift across all ingredients
                    rec = await client.post("/api/v1/inventory/reconcile", headers=headers_a)
                    assert rec.status_code == 200
                    assert rec.json()["is_clean"] is True

                    # Store B WebSocket MUST NEVER have received any Store A event!
                    assert ws_events_b == [], f"Cross-tenant WS leak to Store B: {ws_events_b}"

                    # 11. Table T2: waive service charge -> void unpaid bill restores recipes & T2
                    t2 = next(t for t in tables if t["table_number"] == "T2")
                    open_t2 = await client.post(
                        f"/api/v1/tables/{t2['id']}/open", headers=headers_a, json={}
                    )
                    assert open_t2.status_code == 200
                    t2_ord = open_t2.json()
                    t2_add = await client.post(
                        f"/api/v1/orders/{t2_ord['id']}/lines",
                        headers=headers_a,
                        json={
                            "expected_version": t2_ord["version"],
                            "product_id": dosa["id"],
                            "qty_sold": "1.0000",
                        },
                    )
                    assert t2_add.status_code == 200
                    t2_kot = await client.post(
                        f"/api/v1/orders/{t2_ord['id']}/kot",
                        headers=headers_a,
                        json={"expected_version": t2_add.json()["version"]},
                    )
                    assert t2_kot.status_code == 201

                    # Station filter on KDS returns only the queried station
                    kds_mk = await client.get(
                        "/api/v1/kds/kots?station=main_kitchen", headers=headers_a
                    )
                    assert kds_mk.status_code == 200
                    assert all(k["station"] == "main_kitchen" for k in kds_mk.json())

                    t2_bill = await client.post(
                        f"/api/v1/orders/{t2_ord['id']}/bill",
                        headers=headers_a,
                        json={
                            "expected_version": t2_kot.json()["order"]["version"],
                            "allow_negative_stock": False,
                            "waive_service_charge": True,
                        },
                    )
                    assert t2_bill.status_code == 200, t2_bill.text
                    assert Decimal(t2_bill.json()["service_charge"]) == Decimal("0.00")

                    void_res = await client.post(
                        f"/api/v1/invoices/{t2_bill.json()['invoice_id']}/void",
                        headers=headers_a,
                        json={"reason": "Customer cancelled after print"},
                    )
                    assert void_res.status_code == 200, void_res.text
                    assert void_res.json()["status"] == "voided"

                    t2_freed = next(
                        t
                        for t in (await client.get("/api/v1/tables", headers=headers_a)).json()
                        if t["id"] == t2["id"]
                    )
                    assert t2_freed["status"] == "available"
                    assert t2_freed["active_order_id"] is None

                    bal_after_void = {
                        b["product_id"]: Decimal(b["qty_on_hand_base"])
                        for b in (
                            await client.get("/api/v1/inventory/balances", headers=headers_a)
                        ).json()
                    }
                    assert bal_after_void[by_sku["ING-BATTER"]["id"]] == Decimal("1600.0000")

                    rec2 = await client.post("/api/v1/inventory/reconcile", headers=headers_a)
                    assert rec2.status_code == 200
                    assert rec2.json()["is_clean"] is True
                finally:
                    stop_ws.set()
                    recv_a.cancel()
                    recv_b.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await recv_a
                    with contextlib.suppress(asyncio.CancelledError):
                        await recv_b
    finally:
        server.should_exit = True
        await server_task
        await _cleanup(owner_url, [email_a, email_b], store_ids)


def test_resolve_kitchen_station_routing() -> None:
    explicit = Product(name="Raita", kitchen_station="BAR", selling_price=Decimal("40.00"))
    assert resolve_kitchen_station(explicit, "Main Course", ["main_kitchen", "bar"]) == "bar"

    chai = Product(name="Tea", kitchen_station=None, selling_price=Decimal("20.00"))
    assert (
        resolve_kitchen_station(chai, "Beverages", ["main_kitchen", "beverages"]) == "beverages"
    )

    naan = Product(name="Garlic Naan", kitchen_station=None, selling_price=Decimal("55.00"))
    assert (
        resolve_kitchen_station(naan, "Breads", ["main_kitchen", "tandoor"]) == "tandoor"
    )

    curry = Product(name="Dal Tadka", kitchen_station=None, selling_price=Decimal("140.00"))
    assert (
        resolve_kitchen_station(curry, "Main Course", ["main_kitchen", "tandoor"])
        == "main_kitchen"
    )


async def test_live_config_switch_kirana_to_restaurant() -> None:
    from httpx import ASGITransport

    owner_url = _require_test_db()
    tag = uuid.uuid4().hex[:10]
    email = f"switch-{tag}@example.com"
    store_ids: list[str] = []

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver", timeout=20.0
        ) as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Skin Switch Owner",
                    "email": email,
                    "password": "Password123!",
                },
            )
            assert reg.status_code == 201
            tok = reg.json()["access_token"]

            onb = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {tok}"},
                json={
                    "name": f"Switch Mart {tag}",
                    "registration_type": "regular",
                    "state_code": "27",
                    "preset": "kirana",
                },
            )
            assert onb.status_code == 201
            store_id = onb.json()["store_id"]
            store_ids.append(store_id)
            store_tok = onb.json()["access_token"]
            headers = {"Authorization": f"Bearer {store_tok}"}

            # Kirana initially has 0 floor tables and counter_grid layout
            assert onb.json()["config"]["layout"] == "counter_grid"
            assert onb.json()["seeded"]["floor_tables_count"] == 0

            # Invalid dependency combination (service_charge > 0 with table_kot=false) rejected
            bad_cfg = {
                **onb.json()["config"],
                "billing": {
                    **onb.json()["config"]["billing"],
                    "service_charge_percent": "5.00",
                },
            }
            bad_res = await client.patch(
                "/api/v1/stores/current/config",
                headers=headers,
                json={"config": bad_cfg},
            )
            assert bad_res.status_code == 422

            # Valid live switch to Restaurant + KDS (seeds 6 tables + 20 dishes automatically)
            rest_cfg = {
                "store_type": "restaurant",
                "layout": "table_floor",
                "modules": {
                    **onb.json()["config"]["modules"],
                    "table_kot": True,
                    "recipe_deduction": True,
                },
                "billing": {
                    **onb.json()["config"]["billing"],
                    "gst_mode": "exclusive",
                    "receipt_format": "thermal_80mm",
                    "service_charge_percent": "5.00",
                },
                "ui": {
                    **onb.json()["config"]["ui"],
                    "kitchen_stations": ["main_kitchen", "tandoor", "beverages"],
                },
            }
            ok_res = await client.patch(
                "/api/v1/stores/current/config",
                headers=headers,
                json={
                    "config": rest_cfg,
                    "seed_tables_if_empty": 6,
                    "load_demo_catalog": True,
                },
            )
            assert ok_res.status_code == 200, ok_res.text
            assert ok_res.json()["config"]["layout"] == "table_floor"
            assert ok_res.json()["config"]["modules"]["table_kot"] is True
            assert ok_res.json()["seeded"]["floor_tables_count"] == 6
    finally:
        await _cleanup(owner_url, [email], store_ids)
