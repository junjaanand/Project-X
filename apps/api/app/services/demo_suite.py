"""Day 15 one-click 3-store demo suite seeder (Kirana, Restaurant + KOT, Medical + FEFO)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import set_tenant_context
from app.engine.billing_service import record_split_payments
from app.engine.hooks import HookBus
from app.engine.order_lifecycle import AddLineSpec, OrderLifecycleEngine, create_default_hook_bus
from app.engine.purchase_service import PurchaseLineSpec, record_purchase_entry
from app.models.billing import Invoice
from app.models.catalog import Product
from app.models.foundation import Device, Store, StoreConfig, StoreMembership
from app.models.onboarding_seed import FloorTable, TaxSlab, Unit
from app.models.parties_purchases import Customer, Supplier
from app.modules.table_kot import send_kot_for_order
from app.schemas.stores import (
    DemoSuiteStoreSummary,
    OnboardStoreRequest,
    StoreConfigPayload,
    StorePresetType,
)
from app.services.onboarding import onboard_store

DEMO_STORES_SPEC: tuple[tuple[str, StorePresetType, str, str], ...] = (
    ("Demo Kirana Store", "kirana", "demokirana@okaxis", "27AABCK1234F1Z5"),
    ("Demo Spice Kitchen", "restaurant", "demospice@okicici", "27AABCR5678G1Z2"),
    ("Demo MedPlus Pharmacy", "medical", "demomedplus@okhdfc", "27AABCM9012H1Z9"),
)


@dataclass
class _EnsuredStore:
    store: Store
    device: Device
    config: StoreConfigPayload
    created_fresh: bool


async def _ensure_store_for_demo(
    session: AsyncSession,
    *,
    owner_user_id: UUID,
    name: str,
    preset: StorePresetType,
    upi_vpa: str,
    gstin: str,
) -> _EnsuredStore:
    await set_tenant_context(session, store_id=None, user_id=owner_user_id)
    row = (
        await session.execute(
            select(Store)
            .join(StoreMembership, StoreMembership.store_id == Store.id)
            .where(
                StoreMembership.user_id == owner_user_id,
                StoreMembership.is_active.is_(True),
                Store.name == name,
            )
            .order_by(Store.created_at.asc())
        )
    ).scalar_one_or_none()

    if row is None:
        req = OnboardStoreRequest(
            name=name,
            legal_name=f"{name} Pvt Ltd",
            registration_type="regular",
            gstin=gstin,
            state_code="27",
            upi_vpa=upi_vpa,
            preset=preset,
            service_charge_percent="5.00" if preset == "restaurant" else "0.00",
            service_charge_tax_rate_percent="5.00",
            initial_table_count=6 if preset == "restaurant" else 0,
            device_name="Counter 1",
            owner_pin="1234",
            load_demo_catalog=True,
        )
        store, config_payload, device, _ = await onboard_store(
            session, owner_user_id=owner_user_id, req=req
        )
        return _EnsuredStore(store=store, device=device, config=config_payload, created_fresh=True)

    await set_tenant_context(session, store_id=row.id, user_id=owner_user_id)
    device = (
        await session.execute(
            select(Device).where(Device.store_id == row.id, Device.is_active.is_(True))
        )
    ).scalars().first()
    if device is None:
        device = Device(store_id=row.id, device_code="D1", name="Counter 1")
        session.add(device)
        await session.flush()

    cfg_row = (
        await session.execute(select(StoreConfig).where(StoreConfig.store_id == row.id))
    ).scalar_one()
    config_payload = StoreConfigPayload.model_validate(cfg_row.config)
    return _EnsuredStore(store=row, device=device, config=config_payload, created_fresh=False)


async def _seed_kirana_activity(
    session: AsyncSession,
    *,
    store: Store,
    owner_user_id: UUID,
    engine: OrderLifecycleEngine,
    hook_bus: HookBus,
) -> tuple[int, int]:
    await set_tenant_context(session, store_id=store.id, user_id=owner_user_id)
    inv_count = int((await session.execute(select(func.count(Invoice.id)))).scalar_one())
    if inv_count > 0:
        return 0, 0

    products = {
        p.sku: p
        for p in (await session.execute(select(Product).where(Product.is_active.is_(True))))
        .scalars()
        .all()
        if p.sku
    }
    slabs = {s.id: s for s in (await session.execute(select(TaxSlab))).scalars().all()}
    units = {u.code: u for u in (await session.execute(select(Unit))).scalars().all()}

    supplier = Supplier(
        store_id=store.id,
        name="Mahalaxmi Wholesale Traders",
        phone="9820011223",
        gstin="27AABCM1111A1Z1",
    )
    customer = Customer(
        store_id=store.id,
        name="Ramesh Patil",
        phone="9876543210",
        credit_limit=Decimal("5000.00"),
        notes="Regular monthly kirana khata customer",
    )
    session.add(supplier)
    session.add(customer)
    await session.flush()

    stock_skus = [
        ("KIR-001", Decimal("60.0000")),
        ("KIR-002", Decimal("25.0000")),
        ("KIR-003", Decimal("20.0000")),
        ("KIR-004", Decimal("25.0000")),
        ("KIR-006", Decimal("24.0000")),
        ("KIR-016", Decimal("30.0000")),
    ]
    purchase_lines = []
    for sku, qty in stock_skus:
        prod = products.get(sku)
        if prod is None:
            continue
        purchase_lines.append(
            PurchaseLineSpec(
                product_id=prod.id,
                qty_purchased=qty,
                unit_cost=prod.purchase_price,
                purchase_unit_id=prod.sale_unit_id,
                tax_rate=slabs[prod.tax_slab_id].rate_percent,
            )
        )
    if purchase_lines:
        await record_purchase_entry(
            session,
            store_id=store.id,
            user_id=owner_user_id,
            supplier_id=supplier.id,
            lines_spec=purchase_lines,
            supplier_invoice_no="MWT-DEMO-101",
            payment_status="paid",
            notes="Starter Kirana stock-in",
        )

    invoices_created = 0
    # Sale 1: Cash + UPI counter bill with loose weight split (500g Toor Dal)
    spec_1: list[AddLineSpec] = []
    if "KIR-001" in products:
        spec_1.append(AddLineSpec(product_id=products["KIR-001"].id, qty_sold=Decimal("2.0000")))
    if "KIR-004" in products and "g" in units:
        spec_1.append(
            AddLineSpec(
                product_id=products["KIR-004"].id,
                qty_sold=Decimal("500.0000"),
                sale_unit_id=units["g"].id,
            )
        )
    if "KIR-006" in products:
        spec_1.append(AddLineSpec(product_id=products["KIR-006"].id, qty_sold=Decimal("1.0000")))
    if spec_1:
        order1, _ = await engine.checkout_counter_order(
            session,
            store_id=store.id,
            user_id=owner_user_id,
            lines_spec=spec_1,
            buyer_name="Walk-in Guest",
        )
        inv1 = (
            await session.execute(select(Invoice).where(Invoice.order_id == order1.id))
        ).scalar_one()
        await record_split_payments(
            session,
            store_id=store.id,
            invoice_id=inv1.id,
            tenders=[("upi", inv1.grand_total, "UPI-DEMO-01")],
            user_id=owner_user_id,
            hook_bus=hook_bus,
        )
        invoices_created += 1

    # Sale 2: Customer Udhaar credit bill -> populates Khata + Dashboard receivables
    if "KIR-003" in products and "KIR-016" in products:
        order2, _ = await engine.checkout_counter_order(
            session,
            store_id=store.id,
            user_id=owner_user_id,
            customer_id=customer.id,
            lines_spec=[
                AddLineSpec(product_id=products["KIR-003"].id, qty_sold=Decimal("1.0000")),
                AddLineSpec(product_id=products["KIR-016"].id, qty_sold=Decimal("2.0000")),
            ],
        )
        inv2 = (
            await session.execute(select(Invoice).where(Invoice.order_id == order2.id))
        ).scalar_one()
        await record_split_payments(
            session,
            store_id=store.id,
            invoice_id=inv2.id,
            tenders=[("udhaar", inv2.grand_total, None)],
            user_id=owner_user_id,
            hook_bus=hook_bus,
        )
        invoices_created += 1

    return invoices_created, 0


async def _seed_restaurant_activity(
    session: AsyncSession,
    *,
    store: Store,
    owner_user_id: UUID,
    engine: OrderLifecycleEngine,
    hook_bus: HookBus,
) -> tuple[int, int]:
    await set_tenant_context(session, store_id=store.id, user_id=owner_user_id)
    inv_count = int((await session.execute(select(func.count(Invoice.id)))).scalar_one())
    if inv_count > 0:
        return 0, 0

    products = {
        p.sku: p
        for p in (await session.execute(select(Product).where(Product.is_active.is_(True))))
        .scalars()
        .all()
        if p.sku
    }
    raw_ingredients = [
        p for p in products.values() if p.track_inventory and not p.is_composite_recipe
    ]

    supplier = Supplier(
        store_id=store.id,
        name="Fresh Farms Kitchen Supplies",
        phone="9820044556",
    )
    session.add(supplier)
    await session.flush()

    if raw_ingredients:
        await record_purchase_entry(
            session,
            store_id=store.id,
            user_id=owner_user_id,
            supplier_id=supplier.id,
            lines_spec=[
                PurchaseLineSpec(
                    product_id=ing.id,
                    qty_purchased=Decimal("10000.0000"),
                    unit_cost=ing.purchase_price,
                    tax_rate=Decimal("0.00"),
                )
                for ing in raw_ingredients
            ],
            supplier_invoice_no="FFK-DEMO-201",
            payment_status="paid",
            notes="Starter kitchen ingredient pantry stock",
        )

    tables = list(
        (await session.execute(select(FloorTable).order_by(FloorTable.table_number.asc())))
        .scalars()
        .all()
    )
    invoices_created = 0
    kots_created = 0

    # Settled Dine-In Bill on Table T1 (frees T1 + deducts recipes)
    if tables and "RST-001" in products and "RST-003" in products:
        t1 = tables[0]
        o1, _ = await engine.create_draft(
            session,
            store_id=store.id,
            user_id=owner_user_id,
            order_type="dine_in",
            table_id=t1.id,
        )
        o1 = await engine.add_line(
            session,
            order_id=o1.id,
            expected_version=o1.version,
            user_id=owner_user_id,
            spec=AddLineSpec(product_id=products["RST-001"].id, qty_sold=Decimal("2.0000")),
        )
        o1 = await engine.add_line(
            session,
            order_id=o1.id,
            expected_version=o1.version,
            user_id=owner_user_id,
            spec=AddLineSpec(product_id=products["RST-003"].id, qty_sold=Decimal("2.0000")),
        )
        o1, kots1, _, _ = await send_kot_for_order(
            session,
            store_id=store.id,
            order_id=o1.id,
            user_id=owner_user_id,
            expected_version=o1.version,
            hook_bus=hook_bus,
        )
        kots_created += len(kots1)
        o1 = await engine.bill_order(
            session,
            order_id=o1.id,
            expected_version=o1.version,
            user_id=owner_user_id,
            buyer_name="Table T1 Guest",
        )
        inv1 = (
            await session.execute(select(Invoice).where(Invoice.order_id == o1.id))
        ).scalar_one()
        await record_split_payments(
            session,
            store_id=store.id,
            invoice_id=inv1.id,
            tenders=[("card", inv1.grand_total, "CARD-DEMO-88")],
            user_id=owner_user_id,
            hook_bus=hook_bus,
        )
        invoices_created += 1

    # Live Active KOT on Table T2 -> shows occupied table + multi-station live KDS tickets
    if len(tables) >= 2 and "RST-007" in products and "RST-008" in products:
        t2 = tables[1]
        o2, _ = await engine.create_draft(
            session,
            store_id=store.id,
            user_id=owner_user_id,
            order_type="dine_in",
            table_id=t2.id,
        )
        o2 = await engine.add_line(
            session,
            order_id=o2.id,
            expected_version=o2.version,
            user_id=owner_user_id,
            spec=AddLineSpec(product_id=products["RST-007"].id, qty_sold=Decimal("1.0000")),
        )
        o2 = await engine.add_line(
            session,
            order_id=o2.id,
            expected_version=o2.version,
            user_id=owner_user_id,
            spec=AddLineSpec(product_id=products["RST-008"].id, qty_sold=Decimal("2.0000")),
        )
        if "RST-010" in products:
            o2 = await engine.add_line(
                session,
                order_id=o2.id,
                expected_version=o2.version,
                user_id=owner_user_id,
                spec=AddLineSpec(product_id=products["RST-010"].id, qty_sold=Decimal("1.0000")),
            )
        _, kots2, _, _ = await send_kot_for_order(
            session,
            store_id=store.id,
            order_id=o2.id,
            user_id=owner_user_id,
            expected_version=o2.version,
            hook_bus=hook_bus,
        )
        kots_created += len(kots2)

    return invoices_created, kots_created


async def _seed_medical_activity(
    session: AsyncSession,
    *,
    store: Store,
    owner_user_id: UUID,
    engine: OrderLifecycleEngine,
    hook_bus: HookBus,
) -> tuple[int, int]:
    await set_tenant_context(session, store_id=store.id, user_id=owner_user_id)
    inv_count = int((await session.execute(select(func.count(Invoice.id)))).scalar_one())
    if inv_count > 0:
        return 0, 0

    products = {
        p.sku: p
        for p in (await session.execute(select(Product).where(Product.is_active.is_(True))))
        .scalars()
        .all()
        if p.sku
    }
    slabs = {s.id: s for s in (await session.execute(select(TaxSlab))).scalars().all()}
    units = {u.code: u for u in (await session.execute(select(Unit))).scalars().all()}

    supplier = Supplier(
        store_id=store.id,
        name="Cipla & Medline Distributors",
        phone="9820077889",
        gstin="27AABCM2222B1Z4",
    )
    session.add(supplier)
    await session.flush()

    today = datetime.now(UTC).date()
    # Purchase 1: Near-expiry FEFO lot (14 days) + Schedule H batches
    batch_specs_1: list[PurchaseLineSpec] = []
    if "MED-001" in products:
        p = products["MED-001"]
        batch_specs_1.append(
            PurchaseLineSpec(
                product_id=p.id,
                qty_purchased=Decimal("4.0000"),
                unit_cost=p.purchase_price,
                purchase_unit_id=p.sale_unit_id,
                tax_rate=slabs[p.tax_slab_id].rate_percent,
                batch_number="DL-FEFO-14D",
                expiry_date=today + timedelta(days=14),
            )
        )
    if "MED-003" in products:
        p = products["MED-003"]
        batch_specs_1.append(
            PurchaseLineSpec(
                product_id=p.id,
                qty_purchased=Decimal("6.0000"),
                unit_cost=p.purchase_price,
                purchase_unit_id=p.sale_unit_id,
                tax_rate=slabs[p.tax_slab_id].rate_percent,
                batch_number="AZ-2601",
                expiry_date=today + timedelta(days=240),
            )
        )
    if "MED-004" in products:
        p = products["MED-004"]
        batch_specs_1.append(
            PurchaseLineSpec(
                product_id=p.id,
                qty_purchased=Decimal("3.0000"),
                unit_cost=p.purchase_price,
                purchase_unit_id=p.sale_unit_id,
                tax_rate=slabs[p.tax_slab_id].rate_percent,
                batch_number="AU-WARN-20D",
                expiry_date=today + timedelta(days=20),
            )
        )
    if batch_specs_1:
        await record_purchase_entry(
            session,
            store_id=store.id,
            user_id=owner_user_id,
            supplier_id=supplier.id,
            lines_spec=batch_specs_1,
            supplier_invoice_no="CMD-DEMO-301",
            payment_status="paid",
            notes="FEFO + near-expiry batch stock",
        )

    # Purchase 2: Later-expiry Dolo batch so FEFO prefers DL-FEFO-14D automatically
    if "MED-001" in products:
        p = products["MED-001"]
        await record_purchase_entry(
            session,
            store_id=store.id,
            user_id=owner_user_id,
            supplier_id=supplier.id,
            lines_spec=[
                PurchaseLineSpec(
                    product_id=p.id,
                    qty_purchased=Decimal("10.0000"),
                    unit_cost=p.purchase_price,
                    purchase_unit_id=p.sale_unit_id,
                    tax_rate=slabs[p.tax_slab_id].rate_percent,
                    batch_number="DL-SAFE-180D",
                    expiry_date=today + timedelta(days=180),
                )
            ],
            supplier_invoice_no="CMD-DEMO-302",
            payment_status="paid",
            notes="Long-expiry refill stock",
        )

    # Sample Medical Sale: split strip (5 tab Dolo) + Schedule H (1 strip Azithral)
    invoices_created = 0
    if "MED-001" in products and "MED-003" in products and "tab" in units:
        order, _ = await engine.checkout_counter_order(
            session,
            store_id=store.id,
            user_id=owner_user_id,
            buyer_name="Sunita Deshmukh",
            buyer_phone="9822334455",
            metadata={
                "doctor_name": "Meera Kulkarni",
                "patient_name": "Sunita Deshmukh",
            },
            lines_spec=[
                AddLineSpec(
                    product_id=products["MED-001"].id,
                    qty_sold=Decimal("5.0000"),
                    sale_unit_id=units["tab"].id,
                ),
                AddLineSpec(
                    product_id=products["MED-003"].id,
                    qty_sold=Decimal("1.0000"),
                ),
            ],
        )
        inv = (
            await session.execute(select(Invoice).where(Invoice.order_id == order.id))
        ).scalar_one()
        await record_split_payments(
            session,
            store_id=store.id,
            invoice_id=inv.id,
            tenders=[("upi", inv.grand_total, "UPI-MED-DEMO")],
            user_id=owner_user_id,
            hook_bus=hook_bus,
        )
        invoices_created += 1

    return invoices_created, 0


async def seed_one_demo_store(
    session: AsyncSession,
    *,
    owner_user_id: UUID,
    name: str,
    preset: StorePresetType,
    upi_vpa: str,
    gstin: str,
    engine: OrderLifecycleEngine,
    hook_bus: HookBus,
) -> tuple[Store, Device, DemoSuiteStoreSummary]:
    """Provision and seed a single demo store + sample transactions cleanly."""
    ensured = await _ensure_store_for_demo(
        session,
        owner_user_id=owner_user_id,
        name=name,
        preset=preset,
        upi_vpa=upi_vpa,
        gstin=gstin,
    )
    if preset == "kirana":
        inv_n, kot_n = await _seed_kirana_activity(
            session,
            store=ensured.store,
            owner_user_id=owner_user_id,
            engine=engine,
            hook_bus=hook_bus,
        )
    elif preset == "restaurant":
        inv_n, kot_n = await _seed_restaurant_activity(
            session,
            store=ensured.store,
            owner_user_id=owner_user_id,
            engine=engine,
            hook_bus=hook_bus,
        )
    else:
        inv_n, kot_n = await _seed_medical_activity(
            session,
            store=ensured.store,
            owner_user_id=owner_user_id,
            engine=engine,
            hook_bus=hook_bus,
        )

    summary = DemoSuiteStoreSummary(
        store_id=ensured.store.id,
        name=ensured.store.name,
        preset=preset,
        layout=ensured.config.layout,
        invoices_created=inv_n,
        kots_created=kot_n,
        created_fresh=ensured.created_fresh,
    )
    return ensured.store, ensured.device, summary


async def seed_demo_store_suite(
    session: AsyncSession,
    *,
    owner_user_id: UUID,
) -> tuple[Store, Device, list[DemoSuiteStoreSummary]]:
    """Provision all three contrasting demo stores inside a single caller transaction."""
    hook_bus = create_default_hook_bus()
    engine = OrderLifecycleEngine(hook_bus=hook_bus)

    primary_store: Store | None = None
    primary_device: Device | None = None
    summaries: list[DemoSuiteStoreSummary] = []

    for name, preset, upi_vpa, gstin in DEMO_STORES_SPEC:
        store, device, summary = await seed_one_demo_store(
            session,
            owner_user_id=owner_user_id,
            name=name,
            preset=preset,
            upi_vpa=upi_vpa,
            gstin=gstin,
            engine=engine,
            hook_bus=hook_bus,
        )
        if primary_store is None:
            primary_store = store
            primary_device = device
        summaries.append(summary)

    assert primary_store is not None and primary_device is not None
    await set_tenant_context(session, store_id=None, user_id=owner_user_id)
    return primary_store, primary_device, summaries


async def seed_demo_store_suite_isolated(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    owner_user_id: UUID,
) -> tuple[Store, Device, list[DemoSuiteStoreSummary]]:
    """Commit each demo store in its own short PgBouncer-safe transaction with 1 retry."""
    hook_bus = create_default_hook_bus()
    engine = OrderLifecycleEngine(hook_bus=hook_bus)

    primary_store: Store | None = None
    primary_device: Device | None = None
    summaries: list[DemoSuiteStoreSummary] = []

    for name, preset, upi_vpa, gstin in DEMO_STORES_SPEC:
        last_err: Exception | None = None
        for _attempt in range(2):
            try:
                async with session_factory() as session:
                    async with session.begin():
                        store, device, summary = await seed_one_demo_store(
                            session,
                            owner_user_id=owner_user_id,
                            name=name,
                            preset=preset,
                            upi_vpa=upi_vpa,
                            gstin=gstin,
                            engine=engine,
                            hook_bus=hook_bus,
                        )
                if primary_store is None:
                    primary_store = store
                    primary_device = device
                summaries.append(summary)
                last_err = None
                break
            except OperationalError as exc:
                last_err = exc
        if last_err is not None:
            raise last_err

    assert primary_store is not None and primary_device is not None
    return primary_store, primary_device, summaries
