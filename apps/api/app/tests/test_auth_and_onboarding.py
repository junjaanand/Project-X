"""End-to-end Day 2 tests: Auth, refresh rotation, onboarding presets, RBAC, and PIN hardening."""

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


async def _cleanup_users_and_stores(
    owner_url: str, emails: list[str], store_ids: list[str]
) -> None:
    await dispose_engine()
    engine = create_engine_from_url(owner_url)
    try:
        async with engine.begin() as conn:
            for sid in store_ids:
                await conn.execute(
                    text("DELETE FROM stores WHERE id = :sid"), {"sid": uuid.UUID(sid)}
                )
            for em in emails:
                await conn.execute(text("DELETE FROM users WHERE email = :em"), {"em": em})
    finally:
        await engine.dispose()


async def test_register_onboard_refresh_rotation_and_rbac() -> None:
    owner_url = _require_test_db()
    tag = uuid.uuid4().hex[:10]
    owner_email = f"owner-{tag}@example.com"
    cashier_email = f"cashier-{tag}@example.com"
    created_stores: list[str] = []

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Register new owner -> sets HttpOnly refresh cookie
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Test Owner",
                    "email": owner_email,
                    "password": "StrongPassword123!",
                },
            )
            assert reg.status_code == 201, reg.text
            reg_data = reg.json()
            assert "px_refresh_token" in reg.cookies
            first_refresh_cookie = reg.cookies["px_refresh_token"]
            owner_token = reg_data["access_token"]

            # 2. Invalid module dependency check (table_kot + hostel_wallet conflict)
            bad_onboard = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {owner_token}"},
                json={
                    "name": "Bad Conflict Store",
                    "preset": "restaurant",
                    "modules": {"table_kot": True, "hostel_wallet": True},
                },
            )
            assert bad_onboard.status_code == 422

            # 3. Onboard Restaurant -> auto-seeds units, GST 2.0, counters, tables
            onboard_res = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {owner_token}"},
                json={
                    "name": f"Spice Garden {tag}",
                    "registration_type": "regular",
                    "state_code": "27",
                    "preset": "restaurant",
                    "initial_table_count": 6,
                    "owner_pin": "1122",
                },
            )
            assert onboard_res.status_code == 201, onboard_res.text
            ob = onboard_res.json()
            store_id = ob["store_id"]
            created_stores.append(store_id)
            assert ob["config"]["layout"] == "table_floor"
            assert ob["seeded"]["units_count"] == 8
            assert ob["seeded"]["tax_slabs_count"] == 4
            assert ob["seeded"]["invoice_counters_count"] == 2
            assert ob["seeded"]["floor_tables_count"] == 6
            assert ob["seeded"]["primary_doc_type"] == "tax_invoice"

            store_token = ob["access_token"]
            device_id = ob["device_id"]

            # 4. Read current store details
            curr = await client.get(
                "/api/v1/stores/current",
                headers={"Authorization": f"Bearer {store_token}"},
            )
            assert curr.status_code == 200
            assert curr.json()["store_id"] == store_id

            # 5. Add cashier staff with PIN 4321
            add_staff = await client.post(
                "/api/v1/stores/staff",
                headers={"Authorization": f"Bearer {store_token}"},
                json={
                    "full_name": "Ramesh Cashier",
                    "email": cashier_email,
                    "password": "CashierPassword123!",
                    "role": "cashier",
                    "pin": "4321",
                },
            )
            assert add_staff.status_code == 201, add_staff.text
            cashier_membership_id = add_staff.json()["membership_id"]

            # 6. PIN switch fails with unregistered device
            bad_dev = await client.post(
                "/api/v1/auth/pin-switch",
                headers={"Authorization": f"Bearer {store_token}"},
                json={
                    "membership_id": cashier_membership_id,
                    "pin": "4321",
                    "device_id": str(uuid.uuid4()),
                },
            )
            assert bad_dev.status_code == 403

            # 7. PIN brute-force lockout after 5 wrong attempts
            for attempt in range(4):
                wrong = await client.post(
                    "/api/v1/auth/pin-switch",
                    headers={"Authorization": f"Bearer {store_token}"},
                    json={"membership_id": cashier_membership_id, "pin": "0000"},
                )
                assert wrong.status_code == 401, f"Attempt {attempt + 1}: {wrong.text}"

            fifth = await client.post(
                "/api/v1/auth/pin-switch",
                headers={"Authorization": f"Bearer {store_token}"},
                json={"membership_id": cashier_membership_id, "pin": "0000"},
            )
            assert fifth.status_code == 423
            assert "Retry-After" in fifth.headers

            # Locked even when supplying the real PIN
            locked_even_valid = await client.post(
                "/api/v1/auth/pin-switch",
                headers={"Authorization": f"Bearer {store_token}"},
                json={"membership_id": cashier_membership_id, "pin": "4321"},
            )
            assert locked_even_valid.status_code == 423

            # 8. Owner resets cashier PIN -> clears lockout -> valid PIN switch succeeds
            reset_pin = await client.post(
                "/api/v1/auth/staff-pin",
                headers={"Authorization": f"Bearer {store_token}"},
                json={"membership_id": cashier_membership_id, "pin": "5678"},
            )
            assert reset_pin.status_code == 200

            switched = await client.post(
                "/api/v1/auth/pin-switch",
                headers={"Authorization": f"Bearer {store_token}"},
                json={
                    "membership_id": cashier_membership_id,
                    "pin": "5678",
                    "device_id": device_id,
                },
            )
            assert switched.status_code == 200, switched.text
            cashier_token = switched.json()["access_token"]
            assert switched.json()["active_role"] == "cashier"

            # 9. RBAC guard blocks cashier from owner/manager-only endpoints
            forbidden = await client.get(
                "/api/v1/stores/staff",
                headers={"Authorization": f"Bearer {cashier_token}"},
            )
            assert forbidden.status_code == 403

            # 10. Refresh token rotation & replay reuse detection
            refreshed = await client.post("/api/v1/auth/refresh")
            assert refreshed.status_code == 200
            rotated_cookie = refreshed.cookies["px_refresh_token"]
            assert rotated_cookie != first_refresh_cookie

            # Replay old revoked cookie -> triggers reuse detection (401)
            replayed = await client.post(
                "/api/v1/auth/refresh",
                cookies={"px_refresh_token": first_refresh_cookie},
            )
            assert replayed.status_code == 401

            # Subsequent attempt with rotated cookie also fails because reuse revoked family
            after_reuse = await client.post(
                "/api/v1/auth/refresh",
                cookies={"px_refresh_token": rotated_cookie},
            )
            assert after_reuse.status_code == 401
    finally:
        await _cleanup_users_and_stores(owner_url, [owner_email, cashier_email], created_stores)


