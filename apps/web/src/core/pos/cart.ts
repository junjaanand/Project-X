import { RegistrationType, StoreConfigPayload } from "@/core/auth/client";
import { ProductOut, UnitConversionOut } from "@/core/catalog/types";
import {
  DocumentType,
  InvoiceCalcResult,
  calculateInvoice,
  formatPaise,
  parsePaise,
  parseScaled,
  roundHalfUpDiv,
} from "@/core/money/gst";

export interface CartLineItem {
  lineKey: string;
  product: ProductOut;
  saleUnitId: string;
  unitCode: string;
  qtySold: string;
  unitPrice?: string;
  batchId?: string | null;
  batchNumber?: string | null;
  expiryDate?: string | null;
  lineDiscount: string;
  notes?: string;
}

export interface StockBalanceRecord {
  product_id: string;
  product_name: string;
  sku: string | null;
  base_unit_code: string;
  qty_on_hand_base: string;
  avg_cost: string;
  low_stock_threshold: string;
  is_low_stock: boolean;
  updated_at: string;
}

export interface HeldCartDraft {
  orderId: string;
  version: number;
  label: string;
  heldAt: string;
  billDiscount: string;
  buyerName: string;
  buyerPhone: string;
  lines: CartLineItem[];
}

export interface ApiOrderLineOut {
  id: string;
  product_id: string;
  product_name: string;
  hsn_sac_code: string | null;
  unit_code: string;
  sale_unit_id: string;
  qty_sold: string;
  qty_base: string;
  unit_price: string;
  line_discount: string;
  line_total: string;
  notes?: string | null;
  kot_status?: string;
}

export interface ApiOrderOut {
  id: string;
  order_type?: string;
  table_id?: string | null;
  customer_id?: string | null;
  status: string;
  version: number;
  subtotal?: string;
  discount_total?: string;
  bill_discount: string;
  service_charge?: string;
  tax_total?: string;
  round_off?: string;
  grand_total: string;
  metadata: Record<string, unknown>;
  lines: ApiOrderLineOut[];
  invoice_id: string | null;
  invoice_number: string | null;
  created_at: string;
}

export function deriveDocumentType(
  registrationType: RegistrationType,
  gstEnabled: boolean
): DocumentType {
  if (registrationType === "regular" && gstEnabled) return "tax_invoice";
  if (registrationType === "composition") return "bill_of_supply";
  return "retail_receipt";
}

export function computeCartTotals(params: {
  lines: CartLineItem[];
  config: StoreConfigPayload;
  registrationType: RegistrationType;
  storeStateCode: string;
  billDiscount?: string;
  placeOfSupplyState?: string;
  waiveServiceCharge?: boolean;
}): InvoiceCalcResult {
  const {
    lines,
    config,
    registrationType,
    storeStateCode,
    billDiscount,
    placeOfSupplyState,
    waiveServiceCharge,
  } = params;

  const docType = deriveDocumentType(registrationType, config.billing.gst_enabled);
  const supplyType =
    placeOfSupplyState && placeOfSupplyState !== storeStateCode ? "inter_state" : "intra_state";

  if (lines.length === 0) {
    return {
      lines: [],
      subtotal_taxable: "0.00",
      discount_total: "0.00",
      service_charge: "0.00",
      service_charge_tax: "0.00",
      cgst_total: "0.00",
      sgst_total: "0.00",
      igst_total: "0.00",
      tax_total: "0.00",
      round_off: "0.00",
      grand_total: "0.00",
      grand_total_paise: 0n,
    };
  }

  return calculateInvoice({
    document_type: docType,
    supply_type: supplyType,
    bill_discount: billDiscount && billDiscount.trim() ? billDiscount : "0.00",
    service_charge_percent: waiveServiceCharge ? "0.00" : config.billing.service_charge_percent,
    service_charge_tax_rate_percent:
      config.billing.service_charge_tax_rate_percent ?? "5.00",
    round_off_enabled: config.billing.round_off_enabled,
    lines: lines.map((item) => ({
      qty: item.qtySold,
      unit_price: item.unitPrice ?? item.product.selling_price,
      line_discount: item.lineDiscount || "0.00",
      tax_rate_percent: item.product.tax_rate_percent,
      tax_inclusive: item.product.tax_inclusive,
    })),
  });
}

/**
 * Derive integer-paise per-unit selling rate when splitting a pack/strip unit into base units
 * (matching Python `order_lifecycle._append_line_internal` ROUND_HALF_UP division).
 */
export function resolveUnitPriceForUnit(
  product: ProductOut,
  targetUnitId: string,
  conversions: UnitConversionOut[]
): string {
  if (targetUnitId === product.sale_unit_id || product.sale_unit_id === product.base_unit_id) {
    return product.selling_price;
  }
  if (targetUnitId === product.base_unit_id) {
    const ordered = [...conversions].sort((a, b) => {
      if (a.product_id === product.id && b.product_id !== product.id) return -1;
      if (a.product_id !== product.id && b.product_id === product.id) return 1;
      return 0;
    });
    for (const c of ordered) {
      if (c.product_id !== null && c.product_id !== product.id) continue;
      const mult = parseScaled(c.multiplier, 4);
      if (c.from_unit_id === product.sale_unit_id && c.to_unit_id === product.base_unit_id && mult > 0n) {
        const sellPaise = parsePaise(product.selling_price);
        return formatPaise(roundHalfUpDiv(sellPaise * 10000n, mult));
      }
      if (c.from_unit_id === product.base_unit_id && c.to_unit_id === product.sale_unit_id && mult > 0n) {
        const sellPaise = parsePaise(product.selling_price);
        return formatPaise(roundHalfUpDiv(sellPaise * mult, 10000n));
      }
    }
  }
  return product.selling_price;
}

export function addScaledQty4(currentQty: string, deltaQty: string): string {
  const sum = parseScaled(currentQty, 4) + parseScaled(deltaQty, 4);
  if (sum <= 0n) return "0.0000";
  const whole = sum / 10000n;
  const frac = (sum % 10000n).toString().padStart(4, "0");
  return `${whole.toString()}.${frac}`;
}

export function findBarcodeMatch(products: ProductOut[], rawTerm: string): ProductOut | null {
  const term = rawTerm.trim();
  if (!term) return null;

  const byBarcode = products.find((p) => p.is_active && p.barcode?.trim() === term);
  if (byBarcode) return byBarcode;

  const lower = term.toLowerCase();
  const bySku = products.find((p) => p.is_active && p.sku?.trim().toLowerCase() === lower);
  return bySku ?? null;
}
