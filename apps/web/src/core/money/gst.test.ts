import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import {
  calculateInvoice,
  formatInrDisplay,
  formatPaise,
  parsePaise,
  type DocumentType,
  type SupplyType,
} from "./gst";

interface VectorLineExpected {
  gross: string;
  discount_total: string;
  taxable: string;
  cgst: string;
  sgst: string;
  igst: string;
  tax_total: string;
  line_total: string;
}

interface GoldenVector {
  id: string;
  description: string;
  input: {
    document_type: DocumentType;
    supply_type: SupplyType;
    bill_discount: string;
    service_charge_percent: string;
    service_charge_tax_rate_percent: string;
    round_off_enabled: boolean;
    lines: Array<{
      qty: string;
      unit_price: string;
      line_discount: string;
      tax_rate_percent: string;
      tax_inclusive: boolean;
    }>;
  };
  expected: {
    lines: VectorLineExpected[];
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
  };
}

const vectorsFile = path.resolve(
  __dirname,
  "../../../../../packages/test-vectors/gst_vectors.json"
);
const vectorPayload = JSON.parse(fs.readFileSync(vectorsFile, "utf-8")) as {
  vectors: GoldenVector[];
};

describe("TypeScript BigInt GST 2.0 money engine", () => {
  it("loads at least 40 shared golden vectors", () => {
    expect(vectorPayload.vectors.length).toBeGreaterThanOrEqual(40);
  });

  it("contains zero floating-point parseFloat/Number money conversions in gst.ts", () => {
    const src = fs.readFileSync(path.resolve(__dirname, "gst.ts"), "utf-8");
    expect(src).not.toMatch(/\bparseFloat\s*\(/);
  });

  it("formats Indian INR strings cleanly", () => {
    expect(formatInrDisplay(parsePaise("123456.78"))).toBe("₹1,23,456.78");
    expect(formatPaise(-49n)).toBe("-0.49");
  });

  it.each(vectorPayload.vectors)("$id", (vector) => {
    const got = calculateInvoice(vector.input);
    const exp = vector.expected;

    expect(got.lines.length).toBe(exp.lines.length);
    for (let i = 0; i < got.lines.length; i++) {
      expect(got.lines[i].gross).toBe(exp.lines[i].gross);
      expect(got.lines[i].discount_total).toBe(exp.lines[i].discount_total);
      expect(got.lines[i].taxable).toBe(exp.lines[i].taxable);
      expect(got.lines[i].cgst).toBe(exp.lines[i].cgst);
      expect(got.lines[i].sgst).toBe(exp.lines[i].sgst);
      expect(got.lines[i].igst).toBe(exp.lines[i].igst);
      expect(got.lines[i].tax_total).toBe(exp.lines[i].tax_total);
      expect(got.lines[i].line_total).toBe(exp.lines[i].line_total);
    }

    expect(got.subtotal_taxable).toBe(exp.subtotal_taxable);
    expect(got.discount_total).toBe(exp.discount_total);
    expect(got.service_charge).toBe(exp.service_charge);
    expect(got.service_charge_tax).toBe(exp.service_charge_tax);
    expect(got.cgst_total).toBe(exp.cgst_total);
    expect(got.sgst_total).toBe(exp.sgst_total);
    expect(got.igst_total).toBe(exp.igst_total);
    expect(got.tax_total).toBe(exp.tax_total);
    expect(got.round_off).toBe(exp.round_off);
    expect(got.grand_total).toBe(exp.grand_total);
  });
});
