"""Customers, Udhaar Khata collections, WhatsApp reminders, and Suppliers endpoints."""

from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import StoreContext, get_store_context, require_roles
from app.engine.outbox import dispatch_store_outbox
from app.models.foundation import Store
from app.models.parties_purchases import CreditLedger, Customer, Purchase, Supplier
from app.modules.udhaar_credit import (
    build_collection_whatsapp_url,
    build_udhaar_reminder_urls,
    get_batch_party_totals,
    get_party_totals,
    record_udhaar_collection,
)
from app.schemas.parties_purchases import (
    CollectionReceiptOut,
    CollectSupplierPayableRequest,
    CollectUdhaarRequest,
    CreditLedgerEntryOut,
    CustomerCreateRequest,
    CustomerLedgerDetailOut,
    CustomerOut,
    CustomerUpdateRequest,
    SupplierCreateRequest,
    SupplierOut,
    SupplierUpdateRequest,
)

customers_router = APIRouter(prefix="/customers", tags=["customers"])
suppliers_router = APIRouter(prefix="/suppliers", tags=["suppliers"])

MONEY_SCALE = Decimal("0.01")


def _clean_optional(raw: str | None, max_len: int) -> str | None:
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped[:max_len] if stripped else None


async def _serialize_customer(
    session: AsyncSession,
    store: Store,
    cust: Customer,
    totals: tuple[Decimal, Decimal, Decimal] | None = None,
) -> CustomerOut:
    deb, cred, due = (
        totals
        if totals is not None
        else await get_party_totals(session, party_type="customer", party_id=cust.id)
    )
    upi_uri, wa_url = build_udhaar_reminder_urls(store, cust, balance_due=due)
    return CustomerOut(
        id=cust.id,
        name=cust.name,
        phone=cust.phone,
        gstin=cust.gstin,
        room_number=cust.room_number,
        roll_number=cust.roll_number,
        credit_limit=cust.credit_limit,
        notes=cust.notes,
        is_active=cust.is_active,
        total_debited=deb,
        total_credited=cred,
        balance_due=due,
        upi_pay_uri=upi_uri,
        whatsapp_reminder_url=wa_url,
        created_at=cust.created_at,
        updated_at=cust.updated_at,
    )


@customers_router.get("", response_model=list[CustomerOut])
async def list_customers(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    q: str | None = Query(default=None, max_length=100),
    udhaar_only: bool = Query(default=False),
) -> list[CustomerOut]:
    store = (await ctx.session.execute(select(Store).where(Store.id == ctx.store_id))).scalar_one()
    stmt = select(Customer).where(Customer.is_active.is_(True))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Customer.name.ilike(like),
                Customer.phone.ilike(like),
                Customer.roll_number.ilike(like),
                Customer.room_number.ilike(like),
            )
        )
    customers = list(
        (await ctx.session.execute(stmt.order_by(Customer.name.asc()))).scalars().all()
    )
    totals_map = await get_batch_party_totals(
        ctx.session, party_type="customer", party_ids=[c.id for c in customers]
    )
    out: list[CustomerOut] = []
    for cust in customers:
        tot = totals_map.get(cust.id, (Decimal("0.00"), Decimal("0.00"), Decimal("0.00")))
        if udhaar_only and tot[2] <= Decimal("0.00"):
            continue
        out.append(await _serialize_customer(ctx.session, store, cust, tot))
    return out


@customers_router.post("", response_model=CustomerOut, status_code=status.HTTP_201_CREATED)
async def create_customer(
    req: CustomerCreateRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier", "captain"))],
) -> CustomerOut:
    phone = _clean_optional(req.phone, 32)
    if phone:
        dup = (
            await ctx.session.execute(select(Customer).where(Customer.phone == phone))
        ).scalar_one_or_none()
        if dup is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Customer '{dup.name}' already registered with phone {phone}.",
            )

    cust = Customer(
        store_id=ctx.store_id,
        name=req.name.strip()[:200],
        phone=phone,
        gstin=_clean_optional(req.gstin.upper() if req.gstin else None, 15),
        room_number=_clean_optional(req.room_number, 32),
        roll_number=_clean_optional(req.roll_number, 64),
        credit_limit=(
            req.credit_limit.quantize(MONEY_SCALE) if req.credit_limit is not None else None
        ),
        notes=_clean_optional(req.notes, 240),
    )
    ctx.session.add(cust)
    await ctx.session.flush()
    store = (await ctx.session.execute(select(Store).where(Store.id == ctx.store_id))).scalar_one()
    return await _serialize_customer(ctx.session, store, cust)


