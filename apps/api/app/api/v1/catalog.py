"""Catalog, units/conversions, HSN lookup, recipes, CSV import, and demo seeding API."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import StoreContext, get_store_context, require_roles
from app.models.catalog import (
    Category,
    HsnRateMaster,
    Product,
    Recipe,
    RecipeItem,
    UnitConversion,
)
from app.models.foundation import AuditLog, StoreConfig
from app.models.onboarding_seed import TaxSlab, Unit
from app.schemas.catalog import (
    ApplyGstRateChangeRequest,
    ApplyGstRateChangeResponse,
    CategoryCreate,
    CategoryOut,
    CsvImportRequest,
    CsvImportResponse,
    DemoSeedRequest,
    DemoSeedResponse,
    HsnLookupOut,
    ProductCreate,
    ProductOut,
    ProductUpdate,
    RecipeItemOut,
    RecipeOut,
    RecipeUpsertRequest,
    TaxSlabOut,
    UnitConversionCreate,
    UnitConversionOut,
    UnitOut,
)
from app.services.catalog_csv import SAMPLE_CSV_TEMPLATE, import_products_csv
from app.services.catalog_demo import seed_demo_catalog

router = APIRouter(prefix="/catalog", tags=["catalog"])


async def _build_products_out(session: AsyncSession, products: list[Product]) -> list[ProductOut]:
    if not products:
        return []
    units = {u.id: u for u in (await session.execute(select(Unit))).scalars().all()}
    slabs = {s.id: s for s in (await session.execute(select(TaxSlab))).scalars().all()}
    cats = {c.id: c for c in (await session.execute(select(Category))).scalars().all()}

    product_ids = [p.id for p in products]
    recipes = (
        (await session.execute(select(Recipe).where(Recipe.finished_product_id.in_(product_ids))))
        .scalars()
        .all()
    )
    recipes_by_prod = {r.finished_product_id: r for r in recipes}
    recipe_ids = [r.id for r in recipes]

    items_by_recipe: dict[UUID, list[RecipeItemOut]] = {}
    if recipe_ids:
        item_rows = (
            await session.execute(
                select(RecipeItem, Product)
                .join(Product, Product.id == RecipeItem.ingredient_product_id)
                .where(RecipeItem.recipe_id.in_(recipe_ids))
            )
        ).all()
        for item, ing_prod in item_rows:
            ing_unit = units.get(ing_prod.base_unit_id)
            items_by_recipe.setdefault(item.recipe_id, []).append(
                RecipeItemOut(
                    id=item.id,
                    ingredient_product_id=item.ingredient_product_id,
                    ingredient_name=ing_prod.name,
                    ingredient_base_unit_code=ing_unit.code if ing_unit else "pcs",
                    qty_in_base_unit=item.qty_in_base_unit,
                )
            )

    out: list[ProductOut] = []
    for p in products:
        cat = cats.get(p.category_id) if p.category_id else None
        base_u = units[p.base_unit_id]
        sale_u = units[p.sale_unit_id]
        slab = slabs[p.tax_slab_id]
        rec = recipes_by_prod.get(p.id)
        rec_out = (
            RecipeOut(
                id=rec.id,
                finished_product_id=rec.finished_product_id,
                yield_qty_base=rec.yield_qty_base,
                notes=rec.notes,
                items=items_by_recipe.get(rec.id, []),
            )
            if rec
            else None
        )
        out.append(
            ProductOut(
                id=p.id,
                category_id=p.category_id,
                category_name=cat.name if cat else None,
                sku=p.sku,
                barcode=p.barcode,
                name=p.name,
                hsn_sac_code=p.hsn_sac_code,
                salt_composition=p.salt_composition,
                drug_schedule=p.drug_schedule,
                kitchen_station=p.kitchen_station,
                base_unit_id=p.base_unit_id,
                base_unit_code=base_u.code,
                sale_unit_id=p.sale_unit_id,
                sale_unit_code=sale_u.code,
                purchase_price=p.purchase_price,
                mrp=p.mrp,
                selling_price=p.selling_price,
                wholesale_price=p.wholesale_price,
                tax_slab_id=p.tax_slab_id,
                tax_slab_name=slab.name,
                tax_rate_percent=slab.rate_percent,
                tax_inclusive=p.tax_inclusive,
                track_inventory=p.track_inventory,
                has_batches=p.has_batches,
                is_composite_recipe=p.is_composite_recipe,
                low_stock_threshold=p.low_stock_threshold,
                image_url=p.image_url,
                is_active=p.is_active,
                updated_at=p.updated_at,
                recipe=rec_out,
            )
        )
    return out


@router.get("/units", response_model=list[UnitOut])
async def list_units(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> list[UnitOut]:
    units = (await ctx.session.execute(select(Unit).order_by(Unit.code.asc()))).scalars().all()
    return [
        UnitOut(id=u.id, code=u.code, name=u.name, allow_decimal=u.allow_decimal) for u in units
    ]


@router.get("/tax-slabs", response_model=list[TaxSlabOut])
async def list_tax_slabs(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    include_retired: bool = False,
) -> list[TaxSlabOut]:
    stmt = select(TaxSlab).order_by(TaxSlab.rate_percent.asc())
    if not include_retired:
        stmt = stmt.where(TaxSlab.is_active.is_(True))
    slabs = (await ctx.session.execute(stmt)).scalars().all()
    return [
        TaxSlabOut(
            id=s.id,
            name=s.name,
            rate_percent=s.rate_percent,
            is_active=s.is_active,
            effective_from=s.effective_from,
            effective_to=s.effective_to,
        )
        for s in slabs
    ]


@router.get("/hsn-lookup", response_model=list[HsnLookupOut])
async def lookup_hsn_rates(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    q: str = Query(default="", max_length=64),
) -> list[HsnLookupOut]:
    slabs = (
        (await ctx.session.execute(select(TaxSlab).where(TaxSlab.is_active.is_(True))))
        .scalars()
        .all()
    )
    slab_by_rate = {s.rate_percent.quantize(Decimal("0.01")): s.id for s in slabs}

    stmt = select(HsnRateMaster).where(HsnRateMaster.effective_to.is_(None))
    term = q.strip()
    if term:
        like_term = f"%{term}%"
        stmt = stmt.where(
            or_(
                HsnRateMaster.hsn_code.ilike(f"{term}%"),
                HsnRateMaster.description.ilike(like_term),
            )
        )
    rows = (
        (await ctx.session.execute(stmt.order_by(HsnRateMaster.hsn_code.asc()).limit(25)))
        .scalars()
        .all()
    )
    return [
        HsnLookupOut(
            hsn_code=r.hsn_code,
            description=r.description,
            rate_percent=r.rate_percent,
            category_hint=r.category_hint,
            effective_from=r.effective_from,
            matching_tax_slab_id=slab_by_rate.get(r.rate_percent.quantize(Decimal("0.01"))),
        )
        for r in rows
    ]


@router.post("/apply-gst-rate-change", response_model=ApplyGstRateChangeResponse)
async def apply_gst_rate_change(
    req: ApplyGstRateChangeRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> ApplyGstRateChangeResponse:
    target_slab = (
        await ctx.session.execute(
            select(TaxSlab).where(TaxSlab.id == req.target_tax_slab_id, TaxSlab.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if target_slab is None:
        raise HTTPException(status_code=404, detail="Target active tax slab not found.")

    products = (
        (
            await ctx.session.execute(
                select(Product).where(Product.hsn_sac_code == req.hsn_sac_code.strip())
            )
        )
        .scalars()
        .all()
    )
    now = datetime.now(UTC)
    for p in products:
        p.tax_slab_id = target_slab.id
        p.updated_at = now

    ctx.session.add(
        AuditLog(
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            action="catalog.gst_rate_applied",
            entity_type="hsn_sac",
            entity_id=req.hsn_sac_code.strip(),
            metadata_json={
                "target_tax_slab_id": str(target_slab.id),
                "target_rate": str(target_slab.rate_percent),
                "updated_count": len(products),
            },
        )
    )
    return ApplyGstRateChangeResponse(
        hsn_sac_code=req.hsn_sac_code.strip(),
        updated_products_count=len(products),
        target_tax_slab_name=target_slab.name,
        target_rate_percent=target_slab.rate_percent,
    )


@router.get("/categories", response_model=list[CategoryOut])
async def list_categories(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> list[CategoryOut]:
    cats = (
        (
            await ctx.session.execute(
                select(Category).order_by(Category.sort_order.asc(), Category.name.asc())
            )
        )
        .scalars()
        .all()
    )
    return [CategoryOut(id=c.id, name=c.name, sort_order=c.sort_order) for c in cats]


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
async def create_category(
    req: CategoryCreate,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> CategoryOut:
    cat = Category(store_id=ctx.store_id, name=req.name.strip(), sort_order=req.sort_order)
    ctx.session.add(cat)
    try:
        await ctx.session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Category name already exists in this store.",
        ) from exc
    return CategoryOut(id=cat.id, name=cat.name, sort_order=cat.sort_order)


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_category(
    category_id: UUID,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> Response:
    cat = (
        await ctx.session.execute(select(Category).where(Category.id == category_id))
    ).scalar_one_or_none()
    if cat is None:
        raise HTTPException(status_code=404, detail="Category not found.")
    await ctx.session.delete(cat)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/unit-conversions", response_model=list[UnitConversionOut])
async def list_unit_conversions(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    product_id: UUID | None = None,
) -> list[UnitConversionOut]:
    units = {u.id: u for u in (await ctx.session.execute(select(Unit))).scalars().all()}
    stmt = select(UnitConversion)
    if product_id is not None:
        stmt = stmt.where(
            or_(UnitConversion.product_id == product_id, UnitConversion.product_id.is_(None))
        )
    rows = (await ctx.session.execute(stmt)).scalars().all()
    return [
        UnitConversionOut(
            id=r.id,
            product_id=r.product_id,
            from_unit_id=r.from_unit_id,
            from_unit_code=units[r.from_unit_id].code,
            to_unit_id=r.to_unit_id,
            to_unit_code=units[r.to_unit_id].code,
            multiplier=r.multiplier,
        )
        for r in rows
    ]


@router.post(
    "/unit-conversions", response_model=UnitConversionOut, status_code=status.HTTP_201_CREATED
)
async def create_unit_conversion(
    req: UnitConversionCreate,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> UnitConversionOut:
    units = {u.id: u for u in (await ctx.session.execute(select(Unit))).scalars().all()}
    if req.from_unit_id not in units or req.to_unit_id not in units:
        raise HTTPException(status_code=404, detail="Unit not found in this store.")
    if req.product_id is not None:
        prod = (
            await ctx.session.execute(select(Product).where(Product.id == req.product_id))
        ).scalar_one_or_none()
        if prod is None:
            raise HTTPException(status_code=404, detail="Product not found in this store.")

    conv = UnitConversion(
        store_id=ctx.store_id,
        product_id=req.product_id,
        from_unit_id=req.from_unit_id,
        to_unit_id=req.to_unit_id,
        multiplier=req.multiplier,
    )
    ctx.session.add(conv)
    try:
        await ctx.session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This unit conversion already exists.",
        ) from exc
    return UnitConversionOut(
        id=conv.id,
        product_id=conv.product_id,
        from_unit_id=conv.from_unit_id,
        from_unit_code=units[conv.from_unit_id].code,
        to_unit_id=conv.to_unit_id,
        to_unit_code=units[conv.to_unit_id].code,
        multiplier=conv.multiplier,
    )


@router.get("/products", response_model=list[ProductOut])
async def list_products(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    q: str = Query(default="", max_length=120),
    category_id: UUID | None = None,
    include_inactive: bool = False,
) -> list[ProductOut]:
    stmt = select(Product)
    if not include_inactive:
        stmt = stmt.where(Product.is_active.is_(True))
    if category_id is not None:
        stmt = stmt.where(Product.category_id == category_id)
    term = q.strip()
    if term:
        like_term = f"%{term}%"
        stmt = stmt.where(
            or_(
                Product.name.ilike(like_term),
                Product.sku.ilike(like_term),
                Product.barcode.ilike(like_term),
                Product.salt_composition.ilike(like_term),
                Product.hsn_sac_code.ilike(f"{term}%"),
            )
        )
    products = (await ctx.session.execute(stmt.order_by(Product.name.asc()))).scalars().all()
    return await _build_products_out(ctx.session, list(products))


@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def create_product(
    req: ProductCreate,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> ProductOut:
    unit_ids = {
        u.id
        for u in (
            await ctx.session.execute(
                select(Unit).where(Unit.id.in_([req.base_unit_id, req.sale_unit_id]))
            )
        )
        .scalars()
        .all()
    }
    if req.base_unit_id not in unit_ids or req.sale_unit_id not in unit_ids:
        raise HTTPException(status_code=404, detail="Base or sale unit not found in store.")

    slab = (
        await ctx.session.execute(select(TaxSlab).where(TaxSlab.id == req.tax_slab_id))
    ).scalar_one_or_none()
    if slab is None:
        raise HTTPException(status_code=404, detail="Tax slab not found in store.")

    if req.category_id is not None:
        cat = (
            await ctx.session.execute(select(Category).where(Category.id == req.category_id))
        ).scalar_one_or_none()
        if cat is None:
            raise HTTPException(status_code=404, detail="Category not found in store.")

    product = Product(
        store_id=ctx.store_id,
        category_id=req.category_id,
        sku=req.sku,
        barcode=req.barcode,
        name=req.name,
        hsn_sac_code=req.hsn_sac_code,
        salt_composition=req.salt_composition,
        drug_schedule=req.drug_schedule,
        kitchen_station=req.kitchen_station,
        base_unit_id=req.base_unit_id,
        sale_unit_id=req.sale_unit_id,
        purchase_price=req.purchase_price,
        mrp=req.mrp,
        selling_price=req.selling_price,
        wholesale_price=req.wholesale_price,
        tax_slab_id=req.tax_slab_id,
        tax_inclusive=req.tax_inclusive,
        track_inventory=req.track_inventory,
        has_batches=req.has_batches,
        is_composite_recipe=req.is_composite_recipe,
        low_stock_threshold=req.low_stock_threshold,
        image_url=req.image_url,
    )
    ctx.session.add(product)
    try:
        await ctx.session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate SKU or barcode in this store.",
        ) from exc

    return (await _build_products_out(ctx.session, [product]))[0]


@router.patch("/products/{product_id}", response_model=ProductOut)
async def update_product(
    product_id: UUID,
    req: ProductUpdate,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> ProductOut:
    product = (
        await ctx.session.execute(select(Product).where(Product.id == product_id))
    ).scalar_one_or_none()
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")

    old_price = product.selling_price
    old_slab = product.tax_slab_id

    data = req.model_dump(exclude_unset=True)
    for field, val in data.items():
        if field == "sku" and val is not None:
            val = val.strip().upper() or None
        elif field == "name" and val is not None:
            val = val.strip()
        setattr(product, field, val)
    product.updated_at = datetime.now(UTC)

    try:
        await ctx.session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate SKU or barcode in this store.",
        ) from exc

    if old_price != product.selling_price or old_slab != product.tax_slab_id:
        ctx.session.add(
            AuditLog(
                store_id=ctx.store_id,
                actor_user_id=ctx.user_id,
                action="catalog.product_updated",
                entity_type="product",
                entity_id=str(product.id),
                metadata_json={
                    "old_price": str(old_price),
                    "new_price": str(product.selling_price),
                },
            )
        )
    return (await _build_products_out(ctx.session, [product]))[0]


@router.delete("/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_product(
    product_id: UUID,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> Response:
    product = (
        await ctx.session.execute(select(Product).where(Product.id == product_id))
    ).scalar_one_or_none()
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    product.is_active = False
    product.updated_at = datetime.now(UTC)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/products/{product_id}/recipe", response_model=RecipeOut)
async def upsert_product_recipe(
    product_id: UUID,
    req: RecipeUpsertRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> RecipeOut:
    finished = (
        await ctx.session.execute(select(Product).where(Product.id == product_id))
    ).scalar_one_or_none()
    if finished is None:
        raise HTTPException(status_code=404, detail="Finished product not found.")

    ing_ids = [item.ingredient_product_id for item in req.items]
    if product_id in ing_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A product cannot list itself as an ingredient.",
        )

    ing_products = {
        p.id: p
        for p in (await ctx.session.execute(select(Product).where(Product.id.in_(ing_ids))))
        .scalars()
        .all()
    }
    if len(ing_products) != len(set(ing_ids)):
        raise HTTPException(status_code=404, detail="One or more ingredient products not found.")

    recipe = (
        await ctx.session.execute(select(Recipe).where(Recipe.finished_product_id == product_id))
    ).scalar_one_or_none()
    if recipe is None:
        recipe = Recipe(
            store_id=ctx.store_id,
            finished_product_id=product_id,
            yield_qty_base=req.yield_qty_base,
            notes=req.notes,
        )
        ctx.session.add(recipe)
        await ctx.session.flush()
    else:
        recipe.yield_qty_base = req.yield_qty_base
        recipe.notes = req.notes
        existing_items = (
            (await ctx.session.execute(select(RecipeItem).where(RecipeItem.recipe_id == recipe.id)))
            .scalars()
            .all()
        )
        for old_item in existing_items:
            await ctx.session.delete(old_item)
        await ctx.session.flush()

    finished.is_composite_recipe = True
    units = {u.id: u for u in (await ctx.session.execute(select(Unit))).scalars().all()}
    item_outs: list[RecipeItemOut] = []
    for item in req.items:
        ri = RecipeItem(
            store_id=ctx.store_id,
            recipe_id=recipe.id,
            ingredient_product_id=item.ingredient_product_id,
            qty_in_base_unit=item.qty_in_base_unit,
        )
        ctx.session.add(ri)
        await ctx.session.flush()
        ing_p = ing_products[item.ingredient_product_id]
        item_outs.append(
            RecipeItemOut(
                id=ri.id,
                ingredient_product_id=ri.ingredient_product_id,
                ingredient_name=ing_p.name,
                ingredient_base_unit_code=units[ing_p.base_unit_id].code,
                qty_in_base_unit=ri.qty_in_base_unit,
            )
        )

    return RecipeOut(
        id=recipe.id,
        finished_product_id=recipe.finished_product_id,
        yield_qty_base=recipe.yield_qty_base,
        notes=recipe.notes,
        items=item_outs,
    )


@router.get("/csv-template")
async def download_csv_template() -> Response:
    return Response(
        content=SAMPLE_CSV_TEMPLATE,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="projectx_catalog_template.csv"'},
    )


@router.post("/import-csv", response_model=CsvImportResponse)
async def import_csv_text(
    req: CsvImportRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> CsvImportResponse:
    return await import_products_csv(ctx.session, store_id=ctx.store_id, csv_text=req.csv_text)


@router.post("/import-csv/upload", response_model=CsvImportResponse)
async def import_csv_file(
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
    file: Annotated[UploadFile, File()],
) -> CsvImportResponse:
    raw = await file.read()
    try:
        csv_text = raw.decode("utf-8")
    except UnicodeDecodeError:
        csv_text = raw.decode("latin-1")
    return await import_products_csv(ctx.session, store_id=ctx.store_id, csv_text=csv_text)


@router.post("/seed-demo", response_model=DemoSeedResponse)
async def seed_store_demo_catalog(
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
    req: DemoSeedRequest | None = None,
) -> DemoSeedResponse:
    preset = req.preset if req and req.preset else None
    if preset is None:
        cfg_row = (
            await ctx.session.execute(
                select(StoreConfig).where(StoreConfig.store_id == ctx.store_id)
            )
        ).scalar_one_or_none()
        preset = (
            cfg_row.config.get("store_type", "kirana")
            if cfg_row and isinstance(cfg_row.config, dict)
            else "kirana"
        )

    res = await seed_demo_catalog(ctx.session, store_id=ctx.store_id, preset=preset)
    ctx.session.add(
        AuditLog(
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            action="catalog.demo_seeded",
            entity_type="store",
            entity_id=str(ctx.store_id),
            metadata_json=res.model_dump(mode="json"),
        )
    )
    return res
