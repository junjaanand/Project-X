"use client";

import { Download, MessageCircle, Printer } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { downloadAuthorizedPdf } from "./receipt-actions";
import { InvoiceRecord, documentTitle } from "./types";
import { UpiQrCode } from "./upi-qr";

export function ThermalReceiptView({
  invoice,
  width = "80mm",
}: {
  invoice: InvoiceRecord;
  width?: "58mm" | "80mm";
}) {
  const [activeWidth, setActiveWidth] = useState<"58mm" | "80mm">(width);
  const [pdfError, setPdfError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  const isIgst = Number(invoice.igst_total) > 0;
  const heading = documentTitle(invoice.document_type);

  async function handlePdfDownload() {
    setPdfError(null);
    setDownloading(true);
    try {
      const safeName = `${invoice.invoice_number.replace(/\//g, "-")}.pdf`;
      await downloadAuthorizedPdf(invoice.pdf_path, safeName);
    } catch (err) {
      setPdfError(err instanceof Error ? err.message : "PDF download failed");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="flex flex-col items-center gap-4">
      <div className="no-print flex flex-wrap items-center justify-center gap-2">
        <Button type="button" onClick={() => window.print()} size="sm">
          <Printer className="mr-1.5 h-4 w-4" />
          Print {activeWidth} Thermal
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => setActiveWidth((w) => (w === "80mm" ? "58mm" : "80mm"))}
        >
          Roll: {activeWidth}
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={downloading}
          onClick={() => void handlePdfDownload()}
        >
          <Download className="mr-1.5 h-4 w-4" />
          {downloading ? "Generating PDF..." : "Download A4 PDF"}
        </Button>
        <Button
          nativeButton={false}
          variant="outline"
          size="sm"
          render={
            <a
              href={invoice.whatsapp_share_url}
              target="_blank"
              rel="noopener noreferrer"
            />
          }
        >
          <MessageCircle className="mr-1.5 h-4 w-4" />
          Share WhatsApp
        </Button>
      </div>

      {pdfError ? (
        <p className="no-print text-sm text-destructive">{pdfError}</p>
      ) : null}

      <article
        className="thermal-receipt rounded-md border border-slate-300 p-3 text-[11px] leading-snug shadow-sm"
        data-width={activeWidth}
      >
        <header className="border-b border-dashed border-slate-400 pb-2 text-center">
          <div className="text-sm font-bold uppercase tracking-wide">
            {invoice.store.name}
          </div>
          {invoice.store.legal_name && invoice.store.legal_name !== invoice.store.name ? (
            <div className="text-[10px] text-slate-600">{invoice.store.legal_name}</div>
          ) : null}
          {invoice.store.address ? (
            <div className="text-[10px]">{invoice.store.address}</div>
          ) : null}
          {invoice.store.phone ? (
            <div className="text-[10px]">Ph: {invoice.store.phone}</div>
          ) : null}
          {invoice.store.gstin ? (
            <div className="text-[10px] font-semibold">GSTIN: {invoice.store.gstin}</div>
          ) : null}
          <div className="mt-1 font-bold tracking-wider">{heading}</div>
          {invoice.document_type === "bill_of_supply" ? (
            <div className="text-[9px] text-slate-600">
              Composition taxable person, not eligible to collect tax on supplies.
            </div>
          ) : null}
          {invoice.status === "voided" ? (
            <div className="mt-1 border border-red-600 py-0.5 font-bold text-red-700">
              VOIDED ({invoice.void_reason ?? "CANCELLED"})
            </div>
          ) : null}
        </header>

        <div className="border-b border-dashed border-slate-400 py-1.5 text-[10px]">
          <div className="flex justify-between">
            <span>Bill No:</span>
            <span className="font-bold">{invoice.invoice_number}</span>
          </div>
          <div className="flex justify-between">
            <span>Date:</span>
            <span>{invoice.invoice_date}</span>
          </div>
          {invoice.buyer_name ? (
            <div className="flex justify-between">
              <span>Customer:</span>
              <span>{invoice.buyer_name}</span>
            </div>
          ) : null}
          {invoice.buyer_gstin ? (
            <div className="flex justify-between">
              <span>Buyer GSTIN:</span>
              <span>{invoice.buyer_gstin}</span>
            </div>
          ) : null}
          {invoice.patient_name && invoice.patient_name !== invoice.buyer_name ? (
            <div className="flex justify-between">
              <span>Patient:</span>
              <span>{invoice.patient_name}</span>
            </div>
          ) : null}
          {invoice.doctor_name ? (
            <div className="flex justify-between">
              <span>Rx Doctor:</span>
              <span>Dr. {invoice.doctor_name}</span>
            </div>
          ) : null}
        </div>

        <table className="w-full border-b border-dashed border-slate-400 py-1 text-[10px]">
          <thead>
            <tr className="border-b border-dashed border-slate-300 text-left">
              <th className="py-1 pr-1">Item</th>
              <th className="whitespace-nowrap py-1 pl-2 text-right">Qty</th>
              <th className="whitespace-nowrap py-1 pl-2 text-right">Rate</th>
              <th className="whitespace-nowrap py-1 pl-2 text-right">Amt</th>
            </tr>
          </thead>
          <tbody>
            {invoice.lines.map((line) => (
              <tr key={line.order_line_id}>
                <td className="py-0.5 pr-1">
                  <div className="font-medium">{line.product_name}</div>
                  {line.hsn_sac_code ? (
                    <div className="text-[9px] text-slate-500">
                      HSN {line.hsn_sac_code} · GST {Number(line.tax_rate)}%
                    </div>
                  ) : null}
                  {line.batch_number ? (
                    <div className="text-[9px] font-medium text-slate-600">
                      Batch {line.batch_number}
                      {line.expiry_date ? ` · Exp ${line.expiry_date}` : ""}
                    </div>
                  ) : null}
                </td>
                <td className="whitespace-nowrap py-0.5 pl-2 text-right align-top">
                  {Number(line.qty_sold)} {line.unit_code}
                </td>
                <td className="whitespace-nowrap py-0.5 pl-2 text-right align-top">
                  {line.unit_price}
                </td>
                <td className="whitespace-nowrap py-0.5 pl-2 text-right align-top font-medium">
                  {line.line_total}
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <div className="border-b border-dashed border-slate-400 py-1.5 text-[10px]">
          <div className="flex justify-between">
            <span>Taxable Subtotal</span>
            <span>₹{invoice.taxable_total}</span>
          </div>
          {Number(invoice.service_charge) > 0 ? (
            <div className="flex justify-between">
              <span>Service Charge</span>
              <span>₹{invoice.service_charge}</span>
            </div>
          ) : null}
          {invoice.document_type === "tax_invoice" ? (
            isIgst ? (
              <div className="flex justify-between">
                <span>IGST</span>
                <span>₹{invoice.igst_total}</span>
              </div>
            ) : (
              <>
                <div className="flex justify-between">
                  <span>CGST</span>
                  <span>₹{invoice.cgst_total}</span>
                </div>
                <div className="flex justify-between">
                  <span>SGST</span>
                  <span>₹{invoice.sgst_total}</span>
                </div>
              </>
            )
          ) : null}
          {Number(invoice.round_off) !== 0 ? (
            <div className="flex justify-between">
              <span>Round Off</span>
              <span>₹{invoice.round_off}</span>
            </div>
          ) : null}
          <div className="mt-1 flex justify-between border-t border-slate-300 pt-1 text-xs font-bold">
            <span>GRAND TOTAL</span>
            <span>₹{invoice.grand_total}</span>
          </div>
        </div>

        <div className="border-b border-dashed border-slate-400 py-1.5 text-[10px]">
          {invoice.payments.map((p) => (
            <div key={p.id} className="flex justify-between">
              <span className="uppercase">{p.method}</span>
              <span>₹{p.amount}</span>
            </div>
          ))}
          <div className="flex justify-between font-semibold">
            <span>Paid / Balance Due</span>
            <span>
              ₹{invoice.paid_total} / ₹{invoice.balance_due}
            </span>
          </div>
        </div>

        {invoice.upi_uri ? (
          <div className="py-2 text-center">
            <UpiQrCode uri={invoice.upi_uri} sizePx={104} />
            <div className="mt-1 text-[9px] text-slate-600">
              Scan to Pay via UPI · {invoice.store.upi_vpa}
            </div>
          </div>
        ) : null}

        <footer className="pt-1 text-center text-[9px] text-slate-500">
          {Number(invoice.service_charge) > 0 ? (
            <div className="mb-1 text-[8px] text-slate-600">
              Service Charge (SAC 996331) is voluntary and includes applicable GST in tax totals.
            </div>
          ) : null}
          Thank you! Visit again.
        </footer>
      </article>
    </div>
  );
}
