"""Authoritative Python Decimal GST 2.0 & invoice money calculator.

Strictly uses decimal.Decimal with ROUND_HALF_UP (zero IEEE-754 floats).
Parity against apps/web/src/core/money/gst.ts is enforced by gst_vectors.json.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

DocumentType = Literal["tax_invoice", "bill_of_supply", "retail_receipt"]
SupplyType = Literal["intra_state", "inter_state"]

TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")
ONE_RUPEE = Decimal("1")
HUNDRED = Decimal("100")


def to_decimal(value: Decimal | str | int, *, places: Decimal = TWO_PLACES) -> Decimal:
    """Convert string/int/Decimal cleanly without ever accepting float."""
    if isinstance(value, float):
        raise TypeError("Float values are forbidden in money calculations.")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal value: {value!r}") from exc
    return dec.quantize(places, rounding=ROUND_HALF_UP)


def fmt_money(value: Decimal) -> str:
    return f"{value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP):.2f}"


def _split_cgst_sgst(tax: Decimal) -> tuple[Decimal, Decimal]:
    paise = int((tax * HUNDRED).to_integral_value(rounding=ROUND_HALF_UP))
    cgst = Decimal(paise // 2) / HUNDRED
    sgst = tax - cgst
    return cgst.quantize(TWO_PLACES), sgst.quantize(TWO_PLACES)


@dataclass(frozen=True)
class LineInput:
    qty: Decimal | str
    unit_price: Decimal | str
    line_discount: Decimal | str = Decimal("0.00")
    tax_rate_percent: Decimal | str = Decimal("0.00")
    tax_inclusive: bool = True


@dataclass(frozen=True)
class LineResult:
    gross: Decimal
    discount_total: Decimal
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    tax_total: Decimal
    line_total: Decimal


@dataclass(frozen=True)
class InvoiceInput:
    lines: list[LineInput]
    document_type: DocumentType = "tax_invoice"
    supply_type: SupplyType = "intra_state"
    bill_discount: Decimal | str = Decimal("0.00")
    service_charge_percent: Decimal | str = Decimal("0.00")
    service_charge_tax_rate_percent: Decimal | str = Decimal("5.00")
    round_off_enabled: bool = True


@dataclass(frozen=True)
class InvoiceResult:
    lines: list[LineResult]
    subtotal_taxable: Decimal
    discount_total: Decimal
    service_charge: Decimal
    service_charge_tax: Decimal
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    tax_total: Decimal
    round_off: Decimal
    grand_total: Decimal


def _allocate_bill_discount(weights_paise: list[int], bill_discount_paise: int) -> list[int]:
    """Allocate bill discount proportionally via Hamilton largest-remainder method."""
    if bill_discount_paise <= 0 or not weights_paise:
        return [0] * len(weights_paise)

    total_weight = sum(weights_paise)
    if bill_discount_paise > total_weight:
        raise ValueError("Bill discount cannot exceed net line subtotal.")
    if total_weight == 0:
        return [0] * len(weights_paise)

    floors = [(bill_discount_paise * w) // total_weight for w in weights_paise]
    remainder = bill_discount_paise - sum(floors)
    ranked = sorted(
        (
            ((bill_discount_paise * w) % total_weight, -idx, idx)
            for idx, w in enumerate(weights_paise)
        ),
        reverse=True,
    )
    allocated = list(floors)
    for k in range(remainder):
        allocated[ranked[k][2]] += 1
    return allocated


def calculate_invoice(data: InvoiceInput) -> InvoiceResult:
    """Calculate GST 2.0 line items, discounts, service charge, and rupee round-off."""
    bill_discount = to_decimal(data.bill_discount)
    if bill_discount < Decimal("0.00"):
        raise ValueError("bill_discount cannot be negative.")
    sc_percent = to_decimal(data.service_charge_percent)
    if sc_percent < Decimal("0.00"):
        raise ValueError("service_charge_percent cannot be negative.")
    sc_tax_rate = to_decimal(data.service_charge_tax_rate_percent)
    if sc_tax_rate < Decimal("0.00"):
        raise ValueError("service_charge_tax_rate_percent cannot be negative.")

    prepared: list[tuple[Decimal, Decimal, Decimal, Decimal, bool]] = []
    for line in data.lines:
        qty = to_decimal(line.qty, places=FOUR_PLACES)
        unit_price = to_decimal(line.unit_price)
        line_disc = to_decimal(line.line_discount)
        rate = to_decimal(line.tax_rate_percent)
        if (
            qty < Decimal("0")
            or unit_price < Decimal("0")
            or line_disc < Decimal("0")
            or rate < Decimal("0")
        ):
            raise ValueError(
                "Line quantities, prices, discounts, and tax rates must be non-negative."
            )

        gross = (qty * unit_price).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        after_line_disc = gross - line_disc
        if after_line_disc < Decimal("0"):
            raise ValueError("line_discount cannot exceed line gross amount.")
        prepared.append((gross, line_disc, after_line_disc, rate, line.tax_inclusive))

    weights_paise = [
        int((row[2] * HUNDRED).to_integral_value(rounding=ROUND_HALF_UP)) for row in prepared
    ]
    bill_discount_paise = int((bill_discount * HUNDRED).to_integral_value(rounding=ROUND_HALF_UP))
    bill_shares_paise = _allocate_bill_discount(weights_paise, bill_discount_paise)

    line_results: list[LineResult] = []
    subtotal_taxable = Decimal("0.00")
    discount_total = Decimal("0.00")
    cgst_total = Decimal("0.00")
    sgst_total = Decimal("0.00")
    igst_total = Decimal("0.00")
    tax_total = Decimal("0.00")
    lines_grand_sum = Decimal("0.00")

    for (gross, line_disc, after_line_disc, rate, tax_inclusive), bill_share_p in zip(
        prepared, bill_shares_paise, strict=True
    ):
        bill_share = Decimal(bill_share_p) / HUNDRED
        net_amount = after_line_disc - bill_share
        total_line_disc = (line_disc + bill_share).quantize(TWO_PLACES)

        if data.document_type != "tax_invoice":
            taxable = net_amount.quantize(TWO_PLACES)
            line_tax = Decimal("0.00")
            line_total = net_amount.quantize(TWO_PLACES)
        elif tax_inclusive:
            taxable = (net_amount * HUNDRED / (HUNDRED + rate)).quantize(
                TWO_PLACES, rounding=ROUND_HALF_UP
            )
            line_tax = (net_amount - taxable).quantize(TWO_PLACES)
            line_total = net_amount.quantize(TWO_PLACES)
        else:
            taxable = net_amount.quantize(TWO_PLACES)
            line_tax = (taxable * rate / HUNDRED).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
            line_total = (taxable + line_tax).quantize(TWO_PLACES)

        if data.supply_type == "inter_state":
            cgst = Decimal("0.00")
            sgst = Decimal("0.00")
            igst = line_tax
        else:
            igst = Decimal("0.00")
            cgst, sgst = _split_cgst_sgst(line_tax)

        line_results.append(
            LineResult(
                gross=gross,
                discount_total=total_line_disc,
                taxable=taxable,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                tax_total=line_tax,
                line_total=line_total,
            )
        )
        subtotal_taxable += taxable
        discount_total += total_line_disc
        cgst_total += cgst
        sgst_total += sgst
        igst_total += igst
        tax_total += line_tax
        lines_grand_sum += line_total

    service_charge = (
        (subtotal_taxable * sc_percent / HUNDRED).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        if sc_percent > Decimal("0.00")
        else Decimal("0.00")
    )
    service_charge_tax = (
        (service_charge * sc_tax_rate / HUNDRED).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        if data.document_type == "tax_invoice" and service_charge > Decimal("0.00")
        else Decimal("0.00")
    )

    if data.supply_type == "inter_state":
        igst_total += service_charge_tax
    else:
        sc_cgst, sc_sgst = _split_cgst_sgst(service_charge_tax)
        cgst_total += sc_cgst
        sgst_total += sc_sgst
    tax_total += service_charge_tax

    pre_round = (lines_grand_sum + service_charge + service_charge_tax).quantize(TWO_PLACES)
    if data.round_off_enabled:
        grand_total = pre_round.quantize(ONE_RUPEE, rounding=ROUND_HALF_UP).quantize(TWO_PLACES)
        round_off = (grand_total - pre_round).quantize(TWO_PLACES)
    else:
        grand_total = pre_round
        round_off = Decimal("0.00")

    return InvoiceResult(
        lines=line_results,
        subtotal_taxable=subtotal_taxable.quantize(TWO_PLACES),
        discount_total=discount_total.quantize(TWO_PLACES),
        service_charge=service_charge.quantize(TWO_PLACES),
        service_charge_tax=service_charge_tax.quantize(TWO_PLACES),
        cgst_total=cgst_total.quantize(TWO_PLACES),
        sgst_total=sgst_total.quantize(TWO_PLACES),
        igst_total=igst_total.quantize(TWO_PLACES),
        tax_total=tax_total.quantize(TWO_PLACES),
        round_off=round_off,
        grand_total=grand_total,
    )
