"""20-item realistic demo catalog seeders for Kirana, Restaurant (with recipes), and Medical."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.catalog import Category, Product, Recipe, RecipeItem, UnitConversion
from app.models.onboarding_seed import TaxSlab, Unit
from app.schemas.catalog import DemoSeedResponse

# (sku, barcode, name, category, hsn, base_u, sale_u, purchase, mrp, selling, rate, tax_incl)
KIRANA_ITEMS = [
    (
        "KIR-001",
        "8901030001011",
        "Amul Taaza Milk 500ml",
        "Dairy",
        "0401",
        "pcs",
        "pcs",
        "25.00",
        "27.00",
        "27.00",
        "0.00",
        True,
    ),
    (
        "KIR-002",
        "8901030001028",
        "Amul Malai Paneer 200g",
        "Dairy",
        "040610",
        "pcs",
        "pcs",
        "82.00",
        "95.00",
        "92.00",
        "0.00",
        True,
    ),
    (
        "KIR-003",
        "8901725121013",
        "Aashirvaad Shudh Atta 5kg",
        "Staples",
        "1101",
        "pcs",
        "pcs",
        "235.00",
        "275.00",
        "260.00",
        "0.00",
        True,
    ),
    (
        "KIR-004",
        None,
        "Toor Dal Loose",
        "Staples",
        "0713",
        "g",
        "kg",
        "0.14",
        None,
        "165.00",
        "0.00",
        True,
    ),
    (
        "KIR-005",
        None,
        "Refined Sugar Loose",
        "Staples",
        "1701",
        "g",
        "kg",
        "0.04",
        None,
        "48.00",
        "5.00",
        True,
    ),
    (
        "KIR-006",
        "8901063010017",
        "Fortune Sunflower Oil 1L",
        "Oils",
        "1512",
        "pcs",
        "pcs",
        "132.00",
        "155.00",
        "145.00",
        "5.00",
        True,
    ),
    (
        "KIR-007",
        "8901262010016",
        "Amul Butter 100g",
        "Dairy",
        "0405",
        "pcs",
        "pcs",
        "52.00",
        "60.00",
        "58.00",
        "5.00",
        True,
    ),
    (
        "KIR-008",
        "8901030811012",
        "Tata Tea Gold 250g",
        "Beverages",
        "0902",
        "pcs",
        "pcs",
        "128.00",
        "155.00",
        "145.00",
        "5.00",
        True,
    ),
    (
        "KIR-009",
        "8901719110016",
        "Parle-G Gold 100g",
        "Snacks",
        "190531",
        "pcs",
        "pcs",
        "8.20",
        "10.00",
        "10.00",
        "5.00",
        True,
    ),
    (
        "KIR-010",
        "8901058851014",
        "Maggi 2-Minute Noodles 70g",
        "Snacks",
        "1902",
        "pcs",
        "pcs",
        "12.00",
        "14.00",
        "14.00",
        "5.00",
        True,
    ),
    (
        "KIR-011",
        "8904004400105",
        "Haldiram Aloo Bhujia 200g",
        "Snacks",
        "210690",
        "pcs",
        "pcs",
        "46.00",
        "55.00",
        "52.00",
        "5.00",
        True,
    ),
    (
        "KIR-012",
        "8901314010018",
        "Colgate Strong Teeth 100g",
        "Personal Care",
        "3306",
        "pcs",
        "pcs",
        "54.00",
        "65.00",
        "62.00",
        "5.00",
        True,
    ),
    (
        "KIR-013",
        "8901030690013",
        "Lifebuoy Total Soap 125g",
        "Personal Care",
        "3401",
        "pcs",
        "pcs",
        "30.00",
        "38.00",
        "36.00",
        "5.00",
        True,
    ),
    (
        "KIR-014",
        "8901030710018",
        "Dove Hair Fall Shampoo 180ml",
        "Personal Care",
        "3305",
        "pcs",
        "pcs",
        "145.00",
        "185.00",
        "175.00",
        "5.00",
        True,
    ),
    (
        "KIR-015",
        "8901058000108",
        "Nescafe Classic Jar 45g",
        "Beverages",
        "2101",
        "pcs",
        "pcs",
        "142.00",
        "165.00",
        "160.00",
        "5.00",
        True,
    ),
    (
        "KIR-016",
        "8901764012015",
        "Thums Up 750ml",
        "Beverages",
        "22021010",
        "pcs",
        "pcs",
        "34.00",
        "45.00",
        "45.00",
        "40.00",
        True,
    ),
    (
        "KIR-017",
        "8901030790010",
        "Vim Dishwash Gel 250ml",
        "Home Care",
        "3402",
        "pcs",
        "pcs",
        "49.00",
        "60.00",
        "58.00",
        "18.00",
        True,
    ),
    (
        "KIR-018",
        "8902519001012",
        "Classmate Notebook 172p",
        "Stationery",
        "4820",
        "pcs",
        "pcs",
        "42.00",
        "55.00",
        "50.00",
        "0.00",
        True,
    ),
    (
        "KIR-019",
        "8901537010019",
        "India Gate Basmati Classic 1kg",
        "Staples",
        "1006",
        "pcs",
        "pcs",
        "165.00",
        "210.00",
        "195.00",
        "5.00",
        True,
    ),
    (
        "KIR-020",
        "8904043901015",
        "Tata Salt 1kg",
        "Staples",
        "2501",
        "pcs",
        "pcs",
        "23.00",
        "28.00",
        "27.00",
        "0.00",
        True,
    ),
]

# Restaurant raw ingredients (track_inventory=True, is_composite_recipe=False)
RESTAURANT_INGREDIENTS = [
    ("ING-BATTER", "Dosa Batter (Raw)", "Raw Ingredients", "190590", "g", "0.08", "0.00"),
    ("ING-POTATO", "Potatoes (Raw)", "Raw Ingredients", "0701", "g", "0.03", "0.00"),
    ("ING-ONION", "Onions (Raw)", "Raw Ingredients", "0703", "g", "0.04", "0.00"),
    ("ING-MILK", "Full Cream Milk (Raw)", "Raw Ingredients", "0401", "ml", "0.06", "0.00"),
    ("ING-TEA", "Assam Tea Powder (Raw)", "Raw Ingredients", "0902", "g", "0.45", "5.00"),
    ("ING-SUGAR", "Sugar (Raw)", "Raw Ingredients", "1701", "g", "0.04", "5.00"),
    ("ING-OIL", "Cooking Oil (Raw)", "Raw Ingredients", "1512", "ml", "0.14", "5.00"),
    ("ING-PANEER", "Fresh Paneer (Raw)", "Raw Ingredients", "040610", "g", "0.42", "0.00"),
]

# Restaurant menu dishes (is_composite_recipe=True) + recipe ingredient qty in base_unit (g/ml)
RESTAURANT_DISHES = [
    (
        "RST-001",
        "Masala Dosa",
        "South Indian",
        "996331",
        "95.00",
        [("ING-BATTER", "200"), ("ING-POTATO", "80"), ("ING-OIL", "15")],
    ),
    (
        "RST-002",
        "Plain Sada Dosa",
        "South Indian",
        "996331",
        "65.00",
        [("ING-BATTER", "180"), ("ING-OIL", "10")],
    ),
    (
        "RST-003",
        "Cutting Chai",
        "Beverages",
        "996331",
        "20.00",
        [("ING-MILK", "100"), ("ING-TEA", "5"), ("ING-SUGAR", "10")],
    ),
    (
        "RST-004",
        "Filter Coffee",
        "Beverages",
        "996331",
        "35.00",
        [("ING-MILK", "120"), ("ING-SUGAR", "10")],
    ),
    (
        "RST-005",
        "Kanda Poha",
        "Breakfast",
        "996331",
        "40.00",
        [("ING-ONION", "35"), ("ING-OIL", "10")],
    ),
    ("RST-006", "Vada Pav", "Snacks", "996331", "25.00", [("ING-POTATO", "75"), ("ING-OIL", "20")]),
    (
        "RST-007",
        "Paneer Butter Masala",
        "Main Course",
        "996331",
        "220.00",
        [("ING-PANEER", "150"), ("ING-ONION", "60"), ("ING-OIL", "20")],
    ),
    ("RST-008", "Butter Naan", "Breads", "996331", "45.00", [("ING-OIL", "8")]),
    (
        "RST-009",
        "Paneer Bhurji",
        "Main Course",
        "996331",
        "180.00",
        [("ING-PANEER", "120"), ("ING-ONION", "50"), ("ING-OIL", "15")],
    ),
    (
        "RST-010",
        "Cold Coffee",
        "Beverages",
        "996331",
        "90.00",
        [("ING-MILK", "220"), ("ING-SUGAR", "15")],
    ),
    (
        "RST-011",
        "Aloo Paratha",
        "Breakfast",
        "996331",
        "70.00",
        [("ING-POTATO", "100"), ("ING-OIL", "12")],
    ),
    (
        "RST-012",
        "Sweet Lassi",
        "Beverages",
        "996331",
        "60.00",
        [("ING-MILK", "200"), ("ING-SUGAR", "20")],
    ),
]

# Medical SKUs: (sku, name, cat, hsn, salt, schedule, base_u, sale_u, strip_qty, pur, mrp, sell)
MEDICAL_ITEMS = [
    (
        "MED-001",
        "Dolo 650 Tablet",
        "Analgesics",
        "3004",
        "Paracetamol 650mg",
        None,
        "tab",
        "strip",
        15,
        "25.00",
        "33.76",
        "33.76",
    ),
    (
        "MED-002",
        "Crocin Advance 500",
        "Analgesics",
        "3004",
        "Paracetamol 500mg",
        None,
        "tab",
        "strip",
        15,
        "18.00",
        "24.00",
        "24.00",
    ),
    (
        "MED-003",
        "Azithral 500 Tablet",
        "Antibiotics",
        "3004",
        "Azithromycin 500mg",
        "H",
        "tab",
        "strip",
        5,
        "95.00",
        "131.00",
        "125.00",
    ),
    (
        "MED-004",
        "Augmentin 625 Duo",
        "Antibiotics",
        "3004",
        "Amoxicillin 500mg + Clavulanic Acid 125mg",
        "H",
        "tab",
        "strip",
        10,
        "165.00",
        "223.00",
        "210.00",
    ),
    (
        "MED-005",
        "Pan-D Capsule",
        "Gastro",
        "3004",
        "Pantoprazole 40mg + Domperidone 30mg",
        "H",
        "tab",
        "strip",
        15,
        "148.00",
        "210.00",
        "199.00",
    ),
    (
        "MED-006",
        "Allegra 120 Tablet",
        "Allergy",
        "3004",
        "Fexofenadine 120mg",
        None,
        "tab",
        "strip",
        10,
        "160.00",
        "218.00",
        "205.00",
    ),
    (
        "MED-007",
        "Glycomet 500 SR",
        "Diabetes",
        "3004",
        "Metformin 500mg Sustained Release",
        "H",
        "tab",
        "strip",
        20,
        "34.00",
        "46.00",
        "44.00",
    ),
    (
        "MED-008",
        "Atorva 10 Tablet",
        "Cardiac",
        "3004",
        "Atorvastatin 10mg",
        "H",
        "tab",
        "strip",
        15,
        "58.00",
        "82.00",
        "78.00",
    ),
    (
        "MED-009",
        "Cetzine 10 Tablet",
        "Allergy",
        "3004",
        "Cetirizine 10mg",
        None,
        "tab",
        "strip",
        10,
        "14.00",
        "21.00",
        "20.00",
    ),
    (
        "MED-010",
        "Montair LC Tablet",
        "Respiratory",
        "3004",
        "Montelukast 10mg + Levocetirizine 5mg",
        "H",
        "tab",
        "strip",
        10,
        "155.00",
        "212.00",
        "198.00",
    ),
    (
        "MED-011",
        "Shelcal 500 Tablet",
        "Supplements",
        "3004",
        "Calcium 500mg + Vitamin D3",
        None,
        "tab",
        "strip",
        15,
        "98.00",
        "131.00",
        "125.00",
    ),
    (
        "MED-012",
        "Becosules Z Capsule",
        "Supplements",
        "3004",
        "Vitamin B Complex + Vitamin C + Zinc",
        None,
        "tab",
        "strip",
        20,
        "38.00",
        "51.00",
        "49.00",
    ),
    (
        "MED-013",
        "Ecosprin 75 Tablet",
        "Cardiac",
        "3004",
        "Aspirin 75mg",
        None,
        "tab",
        "strip",
        14,
        "4.00",
        "6.20",
        "6.00",
    ),
    (
        "MED-014",
        "Zincovit Tablet",
        "Supplements",
        "3004",
        "Multivitamin + Multimineral + Grape Seed",
        None,
        "tab",
        "strip",
        15,
        "82.00",
        "110.00",
        "105.00",
    ),
    (
        "MED-015",
        "Electral ORS 21.8g",
        "Hydration",
        "210690",
        "Oral Rehydration Salts IP",
        None,
        "pcs",
        "pcs",
        None,
        "16.00",
        "22.00",
        "22.00",
    ),
    (
        "MED-016",
        "Digene Gel Mint 200ml",
        "Gastro",
        "3004",
        "Dried Aluminium Hydroxide + Magnesium",
        None,
        "pcs",
        "pcs",
        None,
        "118.00",
        "155.00",
        "149.00",
    ),
    (
        "MED-017",
        "Volini Pain Spray 60g",
        "Pain Relief",
        "3004",
        "Diclofenac Diethylamine + Methyl Salicylate",
        None,
        "pcs",
        "pcs",
        None,
        "172.00",
        "225.00",
        "215.00",
    ),
    (
        "MED-018",
        "Betadine Solution 100ml",
        "Antiseptic",
        "3004",
        "Povidone Iodine 10%",
        None,
        "pcs",
        "pcs",
        None,
        "115.00",
        "148.00",
        "140.00",
    ),
    (
        "MED-019",
        "Accu-Chek Active 50 Strips",
        "Diagnostics",
        "9027",
        "Blood Glucose Test Strips",
        None,
        "pcs",
        "pcs",
        None,
        "780.00",
        "1049.00",
        "980.00",
    ),
    (
        "MED-020",
        "Digital Clinical Thermometer",
        "Devices",
        "9025",
        "Digital Temperature Sensor",
        None,
        "pcs",
        "pcs",
        None,
        "145.00",
        "210.00",
        "195.00",
    ),
]


async def _ensure_category(
    session: AsyncSession, store_id: UUID, cache: dict[str, Category], name: str
) -> tuple[Category, bool]:
    key = name.lower()
    if key in cache:
        return cache[key], False
    cat = Category(store_id=store_id, name=name)
    session.add(cat)
    await session.flush()
    cache[key] = cat
    return cat, True


async def _ensure_conversion(
    session: AsyncSession,
    *,
    store_id: UUID,
    product_id: UUID | None,
    from_unit_id: UUID,
    to_unit_id: UUID,
    multiplier: Decimal,
) -> bool:
    existing = (
        await session.execute(
            select(UnitConversion).where(
                UnitConversion.product_id == product_id
                if product_id is not None
                else UnitConversion.product_id.is_(None),
                UnitConversion.from_unit_id == from_unit_id,
                UnitConversion.to_unit_id == to_unit_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return False
    session.add(
        UnitConversion(
            store_id=store_id,
            product_id=product_id,
            from_unit_id=from_unit_id,
            to_unit_id=to_unit_id,
            multiplier=multiplier,
        )
    )
    return True


async def seed_demo_catalog(
    session: AsyncSession, *, store_id: UUID, preset: str
) -> DemoSeedResponse:
    """Idempotently seed ~20 realistic Indian items, unit conversions, and recipes for preset."""
    units_map = {u.code.lower(): u for u in (await session.execute(select(Unit))).scalars().all()}
    slabs = (
        (await session.execute(select(TaxSlab).where(TaxSlab.is_active.is_(True)))).scalars().all()
    )
    slab_by_rate = {s.rate_percent.quantize(Decimal("0.01")): s for s in slabs}
    fallback_slab = slab_by_rate.get(Decimal("5.00")) or slabs[0]

    cat_cache = {
        c.name.lower(): c for c in (await session.execute(select(Category))).scalars().all()
    }
    existing_by_sku: dict[str, Product] = {
        p.sku: p
        for p in (await session.execute(select(Product).where(Product.sku.is_not(None))))
        .scalars()
        .all()
        if p.sku
    }

    categories_created = 0
    products_created = 0
    conversions_created = 0
    recipes_created = 0

    # Global standard metric conversions (1 kg = 1000 g, 1 l = 1000 ml)
    if "kg" in units_map and "g" in units_map:
        if await _ensure_conversion(
            session,
            store_id=store_id,
            product_id=None,
            from_unit_id=units_map["kg"].id,
            to_unit_id=units_map["g"].id,
            multiplier=Decimal("1000.0000"),
        ):
            conversions_created += 1
    if "l" in units_map and "ml" in units_map:
        if await _ensure_conversion(
            session,
            store_id=store_id,
            product_id=None,
            from_unit_id=units_map["l"].id,
            to_unit_id=units_map["ml"].id,
            multiplier=Decimal("1000.0000"),
        ):
            conversions_created += 1

    if preset == "kirana":
        for (
            sku,
            barcode,
            name,
            cat_name,
            hsn,
            base_u,
            sale_u,
            pur,
            mrp,
            sell,
            rate,
            incl,
        ) in KIRANA_ITEMS:
            if sku in existing_by_sku:
                continue
            cat, created_cat = await _ensure_category(session, store_id, cat_cache, cat_name)
            if created_cat:
                categories_created += 1
            slab = slab_by_rate.get(Decimal(rate), fallback_slab)
            prod = Product(
                store_id=store_id,
                category_id=cat.id,
                sku=sku,
                barcode=barcode,
                name=name,
                hsn_sac_code=hsn,
                base_unit_id=units_map[base_u].id,
                sale_unit_id=units_map[sale_u].id,
                purchase_price=Decimal(pur),
                mrp=Decimal(mrp) if mrp else None,
                selling_price=Decimal(sell),
                tax_slab_id=slab.id,
                tax_inclusive=incl,
                track_inventory=True,
                has_batches=False,
                is_composite_recipe=False,
            )
            session.add(prod)
            existing_by_sku[sku] = prod
            products_created += 1

    elif preset == "restaurant":
        for sku, name, cat_name, hsn, unit_code, pur, rate in RESTAURANT_INGREDIENTS:
            if sku in existing_by_sku:
                continue
            cat, created_cat = await _ensure_category(session, store_id, cat_cache, cat_name)
            if created_cat:
                categories_created += 1
            slab = slab_by_rate.get(Decimal(rate), fallback_slab)
            ing = Product(
                store_id=store_id,
                category_id=cat.id,
                sku=sku,
                name=name,
                hsn_sac_code=hsn,
                base_unit_id=units_map[unit_code].id,
                sale_unit_id=units_map[unit_code].id,
                purchase_price=Decimal(pur),
                selling_price=Decimal("0.00"),
                tax_slab_id=slab.id,
                tax_inclusive=True,
                track_inventory=True,
                is_composite_recipe=False,
            )
            session.add(ing)
            await session.flush()
            existing_by_sku[sku] = ing
            products_created += 1

        plate_unit = units_map["plate"]
        gst5_slab = slab_by_rate.get(Decimal("5.00"), fallback_slab)
        station_by_cat = {
            "Beverages": "beverages",
            "Breads": "tandoor",
        }
        for sku, name, cat_name, sac, sell, ing_list in RESTAURANT_DISHES:
            dish = existing_by_sku.get(sku)
            default_station = (
                "tandoor" if sku == "RST-011" else station_by_cat.get(cat_name, "main_kitchen")
            )
            if dish is None:
                cat, created_cat = await _ensure_category(session, store_id, cat_cache, cat_name)
                if created_cat:
                    categories_created += 1
                dish = Product(
                    store_id=store_id,
                    category_id=cat.id,
                    sku=sku,
                    name=name,
                    hsn_sac_code=sac,
                    kitchen_station=default_station,
                    base_unit_id=plate_unit.id,
                    sale_unit_id=plate_unit.id,
                    purchase_price=Decimal("0.00"),
                    selling_price=Decimal(sell),
                    tax_slab_id=gst5_slab.id,
                    tax_inclusive=False,
                    track_inventory=False,
                    is_composite_recipe=True,
                )
                session.add(dish)
                await session.flush()
                existing_by_sku[sku] = dish
                products_created += 1
            elif not dish.kitchen_station:
                dish.kitchen_station = default_station

            existing_recipe = (
                await session.execute(select(Recipe).where(Recipe.finished_product_id == dish.id))
            ).scalar_one_or_none()
            if existing_recipe is None:
                recipe = Recipe(
                    store_id=store_id,
                    finished_product_id=dish.id,
                    yield_qty_base=Decimal("1.0000"),
                    notes=f"Standard 1-plate recipe for {name}",
                )
                session.add(recipe)
                await session.flush()
                for ing_sku, qty_str in ing_list:
                    ing_prod = existing_by_sku[ing_sku]
                    session.add(
                        RecipeItem(
                            store_id=store_id,
                            recipe_id=recipe.id,
                            ingredient_product_id=ing_prod.id,
                            qty_in_base_unit=Decimal(qty_str),
                        )
                    )
                recipes_created += 1

    else:  # medical
        gst5_slab = slab_by_rate.get(Decimal("5.00"), fallback_slab)
        for (
            sku,
            name,
            cat_name,
            hsn,
            salt,
            sched,
            base_u,
            sale_u,
            strip_qty,
            pur,
            mrp,
            sell,
        ) in MEDICAL_ITEMS:
            prod = existing_by_sku.get(sku)
            if prod is None:
                cat, created_cat = await _ensure_category(session, store_id, cat_cache, cat_name)
                if created_cat:
                    categories_created += 1
                prod = Product(
                    store_id=store_id,
                    category_id=cat.id,
                    sku=sku,
                    name=name,
                    hsn_sac_code=hsn,
                    salt_composition=salt,
                    drug_schedule=sched,
                    base_unit_id=units_map[base_u].id,
                    sale_unit_id=units_map[sale_u].id,
                    purchase_price=Decimal(pur),
                    mrp=Decimal(mrp),
                    selling_price=Decimal(sell),
                    tax_slab_id=gst5_slab.id,
                    tax_inclusive=True,
                    track_inventory=True,
                    has_batches=True,
                    is_composite_recipe=False,
                )
                session.add(prod)
                await session.flush()
                existing_by_sku[sku] = prod
                products_created += 1

            if strip_qty is not None and base_u != sale_u:
                if await _ensure_conversion(
                    session,
                    store_id=store_id,
                    product_id=prod.id,
                    from_unit_id=units_map[sale_u].id,
                    to_unit_id=units_map[base_u].id,
                    multiplier=Decimal(str(strip_qty)),
                ):
                    conversions_created += 1

    await session.flush()
    return DemoSeedResponse(
        preset=preset,
        categories_created=categories_created,
        products_created=products_created,
        conversions_created=conversions_created,
        recipes_created=recipes_created,
    )
