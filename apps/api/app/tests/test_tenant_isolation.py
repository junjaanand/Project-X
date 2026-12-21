"""Cross-tenant PostgreSQL FORCE RLS leak tests covering all Day 1–11 tenant tables (32 tables)."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import create_engine_from_url, tenant_transaction

TENANT_TABLES = (
    "stores",
    "store_memberships",
    "store_configs",
    "devices",
    "audit_logs",
    "units",
    "tax_slabs",
    "invoice_counters",
    "floor_tables",
    "categories",
    "products",
    "unit_conversions",
    "recipes",
    "recipe_items",
    "batches",
    "stock_ledger",
    "stock_balances",
    "orders",
    "order_lines",
    "outbox_events",
    "invoices",
    "payments",
    "credit_notes",
    "credit_note_lines",
    "invoice_blocks",
    "kots",
    "kot_items",
    "customers",
    "suppliers",
    "purchases",
    "purchase_lines",
    "credit_ledger",
)


def _require_test_urls() -> tuple[str, str]:
    settings = get_settings()
    owner_url = settings.get_test_owner_database_url()
    runtime_url = settings.get_test_runtime_database_url()
    if not owner_url or not runtime_url:
        pytest.skip(
            "TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL not configured yet in apps/api/.env"
        )
    return owner_url, runtime_url


async def test_cross_tenant_rls_isolates_every_tenant_table() -> None:
    owner_url, runtime_url = _require_test_urls()
    owner_engine = create_engine_from_url(owner_url)
    app_engine = create_engine_from_url(runtime_url)
    owner_factory = async_sessionmaker(owner_engine, expire_on_commit=False)
    app_factory = async_sessionmaker(app_engine, expire_on_commit=False)

    user_a, user_b = uuid.uuid4(), uuid.uuid4()
    store_a, store_b = uuid.uuid4(), uuid.uuid4()
    device_a, device_b = uuid.uuid4(), uuid.uuid4()
    audit_a, audit_b = uuid.uuid4(), uuid.uuid4()
    unit_a_pcs, unit_b_pcs = uuid.uuid4(), uuid.uuid4()
    unit_a_g, unit_b_g = uuid.uuid4(), uuid.uuid4()
    slab_a, slab_b = uuid.uuid4(), uuid.uuid4()
    counter_a, counter_b = uuid.uuid4(), uuid.uuid4()
    table_a, table_b = uuid.uuid4(), uuid.uuid4()
    cat_a, cat_b = uuid.uuid4(), uuid.uuid4()
    ing_a, ing_b = uuid.uuid4(), uuid.uuid4()
    dish_a, dish_b = uuid.uuid4(), uuid.uuid4()
    conv_a, conv_b = uuid.uuid4(), uuid.uuid4()
    recipe_a, recipe_b = uuid.uuid4(), uuid.uuid4()
    ritem_a, ritem_b = uuid.uuid4(), uuid.uuid4()
    batch_a, batch_b = uuid.uuid4(), uuid.uuid4()
    ledger_a, ledger_b = uuid.uuid4(), uuid.uuid4()
    order_a, order_b = uuid.uuid4(), uuid.uuid4()
    oline_a, oline_b = uuid.uuid4(), uuid.uuid4()
    outbox_a, outbox_b = uuid.uuid4(), uuid.uuid4()
    inv_a, inv_b = uuid.uuid4(), uuid.uuid4()
    pay_a, pay_b = uuid.uuid4(), uuid.uuid4()
    cn_a, cn_b = uuid.uuid4(), uuid.uuid4()
    cnl_a, cnl_b = uuid.uuid4(), uuid.uuid4()
    blk_a, blk_b = uuid.uuid4(), uuid.uuid4()
    kot_a, kot_b = uuid.uuid4(), uuid.uuid4()
    kitem_a, kitem_b = uuid.uuid4(), uuid.uuid4()
    cust_a, cust_b = uuid.uuid4(), uuid.uuid4()
    sup_a, sup_b = uuid.uuid4(), uuid.uuid4()
    pur_a, pur_b = uuid.uuid4(), uuid.uuid4()
    pline_a, pline_b = uuid.uuid4(), uuid.uuid4()
    cred_a, cred_b = uuid.uuid4(), uuid.uuid4()

    try:
        # 1. Verify runtime role is non-owner / NOBYPASSRLS and hsn_rate_master is read-only
        async with app_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT current_user, "
                        "(SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user)"
                    )
                )
            ).one()
            assert row[1] is False, f"Runtime DB role {row[0]} must have rolbypassrls=false!"
            hsn_cnt = (
                await session.execute(text("SELECT count(*) FROM hsn_rate_master"))
            ).scalar_one()
            assert hsn_cnt >= 40

        with pytest.raises(DBAPIError):
            async with app_factory() as session:
                async with session.begin():
                    await session.execute(
                        text(
                            "INSERT INTO hsn_rate_master "
                            "(hsn_code, description, rate_percent, effective_from) "
                            "VALUES ('999999', 'Hack', 0.00, '2025-09-22')"
                        )
                    )

        # 2. Seed two isolated tenants across all 20 tenant tables
        async with owner_factory() as session:
            async with session.begin():
                await session.execute(
                    text(
                        "INSERT INTO users (id, full_name, email, password_hash) VALUES "
                        "(:ua, 'Owner A', :ea, 'hash_a'), (:ub, 'Owner B', :eb, 'hash_b')"
                    ),
                    {
                        "ua": user_a,
                        "ub": user_b,
                        "ea": f"a-{user_a}@example.com",
                        "eb": f"b-{user_b}@example.com",
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO stores (id, name, registration_type, owner_id) VALUES "
                        "(:sa, 'Kirana A', 'regular', :ua), (:sb, 'Hotel B', 'regular', :ub)"
                    ),
                    {"sa": store_a, "sb": store_b, "ua": user_a, "ub": user_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO store_memberships (store_id, user_id, role) VALUES "
                        "(:sa, :ua, 'owner'), (:sb, :ub, 'owner')"
                    ),
                    {"sa": store_a, "sb": store_b, "ua": user_a, "ub": user_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO store_configs (store_id, config) VALUES "
                        '(:sa, \'{"layout": "counter_grid"}\'::jsonb), '
                        '(:sb, \'{"layout": "table_floor"}\'::jsonb)'
                    ),
                    {"sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO devices (id, store_id, device_code, name) VALUES "
                        "(:da, :sa, 'D1', 'Counter A'), (:db, :sb, 'D1', 'Counter B')"
                    ),
                    {"da": device_a, "db": device_b, "sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO audit_logs "
                        "(id, store_id, actor_user_id, action, entity_type, entity_id) VALUES "
                        "(:aa, :sa, :ua, 'seed', 'store', :sa_txt), "
                        "(:ab, :sb, :ub, 'seed', 'store', :sb_txt)"
                    ),
                    {
                        "aa": audit_a,
                        "ab": audit_b,
                        "sa": store_a,
                        "sb": store_b,
                        "ua": user_a,
                        "ub": user_b,
                        "sa_txt": str(store_a),
                        "sb_txt": str(store_b),
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO units (id, store_id, code, name) VALUES "
                        "(:uap, :sa, 'pcs', 'Pieces'), (:ubp, :sb, 'pcs', 'Pieces'), "
                        "(:uag, :sa, 'g', 'Grams'), (:ubg, :sb, 'g', 'Grams')"
                    ),
                    {
                        "uap": unit_a_pcs,
                        "ubp": unit_b_pcs,
                        "uag": unit_a_g,
                        "ubg": unit_b_g,
                        "sa": store_a,
                        "sb": store_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO tax_slabs "
                        "(id, store_id, name, rate_percent, effective_from) VALUES "
                        "(:sla, :sa, 'GST 5%', 5.00, '2025-09-22'), "
                        "(:slb, :sb, 'GST 18%', 18.00, '2025-09-22')"
                    ),
                    {"sla": slab_a, "slb": slab_b, "sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO invoice_counters "
                        "(id, store_id, financial_year, doc_type, series_code, prefix) VALUES "
                        "(:ca, :sa, '26-27', 'tax_invoice', 'MAIN', 'INV'), "
                        "(:cb, :sb, '26-27', 'tax_invoice', 'MAIN', 'INV')"
                    ),
                    {"ca": counter_a, "cb": counter_b, "sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO floor_tables (id, store_id, table_number) VALUES "
                        "(:ta, :sa, 'T1'), (:tb, :sb, 'T1')"
                    ),
                    {"ta": table_a, "tb": table_b, "sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO categories (id, store_id, name) VALUES "
                        "(:ca, :sa, 'Cat A'), (:cb, :sb, 'Cat B')"
                    ),
                    {"ca": cat_a, "cb": cat_b, "sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO products "
                        "(id, store_id, category_id, name, base_unit_id, sale_unit_id, "
                        "selling_price, tax_slab_id) VALUES "
                        "(:ia, :sa, :ca, 'Ing A', :uag, :uag, 1.00, :sla), "
                        "(:ib, :sb, :cb, 'Ing B', :ubg, :ubg, 1.00, :slb), "
                        "(:da, :sa, :ca, 'Dish A', :uap, :uap, 50.00, :sla), "
                        "(:db, :sb, :cb, 'Dish B', :ubp, :ubp, 80.00, :slb)"
                    ),
                    {
                        "ia": ing_a,
                        "ib": ing_b,
                        "da": dish_a,
                        "db": dish_b,
                        "sa": store_a,
                        "sb": store_b,
                        "ca": cat_a,
                        "cb": cat_b,
                        "uag": unit_a_g,
                        "ubg": unit_b_g,
                        "uap": unit_a_pcs,
                        "ubp": unit_b_pcs,
                        "sla": slab_a,
                        "slb": slab_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO unit_conversions "
                        "(id, store_id, from_unit_id, to_unit_id, multiplier) VALUES "
                        "(:va, :sa, :uap, :uag, 100.0), (:vb, :sb, :ubp, :ubg, 200.0)"
                    ),
                    {
                        "va": conv_a,
                        "vb": conv_b,
                        "sa": store_a,
                        "sb": store_b,
                        "uap": unit_a_pcs,
                        "uag": unit_a_g,
                        "ubp": unit_b_pcs,
                        "ubg": unit_b_g,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO recipes (id, store_id, finished_product_id) VALUES "
                        "(:ra, :sa, :da), (:rb, :sb, :db)"
                    ),
                    {
                        "ra": recipe_a,
                        "rb": recipe_b,
                        "sa": store_a,
                        "sb": store_b,
                        "da": dish_a,
                        "db": dish_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO recipe_items "
                        "(id, store_id, recipe_id, ingredient_product_id, qty_in_base_unit) VALUES "
                        "(:ria, :sa, :ra, :ia, 100.0), (:rib, :sb, :rb, :ib, 150.0)"
                    ),
                    {
                        "ria": ritem_a,
                        "rib": ritem_b,
                        "sa": store_a,
                        "sb": store_b,
                        "ra": recipe_a,
                        "rb": recipe_b,
                        "ia": ing_a,
                        "ib": ing_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO batches (id, store_id, product_id, batch_number, "
                        "qty_remaining_base) VALUES "
                        "(:ba, :sa, :da, 'B1', 10.0), (:bb, :sb, :db, 'B1', 20.0)"
                    ),
                    {
                        "ba": batch_a,
                        "bb": batch_b,
                        "sa": store_a,
                        "sb": store_b,
                        "da": dish_a,
                        "db": dish_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO stock_ledger "
                        "(id, store_id, product_id, batch_id, movement_type, "
                        "qty_delta_base, reference_type) VALUES "
                        "(:la, :sa, :da, :ba, 'PURCHASE', 10.0, 'seed'), "
                        "(:lb, :sb, :db, :bb, 'PURCHASE', 20.0, 'seed')"
                    ),
                    {
                        "la": ledger_a,
                        "lb": ledger_b,
                        "sa": store_a,
                        "sb": store_b,
                        "da": dish_a,
                        "db": dish_b,
                        "ba": batch_a,
                        "bb": batch_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO stock_balances (store_id, product_id, qty_on_hand_base) "
                        "VALUES (:sa, :da, 10.0), (:sb, :db, 20.0)"
                    ),
                    {"sa": store_a, "sb": store_b, "da": dish_a, "db": dish_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO orders (id, store_id, order_type, status) VALUES "
                        "(:oa, :sa, 'counter', 'draft'), (:ob, :sb, 'counter', 'draft')"
                    ),
                    {"oa": order_a, "ob": order_b, "sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO order_lines "
                        "(id, store_id, order_id, product_id, product_name, unit_code, "
                        "sale_unit_id, qty_sold, qty_base, unit_price) VALUES "
                        "(:ola, :sa, :oa, :da, 'Dish A', 'pcs', :uap, 1, 1, 50.00), "
                        "(:olb, :sb, :ob, :db, 'Dish B', 'pcs', :ubp, 1, 1, 80.00)"
                    ),
                    {
                        "ola": oline_a,
                        "olb": oline_b,
                        "sa": store_a,
                        "sb": store_b,
                        "oa": order_a,
                        "ob": order_b,
                        "da": dish_a,
                        "db": dish_b,
                        "uap": unit_a_pcs,
                        "ubp": unit_b_pcs,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO outbox_events (id, store_id, event_type, payload) VALUES "
                        "(:exa, :sa, 'order.billed', '{}'::jsonb), "
                        "(:exb, :sb, 'order.billed', '{}'::jsonb)"
                    ),
                    {"exa": outbox_a, "exb": outbox_b, "sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO invoices "
                        "(id, store_id, order_id, invoice_number, financial_year, "
                        "document_type, invoice_date, place_of_supply_state, grand_total) VALUES "
                        "(:ia, :sa, :oa, 'INV/26-27/000001', '26-27', 'tax_invoice', "
                        "'2026-12-20', '27', 50.00), "
                        "(:ib, :sb, :ob, 'INV/26-27/000001', '26-27', 'tax_invoice', "
                        "'2026-12-20', '29', 80.00)"
                    ),
                    {
                        "ia": inv_a,
                        "ib": inv_b,
                        "sa": store_a,
                        "sb": store_b,
                        "oa": order_a,
                        "ob": order_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO payments "
                        "(id, store_id, invoice_id, order_id, method, amount) VALUES "
                        "(:pa, :sa, :ia, :oa, 'cash', 50.00), "
                        "(:pb, :sb, :ib, :ob, 'upi', 80.00)"
                    ),
                    {
                        "pa": pay_a,
                        "pb": pay_b,
                        "sa": store_a,
                        "sb": store_b,
                        "ia": inv_a,
                        "ib": inv_b,
                        "oa": order_a,
                        "ob": order_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO credit_notes "
                        "(id, store_id, original_invoice_id, credit_note_number, financial_year, "
                        "reason, refund_total, refund_method) VALUES "
                        "(:ca, :sa, :ia, 'CN/26-27/000001', '26-27', 'Damaged', 25.00, 'cash'), "
                        "(:cb, :sb, :ib, 'CN/26-27/000001', '26-27', 'Expired', 40.00, 'upi')"
                    ),
                    {
                        "ca": cn_a,
                        "cb": cn_b,
                        "sa": store_a,
                        "sb": store_b,
                        "ia": inv_a,
                        "ib": inv_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO credit_note_lines "
                        "(id, store_id, credit_note_id, order_line_id, product_id, product_name, "
                        "qty_returned, qty_base, line_total) VALUES "
                        "(:cla, :sa, :ca, :ola, :da, 'Dish A', 0.5, 0.5, 25.00), "
                        "(:clb, :sb, :cb, :olb, :db, 'Dish B', 0.5, 0.5, 40.00)"
                    ),
                    {
                        "cla": cnl_a,
                        "clb": cnl_b,
                        "sa": store_a,
                        "sb": store_b,
                        "ca": cn_a,
                        "cb": cn_b,
                        "ola": oline_a,
                        "olb": oline_b,
                        "da": dish_a,
                        "db": dish_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO invoice_blocks "
                        "(id, store_id, device_id, financial_year, doc_type, series_code, "
                        "prefix, start_number, end_number, next_unused_number) VALUES "
                        "(:bla, :sa, :da, '26-27', 'tax_invoice', 'D1', 'D1', 1, 50, 1), "
                        "(:blb, :sb, :db, '26-27', 'tax_invoice', 'D1', 'D1', 1, 50, 1)"
                    ),
                    {
                        "bla": blk_a,
                        "blb": blk_b,
                        "sa": store_a,
                        "sb": store_b,
                        "da": device_a,
                        "db": device_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO kots "
                        "(id, store_id, order_id, kot_number, round_number, station, status) "
                        "VALUES "
                        "(:ka, :sa, :oa, 'KOT-0001', 1, 'main_kitchen', 'queued'), "
                        "(:kb, :sb, :ob, 'KOT-0001', 1, 'main_kitchen', 'queued')"
                    ),
                    {
                        "ka": kot_a,
                        "kb": kot_b,
                        "sa": store_a,
                        "sb": store_b,
                        "oa": order_a,
                        "ob": order_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO kot_items "
                        "(id, store_id, kot_id, order_line_id, product_id, product_name, "
                        "qty_sold, unit_code, station, status) VALUES "
                        "(:kia, :sa, :ka, :ola, :da, 'Dish A', 1.0000, 'pcs', "
                        "'main_kitchen', 'queued'), "
                        "(:kib, :sb, :kb, :olb, :db, 'Dish B', 1.0000, 'pcs', "
                        "'main_kitchen', 'queued')"
                    ),
                    {
                        "kia": kitem_a,
                        "kib": kitem_b,
                        "sa": store_a,
                        "sb": store_b,
                        "ka": kot_a,
                        "kb": kot_b,
                        "ola": oline_a,
                        "olb": oline_b,
                        "da": dish_a,
                        "db": dish_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO customers (id, store_id, name, phone) VALUES "
                        "(:ca, :sa, 'Customer A', '9000000001'), "
                        "(:cb, :sb, 'Customer B', '9000000002')"
                    ),
                    {"ca": cust_a, "cb": cust_b, "sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO suppliers (id, store_id, name, phone) VALUES "
                        "(:sua, :sa, 'Supplier A', '8000000001'), "
                        "(:sub, :sb, 'Supplier B', '8000000002')"
                    ),
                    {"sua": sup_a, "sub": sup_b, "sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text(
                        "INSERT INTO purchases "
                        "(id, store_id, supplier_id, purchase_number, invoice_date, grand_total) "
                        "VALUES "
                        "(:pa, :sa, :sua, 'PUR-0001', CURRENT_DATE, 500.00), "
                        "(:pb, :sb, :sub, 'PUR-0001', CURRENT_DATE, 600.00)"
                    ),
                    {
                        "pa": pur_a,
                        "pb": pur_b,
                        "sa": store_a,
                        "sb": store_b,
                        "sua": sup_a,
                        "sub": sup_b,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO purchase_lines "
                        "(id, store_id, purchase_id, product_id, product_name, unit_code, "
                        "purchase_unit_id, qty_purchased, qty_base, unit_cost, line_total) "
                        "VALUES "
                        "(:pla, :sa, :pa, :da, 'Dish A', 'pcs', :uap, "
                        "10.0000, 10.0000, 50.00, 500.00), "
                        "(:plb, :sb, :pb, :db, 'Dish B', 'pcs', :ubp, "
                        "10.0000, 10.0000, 60.00, 600.00)"
                    ),
                    {
                        "pla": pline_a,
                        "plb": pline_b,
                        "sa": store_a,
                        "sb": store_b,
                        "pa": pur_a,
                        "pb": pur_b,
                        "da": dish_a,
                        "db": dish_b,
                        "uap": unit_a_pcs,
                        "ubp": unit_b_pcs,
                    },
                )
                await session.execute(
                    text(
                        "INSERT INTO credit_ledger "
                        "(id, store_id, party_type, party_id, entry_type, amount, reference_type) "
                        "VALUES "
                        "(:cla, :sa, 'customer', :ca, 'debit', 150.00, 'invoice'), "
                        "(:clb, :sb, 'customer', :cb, 'debit', 250.00, 'invoice')"
                    ),
                    {
                        "cla": cred_a,
                        "clb": cred_b,
                        "sa": store_a,
                        "sb": store_b,
                        "ca": cust_a,
                        "cb": cust_b,
                    },
                )

        # 3. Missing tenant context MUST return 0 rows on EVERY tenant table (all 32)
        async with tenant_transaction(app_factory, store_id=None, user_id=None) as session:
            for tbl in TENANT_TABLES:
                count = (await session.execute(text(f"SELECT count(*) FROM {tbl}"))).scalar_one()
                assert count == 0, f"Unscoped query on {tbl} leaked {count} rows!"

        # 4. Authenticated as Store A: sees ONLY Store A, NEVER Store B across all 20 tables
        async with tenant_transaction(app_factory, store_id=store_a, user_id=user_a) as session:
            assert (await session.execute(text("SELECT id FROM stores"))).scalars().all() == [
                store_a
            ]
            assert (
                await session.execute(text("SELECT store_id FROM store_configs"))
            ).scalars().all() == [store_a]
            assert (
                await session.execute(text("SELECT store_id FROM store_memberships"))
            ).scalars().all() == [store_a]
            assert (await session.execute(text("SELECT id FROM devices"))).scalars().all() == [
                device_a
            ]
            assert (await session.execute(text("SELECT id FROM audit_logs"))).scalars().all() == [
                audit_a
            ]
            assert set((await session.execute(text("SELECT id FROM units"))).scalars().all()) == {
                unit_a_pcs,
                unit_a_g,
            }
            assert (await session.execute(text("SELECT id FROM tax_slabs"))).scalars().all() == [
                slab_a
            ]
            assert (
                await session.execute(text("SELECT id FROM invoice_counters"))
            ).scalars().all() == [counter_a]
            assert (await session.execute(text("SELECT id FROM floor_tables"))).scalars().all() == [
                table_a
            ]
            assert (await session.execute(text("SELECT id FROM categories"))).scalars().all() == [
                cat_a
            ]
            assert set(
                (await session.execute(text("SELECT id FROM products"))).scalars().all()
            ) == {
                ing_a,
                dish_a,
            }
            assert (
                await session.execute(text("SELECT id FROM unit_conversions"))
            ).scalars().all() == [conv_a]
            assert (await session.execute(text("SELECT id FROM recipes"))).scalars().all() == [
                recipe_a
            ]
            assert (await session.execute(text("SELECT id FROM recipe_items"))).scalars().all() == [
                ritem_a
            ]
            assert (await session.execute(text("SELECT id FROM batches"))).scalars().all() == [
                batch_a
            ]
            assert (await session.execute(text("SELECT id FROM stock_ledger"))).scalars().all() == [
                ledger_a
            ]
            assert (
                await session.execute(text("SELECT product_id FROM stock_balances"))
            ).scalars().all() == [dish_a]
            assert (await session.execute(text("SELECT id FROM orders"))).scalars().all() == [
                order_a
            ]
            assert (await session.execute(text("SELECT id FROM order_lines"))).scalars().all() == [
                oline_a
            ]
            assert (
                await session.execute(text("SELECT id FROM outbox_events"))
            ).scalars().all() == [outbox_a]
            assert (await session.execute(text("SELECT id FROM invoices"))).scalars().all() == [
                inv_a
            ]
            assert (await session.execute(text("SELECT id FROM payments"))).scalars().all() == [
                pay_a
            ]
            assert (await session.execute(text("SELECT id FROM credit_notes"))).scalars().all() == [
                cn_a
            ]
            assert (
                await session.execute(text("SELECT id FROM credit_note_lines"))
            ).scalars().all() == [cnl_a]
            assert (
                await session.execute(text("SELECT id FROM invoice_blocks"))
            ).scalars().all() == [blk_a]
            assert (await session.execute(text("SELECT id FROM kots"))).scalars().all() == [kot_a]
            assert (await session.execute(text("SELECT id FROM kot_items"))).scalars().all() == [
                kitem_a
            ]
            assert (await session.execute(text("SELECT id FROM customers"))).scalars().all() == [
                cust_a
            ]
            assert (await session.execute(text("SELECT id FROM suppliers"))).scalars().all() == [
                sup_a
            ]
            assert (await session.execute(text("SELECT id FROM purchases"))).scalars().all() == [
                pur_a
            ]
            assert (
                await session.execute(text("SELECT id FROM purchase_lines"))
            ).scalars().all() == [pline_a]
            assert (
                await session.execute(text("SELECT id FROM credit_ledger"))
            ).scalars().all() == [cred_a]

        # 5. Cross-tenant write AND append-only ledger/billing DELETE MUST fail
        with pytest.raises(DBAPIError):
            async with tenant_transaction(app_factory, store_id=store_a, user_id=user_a) as session:
                await session.execute(
                    text("INSERT INTO orders (store_id, order_type) VALUES (:sb, 'counter')"),
                    {"sb": store_b},
                )

        for sql_stmt, params in [
            ("DELETE FROM stock_ledger WHERE id = :id", {"id": ledger_a}),
            ("DELETE FROM invoices WHERE id = :id", {"id": inv_a}),
            ("DELETE FROM payments WHERE id = :id", {"id": pay_a}),
            ("DELETE FROM credit_notes WHERE id = :id", {"id": cn_a}),
            ("DELETE FROM kots WHERE id = :id", {"id": kot_a}),
            ("DELETE FROM kot_items WHERE id = :id", {"id": kitem_a}),
            ("DELETE FROM purchases WHERE id = :id", {"id": pur_a}),
            ("DELETE FROM purchase_lines WHERE id = :id", {"id": pline_a}),
            ("DELETE FROM credit_ledger WHERE id = :id", {"id": cred_a}),
            ("UPDATE credit_ledger SET amount = 1.00 WHERE id = :id", {"id": cred_a}),
        ]:
            with pytest.raises(DBAPIError):
                async with tenant_transaction(
                    app_factory, store_id=store_a, user_id=user_a
                ) as session:
                    await session.execute(text(sql_stmt), params)
    finally:
        async with owner_factory() as session:
            async with session.begin():
                await session.execute(
                    text("DELETE FROM stores WHERE id IN (:sa, :sb)"),
                    {"sa": store_a, "sb": store_b},
                )
                await session.execute(
                    text("DELETE FROM users WHERE id IN (:ua, :ub)"),
                    {"ua": user_a, "ub": user_b},
                )
        await owner_engine.dispose()
        await app_engine.dispose()
