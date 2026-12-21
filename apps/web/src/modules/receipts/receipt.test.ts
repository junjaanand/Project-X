import { describe, expect, it } from "vitest";

import {
  buildClientUpiUri,
  buildClientWhatsAppUrl,
  documentTitle,
} from "./types";
import { buildQrGrid } from "./upi-qr";

describe("receipt helpers and UPI QR generation", () => {
  it("formats document titles by GST registration type", () => {
    expect(documentTitle("tax_invoice")).toBe("TAX INVOICE");
    expect(documentTitle("bill_of_supply")).toBe("BILL OF SUPPLY");
    expect(documentTitle("retail_receipt")).toBe("RETAIL RECEIPT");
  });

  it("builds NPCI UPI URI and omits when VPA or amount missing", () => {
    const uri = buildClientUpiUri({
      upiVpa: "sharmakirana@okicici",
      payeeName: "Sharma Kirana",
      invoiceNumber: "INV/26-27/000001",
      amount: "145.50",
    });
    expect(uri).toBe(
      "upi://pay?pa=sharmakirana@okicici&pn=Sharma%20Kirana&tr=INV%2F26-27%2F000001&tn=Invoice%20INV%2F26-27%2F000001&am=145.50&cu=INR"
    );

    expect(
      buildClientUpiUri({
        upiVpa: "sharmakirana@okicici",
        payeeName: "Sharma Kirana",
        invoiceNumber: "INV/26-27/000001",
        amount: "0.00",
      })
    ).toBeNull();

    expect(
      buildClientUpiUri({
        upiVpa: null,
        payeeName: "Sharma Kirana",
        invoiceNumber: "INV/26-27/000001",
        amount: "145.50",
      })
    ).toBeNull();
  });

  it("generates WhatsApp click-to-chat URL with 10-digit Indian mobile normalization", () => {
    const url = buildClientWhatsAppUrl({
      storeName: "Sharma Kirana",
      docType: "tax_invoice",
      invoiceNumber: "INV/26-27/000001",
      invoiceDate: "2026-12-20",
      grandTotal: "250.00",
      balanceDue: "100.00",
      buyerPhone: "9876543210",
      upiUri: "upi://pay?pa=test@upi&am=100.00",
    });
    expect(url.startsWith("https://wa.me/919876543210?text=")).toBe(true);
    expect(decodeURIComponent(url)).toContain("Balance Due: Rs. 100.00");
    expect(decodeURIComponent(url)).toContain("Pay via UPI: upi://pay?pa=test@upi&am=100.00");
  });

  it("creates a valid square QR bitmatrix synchronously for offline rendering", () => {
    const grid = buildQrGrid("upi://pay?pa=shop@upi&pn=Shop&am=100.00&cu=INR");
    expect(grid.size).toBeGreaterThanOrEqual(21);
    expect(grid.cells.length).toBe(grid.size * grid.size);
  });
});
