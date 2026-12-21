"""Recipe deduction hook subscriber: computes ingredient usage and deducts RECIPE_CONSUME."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.errors import DomainError
from app.engine.hooks import HookContext
from app.engine.inventory_ledger import prepare_locked_balances, record_movement
from app.models.catalog import Product, Recipe, RecipeItem
from app.models.foundation import StoreConfig
from app.models.inventory_orders import Order, OrderLine

QTY_SCALE = Decimal("0.0001")


@dataclass(frozen=True)
class IngredientConsumption:
    ingredient_id: UUID
    ingredient_name: str
    unit_cost: Decimal
    track_inventory: bool
    qty_base: Decimal


async def _load_store_modules(ctx: HookContext) -> dict[str, Any]:
    cfg = ctx.data.get("store_config")
    if isinstance(cfg, dict):
        mods = cfg.get("modules")
        return mods if isinstance(mods, dict) else {}

    cfg_row = (
        await ctx.session.execute(
            select(StoreConfig).where(StoreConfig.store_id == ctx.store_id)
        )
    ).scalar_one_or_none()
    full = cfg_row.config if cfg_row and isinstance(cfg_row.config, dict) else {}
    ctx.data["store_config"] = full
    mods = full.get("modules")
    return mods if isinstance(mods, dict) else {}


async def compute_recipe_requirements(
    session: AsyncSession,
    *,
    lines: list[OrderLine],
    products_map: dict[UUID, Product],
) -> list[IngredientConsumption]:
    """Compute sorted aggregated ingredient consumption for composite dishes in order lines."""
    composite_lines = [
        line
        for line in lines
        if line.product_id in products_map and products_map[line.product_id].is_composite_recipe
    ]
    if not composite_lines:
        return []

    finished_ids = list({line.product_id for line in composite_lines})
    recipes = {
        r.finished_product_id: r
        for r in (
            await session.execute(
                select(Recipe).where(Recipe.finished_product_id.in_(finished_ids))
            )
        )
        .scalars()
        .all()
    }
    recipe_ids = [r.id for r in recipes.values()]

    items_by_recipe: dict[UUID, list[tuple[RecipeItem, Product]]] = {}
    if recipe_ids:
        rows = (
            await session.execute(
                select(RecipeItem, Product)
                .join(Product, Product.id == RecipeItem.ingredient_product_id)
                .where(RecipeItem.recipe_id.in_(recipe_ids))
            )
        ).all()
        for item, ing_prod in rows:
            items_by_recipe.setdefault(item.recipe_id, []).append((item, ing_prod))

    aggregated: dict[UUID, Decimal] = {}
    meta: dict[UUID, Product] = {}

    for line in composite_lines:
        dish = products_map[line.product_id]
        recipe = recipes.get(dish.id)
        rec_items = items_by_recipe.get(recipe.id, []) if recipe else []
        if recipe is None or not rec_items:
            raise DomainError(
                "RECIPE_NOT_CONFIGURED",
                f"Composite dish '{dish.name}' has no recipe configured.",
                status_code=422,
            )
        for item, ing_prod in rec_items:
            consumed = (
                (line.qty_base * item.qty_in_base_unit) / recipe.yield_qty_base
            ).quantize(QTY_SCALE, rounding=ROUND_HALF_UP)
            if consumed <= Decimal("0.0000"):
                continue
            aggregated[ing_prod.id] = (
                aggregated.get(ing_prod.id, Decimal("0.0000")) + consumed
            ).quantize(QTY_SCALE, rounding=ROUND_HALF_UP)
            meta[ing_prod.id] = ing_prod

    return [
        IngredientConsumption(
            ingredient_id=ing_id,
            ingredient_name=meta[ing_id].name,
            unit_cost=meta[ing_id].purchase_price,
            track_inventory=meta[ing_id].track_inventory,
            qty_base=aggregated[ing_id],
        )
        for ing_id in sorted(aggregated.keys(), key=lambda uid: str(uid))
    ]


async def hook_recipe_preview_on_confirm(ctx: HookContext) -> None:
    """Compute ingredient requirements when a KOT round is confirmed."""
    modules = await _load_store_modules(ctx)
    if not modules.get("recipe_deduction", False):
        return

    lines: list[OrderLine] = ctx.data.get("confirmed_lines") or ctx.data.get("lines") or []
    products_map: dict[UUID, Product] = ctx.data.get("products_map") or {}
    reqs = await compute_recipe_requirements(
        ctx.session, lines=lines, products_map=products_map
    )
    ctx.data["recipe_consumption_preview"] = [
        {
            "ingredient_product_id": str(r.ingredient_id),
            "ingredient_name": r.ingredient_name,
            "qty_consumed_base": str(r.qty_base),
        }
        for r in reqs
    ]


async def hook_recipe_deduct_on_bill(ctx: HookContext) -> None:
    """Atomically deduct raw ingredients via RECIPE_CONSUME on bill creation."""
    modules = await _load_store_modules(ctx)
    if not modules.get("recipe_deduction", False):
        return

    order: Order = ctx.order
    lines: list[OrderLine] = ctx.data.get("lines") or []
    products_map: dict[UUID, Product] = ctx.data.get("products_map") or {}
    allow_negative: bool = bool(ctx.data.get("allow_negative_stock", False))
    neg_alerts: list[dict[str, str]] = ctx.data.setdefault("negative_stock_alerts", [])

    reqs = [
        r
        for r in await compute_recipe_requirements(
            ctx.session, lines=lines, products_map=products_map
        )
        if r.track_inventory
    ]
    if not reqs:
        return
    locked_balances = await prepare_locked_balances(
        ctx.session,
        store_id=ctx.store_id,
        product_ids=[r.ingredient_id for r in reqs],
    )
    for req in reqs:
        _, bal = await record_movement(
            ctx.session,
            store_id=ctx.store_id,
            product_id=req.ingredient_id,
            movement_type="RECIPE_CONSUME",
            qty_delta_base=-req.qty_base,
            unit_cost=req.unit_cost,
            reference_type="order",
            reference_id=order.id,
            notes=f"Recipe consume for order {str(order.id)[:8]}",
            created_by=ctx.user_id,
            allow_negative_stock=allow_negative,
            prefetched_balance=locked_balances[req.ingredient_id],
            defer_flush=True,
        )
        if bal.qty_on_hand_base < Decimal("0.0000"):
            neg_alerts.append(
                {
                    "product_id": str(req.ingredient_id),
                    "product_name": req.ingredient_name,
                    "qty_on_hand_base": str(bal.qty_on_hand_base),
                }
            )
    await ctx.session.flush()


async def hook_recipe_restore_on_void(ctx: HookContext) -> None:
    """Restore raw recipe ingredients via compensating RETURN when an unpaid bill is voided."""
    if ctx.data.get("mode") != "void":
        return
    modules = await _load_store_modules(ctx)
    if not modules.get("recipe_deduction", False):
        return

    lines: list[OrderLine] = ctx.data.get("lines") or []
    products_map: dict[UUID, Product] = ctx.data.get("products_map") or {}
    invoice = ctx.data.get("invoice")
    reason = str(ctx.data.get("reason") or "Unpaid bill voided")
    if not lines or not products_map or invoice is None:
        return

    reqs = await compute_recipe_requirements(
        ctx.session, lines=lines, products_map=products_map
    )
    for req in reqs:
        if not req.track_inventory:
            continue
        await record_movement(
            ctx.session,
            store_id=ctx.store_id,
            product_id=req.ingredient_id,
            movement_type="RETURN",
            qty_delta_base=req.qty_base,
            unit_cost=req.unit_cost,
            reference_type="invoice_void",
            reference_id=invoice.id,
            notes=f"Void recipe {invoice.invoice_number}: {reason[:100]}",
            created_by=ctx.user_id,
            allow_negative_stock=True,
        )
