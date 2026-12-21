/**
 * Pure BigInt Integer-Paise Money & Indian GST 2.0 Calculator.
 *
 * Strictly zero IEEE-754 floating-point arithmetic.
 * Must match apps/api/app/engine/gst_calculator.py on all vectors in packages/test-vectors/gst_vectors.json.
 */

export type DocumentType = "tax_invoice" | "bill_of_supply" | "retail_receipt";
export type SupplyType = "intra_state" | "inter_state";

export interface CartLineInput {
  qty: string;
  unit_price: string;
  line_discount?: string;
  tax_rate_percent: string;
  tax_inclusive: boolean;
}

export interface InvoiceCalcInput {
  document_type: DocumentType;
  supply_type: SupplyType;
  bill_discount?: string;
  service_charge_percent?: string;
  service_charge_tax_rate_percent?: string;
  round_off_enabled: boolean;
  lines: CartLineInput[];
}

export interface CalculatedLine {
  gross: string;
  discount_total: string;
  taxable: string;
  cgst: string;
  sgst: string;
  igst: string;
  tax_total: string;
  line_total: string;
  gross_paise: bigint;
  taxable_paise: bigint;
  tax_total_paise: bigint;
  line_total_paise: bigint;
}

export interface InvoiceCalcResult {
  lines: CalculatedLine[];
  subtotal_taxable: string;
  discount_total: string;
  service_charge: string;
  service_charge_tax: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  tax_total: string;
  round_off: string;
  grand_total: string;
  grand_total_paise: bigint;
}

const QTY_SCALE = 10000n;
const BPS_SCALE = 10000n;

export function parseScaled(raw: string, decimals: number): bigint {
  const trimmed = raw.trim();
  if (!trimmed) {
    throw new Error("Empty decimal string");
  }
  const negative = trimmed.startsWith("-");
  const unsigned = negative || trimmed.startsWith("+") ? trimmed.slice(1) : trimmed;
  if (!/^\d+(\.\d+)?$/.test(unsigned)) {
    throw new Error(`Invalid decimal string: "${raw}"`);
  }

  const [wholePart, fracPart = ""] = unsigned.split(".");
  const padded = fracPart.padEnd(decimals + 1, "0");
  const mainFrac = padded.slice(0, decimals);
  const nextDigit = Number.parseInt(padded[decimals] ?? "0", 10);

  const scale = 10n ** BigInt(decimals);
  let scaled = BigInt(wholePart) * scale + (decimals > 0 ? BigInt(mainFrac) : 0n);
  if (nextDigit >= 5) {
    scaled += 1n;
  }
  return negative ? -scaled : scaled;
}

export function parsePaise(raw: string): bigint {
  return parseScaled(raw, 2);
}

export function formatPaise(paise: bigint): string {
  const sign = paise < 0n ? "-" : "";
  const absVal = paise < 0n ? -paise : paise;
  const rupees = absVal / 100n;
  const rem = (absVal % 100n).toString().padStart(2, "0");
  return `${sign}${rupees.toString()}.${rem}`;
}

export function formatScaled(value: bigint, decimals: number): string {
  if (decimals <= 0) return value.toString();
  const sign = value < 0n ? "-" : "";
  const absVal = value < 0n ? -value : value;
  const scale = 10n ** BigInt(decimals);
  const whole = absVal / scale;
  const frac = (absVal % scale).toString().padStart(decimals, "0");
  return `${sign}${whole.toString()}.${frac}`;
}

export function formatInrDisplay(paise: bigint): string {
  const sign = paise < 0n ? "-" : "";
  const absVal = paise < 0n ? -paise : paise;
  const rupeesStr = (absVal / 100n).toString();
  const remStr = (absVal % 100n).toString().padStart(2, "0");

  // Indian numbering system (e.g. 12,34,567.89) without floats
  let grouped = rupeesStr;
  if (rupeesStr.length > 3) {
    const last3 = rupeesStr.slice(-3);
    const rest = rupeesStr.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
    grouped = `${rest},${last3}`;
  }
  return `${sign}₹${grouped}.${remStr}`;
}