@customers_router.patch("/{customer_id}", response_model=CustomerOut)
async def update_customer(
    customer_id: UUID,
    req: CustomerUpdateRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier"))],
) -> CustomerOut:
    cust = (
        await ctx.session.execute(select(Customer).where(Customer.id == customer_id))
    ).scalar_one_or_none()
    if cust is None:
        raise HTTPException(status_code=404, detail="Customer not found.")

    if req.name is not None:
        cust.name = req.name.strip()[:200]
    if req.phone is not None:
        next_phone = _clean_optional(req.phone, 32)
        if next_phone and next_phone != cust.phone:
            dup = (
                await ctx.session.execute(
                    select(Customer).where(Customer.phone == next_phone, Customer.id != cust.id)
                )
            ).scalar_one_or_none()
            if dup is not None:
                raise HTTPException(
                    status_code=409, detail="Phone already linked to another customer."
                )
        cust.phone = next_phone
    if req.gstin is not None:
        cust.gstin = _clean_optional(req.gstin.upper(), 15)
    if req.room_number is not None:
        cust.room_number = _clean_optional(req.room_number, 32)
    if req.roll_number is not None:
        cust.roll_number = _clean_optional(req.roll_number, 64)
    if "credit_limit" in req.model_fields_set:
        cust.credit_limit = (
            req.credit_limit.quantize(MONEY_SCALE) if req.credit_limit is not None else None
        )
    if req.notes is not None:
        cust.notes = _clean_optional(req.notes, 240)
    if req.is_active is not None:
        cust.is_active = req.is_active

    cust.updated_at = datetime.now(UTC)
    await ctx.session.flush()
    store = (await ctx.session.execute(select(Store).where(Store.id == ctx.store_id))).scalar_one()
    return await _serialize_customer(ctx.session, store, cust)


@customers_router.get("/{customer_id}/ledger", response_model=CustomerLedgerDetailOut)
async def get_customer_ledger(
    customer_id: UUID,
    ctx: Annotated[StoreContext, Depends(get_store_context)],
) -> CustomerLedgerDetailOut:
    cust = (
        await ctx.session.execute(select(Customer).where(Customer.id == customer_id))
    ).scalar_one_or_none()
    if cust is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    store = (await ctx.session.execute(select(Store).where(Store.id == ctx.store_id))).scalar_one()
    entries = list(
        (
            await ctx.session.execute(
                select(CreditLedger)
                .where(CreditLedger.party_type == "customer", CreditLedger.party_id == cust.id)
                .order_by(CreditLedger.created_at.desc())
                .limit(200)
            )
        )
        .scalars()
        .all()
    )
    return CustomerLedgerDetailOut(
        customer=await _serialize_customer(ctx.session, store, cust),
        entries=[
            CreditLedgerEntryOut(
                id=e.id,
                party_type=e.party_type,
                party_id=e.party_id,
                entry_type=e.entry_type,
                payment_mode=e.payment_mode,
                amount=e.amount,
                reference_type=e.reference_type,
                reference_id=e.reference_id,
                receipt_number=e.receipt_number,
                notes=e.notes,
                created_at=e.created_at,
            )
            for e in entries
        ],
    )


@customers_router.post(
    "/{customer_id}/collections",
    response_model=CollectionReceiptOut,
    status_code=status.HTTP_201_CREATED,
)
async def collect_udhaar_endpoint(
    customer_id: UUID,
    req: CollectUdhaarRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "cashier"))],
) -> CollectionReceiptOut:
    entry, customer, store, prev_bal, new_bal = await record_udhaar_collection(
        ctx.session,
        store_id=ctx.store_id,
        customer_id=customer_id,
        user_id=ctx.user_id,
        amount=req.amount,
        payment_mode=req.payment_mode,
        reference_code=req.reference_code,
        notes=req.notes,
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    upi_uri, _ = build_udhaar_reminder_urls(store, customer, balance_due=new_bal)
    wa_url = build_collection_whatsapp_url(
        store,
        customer,
        receipt_number=entry.receipt_number or "COL",
        collected=entry.amount,
        new_balance=new_bal,
        payment_mode=req.payment_mode,
    )
    return CollectionReceiptOut(
        ledger_entry_id=entry.id,
        receipt_number=entry.receipt_number or "COL",
        customer_id=customer.id,
        customer_name=customer.name,
        customer_phone=customer.phone,
        payment_mode=req.payment_mode,
        amount_collected=entry.amount,
        previous_balance=prev_bal,
        new_balance=new_bal,
        notes=entry.notes,
        store_name=store.name,
        upi_pay_uri=upi_uri,
        whatsapp_url=wa_url,
        collected_at=entry.created_at,
    )


async def _serialize_supplier(
    session: AsyncSession,
    sup: Supplier,
    totals: tuple[Decimal, Decimal, Decimal] | None = None,
    purchase_stats: tuple[int, Decimal] | None = None,
) -> SupplierOut:
    _, _, payable = (
        totals
        if totals is not None
        else await get_party_totals(session, party_type="supplier", party_id=sup.id)
    )
    if purchase_stats is None:
        cnt_raw, amt_raw = (
            await session.execute(
                select(
                    func.count(Purchase.id),
                    func.coalesce(func.sum(Purchase.grand_total), 0),
                ).where(Purchase.supplier_id == sup.id)
            )
        ).one()
        p_count = int(cnt_raw or 0)
        p_total = Decimal(str(amt_raw or 0)).quantize(MONEY_SCALE)
    else:
        p_count, p_total = purchase_stats
    return SupplierOut(
        id=sup.id,
        name=sup.name,
        phone=sup.phone,
        gstin=sup.gstin,
        address=sup.address,
        notes=sup.notes,
        is_active=sup.is_active,
        purchase_count=p_count,
        total_purchased=p_total,
        balance_payable=payable,
        created_at=sup.created_at,
        updated_at=sup.updated_at,
    )


@suppliers_router.get("", response_model=list[SupplierOut])
async def list_suppliers(
    ctx: Annotated[StoreContext, Depends(get_store_context)],
    q: str | None = Query(default=None, max_length=100),
) -> list[SupplierOut]:
    stmt = select(Supplier).where(Supplier.is_active.is_(True))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Supplier.name.ilike(like), Supplier.phone.ilike(like)))
    suppliers = list(
        (await ctx.session.execute(stmt.order_by(Supplier.name.asc()))).scalars().all()
    )
    sup_ids = [s.id for s in suppliers]
    totals_map = await get_batch_party_totals(
        ctx.session, party_type="supplier", party_ids=sup_ids
    )
    stats_map: dict[UUID, tuple[int, Decimal]] = {}
    if sup_ids:
        for sid, cnt_raw, amt_raw in (
            await ctx.session.execute(
                select(
                    Purchase.supplier_id,
                    func.count(Purchase.id),
                    func.coalesce(func.sum(Purchase.grand_total), 0),
                )
                .where(Purchase.supplier_id.in_(sup_ids))
                .group_by(Purchase.supplier_id)
            )
        ).all():
            stats_map[sid] = (int(cnt_raw or 0), Decimal(str(amt_raw or 0)).quantize(MONEY_SCALE))

    return [
        await _serialize_supplier(
            ctx.session,
            sup,
            totals_map.get(sup.id, (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))),
            stats_map.get(sup.id, (0, Decimal("0.00"))),
        )
        for sup in suppliers
    ]


