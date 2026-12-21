"""CSV catalog importer with row-level validation and error reporting."""

import csv
import io
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.catalog import Category, HsnRateMaster, Product
from app.models.onboarding_seed import TaxSlab, Unit
from app.schemas.catalog import CsvImportErrorRow, CsvImportResponse

SAMPLE_CSV_TEMPLATE = (
    "name,sku,barcode,category,hsn_sac_code,salt_composition,drug_schedule,"
    "base_unit,sale_unit,selling_price,purchase_price,mrp,tax_rate,tax_inclusive,"
    "track_inventory,has_batches,low_stock_threshold,image_url\n"
    "Parle-G Gold 100g,KIR-101,8901719110016,Snacks,190531,,,pcs,pcs,"
    "10.00,8.20,10.00,5,true,true,false,10,\n"
    "Dolo 650 Strip,MED-101,,Analgesics,3004,Paracetamol 650mg,,"
    "tab,strip,33.76,25.00,33.76,5,true,true,true,5,\n"
)


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    val = raw.strip().lower()
    if val in ("true", "1", "yes", "y"):
        return True
    if val in ("false", "0", "no", "n"):
        return False
    raise ValueError(f"Invalid boolean '{raw}'")


def _parse_decimal(raw: str | None, field: str, default: Decimal | None = None) -> Decimal | None:
    if raw is None or not raw.strip():
        return default
    try:
        val = Decimal(raw.strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal for {field}: '{raw}'") from exc
    if val < Decimal("0"):
        raise ValueError(f"{field} cannot be negative")
    return val


async def import_products_csv(
    session: AsyncSession,
    *,
    store_id: UUID,
    csv_text: str,
) -> CsvImportResponse:
    """Parse CSV text and import valid rows while reporting exact row-level errors."""
    cleaned = csv_text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames or "name" not in [f.strip().lower() for f in reader.fieldnames]:
        return CsvImportResponse(
            total_rows=0,
            imported_count=0,
            skipped_count=0,
            errors=[CsvImportErrorRow(row=1, error="CSV header must include 'name' column.")],
        )

    units_map = {u.code.lower(): u for u in (await session.execute(select(Unit))).scalars().all()}
    slabs = (
        (await session.execute(select(TaxSlab).where(TaxSlab.is_active.is_(True)))).scalars().all()
    )
    slab_by_rate: dict[Decimal, TaxSlab] = {
        s.rate_percent.quantize(Decimal("0.01")): s for s in slabs
    }
    default_slab = slab_by_rate.get(Decimal("5.00")) or (slabs[0] if slabs else None)

    hsn_rates = {
        h.hsn_code: h.rate_percent.quantize(Decimal("0.01"))
        for h in (
            await session.execute(select(HsnRateMaster).where(HsnRateMaster.effective_to.is_(None)))
        )
        .scalars()
        .all()
    }

    categories_map: dict[str, Category] = {
        c.name.lower(): c for c in (await session.execute(select(Category))).scalars().all()
    }
    existing_skus: set[str] = {
        s.upper()
        for s in (await session.execute(select(Product.sku).where(Product.sku.is_not(None))))
        .scalars()
        .all()
        if s
    }
    existing_barcodes: set[str] = {
        b
        for b in (
            await session.execute(select(Product.barcode).where(Product.barcode.is_not(None)))
        )
        .scalars()
        .all()
        if b
    }

    errors: list[CsvImportErrorRow] = []
    imported_count = 0
    total_rows = 0

    for row_num, raw_row in enumerate(reader, start=2):
        # Normalize keys to lowercase stripped
        row = {
            (k.strip().lower() if k else ""): (v.strip() if v is not None else "")
            for k, v in raw_row.items()
        }
        if not any(row.values()):
            continue
        total_rows += 1

        name = row.get("name", "")
        sku = row.get("sku", "").upper() or None
        barcode = row.get("barcode", "") or None

        try:
            if not name:
                raise ValueError("Missing product name")
            if sku and sku in existing_skus:
                raise ValueError(f"Duplicate SKU '{sku}'")
            if barcode and barcode in existing_barcodes:
                raise ValueError(f"Duplicate barcode '{barcode}'")

            selling_price = _parse_decimal(row.get("selling_price"), "selling_price")
            if selling_price is None:
                raise ValueError("Missing selling_price")
            purchase_price = _parse_decimal(
                row.get("purchase_price"), "purchase_price", default=Decimal("0.00")
            )
            assert purchase_price is not None
            mrp = _parse_decimal(row.get("mrp"), "mrp", default=None)
            wholesale_price = _parse_decimal(
                row.get("wholesale_price"), "wholesale_price", default=None
            )
            low_stock = _parse_decimal(
                row.get("low_stock_threshold"), "low_stock_threshold", default=Decimal("5.000")
            )
            assert low_stock is not None

            base_code = (row.get("base_unit") or "pcs").lower()
            sale_code = (row.get("sale_unit") or base_code).lower()
            if base_code not in units_map:
                raise ValueError(f"Unknown base_unit '{base_code}'")
            if sale_code not in units_map:
                raise ValueError(f"Unknown sale_unit '{sale_code}'")

            hsn = row.get("hsn_sac_code") or None
            tax_rate_raw = row.get("tax_rate")
            if tax_rate_raw:
                rate_val = _parse_decimal(tax_rate_raw, "tax_rate")
                assert rate_val is not None
                rate_q = rate_val.quantize(Decimal("0.01"))
                slab = slab_by_rate.get(rate_q)
                if slab is None:
                    raise ValueError(f"No active tax slab matches {rate_q}%")
            elif hsn and hsn in hsn_rates and hsn_rates[hsn] in slab_by_rate:
                slab = slab_by_rate[hsn_rates[hsn]]
            else:
                if default_slab is None:
                    raise ValueError("No active tax slab available for store")
                slab = default_slab

            tax_inclusive = _parse_bool(row.get("tax_inclusive"), True)
            track_inventory = _parse_bool(row.get("track_inventory"), True)
            has_batches = _parse_bool(row.get("has_batches"), False)
            is_composite = _parse_bool(row.get("is_composite_recipe"), False)

            image_url = row.get("image_url") or None
            if image_url and not (
                image_url.startswith("http://")
                or image_url.startswith("https://")
                or image_url.startswith("/")
            ):
                raise ValueError("image_url must start with http://, https://, or /")

            cat_id: UUID | None = None
            cat_name = row.get("category", "")
            if cat_name:
                cat_key = cat_name.lower()
                if cat_key not in categories_map:
                    new_cat = Category(store_id=store_id, name=cat_name)
                    session.add(new_cat)
                    await session.flush()
                    categories_map[cat_key] = new_cat
                cat_id = categories_map[cat_key].id

            drug_schedule = row.get("drug_schedule", "").upper() or None
            salt_comp = row.get("salt_composition") or None

            product = Product(
                store_id=store_id,
                category_id=cat_id,
                sku=sku,
                barcode=barcode,
                name=name,
                hsn_sac_code=hsn,
                salt_composition=salt_comp,
                drug_schedule=drug_schedule,
                base_unit_id=units_map[base_code].id,
                sale_unit_id=units_map[sale_code].id,
                purchase_price=purchase_price,
                mrp=mrp,
                selling_price=selling_price,
                wholesale_price=wholesale_price,
                tax_slab_id=slab.id,
                tax_inclusive=tax_inclusive,
                track_inventory=track_inventory,
                has_batches=has_batches,
                is_composite_recipe=is_composite,
                low_stock_threshold=low_stock,
                image_url=image_url,
            )
            session.add(product)
            if sku:
                existing_skus.add(sku)
            if barcode:
                existing_barcodes.add(barcode)
            imported_count += 1
        except ValueError as exc:
            errors.append(
                CsvImportErrorRow(row=row_num, sku=sku, name=name or None, error=str(exc))
            )

    await session.flush()
    return CsvImportResponse(
        total_rows=total_rows,
        imported_count=imported_count,
        skipped_count=len(errors),
        errors=errors,
    )
