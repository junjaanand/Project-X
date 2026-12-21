"""Golden vector parity tests and float-ban checks for gst_calculator.py."""

import json
import re
from pathlib import Path

import pytest

from app.engine.gst_calculator import InvoiceInput, LineInput, calculate_invoice, fmt_money

VECTORS_PATH = (
    Path(__file__).resolve().parents[4] / "packages" / "test-vectors" / "gst_vectors.json"
)
VECTOR_DATA = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))["vectors"]


def test_at_least_40_golden_vectors_present() -> None:
    assert len(VECTOR_DATA) >= 40


def test_gst_calculator_contains_no_float_calls() -> None:
    source = (Path(__file__).resolve().parents[1] / "engine" / "gst_calculator.py").read_text(
        encoding="utf-8"
    )
    assert not re.search(r"\bfloat\s*\(", source)


@pytest.mark.parametrize("vector", VECTOR_DATA, ids=[v["id"] for v in VECTOR_DATA])
def test_gst_golden_vector(vector: dict) -> None:
    inp = vector["input"]
    exp = vector["expected"]

    result = calculate_invoice(
        InvoiceInput(
            document_type=inp["document_type"],
            supply_type=inp["supply_type"],
            bill_discount=inp["bill_discount"],
            service_charge_percent=inp["service_charge_percent"],
            service_charge_tax_rate_percent=inp["service_charge_tax_rate_percent"],
            round_off_enabled=inp["round_off_enabled"],
            lines=[
                LineInput(
                    qty=line["qty"],
                    unit_price=line["unit_price"],
                    line_discount=line["line_discount"],
                    tax_rate_percent=line["tax_rate_percent"],
                    tax_inclusive=line["tax_inclusive"],
                )
                for line in inp["lines"]
            ],
        )
    )

    assert len(result.lines) == len(exp["lines"])
    for got_line, exp_line in zip(result.lines, exp["lines"], strict=True):
        assert fmt_money(got_line.gross) == exp_line["gross"]
        assert fmt_money(got_line.discount_total) == exp_line["discount_total"]
        assert fmt_money(got_line.taxable) == exp_line["taxable"]
        assert fmt_money(got_line.cgst) == exp_line["cgst"]
        assert fmt_money(got_line.sgst) == exp_line["sgst"]
        assert fmt_money(got_line.igst) == exp_line["igst"]
        assert fmt_money(got_line.tax_total) == exp_line["tax_total"]
        assert fmt_money(got_line.line_total) == exp_line["line_total"]

    assert fmt_money(result.subtotal_taxable) == exp["subtotal_taxable"]
    assert fmt_money(result.discount_total) == exp["discount_total"]
    assert fmt_money(result.service_charge) == exp["service_charge"]
    assert fmt_money(result.service_charge_tax) == exp["service_charge_tax"]
    assert fmt_money(result.cgst_total) == exp["cgst_total"]
    assert fmt_money(result.sgst_total) == exp["sgst_total"]
    assert fmt_money(result.igst_total) == exp["igst_total"]
    assert fmt_money(result.tax_total) == exp["tax_total"]
    assert fmt_money(result.round_off) == exp["round_off"]
    assert fmt_money(result.grand_total) == exp["grand_total"]


def test_gst_calculator_rejects_float_inputs() -> None:
    with pytest.raises(TypeError):
        calculate_invoice(
            InvoiceInput(lines=[LineInput(qty="1", unit_price=10.5)])  # type: ignore[arg-type]
        )
