"""Day 5 tests: atomic stock_ledger + orders, optimistic locks, hooks, outbox, 50x concurrency."""

import asyncio
import uuid
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import create_engine_from_url, dispose_engine
from app.core.rate_limit import rate_limiter
from app.engine.hooks import HookBus, HookContext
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


async def test_hook_priority_ordering() -> None:
    bus = HookBus()
    order_log: list[str] = []

    async def h_late(_ctx: HookContext) -> None:
        order_log.append("late_90")

    async def h_early(_ctx: HookContext) -> None:
        order_log.append("early_10")

    async def h_mid(_ctx: HookContext) -> None:
        order_log.append("mid_20")

    bus.register("before_bill", priority=90, name="late", fn=h_late)
    bus.register("before_bill", priority=10, name="early", fn=h_early)
    bus.register("before_bill", priority=20, name="mid", fn=h_mid)

    assert bus.list_hooks("before_bill") == ["early", "mid", "late"]


async def test_orders_snapshots_optimistic_lock_rollback_outbox_and_50_parallel_checkouts() -> None:
    owner_url = _require_test_db()
    tag = uuid.uuid4().hex[:10]
    email = f"pos-{tag}@example.com"
    store_ids: list[str] = []

    dispatched_events: list[tuple[str, dict]] = []

    async def _capture_event(ev) -> None:
        dispatched_events.append((ev.event_type, ev.payload))

    outbox_dispatcher.subscribe("*", _capture_event)

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={"full_name": "POS Tester", "email": email, "password": "Password123!"},
            )
            assert reg.status_code == 201
            user_token = reg.json()["access_token"]

            ob = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {user_token}"},
                json={
                    "name": f"Atomic Kirana {tag}",
                    "preset": "kirana",
                    "load_demo_catalog": True,
                },
            )
            assert ob.status_code == 201, ob.text
            token = ob.json()["access_token"]
            store_ids.append(ob.json()["store_id"])
            headers = {"Authorization": f"Bearer {token}"}

            prods = (await client.get("/api/v1/catalog/products", headers=headers)).json()
            toor_dal = next(p for p in prods if p["sku"] == "KIR-004")  # g base, kg sale, 0%
            parle_g = next(p for p in prods if p["sku"] == "KIR-009")  # pcs, 10.00 MRP, 5%
            maggi = next(p for p in prods if p["sku"] == "KIR-010")  # pcs, 14.00 MRP, 5%

            # Stock-in 5000g Toor Dal, 100 Parle-G, and 5 Maggi
            for prod_id, qty, cost in [
                (toor_dal["id"], "5000.0000", "0.14"),
                (parle_g["id"], "100.0000", "8.20"),
                (maggi["id"], "5.0000", "12.00"),
            ]:
                adj = await client.post(
                    "/api/v1/inventory/adjust",
                    headers=headers,
                    json={
                        "product_id": prod_id,
                        "movement_type": "PURCHASE",
                        "qty_delta_base": qty,
                        "unit_cost": cost,
                        "notes": "Opening stock",
                    },
                )
                assert adj.status_code == 201, adj.text

            # 1. Draft order + unit splitting (0.2500 kg -> 250g) + optimistic version lock
            draft = await client.post(
                "/api/v1/orders",
                headers=headers,
                json={"order_type": "counter"},
            )
            assert draft.status_code == 201
            order_id = draft.json()["id"]
            assert draft.json()["version"] == 1

            added = await client.post(
                f"/api/v1/orders/{order_id}/lines",
                headers=headers,
                json={"expected_version": 1, "product_id": toor_dal["id"], "qty_sold": "0.2500"},
            )
            assert added.status_code == 200, added.text
            assert added.json()["version"] == 2
            assert Decimal(added.json()["lines"][0]["qty_base"]) == Decimal("250.0000")
            assert added.json()["lines"][0]["hsn_sac_code"] == "0713"
            assert added.json()["lines"][0]["unit_code"] == "kg"

            # Stale expected_version=1 MUST return 409 VERSION_CONFLICT
            stale = await client.post(
                f"/api/v1/orders/{order_id}/lines",
                headers=headers,
                json={"expected_version": 1, "product_id": toor_dal["id"], "qty_sold": "0.2500"},
            )
            assert stale.status_code == 409
            assert stale.json()["code"] == "VERSION_CONFLICT"

            # Edit catalog product name/HSN AFTER line added -> frozen snapshot stays unchanged
            patch_prod = await client.patch(
                f"/api/v1/catalog/products/{toor_dal['id']}",
                headers=headers,
                json={"name": "Toor Dal Renamed", "hsn_sac_code": "9999"},
            )
            assert patch_prod.status_code == 200

            billed = await client.post(
                f"/api/v1/orders/{order_id}/bill",
                headers=headers,
                json={"expected_version": 2},
            )
            assert billed.status_code == 200, billed.text
            assert billed.json()["status"] == "billed"
            assert billed.json()["lines"][0]["product_name"] == "Toor Dal Loose"
            assert billed.json()["lines"][0]["hsn_sac_code"] == "0713"
            assert any(ev[0] == "order.billed" for ev in dispatched_events)

            # 2. Failed checkout (insufficient stock) rolls back order + emits ZERO outbox events
            events_before = len(dispatched_events)
            fail_co = await client.post(
                "/api/v1/orders/checkout",
                headers=headers,
                json={
                    "allow_negative_stock": False,
                    "lines": [{"product_id": toor_dal["id"], "qty_sold": "999.0000"}],
                },
            )
            assert fail_co.status_code == 422
            assert fail_co.json()["code"] == "INSUFFICIENT_STOCK"
            assert len(dispatched_events) == events_before

            # 3. Idempotent checkout replay does NOT double-deduct stock
            idem_key = f"off-dev1-{tag}"
            co1 = await client.post(
                "/api/v1/orders/checkout",
                headers=headers,
                json={
                    "idempotency_key": idem_key,
                    "lines": [{"product_id": parle_g["id"], "qty_sold": "10.0000"}],
                },
            )
            assert co1.status_code == 201
            assert co1.json()["idempotent_replay"] is False
            co2 = await client.post(
                "/api/v1/orders/checkout",
                headers=headers,
                json={
                    "idempotency_key": idem_key,
                    "lines": [{"product_id": parle_g["id"], "qty_sold": "10.0000"}],
                },
            )
            assert co2.status_code == 201
            assert co2.json()["idempotent_replay"] is True
            assert co2.json()["id"] == co1.json()["id"]

            # 4. Negative stock policy flag (allow_negative_stock=True) emits NEGATIVE_STOCK event
            neg_co = await client.post(
                "/api/v1/orders/checkout",
                headers=headers,
                json={
                    "allow_negative_stock": True,
                    "lines": [{"product_id": toor_dal["id"], "qty_sold": "10.0000"}],
                },
            )
            assert neg_co.status_code == 201
            assert any(ev[0] == "NEGATIVE_STOCK" for ev in dispatched_events)

            # 5. Concurrency test: 50 parallel checkouts on Parle-G (currently 90 left -> 40 left)
            async def _buy_one_parle(idx: int):
                return await client.post(
                    "/api/v1/orders/checkout",
                    headers=headers,
                    json={
                        "idempotency_key": f"par-50-{idx}-{tag}",
                        "allow_negative_stock": False,
                        "lines": [{"product_id": parle_g["id"], "qty_sold": "1.0000"}],
                    },
                )

            results_50 = await asyncio.gather(*(_buy_one_parle(i) for i in range(50)))
            statuses_50 = [r.status_code for r in results_50]
            assert all(s == 201 for s in statuses_50), f"Unexpected statuses: {statuses_50}"
            order_ids_50 = {r.json()["id"] for r in results_50}
            assert len(order_ids_50) == 50

            # 6. Oversell concurrency test: 12 parallel checkouts on Maggi (5 left -> 5 win, 7 veto)
            async def _buy_one_maggi(idx: int):
                return await client.post(
                    "/api/v1/orders/checkout",
                    headers=headers,
                    json={
                        "idempotency_key": f"maggi-12-{idx}-{tag}",
                        "allow_negative_stock": False,
                        "lines": [{"product_id": maggi["id"], "qty_sold": "1.0000"}],
                    },
                )

            results_12 = await asyncio.gather(*(_buy_one_maggi(i) for i in range(12)))
            wins = [r for r in results_12 if r.status_code == 201]
            vetoes = [r for r in results_12 if r.status_code == 422]
            assert len(wins) == 5
            assert len(vetoes) == 7

            # Verify exact final stock balances + zero drift via reconcile_stock
            bals = (await client.get("/api/v1/inventory/balances", headers=headers)).json()
            bal_map = {b["product_id"]: Decimal(b["qty_on_hand_base"]) for b in bals}
            assert bal_map[parle_g["id"]] == Decimal("40.0000")
            assert bal_map[maggi["id"]] == Decimal("0.0000")
            assert bal_map[toor_dal["id"]] == Decimal("-5250.0000")

            # 7. Hold & Discard draft order leaves stock untouched
            held = await client.post(
                "/api/v1/orders",
                headers=headers,
                json={"order_type": "counter"},
            )
            assert held.status_code == 201
            discarded = await client.post(
                f"/api/v1/orders/{held.json()['id']}/discard",
                headers=headers,
            )
            assert discarded.status_code == 200
            assert discarded.json()["status"] == "voided"

            rec = await client.post("/api/v1/inventory/reconcile", headers=headers)
            assert rec.status_code == 200
            rec_body = rec.json()
            assert rec_body["is_clean"] is True
            assert rec_body["balance_drifts"] == []
            assert rec_body["batch_drifts"] == []
    finally:
        await _cleanup(owner_url, email, store_ids)
