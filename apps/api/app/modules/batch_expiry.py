"""Batch & Expiry hook subscribers: FEFO resolution, expiry block/warn, and Schedule H Rx gate."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.engine.errors import DomainError
from app.engine.hooks import HookContext
from app.models.catalog import Product
from app.models.foundation import StoreConfig
from app.models.inventory_orders import Batch, OrderLine

NEAR_EXPIRY_WARNING_DAYS = 30


async def _load_store_config(ctx: HookContext) -> dict[str, Any]:
    existing = ctx.data.get("store_config")
    if isinstance(existing, dict):
        return existing
    cfg_row = (
        await ctx.session.execute(
            select(StoreConfig).where(StoreConfig.store_id == ctx.store_id)
        )
    ).scalar_one_or_none()
    cfg = cfg_row.config if cfg_row and isinstance(cfg_row.config, dict) else {}
    ctx.data["store_config"] = cfg
    return cfg


def _near_expiry_payload(
    *, product: Product, batch: Batch, today_date: Any
) -> dict[str, Any] | None:
    if batch.expiry_date is None:
        return None
    days_left = (batch.expiry_date - today_date).days
    if days_left > NEAR_EXPIRY_WARNING_DAYS:
        return None
    return {
        "batch_id": str(batch.id),
        "batch_number": batch.batch_number,
        "product_id": str(product.id),
        "product_name": product.name,
        "expiry_date": batch.expiry_date.isoformat(),
        "days_to_expiry": days_left,
    }


async def hook_batch_expiry_before_add_line(ctx: HookContext) -> None:
    """Resolve FEFO batch (or validate explicit batch) after unit splitting (priority 20)."""
    cfg = await _load_store_config(ctx)
    modules = cfg.get("modules", {}) if isinstance(cfg.get("modules"), dict) else {}
    if not modules.get("batch_expiry", False):
        return

    product: Product = ctx.data["product"]
    if not product.track_inventory or not product.has_batches:
        return

    today = datetime.now(UTC).date()
    qty_base: Decimal = ctx.data["qty_base"]
    explicit_batch_id: UUID | None = ctx.data.get("batch_id")

    if explicit_batch_id is not None:
        batch = (
            await ctx.session.execute(
                select(Batch)
                .where(Batch.id == explicit_batch_id, Batch.product_id == product.id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if batch is None:
            raise DomainError(
                "BATCH_NOT_FOUND",
                f"Selected batch was not found for '{product.name}'.",
                status_code=404,
            )
        if batch.expiry_date is not None and batch.expiry_date < today:
            raise DomainError(
                "BATCH_EXPIRED",
                (
                    f"Batch {batch.batch_number} of '{product.name}' expired on "
                    f"{batch.expiry_date.isoformat()}."
                ),
                status_code=422,
                details={
                    "product_id": str(product.id),
                    "batch_id": str(batch.id),
                    "batch_number": batch.batch_number,
                    "expiry_date": batch.expiry_date.isoformat(),
                },
            )
        warn = _near_expiry_payload(product=product, batch=batch, today_date=today)
        if warn is not None:
            ctx.data["near_expiry_warning"] = warn
        return

    all_batches = list(
        (
            await ctx.session.execute(
                select(Batch)
                .where(Batch.product_id == product.id)
                .order_by(Batch.expiry_date.asc().nulls_last(), Batch.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    if not all_batches:
        return

    unexpired_positive = [
        b
        for b in all_batches
        if b.qty_remaining_base > Decimal("0.0000")
        and (b.expiry_date is None or b.expiry_date >= today)
    ]
    if not unexpired_positive:
        expired_positive = [
            b
            for b in all_batches
            if b.qty_remaining_base > Decimal("0.0000")
            and b.expiry_date is not None
            and b.expiry_date < today
        ]
        if expired_positive:
            first_exp = expired_positive[0]
            raise DomainError(
                "ALL_BATCHES_EXPIRED",
                (
                    f"All stocked batches of '{product.name}' are expired "
                    f"(e.g. {first_exp.batch_number}, exp {first_exp.expiry_date})."
                ),
                status_code=422,
                details={
                    "product_id": str(product.id),
                    "batch_id": str(first_exp.id),
                    "batch_number": first_exp.batch_number,
                    "expiry_date": first_exp.expiry_date.isoformat()
                    if first_exp.expiry_date
                    else None,
                },
            )
        return

    candidate = next(
        (b for b in unexpired_positive if b.qty_remaining_base >= qty_base),
        unexpired_positive[0],
    )
    chosen = (
        await ctx.session.execute(
            select(Batch).where(Batch.id == candidate.id).with_for_update()
        )
    ).scalar_one()
    ctx.data["batch_id"] = chosen.id
    warn = _near_expiry_payload(product=product, batch=chosen, today_date=today)
    if warn is not None:
        ctx.data["near_expiry_warning"] = warn


async def hook_batch_expiry_before_bill(ctx: HookContext) -> None:
    """Block expired batches on draft bills and enforce Doctor + Patient on scheduled drugs."""
    cfg = await _load_store_config(ctx)
    modules = cfg.get("modules", {}) if isinstance(cfg.get("modules"), dict) else {}
    if not modules.get("batch_expiry", False):
        return

    today = datetime.now(UTC).date()
    lines: list[OrderLine] = ctx.data.get("lines") or []
    products_map: dict[UUID, Product] = ctx.data.get("products_map") or {}

    batch_ids = list({ln.batch_id for ln in lines if ln.batch_id is not None})
    batches_by_id: dict[UUID, Batch] = {}
    if batch_ids:
        batches_by_id = {
            b.id: b
            for b in (await ctx.session.execute(select(Batch).where(Batch.id.in_(batch_ids))))
            .scalars()
            .all()
        }

    scheduled_products: list[Product] = []
    near_warnings: list[dict[str, Any]] = []
    seen_warn_batches: set[str] = set()

    for ln in lines:
        prod = products_map.get(ln.product_id)
        if prod is not None and prod.drug_schedule:
            scheduled_products.append(prod)
        if ln.batch_id is not None:
            batch = batches_by_id.get(ln.batch_id)
            if batch is not None:
                if batch.expiry_date is not None and batch.expiry_date < today:
                    raise DomainError(
                        "BATCH_EXPIRED",
                        (
                            f"Batch {batch.batch_number} of '{ln.product_name}' expired on "
                            f"{batch.expiry_date.isoformat()}."
                        ),
                        status_code=422,
                        details={
                            "product_id": str(ln.product_id),
                            "batch_id": str(batch.id),
                            "batch_number": batch.batch_number,
                            "expiry_date": batch.expiry_date.isoformat(),
                        },
                    )
                if prod is not None:
                    w = _near_expiry_payload(product=prod, batch=batch, today_date=today)
                    if w is not None and str(batch.id) not in seen_warn_batches:
                        seen_warn_batches.add(str(batch.id))
                        near_warnings.append(w)

    meta = dict(ctx.order.metadata_json or {})
    if near_warnings:
        meta["near_expiry_warnings"] = near_warnings

    if scheduled_products:
        doctor_name = str(meta.get("doctor_name") or "").strip()
        patient_name = str(meta.get("patient_name") or meta.get("buyer_name") or "").strip()
        if not doctor_name or not patient_name:
            first_med = scheduled_products[0]
            raise DomainError(
                "PRESCRIPTION_REQUIRED",
                (
                    f"Doctor name and Patient name are mandatory for Schedule "
                    f"{first_med.drug_schedule} drug '{first_med.name}'."
                ),
                status_code=422,
                details={
                    "product_id": str(first_med.id),
                    "drug_schedule": first_med.drug_schedule,
                    "missing_fields": [
                        name
                        for name, val in [
                            ("doctor_name", doctor_name),
                            ("patient_name", patient_name),
                        ]
                        if not val
                    ],
                },
            )
        meta["prescription_required"] = True
        meta["doctor_name"] = doctor_name
        meta["patient_name"] = patient_name
        if not meta.get("buyer_name"):
            meta["buyer_name"] = patient_name

    if meta != (ctx.order.metadata_json or {}):
        ctx.order.metadata_json = meta
