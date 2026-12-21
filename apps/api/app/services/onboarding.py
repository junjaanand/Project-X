"""Store onboarding presets, validation, and atomic auto-seed transaction."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.security import hash_pin
from app.models.foundation import AuditLog, Device, Store, StoreConfig, StoreMembership
from app.models.onboarding_seed import FloorTable, InvoiceCounter, TaxSlab, Unit
from app.schemas.stores import (
    BillingConfig,
    ModuleFlags,
    OnboardStoreRequest,
    SeededSummary,
    StoreConfigPayload,
    StorePresetType,
    UiConfig,
)

DEFAULT_UNITS = [
    ("pcs", "Pieces", False),
    ("g", "Grams", True),
    ("kg", "Kilograms", True),
    ("ml", "Millilitres", True),
    ("l", "Litres", True),
    ("strip", "Strip", False),
    ("tab", "Tablet", False),
    ("plate", "Plate", False),
]

# India GST 2.0 slabs in force since 22 Sept 2025
GST_2_0_EFFECTIVE_DATE = date(2025, 9, 22)
DEFAULT_GST_SLABS = [
    ("GST 0%", Decimal("0.00")),
    ("GST 5%", Decimal("5.00")),
    ("GST 18%", Decimal("18.00")),
    ("GST 40%", Decimal("40.00")),
]


def current_indian_financial_year(today: date | None = None) -> str:
    """Return Indian FY string like '26-27' (April 1 -> March 31)."""
    d = today or datetime.now(UTC).date()
    start_year = d.year if d.month >= 4 else d.year - 1
    end_year = (start_year + 1) % 100
    return f"{start_year % 100:02d}-{end_year:02d}"


def build_preset_config(req: OnboardStoreRequest) -> StoreConfigPayload:
    preset: StorePresetType = req.preset
    gst_enabled = req.registration_type == "regular"

    if preset == "kirana":
        layout = "counter_grid"
        modules = ModuleFlags(unit_splitting=True, udhaar_credit=True)
        receipt_fmt = req.receipt_format or "thermal_58mm"
        gst_mode = req.gst_mode or "inclusive"
        ui = UiConfig(quick_buttons=["milk", "bread", "sugar_1kg"])
    elif preset == "restaurant":
        layout = "table_floor"
        modules = ModuleFlags(table_kot=True, recipe_deduction=True, udhaar_credit=True)
        receipt_fmt = req.receipt_format or "thermal_80mm"
        gst_mode = req.gst_mode or "exclusive"
        ui = UiConfig(
            quick_buttons=["chai", "masala_dosa", "filter_coffee"],
            kitchen_stations=["main_kitchen", "tandoor", "beverages"],
        )
    else:  # medical
        layout = "counter_search"
        modules = ModuleFlags(batch_expiry=True, unit_splitting=True, udhaar_credit=True)
        receipt_fmt = req.receipt_format or "thermal_80mm"
        gst_mode = req.gst_mode or "inclusive"
        ui = UiConfig()

    if req.modules is not None:
        modules = req.modules
        if modules.table_kot:
            layout = "table_floor"
        elif preset == "restaurant" and not modules.table_kot:
            layout = "counter_grid"

    default_prefix = (
        "INV"
        if req.registration_type == "regular"
        else ("BOS" if req.registration_type == "composition" else "RCP")
    )

    billing = BillingConfig(
        gst_enabled=gst_enabled,
        gst_mode=gst_mode,
        default_state_code=req.state_code,
        invoice_prefix=(req.invoice_prefix or default_prefix).upper(),
        receipt_format=receipt_fmt,
        service_charge_percent=req.service_charge_percent,
        service_charge_tax_rate_percent=req.service_charge_tax_rate_percent,
    )

    return StoreConfigPayload(
        store_type=preset,
        layout=layout,
        modules=modules,
        billing=billing,
        ui=ui,
    )


async def onboard_store(
    session: AsyncSession,
    *,
    owner_user_id: UUID,
    req: OnboardStoreRequest,
) -> tuple[Store, StoreConfigPayload, Device, SeededSummary]:
    """Create store, switch RLS context to the new store, and auto-seed all starter rows."""
    config_payload = build_preset_config(req)

    store = Store(
        name=req.name.strip(),
        legal_name=req.legal_name.strip() if req.legal_name else None,
        registration_type=req.registration_type,
        gstin=req.gstin,
        state_code=req.state_code,
        phone=req.phone.strip() if req.phone else None,
        address=req.address.strip() if req.address else None,
        upi_vpa=req.upi_vpa.strip() if req.upi_vpa else None,
        owner_id=owner_user_id,
    )
    session.add(store)
    await session.flush()

    # Bind transaction-local RLS context to the newly created store for child table inserts
    await set_tenant_context(session, store_id=store.id, user_id=owner_user_id)

    membership = StoreMembership(
        store_id=store.id,
        user_id=owner_user_id,
        role="owner",
        pin_hash=hash_pin(req.owner_pin, owner_user_id) if req.owner_pin else None,
    )
    session.add(membership)

    device = Device(
        store_id=store.id,
        device_code="D1",
        name=req.device_name.strip(),
    )
    session.add(device)

    store_cfg = StoreConfig(
        store_id=store.id,
        config=config_payload.model_dump(mode="json"),
        schema_version=1,
    )
    session.add(store_cfg)

    for code, name, allow_decimal in DEFAULT_UNITS:
        session.add(Unit(store_id=store.id, code=code, name=name, allow_decimal=allow_decimal))

    for slab_name, rate in DEFAULT_GST_SLABS:
        session.add(
            TaxSlab(
                store_id=store.id,
                name=slab_name,
                rate_percent=rate,
                is_active=True,
                effective_from=GST_2_0_EFFECTIVE_DATE,
            )
        )

    fy = current_indian_financial_year()
    primary_doc_type = (
        "tax_invoice"
        if req.registration_type == "regular"
        else ("bill_of_supply" if req.registration_type == "composition" else "receipt")
    )
    session.add(
        InvoiceCounter(
            store_id=store.id,
            financial_year=fy,
            doc_type=primary_doc_type,
            series_code="MAIN",
            prefix=config_payload.billing.invoice_prefix,
            last_number=0,
        )
    )
    session.add(
        InvoiceCounter(
            store_id=store.id,
            financial_year=fy,
            doc_type="credit_note",
            series_code="MAIN",
            prefix="CN",
            last_number=0,
        )
    )

    seeded_tables = 0
    if config_payload.modules.table_kot and req.initial_table_count > 0:
        for i in range(1, req.initial_table_count + 1):
            session.add(
                FloorTable(
                    store_id=store.id,
                    zone_name="Main Hall",
                    table_number=f"T{i}",
                    capacity=4,
                    status="available",
                )
            )
        seeded_tables = req.initial_table_count

    await session.flush()

    if req.load_demo_catalog:
        from app.services.catalog_demo import seed_demo_catalog

        await seed_demo_catalog(session, store_id=store.id, preset=req.preset)

    session.add(
        AuditLog(
            store_id=store.id,
            actor_user_id=owner_user_id,
            action="store.onboarded",
            entity_type="store",
            entity_id=str(store.id),
            metadata_json={
                "preset": req.preset,
                "registration_type": req.registration_type,
                "layout": config_payload.layout,
            },
        )
    )

    seeded = SeededSummary(
        units_count=len(DEFAULT_UNITS),
        tax_slabs_count=len(DEFAULT_GST_SLABS),
        invoice_counters_count=2,
        floor_tables_count=seeded_tables,
        financial_year=fy,
        primary_doc_type=primary_doc_type,
    )
    return store, config_payload, device, seeded
