"""Day 11 Udhaar khata module: lifecycle hooks, collection receipts, and WhatsApp links."""

from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import quote
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.billing_service import _format_whatsapp_digits
from app.engine.errors import DomainError
from app.engine.hooks import HookContext
from app.engine.outbox import enqueue_outbox_event
from app.models.billing import CreditNote, Invoice, Payment
from app.models.foundation import AuditLog, Store, StoreConfig
from app.models.inventory_orders import Order
from app.models.parties_purchases import CreditLedger, Customer

MONEY_SCALE = Decimal("0.01")


async def get_party_totals(
    session: AsyncSession,
    *,
    party_type: str,
    party_id: UUID,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return (debit_sum, credit_sum, net_balance) for a customer or supplier."""
    stmt = select(
        func.coalesce(
            func.sum(case((CreditLedger.entry_type == "debit", CreditLedger.amount), else_=0)), 0
        ),
        func.coalesce(
            func.sum(case((CreditLedger.entry_type == "credit", CreditLedger.amount), else_=0)), 0
        ),
    ).where(CreditLedger.party_type == party_type, CreditLedger.party_id == party_id)
    deb_raw, cred_raw = (await session.execute(stmt)).one()
    deb = Decimal(str(deb_raw)).quantize(MONEY_SCALE)
    cred = Decimal(str(cred_raw)).quantize(MONEY_SCALE)
    # Customers owe deb - cred; Suppliers are owed cred - deb
    net = (deb - cred if party_type == "customer" else cred - deb).quantize(MONEY_SCALE)
    return deb, cred, net


async def get_batch_party_totals(
    session: AsyncSession,
    *,
    party_type: str,
    party_ids: list[UUID],
) -> dict[UUID, tuple[Decimal, Decimal, Decimal]]:
    if not party_ids:
        return {}
    stmt = (
        select(
            CreditLedger.party_id,
            func.coalesce(
                func.sum(
                    case((CreditLedger.entry_type == "debit", CreditLedger.amount), else_=0)
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case((CreditLedger.entry_type == "credit", CreditLedger.amount), else_=0)
                ),
                0,
            ),
        )
        .where(CreditLedger.party_type == party_type, CreditLedger.party_id.in_(party_ids))
        .group_by(CreditLedger.party_id)
    )
    out: dict[UUID, tuple[Decimal, Decimal, Decimal]] = {}
    for pid, deb_raw, cred_raw in (await session.execute(stmt)).all():
        deb = Decimal(str(deb_raw)).quantize(MONEY_SCALE)
        cred = Decimal(str(cred_raw)).quantize(MONEY_SCALE)
        net = (deb - cred if party_type == "customer" else cred - deb).quantize(MONEY_SCALE)
        out[pid] = (deb, cred, net)
    return out


def build_udhaar_upi_uri(
    store: Store,
    *,
    amount: Decimal,
    note: str = "Udhaar Payment",
    ref: str | None = None,
) -> str | None:
    if not store.upi_vpa or amount <= Decimal("0.00"):
        return None
    vpa = store.upi_vpa.strip()
    payee_name = quote((store.legal_name or store.name).strip(), safe="")
    am = f"{amount.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP):.2f}"
    tn = quote(note.strip()[:60], safe="")
    tr_part = f"&tr={quote(ref.strip()[:35], safe='')}" if ref and ref.strip() else ""
    return f"upi://pay?pa={quote(vpa, safe='@._-')}&pn={payee_name}{tr_part}&tn={tn}&am={am}&cu=INR"


def build_udhaar_reminder_urls(
    store: Store,
    customer: Customer,
    *,
    balance_due: Decimal,
) -> tuple[str | None, str | None]:
    """Return (upi_pay_uri, whatsapp_reminder_url) for outstanding Udhaar dues."""
    due = balance_due.quantize(MONEY_SCALE)
    if due <= Decimal("0.00"):
        return None, None
    upi_uri = build_udhaar_upi_uri(
        store,
        amount=due,
        note=f"Udhaar {customer.name}",
    )
    lines = [
        f"Namaste {customer.name},",
        f"Friendly payment reminder from *{store.name}*.",
        f"Pending Udhaar Balance: Rs. {due:.2f}",
    ]
    if upi_uri:
        lines.append(f"Pay directly via UPI: {upi_uri}")
    lines.append("Thank you!")
    text_param = quote("\n".join(lines), safe="")
    digits = _format_whatsapp_digits(customer.phone)
    wa_url = (
        f"https://wa.me/{digits}?text={text_param}"
        if digits
        else f"https://wa.me/?text={text_param}"
    )
    return upi_uri, wa_url


def build_collection_whatsapp_url(
    store: Store,
    customer: Customer,
    *,
    receipt_number: str,
    collected: Decimal,
    new_balance: Decimal,
    payment_mode: str,
) -> str:
    lines = [
        f"*{store.name}* — Payment Receipt ({receipt_number})",
        f"Received from: {customer.name}",
        f"Amount Received: Rs. {collected:.2f} ({payment_mode.upper()})",
        f"Remaining Balance: Rs. {new_balance:.2f}",
        "Thank you!",
    ]
    text_param = quote("\n".join(lines), safe="")
    digits = _format_whatsapp_digits(customer.phone)
    if digits:
        return f"https://wa.me/{digits}?text={text_param}"
    return f"https://wa.me/?text={text_param}"


async def hook_udhaar_on_payment(ctx: HookContext) -> None:
    """Debit customer's Udhaar khata atomically whenever a payment includes method='udhaar'."""
    payments: list[Payment] = ctx.data.get("payments") or []
    udhaar_rows = [p for p in payments if p.method == "udhaar"]
    if not udhaar_rows:
        return

    cfg_row = (
        await ctx.session.execute(select(StoreConfig).where(StoreConfig.store_id == ctx.store_id))
    ).scalar_one_or_none()
    cfg = cfg_row.config if cfg_row and isinstance(cfg_row.config, dict) else {}
    modules = cfg.get("modules", {}) if isinstance(cfg.get("modules"), dict) else {}
    if not modules.get("udhaar_credit", False):
        raise DomainError(
            "MODULE_DISABLED",
            "Udhaar credit module is disabled in store settings.",
            status_code=422,
        )

    order: Order = ctx.order
    invoice: Invoice | None = ctx.data.get("invoice")
    customer: Customer | None = None

    if order.customer_id is not None:
        customer = (
            await ctx.session.execute(
                select(Customer).where(Customer.id == order.customer_id).with_for_update()
            )
        ).scalar_one_or_none()
        if customer is None or not customer.is_active:
            raise DomainError(
                "CUSTOMER_NOT_FOUND",
                "Selected customer was not found or is inactive.",
                status_code=404,
            )
    elif invoice is not None and (invoice.buyer_name or invoice.buyer_phone):
        # Auto-resolve or create khata party when cashier supplied buyer name/phone inline
        clean_phone = invoice.buyer_phone.strip()[:32] if invoice.buyer_phone else None
        if clean_phone:
            customer = (
                await ctx.session.execute(
                    select(Customer).where(Customer.phone == clean_phone).with_for_update()
                )
            ).scalar_one_or_none()
        if customer is None:
            customer = Customer(
                store_id=ctx.store_id,
                name=(invoice.buyer_name or f"Customer {clean_phone}").strip()[:200],
                phone=clean_phone,
                gstin=invoice.buyer_gstin,
            )
            ctx.session.add(customer)
            await ctx.session.flush()
        order.customer_id = customer.id
    else:
        raise DomainError(
            "UDHAAR_CUSTOMER_REQUIRED",
            "Select or enter a Customer before recording an Udhaar (credit) sale.",
            status_code=422,
        )

    udhaar_total = sum((p.amount for p in udhaar_rows), Decimal("0.00")).quantize(MONEY_SCALE)
    if customer.credit_limit is not None:
        _, _, current_due = await get_party_totals(
            ctx.session, party_type="customer", party_id=customer.id
        )
        projected = (current_due + udhaar_total).quantize(MONEY_SCALE)
        if projected > customer.credit_limit:
            raise DomainError(
                "CREDIT_LIMIT_EXCEEDED",
                f"Udhaar limit exceeded for {customer.name}: "
                f"projected balance ₹{projected:.2f} exceeds limit ₹{customer.credit_limit:.2f}.",
                status_code=422,
                details={
                    "customer_id": str(customer.id),
                    "current_balance": str(current_due),
                    "attempted_udhaar": str(udhaar_total),
                    "credit_limit": str(customer.credit_limit),
                },
            )

    inv_num = invoice.invoice_number if invoice else str(order.id)[:8]
    entry = CreditLedger(
        store_id=ctx.store_id,
        party_type="customer",
        party_id=customer.id,
        entry_type="debit",
        payment_mode="udhaar",
        amount=udhaar_total,
        reference_type="invoice",
        reference_id=invoice.id if invoice else order.id,
        notes=f"Credit sale · {inv_num}",
        created_by=ctx.user_id,
    )
    ctx.session.add(entry)
    await ctx.session.flush()


async def hook_udhaar_on_void(ctx: HookContext) -> None:
    """Credit customer's Udhaar khata when a credit note refunds via 'udhaar_adjust'."""
    if ctx.data.get("mode") != "credit_note":
        return
    cn: CreditNote | None = ctx.data.get("credit_note")
    invoice: Invoice | None = ctx.data.get("invoice")
    if cn is None or cn.refund_method != "udhaar_adjust":
        return

    order: Order = ctx.order
    if order.customer_id is None:
        raise DomainError(
            "UDHAAR_CUSTOMER_REQUIRED",
            "Cannot issue 'udhaar_adjust' refund on an invoice with no linked Customer.",
            status_code=422,
        )

    customer = (
        await ctx.session.execute(
            select(Customer).where(Customer.id == order.customer_id).with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None:
        raise DomainError("CUSTOMER_NOT_FOUND", "Linked customer not found.", status_code=404)

    inv_num = invoice.invoice_number if invoice else ""
    ctx.session.add(
        CreditLedger(
            store_id=ctx.store_id,
            party_type="customer",
            party_id=customer.id,
            entry_type="credit",
            payment_mode="udhaar_adjust",
            amount=cn.refund_total,
            reference_type="credit_note",
            reference_id=cn.id,
            receipt_number=cn.credit_note_number,
            notes=f"Return credit {cn.credit_note_number} against {inv_num}",
            created_by=ctx.user_id,
        )
    )
    await ctx.session.flush()


async def record_udhaar_collection(
    session: AsyncSession,
    *,
    store_id: UUID,
    customer_id: UUID,
    user_id: UUID | None,
    amount: Decimal,
    payment_mode: str,
    reference_code: str | None = None,
    notes: str | None = None,
) -> tuple[CreditLedger, Customer, Store, Decimal, Decimal]:
    """Record a payment collection against customer's Udhaar khata and issue COL-xxxx receipt."""
    amt = amount.quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)
    if amt <= Decimal("0.00"):
        raise DomainError("INVALID_COLLECTION_AMOUNT", "Collection amount must be positive.")

    # Lock Store row for sequential store-scoped receipt numbering + Customer FOR UPDATE
    store = (
        await session.execute(select(Store).where(Store.id == store_id).with_for_update())
    ).scalar_one()
    customer = (
        await session.execute(
            select(Customer).where(Customer.id == customer_id).with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None:
        raise DomainError("CUSTOMER_NOT_FOUND", "Customer not found in store.", status_code=404)

    _, _, prev_balance = await get_party_totals(
        session, party_type="customer", party_id=customer.id
    )
    if prev_balance <= Decimal("0.00"):
        raise DomainError(
            "NO_OUTSTANDING_UDHAAR",
            f"{customer.name} has no pending Udhaar balance to collect.",
            status_code=422,
        )
    if amt > prev_balance:
        raise DomainError(
            "EXCEEDS_OUTSTANDING_UDHAAR",
            f"Collection ₹{amt:.2f} exceeds pending Udhaar ₹{prev_balance:.2f}.",
            status_code=422,
            details={"pending_balance": str(prev_balance), "attempted": str(amt)},
        )

    existing_cnt = (
        await session.execute(
            select(func.count(CreditLedger.id)).where(
                CreditLedger.party_type == "customer",
                CreditLedger.reference_type == "collection",
            )
        )
    ).scalar_one()
    receipt_number = f"COL-{int(existing_cnt) + 1:04d}"

    ref_suffix = (
        f" (Ref: {reference_code.strip()[:40]})"
        if reference_code and reference_code.strip()
        else ""
    )
    clean_note = f"{(notes or 'Udhaar collection').strip()}{ref_suffix}"[:240]

    entry = CreditLedger(
        store_id=store_id,
        party_type="customer",
        party_id=customer.id,
        entry_type="credit",
        payment_mode=payment_mode,
        amount=amt,
        reference_type="collection",
        receipt_number=receipt_number,
        notes=clean_note,
        created_by=user_id,
    )
    session.add(entry)
    await session.flush()

    new_balance = (prev_balance - amt).quantize(MONEY_SCALE)
    session.add(
        AuditLog(
            store_id=store_id,
            actor_user_id=user_id,
            action="udhaar.collected",
            entity_type="customer",
            entity_id=str(customer.id),
            metadata_json={
                "receipt_number": receipt_number,
                "amount": str(amt),
                "payment_mode": payment_mode,
                "previous_balance": str(prev_balance),
                "new_balance": str(new_balance),
            },
        )
    )
    await enqueue_outbox_event(
        session,
        store_id=store_id,
        event_type="udhaar.collected",
        payload={
            "customer_id": str(customer.id),
            "customer_name": customer.name,
            "receipt_number": receipt_number,
            "amount": str(amt),
            "new_balance": str(new_balance),
        },
    )
    return entry, customer, store, prev_balance, new_balance
