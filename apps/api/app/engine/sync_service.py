"""Day 8 offline sync service: block leasing, idempotent replay, TAX_DRIFT & stock alerts."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.billing_service import derive_document_type, record_split_payments
from app.engine.errors import DomainError
from app.engine.hooks import HookBus
from app.engine.invoice_numbering import (
    format_doc_number,
    lease_invoice_block,
    parse_doc_sequence,
)
from app.engine.order_lifecycle import (
    AddLineSpec,
    OrderLifecycleEngine,
    default_hook_bus,
    recompute_order_with_calc,
)
from app.engine.outbox import enqueue_outbox_event
from app.models.billing import Invoice, InvoiceBlock
from app.models.foundation import AuditLog, Device, Store, StoreConfig
from app.models.inventory_orders import Order
from app.schemas.sync import (
    NegativeStockAlertOut,
    SyncOrderIn,
    SyncOrderResultOut,
)
from app.services.onboarding import current_indian_financial_year

MONEY_SCALE = Decimal("0.01")


async def resolve_store_device(
    session: AsyncSession,
    *,
    store_id: UUID,
    requested_device_id: UUID | None,
    token_device_id: UUID | None,
) -> Device:
    target_id = requested_device_id or token_device_id
    if target_id is not None:
        dev = (
            await session.execute(
                select(Device).where(
                    Device.id == target_id,
                    Device.store_id == store_id,
                    Device.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if dev is None:
            raise DomainError(
                "DEVICE_NOT_FOUND", "Registered active device not found.", status_code=404
            )
        return dev

    dev = (
        await session.execute(
            select(Device)
            .where(Device.store_id == store_id, Device.is_active.is_(True))
            .order_by(Device.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if dev is None:
        raise DomainError(
            "NO_ACTIVE_DEVICE", "No active device registered for store.", status_code=404
        )
    return dev


async def lease_device_invoice_block(
    session: AsyncSession,
    *,
    store_id: UUID,
    device: Device,
    user_id: UUID | None,
    block_size: int = 50,
    min_remaining: int | None = None,
) -> InvoiceBlock:
    store = (await session.execute(select(Store).where(Store.id == store_id))).scalar_one()
    cfg_row = (
        await session.execute(select(StoreConfig).where(StoreConfig.store_id == store_id))
    ).scalar_one_or_none()
    cfg = cfg_row.config if cfg_row and isinstance(cfg_row.config, dict) else {}
    billing_cfg = cfg.get("billing", {}) if isinstance(cfg.get("billing"), dict) else {}
    _, counter_doc_type = derive_document_type(store, billing_cfg)
    fy = current_indian_financial_year()

    if min_remaining is not None:
        existing = (
            await session.execute(
                select(InvoiceBlock)
                .where(
                    InvoiceBlock.device_id == device.id,
                    InvoiceBlock.financial_year == fy,
                    InvoiceBlock.doc_type == counter_doc_type,
                )
                .order_by(InvoiceBlock.start_number.desc())
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if existing is not None:
            remaining = max(0, existing.end_number - existing.next_unused_number + 1)
            if remaining >= min_remaining:
                return existing

    block = await lease_invoice_block(
        session,
        store_id=store_id,
        device_id=device.id,
        device_code=device.device_code,
        doc_type=counter_doc_type,
        block_size=block_size,
    )
    session.add(
        AuditLog(
            store_id=store_id,
            actor_user_id=user_id,
            action="invoice_block.leased",
            entity_type="invoice_block",
            entity_id=str(block.id),
            metadata_json={
                "device_code": device.device_code,
                "series_code": block.series_code,
                "doc_type": block.doc_type,
                "start_number": block.start_number,
                "end_number": block.end_number,
            },
        )
    )
    return block


async def _find_existing_order(
    session: AsyncSession, *, item: SyncOrderIn
) -> Order | None:
    return (
        await session.execute(
            select(Order).where(
                or_(
                    Order.idempotency_key == item.idempotency_key,
                    Order.client_temp_id == item.client_temp_id,
                )
            )
        )
    ).scalar_one_or_none()


def _extract_alerts_from_sync_meta(meta: dict[str, object]) -> list[NegativeStockAlertOut]:
    raw = meta.get("negative_stock_alerts")
    if not isinstance(raw, list):
        return []
    alerts: list[NegativeStockAlertOut] = []
    for entry in raw:
        if isinstance(entry, dict) and entry.get("product_id"):
            alerts.append(
                NegativeStockAlertOut(
                    product_id=UUID(str(entry["product_id"])),
                    product_name=str(entry.get("product_name") or ""),
                    qty_on_hand_base=Decimal(str(entry.get("qty_on_hand_base") or "0.0000")),
                )
            )
    return alerts


async def sync_offline_orders(
    session: AsyncSession,
    *,
    store_id: UUID,
    user_id: UUID,
    device: Device,
    orders: list[SyncOrderIn],
    order_engine: OrderLifecycleEngine | None = None,
    hook_bus: HookBus | None = None,
) -> list[SyncOrderResultOut]:
    """Process offline queued orders in client_created_at order with full idempotent replay."""
    engine = order_engine or OrderLifecycleEngine()
    bus = hook_bus or default_hook_bus
    ordered = sorted(orders, key=lambda o: (o.client_created_at, str(o.client_temp_id)))

    results: list[SyncOrderResultOut] = []
    for item in ordered:
        existing = await _find_existing_order(session, item=item)
        if existing is not None:
            inv = (
                await session.execute(select(Invoice).where(Invoice.order_id == existing.id))
            ).scalar_one_or_none()
            if inv is None:
                raise DomainError(
                    "INVOICE_NOT_FOUND",
                    f"Synced order {existing.id} has no invoice record.",
                    status_code=500,
                )
            sync_meta = inv.sync_metadata if isinstance(inv.sync_metadata, dict) else {}
            prov = sync_meta.get("provisional_number")
            srv_total = sync_meta.get("server_grand_total")
            results.append(
                SyncOrderResultOut(
                    client_temp_id=item.client_temp_id,
                    idempotency_key=item.idempotency_key,
                    order_id=existing.id,
                    invoice_id=inv.id,
                    invoice_number=inv.invoice_number,
                    provisional_number=str(prov) if prov else None,
                    is_provisional=inv.is_provisional,
                    status=existing.status,
                    grand_total=inv.grand_total,
                    server_grand_total=Decimal(str(srv_total)) if srv_total else inv.grand_total,
                    tax_drift=inv.has_tax_drift,
                    negative_stock_alerts=_extract_alerts_from_sync_meta(sync_meta),
                    idempotent_replay=True,
                )
            )
            continue

        order, _ = await engine.create_draft(
            session,
            store_id=store_id,
            user_id=user_id,
            order_type=item.order_type,
            customer_id=item.customer_id,
            client_temp_id=item.client_temp_id,
            idempotency_key=item.idempotency_key,
            bill_discount=item.bill_discount,
            metadata={
                **(item.metadata or {}),
                "device_code": device.device_code,
                "synced_from_offline": True,
                "client_created_at": item.client_created_at.isoformat(),
            },
        )
        for line in item.lines:
            await engine._append_line_internal(
                session,
                order=order,
                user_id=user_id,
                spec=AddLineSpec(
                    product_id=line.product_id,
                    qty_sold=line.qty_sold,
                    sale_unit_id=line.sale_unit_id,
                    line_discount=line.line_discount,
                    batch_id=line.batch_id,
                    notes=line.notes,
                    unit_price_override=line.unit_price,
                ),
            )

        lines_list, server_calc, _, _ = await recompute_order_with_calc(session, order=order)
        server_grand = (
            server_calc.grand_total if server_calc is not None else order.grand_total
        ).quantize(MONEY_SCALE)
        server_tax = (
            server_calc.tax_total if server_calc is not None else order.tax_total
        ).quantize(MONEY_SCALE)
        client_grand = item.client_grand_total.quantize(MONEY_SCALE)
        client_tax = item.client_tax_total.quantize(MONEY_SCALE)

        rate_mismatch = any(
            line_in.client_tax_rate_percent is not None
            and line_in.client_tax_rate_percent.quantize(MONEY_SCALE)
            != db_line.tax_rate.quantize(MONEY_SCALE)
            for line_in, db_line in zip(item.lines, lines_list, strict=True)
        )
        has_tax_drift = (
            server_grand != client_grand or server_tax != client_tax or rate_mismatch
        )

        sync_meta: dict[str, object] = {
            "client_grand_total": str(client_grand),
            "server_grand_total": str(server_grand),
            "client_tax_total": str(client_tax),
            "server_tax_total": str(server_tax),
            "rate_mismatch": rate_mismatch,
        }

        forced_num: str | None = None
        forced_series: str = device.device_code
        forced_fy: str | None = None
        provisional_num: str | None = None

        if item.offline_invoice_number and not item.is_provisional:
            if item.invoice_block_id is None:
                raise DomainError(
                    "MISSING_INVOICE_BLOCK",
                    "Leased offline invoice number requires invoice_block_id.",
                    status_code=422,
                )
            block = (
                await session.execute(
                    select(InvoiceBlock)
                    .where(
                        InvoiceBlock.id == item.invoice_block_id,
                        InvoiceBlock.store_id == store_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if block is None:
                raise DomainError(
                    "INVALID_INVOICE_BLOCK",
                    "Referenced invoice block does not exist in this store.",
                    status_code=422,
                )
            seq = parse_doc_sequence(item.offline_invoice_number)
            if (
                seq is None
                or seq < block.start_number
                or seq > block.end_number
                or format_doc_number(block.prefix, block.financial_year, seq)
                != item.offline_invoice_number
            ):
                raise DomainError(
                    "INVALID_LEASED_INVOICE_NUMBER",
                    f"Number '{item.offline_invoice_number}' does not fit leased block range "
                    f"[{block.start_number}..{block.end_number}].",
                    status_code=422,
                )
            dup_inv = (
                await session.execute(
                    select(Invoice.id).where(
                        Invoice.invoice_number == item.offline_invoice_number
                    )
                )
            ).scalar_one_or_none()
            if dup_inv is not None:
                raise DomainError(
                    "DUPLICATE_OFFLINE_INVOICE_NUMBER",
                    f"Invoice number '{item.offline_invoice_number}' was already claimed.",
                    status_code=409,
                )
            block.next_unused_number = max(block.next_unused_number, seq + 1)
            forced_num = item.offline_invoice_number
            forced_series = block.series_code
            forced_fy = block.financial_year
        elif item.offline_invoice_number and item.is_provisional:
            provisional_num = item.offline_invoice_number
            sync_meta["provisional_number"] = provisional_num

        if has_tax_drift:
            await enqueue_outbox_event(
                session,
                store_id=store_id,
                event_type="TAX_DRIFT",
                payload={
                    "order_id": str(order.id),
                    "client_temp_id": str(item.client_temp_id),
                    "offline_invoice_number": forced_num or provisional_num,
                    "client_grand_total": str(client_grand),
                    "server_grand_total": str(server_grand),
                    "client_tax_total": str(client_tax),
                    "server_tax_total": str(server_tax),
                },
            )
            session.add(
                AuditLog(
                    store_id=store_id,
                    actor_user_id=user_id,
                    action="sync.tax_drift",
                    entity_type="order",
                    entity_id=str(order.id),
                    metadata_json={
                        "client_grand_total": str(client_grand),
                        "server_grand_total": str(server_grand),
                        "client_tax_total": str(client_tax),
                        "server_tax_total": str(server_tax),
                    },
                )
            )

        sync_opts = {
            "forced_invoice_number": forced_num,
            "forced_series_code": forced_series,
            "forced_fy": forced_fy,
            "is_provisional": bool(provisional_num),
            "has_tax_drift": has_tax_drift,
            "client_grand_total": str(client_grand),
            "client_tax_total": str(client_tax),
            "sync_metadata": sync_meta,
        }
        await engine.bill_order(
            session,
            order_id=order.id,
            expected_version=order.version,
            user_id=user_id,
            allow_negative_stock=True,
            buyer_name=item.buyer_name,
            buyer_phone=item.buyer_phone,
            buyer_gstin=item.buyer_gstin,
            place_of_supply_state=item.place_of_supply_state,
            series_code=forced_series,
            sync_invoice_opts=sync_opts,
        )

        invoice = (
            await session.execute(select(Invoice).where(Invoice.order_id == order.id))
        ).scalar_one()

        if item.payments:
            tenders = [(p.method, p.amount, p.reference_code) for p in item.payments]
            invoice, order, _ = await record_split_payments(
                session,
                store_id=store_id,
                invoice_id=invoice.id,
                tenders=tenders,
                user_id=user_id,
                hook_bus=bus,
            )

        inv_meta = invoice.sync_metadata if isinstance(invoice.sync_metadata, dict) else {}
        alerts = _extract_alerts_from_sync_meta(inv_meta)
        results.append(
            SyncOrderResultOut(
                client_temp_id=item.client_temp_id,
                idempotency_key=item.idempotency_key,
                order_id=order.id,
                invoice_id=invoice.id,
                invoice_number=invoice.invoice_number,
                provisional_number=provisional_num,
                is_provisional=invoice.is_provisional,
                status=order.status,
                grand_total=invoice.grand_total,
                server_grand_total=server_grand,
                tax_drift=has_tax_drift,
                negative_stock_alerts=alerts,
                idempotent_replay=False,
            )
        )

    device.last_sync_at = datetime.now(UTC)
    await session.flush()
    return results