@suppliers_router.post("", response_model=SupplierOut, status_code=status.HTTP_201_CREATED)
async def create_supplier(
    req: SupplierCreateRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> SupplierOut:
    sup = Supplier(
        store_id=ctx.store_id,
        name=req.name.strip()[:200],
        phone=_clean_optional(req.phone, 32),
        gstin=_clean_optional(req.gstin.upper() if req.gstin else None, 15),
        address=_clean_optional(req.address, 500),
        notes=_clean_optional(req.notes, 240),
    )
    ctx.session.add(sup)
    await ctx.session.flush()
    return await _serialize_supplier(
        ctx.session,
        sup,
        (Decimal("0.00"), Decimal("0.00"), Decimal("0.00")),
        (0, Decimal("0.00")),
    )


@suppliers_router.patch("/{supplier_id}", response_model=SupplierOut)
async def update_supplier(
    supplier_id: UUID,
    req: SupplierUpdateRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager", "inventory_clerk"))],
) -> SupplierOut:
    sup = (
        await ctx.session.execute(select(Supplier).where(Supplier.id == supplier_id))
    ).scalar_one_or_none()
    if sup is None:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    if req.name is not None:
        sup.name = req.name.strip()[:200]
    if req.phone is not None:
        sup.phone = _clean_optional(req.phone, 32)
    if req.gstin is not None:
        sup.gstin = _clean_optional(req.gstin.upper(), 15)
    if req.address is not None:
        sup.address = _clean_optional(req.address, 500)
    if req.notes is not None:
        sup.notes = _clean_optional(req.notes, 240)
    if req.is_active is not None:
        sup.is_active = req.is_active
    sup.updated_at = datetime.now(UTC)
    await ctx.session.flush()
    return await _serialize_supplier(ctx.session, sup)


@suppliers_router.post(
    "/{supplier_id}/payments",
    response_model=SupplierOut,
    status_code=status.HTTP_201_CREATED,
)
async def pay_supplier_payable(
    supplier_id: UUID,
    req: CollectSupplierPayableRequest,
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
) -> SupplierOut:
    sup = (
        await ctx.session.execute(
            select(Supplier).where(Supplier.id == supplier_id).with_for_update()
        )
    ).scalar_one_or_none()
    if sup is None:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    _, _, payable = await get_party_totals(ctx.session, party_type="supplier", party_id=sup.id)
    amt = req.amount.quantize(MONEY_SCALE)
    if amt > payable:
        raise HTTPException(
            status_code=422,
            detail=f"Payment ₹{amt:.2f} exceeds supplier payable ₹{payable:.2f}.",
        )
    ctx.session.add(
        CreditLedger(
            store_id=ctx.store_id,
            party_type="supplier",
            party_id=sup.id,
            entry_type="debit",
            payment_mode=req.payment_mode,
            amount=amt,
            reference_type="supplier_payment",
            notes=_clean_optional(req.notes, 240) or f"Paid supplier {sup.name}",
            created_by=ctx.user_id,
        )
    )
    await ctx.session.flush()
    return await _serialize_supplier(ctx.session, sup)