export function roundHalfUpDiv(numerator: bigint, denominator: bigint): bigint {
  if (denominator <= 0n) {
    throw new Error("Denominator must be positive");
  }
  if (numerator < 0n) {
    throw new Error("Numerator must be non-negative");
  }
  return (2n * numerator + denominator) / (2n * denominator);
}

function splitCgstSgst(taxPaise: bigint): { cgst: bigint; sgst: bigint } {
  const cgst = taxPaise / 2n;
  const sgst = taxPaise - cgst;
  return { cgst, sgst };
}

function allocateBillDiscount(weights: bigint[], billDiscountPaise: bigint): bigint[] {
  if (billDiscountPaise <= 0n || weights.length === 0) {
    return weights.map(() => 0n);
  }
  let totalWeight = 0n;
  for (const w of weights) {
    totalWeight += w;
  }
  if (billDiscountPaise > totalWeight) {
    throw new Error("Bill discount cannot exceed net line subtotal.");
  }
  if (totalWeight === 0n) {
    return weights.map(() => 0n);
  }

  const allocated: bigint[] = [];
  let sumFloors = 0n;
  const remainders: Array<{ rem: bigint; idx: number }> = [];

  for (let i = 0; i < weights.length; i++) {
    const prod = billDiscountPaise * weights[i];
    const floorShare = prod / totalWeight;
    allocated.push(floorShare);
    sumFloors += floorShare;
    remainders.push({ rem: prod % totalWeight, idx: i });
  }

  const left = Number(billDiscountPaise - sumFloors);
  remainders.sort((a, b) => {
    if (a.rem > b.rem) return -1;
    if (a.rem < b.rem) return 1;
    return a.idx - b.idx;
  });

  for (let k = 0; k < left; k++) {
    allocated[remainders[k].idx] += 1n;
  }
  return allocated;
}

