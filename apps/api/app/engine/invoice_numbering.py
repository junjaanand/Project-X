"""Gap-free, pooler-safe invoice numbering & device block leasing via SELECT ... FOR UPDATE."""

import re
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.errors import DomainError
from app.models.billing import InvoiceBlock
from app.models.onboarding_seed import InvoiceCounter
from app.services.onboarding import current_indian_financial_year

DOC_NUMBER_RE = re.compile(r"^[A-Za-z0-9/-]{1,16}$")
MAX_DOC_NUMBER_LEN = 16


def format_doc_number(prefix: str, financial_year: str, seq: int) -> str:
    """Format a <=16-char Indian GST document number like INV/26-27/000001."""
    clean_prefix = re.sub(r"[^A-Za-z0-9]", "", prefix.strip().upper())[:6]
    if not clean_prefix:
        raise DomainError("INVALID_INVOICE_PREFIX", "Invoice prefix cannot be empty.")

    candidate_6 = f"{clean_prefix}/{financial_year}/{seq:06d}"
    if len(candidate_6) <= MAX_DOC_NUMBER_LEN:
        return candidate_6

    rem_width = MAX_DOC_NUMBER_LEN - len(clean_prefix) - len(financial_year) - 2
    if rem_width >= 3 and seq < (10**rem_width):
        formatted = f"{clean_prefix}/{financial_year}/{seq:0{rem_width}d}"
        if DOC_NUMBER_RE.fullmatch(formatted):
            return formatted

    compact_fy = financial_year.replace("-", "")
    rem_compact = MAX_DOC_NUMBER_LEN - len(clean_prefix) - len(compact_fy) - 2
    if rem_compact >= 1 and seq < (10**rem_compact):
        formatted = f"{clean_prefix}/{compact_fy}/{seq:0{rem_compact}d}"
        if DOC_NUMBER_RE.fullmatch(formatted):
            return formatted

    raise DomainError(
        "INVOICE_SERIES_EXHAUSTED",
        f"Sequence {seq} with prefix '{clean_prefix}' exceeds GST 16-character limit.",
        status_code=422,
    )


def parse_doc_sequence(doc_number: str) -> int | None:
    """Extract trailing numeric sequence from a formatted invoice number like D1/26-27/000001."""
    parts = doc_number.strip().rsplit("/", 1)
    if len(parts) != 2 or not parts[1].isdigit():
        return None
    return int(parts[1])


async def _lock_or_create_counter(
    session: AsyncSession,
    *,
    store_id: UUID,
    doc_type: str,
    series_code: str,
    default_prefix: str,
    fy: str,
) -> InvoiceCounter:
    clean_series = (series_code.strip().upper() or "MAIN")[:12]
    stmt = (
        select(InvoiceCounter)
        .where(
            InvoiceCounter.store_id == store_id,
            InvoiceCounter.financial_year == fy,
            InvoiceCounter.doc_type == doc_type,
            InvoiceCounter.series_code == clean_series,
        )
        .with_for_update()
    )
    counter = (await session.execute(stmt)).scalar_one_or_none()
    if counter is None:
        seed_prefix = (
            clean_series[:6]
            if clean_series != "MAIN" and doc_type != "credit_note"
            else default_prefix.strip().upper()[:6]
        )
        await session.execute(
            pg_insert(InvoiceCounter)
            .values(
                store_id=store_id,
                financial_year=fy,
                doc_type=doc_type,
                series_code=clean_series,
                prefix=seed_prefix or "INV",
                last_number=0,
            )
            .on_conflict_do_nothing(constraint="uq_invoice_counters_series")
        )
        counter = (await session.execute(stmt)).scalar_one()
    return counter


async def acquire_next_doc_number(
    session: AsyncSession,
    *,
    store_id: UUID,
    doc_type: str,
    series_code: str = "MAIN",
    default_prefix: str = "INV",
    doc_date: date | None = None,
) -> tuple[str, str, str]:
    """Atomically increment invoice_counters with FOR UPDATE and return (number, fy, series)."""
    fy = current_indian_financial_year(doc_date)
    clean_series = (series_code.strip().upper() or "MAIN")[:12]
    counter = await _lock_or_create_counter(
        session,
        store_id=store_id,
        doc_type=doc_type,
        series_code=clean_series,
        default_prefix=default_prefix,
        fy=fy,
    )
    counter.last_number += 1
    await session.flush()

    doc_number = format_doc_number(counter.prefix, fy, counter.last_number)
    return doc_number, fy, clean_series


async def lease_invoice_block(
    session: AsyncSession,
    *,
    store_id: UUID,
    device_id: UUID,
    device_code: str,
    doc_type: str,
    block_size: int = 50,
    doc_date: date | None = None,
) -> InvoiceBlock:
    """Atomically reserve a gap-free range of invoice numbers on a device's own series."""
    if block_size < 1 or block_size > 200:
        raise DomainError("INVALID_BLOCK_SIZE", "Block size must be between 1 and 200.")

    fy = current_indian_financial_year(doc_date)
    series_code = (device_code.strip().upper() or "D1")[:12]
    prefix = re.sub(r"[^A-Za-z0-9]", "", series_code)[:6] or "D1"

    counter = await _lock_or_create_counter(
        session,
        store_id=store_id,
        doc_type=doc_type,
        series_code=series_code,
        default_prefix=prefix,
        fy=fy,
    )
    start_num = counter.last_number + 1
    end_num = counter.last_number + block_size
    # Validate formatted max number fits within GST 16-char cap before reserving
    format_doc_number(counter.prefix, fy, end_num)

    counter.last_number = end_num
    block = InvoiceBlock(
        store_id=store_id,
        device_id=device_id,
        financial_year=fy,
        doc_type=doc_type,
        series_code=series_code,
        prefix=counter.prefix,
        start_number=start_num,
        end_number=end_num,
        next_unused_number=start_num,
        leased_at=datetime.now(UTC),
    )
    session.add(block)
    await session.flush()
    return block
