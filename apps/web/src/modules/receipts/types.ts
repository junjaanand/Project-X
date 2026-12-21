import { formatPaise, parsePaise } from "@/core/money/gst";

export type DocumentType = "tax_invoice" | "bill_of_supply" | "retail_receipt";

export interface PaymentRecord {
  id: string;
  method: string;
  amount: string;
  reference_code: string | null;
  paid_at: string;
}

export interface InvoiceLineRecord {
  order_line_id: string;
  product_id: string;
  product_name: string;
  hsn_sac_code: string | null;
  unit_code: string;
  tax_inclusive: boolean;
  batch_id?: string | null;
  batch_number?: string | null;
  expiry_date?: string | null;
  qty_sold: string;
  unit_price: string;
  discount_amount: string;
  tax_rate: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  line_total: string;
}

export interface CreditNoteLineRecord {
  id: string;
  order_line_id: string;
  product_id: string;
  product_name: string;
  hsn_sac_code: string | null;
  qty_returned: string;
  qty_base: string;
  restock: boolean;
  taxable_amount: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  line_total: string;
}

export interface CreditNoteRecord {
  id: string;
  original_invoice_id: string;
  credit_note_number: string;
  financial_year: string;
  series_code: string;
  reason: string;
  taxable_total: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  tax_total: string;
  round_off: string;
  refund_total: string;
  refund_method: string;
  lines: CreditNoteLineRecord[];
  created_at: string;
}

export interface StoreHeaderRecord {
  id: string;
  name: string;
  legal_name: string | null;
  gstin: string | null;
  registration_type: string;
  state_code: string;
  phone: string | null;
  address: string | null;
  upi_vpa: string | null;
  receipt_format: string;
}

export interface InvoiceRecord {
  id: string;
  order_id: string;
  invoice_number: string;
  financial_year: string;
  series_code: string;
  document_type: DocumentType | string;
  invoice_date: string;
  buyer_name: string | null;
  buyer_phone: string | null;
  buyer_gstin: string | null;
  doctor_name?: string | null;
  patient_name?: string | null;
  near_expiry_warnings?: Array<{
    batch_id?: string;
    batch_number?: string;
    product_name?: string;
    expiry_date?: string;
    days_to_expiry?: number;
  }>;
  place_of_supply_state: string;
  taxable_total: string;
  service_charge: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  tax_total: string;
  round_off: string;
  grand_total: string;
  paid_total: string;
  balance_due: string;
  status: "issued" | "voided" | string;
  void_reason: string | null;
  voided_at: string | null;
  created_at: string;
  upi_uri: string | null;
  whatsapp_share_url: string;
  pdf_path: string;
  store: StoreHeaderRecord;
  lines: InvoiceLineRecord[];
  payments: PaymentRecord[];
  credit_notes: CreditNoteRecord[];
}

export function documentTitle(docType: string): string {
  if (docType === "bill_of_supply") return "BILL OF SUPPLY";
  if (docType === "retail_receipt") return "RETAIL RECEIPT";
  return "TAX INVOICE";
}

export function buildClientUpiUri(params: {
  upiVpa: string | null | undefined;
  payeeName: string;
  invoiceNumber: string;
  amount: string;
}): string | null {
  const vpa = params.upiVpa?.trim();
  if (!vpa) return null;
  let amountPaise = 0n;
  try {
    amountPaise = parsePaise(params.amount);
  } catch {
    return null;
  }
  if (amountPaise <= 0n) return null;

  const am = formatPaise(amountPaise);
  const pn = encodeURIComponent(params.payeeName.trim());
  const tr = encodeURIComponent(params.invoiceNumber);
  const tn = encodeURIComponent(`Invoice ${params.invoiceNumber}`);
  const pa = encodeURIComponent(vpa).replace(/%40/g, "@");
  return `upi://pay?pa=${pa}&pn=${pn}&tr=${tr}&tn=${tn}&am=${am}&cu=INR`;
}

export function buildClientWhatsAppUrl(params: {
  storeName: string;
  docType: string;
  invoiceNumber: string;
  invoiceDate: string;
  grandTotal: string;
  balanceDue: string;
  buyerPhone?: string | null;
  upiUri?: string | null;
}): string {
  const title = documentTitle(params.docType)
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase());
  const lines = [
    `*${params.storeName}*`,
    `${title}: ${params.invoiceNumber}`,
    `Date: ${params.invoiceDate}`,
    `Total: Rs. ${params.grandTotal}`,
  ];
  if (Number(params.balanceDue) > 0) {
    lines.push(`Balance Due: Rs. ${params.balanceDue}`);
    if (params.upiUri) {
      lines.push(`Pay via UPI: ${params.upiUri}`);
    }
  } else {
    lines.push("Status: PAID");
  }
  const encoded = encodeURIComponent(lines.join("\n"));
  const digits = (params.buyerPhone ?? "").replace(/\D/g, "");
  const normalized = digits.length === 10 ? `91${digits}` : digits;
  return normalized ? `https://wa.me/${normalized}?text=${encoded}` : `https://wa.me/?text=${encoded}`;
}