export function calculateInvoice(input: InvoiceCalcInput): InvoiceCalcResult {
  const billDiscountPaise = parsePaise(input.bill_discount ?? "0.00");
  if (billDiscountPaise < 0n) {
    throw new Error("bill_discount cannot be negative.");
  }
  const scBps = parseScaled(input.service_charge_percent ?? "0.00", 2);
  if (scBps < 0n) {
    throw new Error("service_charge_percent cannot be negative.");
  }
  const scTaxBps = parseScaled(input.service_charge_tax_rate_percent ?? "5.00", 2);
  if (scTaxBps < 0n) {
    throw new Error("service_charge_tax_rate_percent cannot be negative.");
  }

  const prepared = input.lines.map((line) => {
    const qtyScaled = parseScaled(line.qty, 4);
    const unitPricePaise = parsePaise(line.unit_price);
    const lineDiscPaise = parsePaise(line.line_discount ?? "0.00");
    const rateBps = parseScaled(line.tax_rate_percent, 2);

    if (qtyScaled < 0n || unitPricePaise < 0n || lineDiscPaise < 0n || rateBps < 0n) {
      throw new Error("Line quantities, prices, discounts, and tax rates must be non-negative.");
    }

    const grossPaise = roundHalfUpDiv(qtyScaled * unitPricePaise, QTY_SCALE);
    const afterLineDisc = grossPaise - lineDiscPaise;
    if (afterLineDisc < 0n) {
      throw new Error("line_discount cannot exceed line gross amount.");
    }
    return {
      grossPaise,
      lineDiscPaise,
      afterLineDisc,
      rateBps,
      taxInclusive: line.tax_inclusive,
    };
  });

  const billShares = allocateBillDiscount(
    prepared.map((p) => p.afterLineDisc),
    billDiscountPaise
  );

  let subtotalTaxable = 0n;
  let discountTotal = 0n;
  let cgstTotal = 0n;
  let sgstTotal = 0n;
  let igstTotal = 0n;
  let taxTotal = 0n;
  let linesGrandSum = 0n;

  const lines: CalculatedLine[] = prepared.map((p, idx) => {
    const billShare = billShares[idx];
    const netAmount = p.afterLineDisc - billShare;
    const totalLineDisc = p.lineDiscPaise + billShare;

    let taxablePaise: bigint;
    let lineTaxPaise: bigint;
    let lineTotalPaise: bigint;

    if (input.document_type !== "tax_invoice") {
      taxablePaise = netAmount;
      lineTaxPaise = 0n;
      lineTotalPaise = netAmount;
    } else if (p.taxInclusive) {
      taxablePaise = roundHalfUpDiv(netAmount * BPS_SCALE, BPS_SCALE + p.rateBps);
      lineTaxPaise = netAmount - taxablePaise;
      lineTotalPaise = netAmount;
    } else {
      taxablePaise = netAmount;
      lineTaxPaise = roundHalfUpDiv(taxablePaise * p.rateBps, BPS_SCALE);
      lineTotalPaise = taxablePaise + lineTaxPaise;
    }

    let cgst = 0n;
    let sgst = 0n;
    let igst = 0n;
    if (input.supply_type === "inter_state") {
      igst = lineTaxPaise;
    } else {
      const split = splitCgstSgst(lineTaxPaise);
      cgst = split.cgst;
      sgst = split.sgst;
    }

    subtotalTaxable += taxablePaise;
    discountTotal += totalLineDisc;
    cgstTotal += cgst;
    sgstTotal += sgst;
    igstTotal += igst;
    taxTotal += lineTaxPaise;
    linesGrandSum += lineTotalPaise;

    return {
      gross: formatPaise(p.grossPaise),
      discount_total: formatPaise(totalLineDisc),
      taxable: formatPaise(taxablePaise),
      cgst: formatPaise(cgst),
      sgst: formatPaise(sgst),
      igst: formatPaise(igst),
      tax_total: formatPaise(lineTaxPaise),
      line_total: formatPaise(lineTotalPaise),
      gross_paise: p.grossPaise,
      taxable_paise: taxablePaise,
      tax_total_paise: lineTaxPaise,
      line_total_paise: lineTotalPaise,
    };
  });

  const serviceCharge = scBps > 0n ? roundHalfUpDiv(subtotalTaxable * scBps, BPS_SCALE) : 0n;
  const serviceChargeTax =
    input.document_type === "tax_invoice" && serviceCharge > 0n
      ? roundHalfUpDiv(serviceCharge * scTaxBps, BPS_SCALE)
      : 0n;

  if (input.supply_type === "inter_state") {
    igstTotal += serviceChargeTax;
  } else {
    const scSplit = splitCgstSgst(serviceChargeTax);
    cgstTotal += scSplit.cgst;
    sgstTotal += scSplit.sgst;
  }
  taxTotal += serviceChargeTax;

  const preRound = linesGrandSum + serviceCharge + serviceChargeTax;
  let grandTotal = preRound;
  let roundOff = 0n;
  if (input.round_off_enabled) {
    grandTotal = ((preRound + 50n) / 100n) * 100n;
    roundOff = grandTotal - preRound;
  }

  return {
    lines,
    subtotal_taxable: formatPaise(subtotalTaxable),
    discount_total: formatPaise(discountTotal),
    service_charge: formatPaise(serviceCharge),
    service_charge_tax: formatPaise(serviceChargeTax),
    cgst_total: formatPaise(cgstTotal),
    sgst_total: formatPaise(sgstTotal),
    igst_total: formatPaise(igstTotal),
    tax_total: formatPaise(taxTotal),
    round_off: formatPaise(roundOff),
    grand_total: formatPaise(grandTotal),
    grand_total_paise: grandTotal,
  };
}
