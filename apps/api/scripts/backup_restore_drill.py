"""Logical Postgres backup and isolated-schema restore verification drill."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import get_settings
from app.core.db import create_engine_from_url

DRILL_TABLES = ("stores", "products", "invoices", "payments", "stock_ledger", "stock_balances")


@dataclass(frozen=True)
class RestoreDrillReport:
    schema_name: str
    row_counts: dict[str, int]
    invoice_grand_sum: Decimal
    restored_invoice_grand_sum: Decimal
    ledger_net_sum: Decimal
    restored_ledger_net_sum: Decimal
    verified: bool


async def run_backup_restore_drill(
    owner_url: str,
    *,
    store_id: uuid.UUID | None = None,
    output_path: Path | None = None,
) -> RestoreDrillReport:
    """Export critical billing/stock rows and restore-verify them in an isolated PG schema."""
    engine: AsyncEngine = create_engine_from_url(owner_url)
    drill_schema = f"restore_drill_{uuid.uuid4().hex[:10]}"
    snapshot: dict[str, list[dict[str, Any]]] = {}
    row_counts: dict[str, int] = {}

    try:
        async with engine.begin() as conn:
            # 1. Logical export + source checksums
            for tbl in DRILL_TABLES:
                if store_id is not None:
                    col = "id" if tbl == "stores" else "store_id"
                    res = await conn.execute(
                        text(f"SELECT row_to_json(t) FROM {tbl} AS t WHERE {col} = :sid"),
                        {"sid": store_id},
                    )
                else:
                    res = await conn.execute(text(f"SELECT row_to_json(t) FROM {tbl} AS t"))
                rows = [r[0] for r in res.all()]
                snapshot[tbl] = rows
                row_counts[tbl] = len(rows)

            if store_id is not None:
                inv_sum_raw = (
                    await conn.execute(
                        text(
                            "SELECT coalesce(sum(grand_total), 0)::text FROM invoices "
                            "WHERE store_id = :sid"
                        ),
                        {"sid": store_id},
                    )
                ).scalar_one()
                led_sum_raw = (
                    await conn.execute(
                        text(
                            "SELECT coalesce(sum(qty_delta_base), 0)::text FROM stock_ledger "
                            "WHERE store_id = :sid"
                        ),
                        {"sid": store_id},
                    )
                ).scalar_one()
            else:
                inv_sum_raw = (
                    await conn.execute(
                        text("SELECT coalesce(sum(grand_total), 0)::text FROM invoices")
                    )
                ).scalar_one()
                led_sum_raw = (
                    await conn.execute(
                        text("SELECT coalesce(sum(qty_delta_base), 0)::text FROM stock_ledger")
                    )
                ).scalar_one()

            src_inv_sum = Decimal(inv_sum_raw)
            src_led_sum = Decimal(led_sum_raw)

            if output_path is not None:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(
                    json.dumps(
                        {
                            "row_counts": row_counts,
                            "invoice_grand_sum": str(src_inv_sum),
                            "ledger_net_sum": str(src_led_sum),
                            "tables": snapshot,
                        },
                        default=str,
                    ),
                    encoding="utf-8",
                )

            # 2. Isolated schema restore + checksum parity verification
            await conn.execute(text(f'CREATE SCHEMA "{drill_schema}"'))
            for tbl in DRILL_TABLES:
                await conn.execute(
                    text(
                        f'CREATE TABLE "{drill_schema}"."{tbl}" '
                        f"(LIKE public.{tbl} INCLUDING DEFAULTS)"
                    )
                )
                rows = snapshot[tbl]
                if rows:
                    await conn.execute(
                        text(
                            f'INSERT INTO "{drill_schema}"."{tbl}" '
                            f"SELECT * FROM jsonb_populate_recordset("
                            f'NULL::"{drill_schema}"."{tbl}", CAST(:payload AS jsonb))'
                        ),
                        {"payload": json.dumps(rows)},
                    )
                restored_cnt = (
                    await conn.execute(text(f'SELECT count(*) FROM "{drill_schema}"."{tbl}"'))
                ).scalar_one()
                if int(restored_cnt) != row_counts[tbl]:
                    raise RuntimeError(
                        f"Restore row mismatch for {tbl}: expected {row_counts[tbl]}, "
                        f"got {restored_cnt}"
                    )

            rest_inv_sum = Decimal(
                (
                    await conn.execute(
                        text(
                            f"SELECT coalesce(sum(grand_total), 0)::text "
                            f'FROM "{drill_schema}".invoices'
                        )
                    )
                ).scalar_one()
            )
            rest_led_sum = Decimal(
                (
                    await conn.execute(
                        text(
                            f"SELECT coalesce(sum(qty_delta_base), 0)::text "
                            f'FROM "{drill_schema}".stock_ledger'
                        )
                    )
                ).scalar_one()
            )
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{drill_schema}" CASCADE'))

        verified = src_inv_sum == rest_inv_sum and src_led_sum == rest_led_sum
        return RestoreDrillReport(
            schema_name=drill_schema,
            row_counts=row_counts,
            invoice_grand_sum=src_inv_sum,
            restored_invoice_grand_sum=rest_inv_sum,
            ledger_net_sum=src_led_sum,
            restored_ledger_net_sum=rest_led_sum,
            verified=verified,
        )
    finally:
        await engine.dispose()


def main() -> int:
    settings = get_settings()
    owner_url = settings.get_owner_database_url() or settings.get_test_owner_database_url()
    if not owner_url:
        raise SystemExit("No owner database URL configured.")
    report = asyncio.run(run_backup_restore_drill(owner_url))
    print(
        f"backup_restore_drill verified={report.verified} "
        f"row_counts={report.row_counts} "
        f"invoice_sum={report.invoice_grand_sum} ledger_sum={report.ledger_net_sum}"
    )
    return 0 if report.verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
