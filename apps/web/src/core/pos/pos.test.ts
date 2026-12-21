import { describe, expect, it } from "vitest";

import { StoreConfigPayload } from "@/core/auth/client";
import { ProductOut, UnitConversionOut } from "@/core/catalog/types";

import { computeCartTotals, findBarcodeMatch, resolveUnitPriceForUnit } from "./cart";
import { generateUuidV7 } from "./uuidv7";
import { getWeightPillsForProduct } from "./weights";

const BASE_CONFIG: StoreConfigPayload = {
  store_type: "kirana",
  layout: "counter_grid",
  modules: {
    table_kot: false,
    recipe_deduction: false,
    batch_expiry: false,
    unit_splitting: true,
    hostel_wallet: false,
    udhaar_credit: true,
    vision_checkout: false,
    supplier_bill_scan: false,
    owner_ai_copilot: false,
  },
  billing: {
    gst_enabled: true,
    gst_mode: "inclusive",
    default_state_code: "27",
    invoice_prefix: "INV",
    round_off_enabled: true,
    allow_negative_stock: false,
    receipt_format: "thermal_80mm",
    service_charge_percent: "0.00",
  },
  ui: {
    language: "en",
    currency_symbol: "₹",
    quick_buttons: ["milk", "bread", "sugar_1kg"],
    kitchen_stations: [],
  },
};

function makeProduct(overrides: Partial<ProductOut>): ProductOut {
  return {
    id: "prod-1",
    category_id: "cat-1",
    category_name: "Staples",
    sku: "KIR-004",
    barcode: null,
    name: "Toor Dal Loose",
    hsn_sac_code: "0713",
    salt_composition: null,
    drug_schedule: null,
    base_unit_id: "u-g",
    base_unit_code: "g",
    sale_unit_id: "u-kg",
    sale_unit_code: "kg",
    purchase_price: "0.14",
    mrp: null,
    selling_price: "165.00",
    wholesale_price: null,
    tax_slab_id: "slab-0",
    tax_slab_name: "GST 0%",
    tax_rate_percent: "0.00",
    tax_inclusive: true,
    track_inventory: true,
    has_batches: false,
    is_composite_recipe: false,
    low_stock_threshold: "500.0000",
    image_url: null,
    is_active: true,
    updated_at: "2026-12-20T00:00:00Z",
    recipe: null,
    ...overrides,
  };
}

describe("POS cart money preview, weight pills, barcode lookup, and UUIDv7", () => {
  it("generates valid RFC-9562 UUIDv7 strings", () => {
    const id1 = generateUuidV7();
    const id2 = generateUuidV7();
    expect(id1).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(id1).not.toBe(id2);
  });

  it("converts loose weight pills via unit_conversions into sale_unit without floats", () => {
    const dal = makeProduct({});
    const conversions: UnitConversionOut[] = [
      {
        id: "c1",
        product_id: null,
        from_unit_id: "u-kg",
        from_unit_code: "kg",
        to_unit_id: "u-g",
        to_unit_code: "g",
        multiplier: "1000.0000",
      },
    ];

    const pills = getWeightPillsForProduct(dal, conversions);
    expect(pills.map((p) => `${p.label}=${p.qtySold}`)).toEqual([
      "100g=0.1000",
      "250g=0.2500",
      "500g=0.5000",
      "1kg=1.0000",
    ]);

    const calc = computeCartTotals({
      lines: [
        {
          lineKey: "1",
          product: dal,
          saleUnitId: pills[1].saleUnitId,
          unitCode: "kg",
          qtySold: pills[1].qtySold,
          lineDiscount: "0.00",
        },
      ],
      config: BASE_CONFIG,
      registrationType: "regular",
      storeStateCode: "27",
    });
    // 0.25 kg at Rs. 165/kg = Rs. 41.25 -> rounded down 0.25 -> 41.00 with round-off -0.25
    expect(calc.lines[0].line_total).toBe("41.25");
    expect(calc.round_off).toBe("-0.25");
    expect(calc.grand_total).toBe("41.00");
  });

  it("matches barcodes and SKUs deterministically for keyboard-wedge scanning", () => {
    const products = [
      makeProduct({ id: "p1", sku: "KIR-001", barcode: "8901030001011", name: "Amul Milk" }),
      makeProduct({ id: "p2", sku: "KIR-006", barcode: "8901063010017", name: "Fortune Oil" }),
    ];

    expect(findBarcodeMatch(products, "8901063010017")?.id).toBe("p2");
    expect(findBarcodeMatch(products, "kir-001")?.id).toBe("p1");
    expect(findBarcodeMatch(products, "Amul")).toBeNull();
  });

  it("derives exact integer-paise per-tablet price for medical strip splitting", () => {
    const dolo = makeProduct({
      id: "med-dolo",
      sku: "MED-001",
      name: "Dolo 650 Tablet",
      base_unit_id: "u-tab",
      base_unit_code: "tab",
      sale_unit_id: "u-strip",
      sale_unit_code: "strip",
      purchase_price: "25.00",
      selling_price: "33.76",
      tax_rate_percent: "5.00",
      has_batches: true,
    });
    const convs: UnitConversionOut[] = [
      {
        id: "c-med",
        product_id: "med-dolo",
        from_unit_id: "u-strip",
        from_unit_code: "strip",
        to_unit_id: "u-tab",
        to_unit_code: "tab",
        multiplier: "15.0000",
      },
    ];

    expect(resolveUnitPriceForUnit(dolo, "u-strip", convs)).toBe("33.76");
    expect(resolveUnitPriceForUnit(dolo, "u-tab", convs)).toBe("2.25");

    const calc = computeCartTotals({
      lines: [
        {
          lineKey: "med-dolo:u-tab",
          product: dolo,
          saleUnitId: "u-tab",
          unitCode: "tab",
          qtySold: "5.0000",
          unitPrice: "2.25",
          lineDiscount: "0.00",
        },
      ],
      config: {
        ...BASE_CONFIG,
        store_type: "medical",
        layout: "counter_search",
        billing: { ...BASE_CONFIG.billing, round_off_enabled: false },
      },
      registrationType: "regular",
      storeStateCode: "27",
    });
    expect(calc.lines[0].line_total).toBe("11.25");
  });
});