async def test_login_rate_limiting_and_composition_bill_of_supply() -> None:
    owner_url = _require_test_db()
    tag = uuid.uuid4().hex[:10]
    email = f"kirana-{tag}@example.com"
    created_stores: list[str] = []

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={"full_name": "Kirana Owner", "email": email, "password": "Password123!"},
            )
            assert reg.status_code == 201
            token = reg.json()["access_token"]

            onboard = await client.post(
                "/api/v1/stores/onboard",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "name": f"Apna Kirana {tag}",
                    "registration_type": "composition",
                    "preset": "kirana",
                },
            )
            assert onboard.status_code == 201
            ob = onboard.json()
            created_stores.append(ob["store_id"])
            assert ob["config"]["layout"] == "counter_grid"
            assert ob["seeded"]["primary_doc_type"] == "bill_of_supply"
            assert ob["seeded"]["floor_tables_count"] == 0

            # Login rate limiter triggers 429 after exceeding max attempts
            settings = get_settings()
            for _ in range(settings.login_rate_limit_max):
                resp = await client.post(
                    "/api/v1/auth/login",
                    json={"identifier": email, "password": "wrong-password"},
                )
                assert resp.status_code == 401

            blocked = await client.post(
                "/api/v1/auth/login",
                json={"identifier": email, "password": "Password123!"},
            )
            assert blocked.status_code == 429
            assert "Retry-After" in blocked.headers
    finally:
        await _cleanup_users_and_stores(owner_url, [email], created_stores)
