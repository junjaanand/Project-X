"""Append-only stock ledger (single source of truth), balance cache, and reconcile_stock."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.errors import DomainError
from app.engine.outbox import enqueue_outbox_event
from app.models.foundation import AuditLog
from app.models.inventory_orders import Batch, StockBalance, StockLedger

QTY_SCALE = Decimal("0.0001")
COST_SCALE = Decimal("0.01")


@dataclass(frozen=True)
class ProductDrift:
    product_id: UUID
    ledger_sum: Decimal
    balance_qty: Decimal
    drift: Decimal


@dataclass(frozen=True)
class BatchDrift:
    batch_id: UUID
    ledger_sum: Decimal
    batch_qty: Decimal
    drift: Decimal


@dataclass(frozen=True)
class ReconcileReport:
    store_id: UUID
    checked_products: int
    checked_batches: int
    balance_drifts: list[ProductDrift]
    batch_drifts: list[BatchDrift]

    @property
    def is_clean(self) -> bool:
        return len(self.balance_drifts) == 0 and len(self.batch_drifts) == 0


async def prepare_locked_balances(
    session: AsyncSession,
    *,
    store_id: UUID,
    product_ids: list[UUID],
) -> dict[UUID, StockBalance]:
    """Ensure and row-lock all StockBalance rows for product_ids in ascending order."""
    unique_ids = sorted(set(product_ids), key=lambda pid: str(pid))
    if not unique_ids:
        return {}

    rows = (
        (
            await session.execute(
                select(StockBalance)
                .where(StockBalance.store_id == store_id, StockBalance.product_id.in_(unique_ids))
                .order_by(StockBalance.product_id.asc())
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    balances = {row.product_id: row for row in rows}
    missing = [pid for pid in unique_ids if pid not in balances]
    if missing:
        await session.execute(
            pg_insert(StockBalance)
            .values(
                [
                    {
                        "store_id": store_id,
                        "product_id": pid,
                        "qty_on_hand_base": Decimal("0.0000"),
                        "avg_cost": Decimal("0.00"),
                    }
                    for pid in missing
                ]
            )
            .on_conflict_do_nothing(index_elements=["store_id", "product_id"])
        )
        rows = (
            (
                await session.execute(
                    select(StockBalance)
                    .where(
                        StockBalance.store_id == store_id,
                        StockBalance.product_id.in_(unique_ids),
                    )
                    .order_by(StockBalance.product_id.asc())
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            )
            .scalars()
            .all()
        )
        balances = {row.product_id: row for row in rows}
    return balances


async def record_movement(
    session: AsyncSession,
    *,
    store_id: UUID,
    product_id: UUID,
    movement_type: str,
    qty_delta_base: Decimal,
    unit_cost: Decimal = Decimal("0.00"),
    reference_type: str = "manual",
    reference_id: UUID | None = None,
    batch_id: UUID | None = None,
    notes: str | None = None,
    created_by: UUID | None = None,
    allow_negative_stock: bool = False,
    fallback_unit_cost: Decimal = Decimal("0.00"),
    prefetched_balance: StockBalance | None = None,
    defer_flush: bool = False,
) -> tuple[StockLedger, StockBalance]:
    """Append an immutable stock_ledger row and update stock_balances (+ batch) atomically.

    Uses INSERT ... ON CONFLICT DO NOTHING + SELECT ... FOR UPDATE on stock_balances so parallel
    checkouts serialize cleanly per product without lost updates or phantom drift.
    """
    delta = qty_delta_base.quantize(QTY_SCALE, rounding=ROUND_HALF_UP)
    if delta == Decimal("0.0000"):
        raise DomainError("ZERO_MOVEMENT", "Stock movement quantity cannot be zero.")

    cost = unit_cost.quantize(COST_SCALE, rounding=ROUND_HALF_UP)
    fallback_cost = fallback_unit_cost.quantize(COST_SCALE, rounding=ROUND_HALF_UP)
    if cost < Decimal("0.00") or fallback_cost < Decimal("0.00"):
        raise DomainError("NEGATIVE_COST", "Unit cost cannot be negative.")

    if prefetched_balance is not None:
        balance = prefetched_balance
    else:
        balance = (
            await session.execute(
                select(StockBalance)
                .where(StockBalance.store_id == store_id, StockBalance.product_id == product_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if balance is None:
            # Cold-start balance row: serialize concurrent creators safely
            await session.execute(
                pg_insert(StockBalance)
                .values(
                    store_id=store_id,
                    product_id=product_id,
                    qty_on_hand_base=Decimal("0.0000"),
                    avg_cost=Decimal("0.00"),
                )
                .on_conflict_do_nothing(index_elements=["store_id", "product_id"])
            )
            balance = (
                await session.execute(
                    select(StockBalance)
                    .where(
                        StockBalance.store_id == store_id,
                        StockBalance.product_id == product_id,
                    )
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one()

    batch: Batch | None = None
    if batch_id is not None:
        batch = (
            await session.execute(
                select(Batch)
                .where(Batch.id == batch_id, Batch.product_id == product_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if batch is None:
            raise DomainError("BATCH_NOT_FOUND", "Referenced batch not found.", status_code=404)
        next_batch_qty = (batch.qty_remaining_base + delta).quantize(QTY_SCALE)
        if next_batch_qty < Decimal("0.0000") and not allow_negative_stock:
            raise DomainError(
                "INSUFFICIENT_BATCH_STOCK",
                f"Insufficient batch stock ({batch.batch_number}): "
                f"available {batch.qty_remaining_base}, requested {-delta}.",
                details={"batch_id": str(batch_id), "available": str(batch.qty_remaining_base)},
            )

    next_qty = (balance.qty_on_hand_base + delta).quantize(QTY_SCALE)
    if next_qty < Decimal("0.0000") and not allow_negative_stock:
        raise DomainError(
            "INSUFFICIENT_STOCK",
            f"Insufficient stock: available {balance.qty_on_hand_base}, requested {-delta}.",
            details={
                "product_id": str(product_id),
                "available": str(balance.qty_on_hand_base),
                "requested": str(-delta),
            },
        )

    if movement_type == "PURCHASE" and delta > Decimal("0.0000"):
        prev_qty = max(balance.qty_on_hand_base, Decimal("0.0000"))
        total_qty = prev_qty + delta
        if total_qty > Decimal("0.0000"):
            weighted = ((prev_qty * balance.avg_cost) + (delta * cost)) / total_qty
            balance.avg_cost = weighted.quantize(COST_SCALE, rounding=ROUND_HALF_UP)

    balance.qty_on_hand_base = next_qty
    balance.updated_at = datetime.now(UTC)

    if batch is not None:
        batch.qty_remaining_base = (batch.qty_remaining_base + delta).quantize(QTY_SCALE)

    ledger_row = StockLedger(
        store_id=store_id,
        product_id=product_id,
        batch_id=batch_id,
        movement_type=movement_type,
        qty_delta_base=delta,
        unit_cost=(
            cost
            if cost > Decimal("0.00")
            else (balance.avg_cost if balance.avg_cost > Decimal("0.00") else fallback_cost)
        ),
        reference_type=reference_type,
        reference_id=reference_id,
        notes=notes,
        created_by=created_by,
    )
    session.add(ledger_row)
    if not defer_flush:
        await session.flush()

    if next_qty < Decimal("0.0000"):
        await enqueue_outbox_event(
            session,
            store_id=store_id,
            event_type="NEGATIVE_STOCK",
            payload={
                "product_id": str(product_id),
                "qty_on_hand_base": str(next_qty),
                "reference_type": reference_type,
                "reference_id": str(reference_id) if reference_id else None,
            },
        )
        session.add(
            AuditLog(
                store_id=store_id,
                actor_user_id=created_by,
                action="inventory.negative_stock",
                entity_type="product",
                entity_id=str(product_id),
                metadata_json={"qty_on_hand_base": str(next_qty)},
            )
        )

    return ledger_row, balance


async def reconcile_stock(session: AsyncSession, *, store_id: UUID) -> ReconcileReport:
    """Compare append-only stock_ledger sums against stock_balances and batches caches."""
    ledger_prod_rows = (
        await session.execute(
            select(
                StockLedger.product_id, func.coalesce(func.sum(StockLedger.qty_delta_base), 0)
            ).group_by(StockLedger.product_id)
        )
    ).all()
    ledger_by_prod = {
        pid: Decimal(str(total)).quantize(QTY_SCALE) for pid, total in ledger_prod_rows
    }

    bal_rows = (await session.execute(select(StockBalance))).scalars().all()
    bal_by_prod = {b.product_id: b.qty_on_hand_base.quantize(QTY_SCALE) for b in bal_rows}

    all_prod_ids = sorted(set(ledger_by_prod.keys()) | set(bal_by_prod.keys()), key=str)
    balance_drifts: list[ProductDrift] = []
    for pid in all_prod_ids:
        l_sum = ledger_by_prod.get(pid, Decimal("0.0000"))
        b_qty = bal_by_prod.get(pid, Decimal("0.0000"))
        if l_sum != b_qty:
            balance_drifts.append(
                ProductDrift(
                    product_id=pid,
                    ledger_sum=l_sum,
                    balance_qty=b_qty,
                    drift=(b_qty - l_sum).quantize(QTY_SCALE),
                )
            )

    ledger_batch_rows = (
        await session.execute(
            select(StockLedger.batch_id, func.coalesce(func.sum(StockLedger.qty_delta_base), 0))
            .where(StockLedger.batch_id.is_not(None))
            .group_by(StockLedger.batch_id)
        )
    ).all()
    ledger_by_batch = {
        bid: Decimal(str(total)).quantize(QTY_SCALE) for bid, total in ledger_batch_rows if bid
    }

    batch_rows = (await session.execute(select(Batch))).scalars().all()
    qty_by_batch = {b.id: b.qty_remaining_base.quantize(QTY_SCALE) for b in batch_rows}

    all_batch_ids = sorted(set(ledger_by_batch.keys()) | set(qty_by_batch.keys()), key=str)
    batch_drifts: list[BatchDrift] = []
    for bid in all_batch_ids:
        l_sum = ledger_by_batch.get(bid, Decimal("0.0000"))
        b_qty = qty_by_batch.get(bid, Decimal("0.0000"))
        if l_sum != b_qty:
            batch_drifts.append(
                BatchDrift(
                    batch_id=bid,
                    ledger_sum=l_sum,
                    batch_qty=b_qty,
                    drift=(b_qty - l_sum).quantize(QTY_SCALE),
                )
            )

    return ReconcileReport(
        store_id=store_id,
        checked_products=len(all_prod_ids),
        checked_batches=len(all_batch_ids),
        balance_drifts=balance_drifts,
        batch_drifts=batch_drifts,
    )
