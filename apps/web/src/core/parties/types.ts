export interface CustomerOut {
  id: string;
  name: string;
  phone: string | null;
  gstin: string | null;
  room_number: string | null;
  roll_number: string | null;
  credit_limit: string | null;
  notes: string | null;
  is_active: boolean;
  total_debited: string;
  total_credited: string;
  balance_due: string;
  upi_pay_uri: string | null;
  whatsapp_reminder_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface CreditLedgerEntryOut {
  id: string;
  party_type: string;
  party_id: string;
  entry_type: "debit" | "credit";
  payment_mode: string | null;
  amount: string;
  reference_type: string;
  reference_id: string | null;
  receipt_number: string | null;
  notes: string | null;
  created_at: string;
}

export interface CustomerLedgerDetailOut {
  customer: CustomerOut;
  entries: CreditLedgerEntryOut[];
}

export interface CollectionReceiptOut {
  ledger_entry_id: string;
  receipt_number: string;
  customer_id: string;
  customer_name: string;
  customer_phone: string | null;
  payment_mode: string;
  amount_collected: string;
  previous_balance: string;
  new_balance: string;
  notes: string | null;
  store_name: string;
  upi_pay_uri: string | null;
  whatsapp_url: string | null;
  collected_at: string;
}

export interface SupplierOut {
  id: string;
  name: string;
  phone: string | null;
  gstin: string | null;
  address: string | null;
  notes: string | null;
  is_active: boolean;
  purchase_count: number;
  total_purchased: string;
  balance_payable: string;
  created_at: string;
  updated_at: string;
}

export interface BatchOut {
  id: string;
  product_id: string;
  product_name: string;
  sku: string | null;
  salt_composition: string | null;
  drug_schedule: string | null;
  batch_number: string;
  expiry_date: string | null;
  purchase_price: string;
  mrp: string | null;
  qty_remaining_base: string;
  base_unit_code: string;
  is_expired: boolean;
  is_expiring_soon: boolean;
  days_to_expiry: number | null;
}

export interface PurchaseLineOut {
  id: string;
  product_id: string;
  product_name: string;
  unit_code: string;
  purchase_unit_id: string;
  qty_purchased: string;
  qty_base: string;
  unit_cost: string;
  tax_rate: string;
  tax_amount: string;
  line_total: string;
  batch_id: string | null;
  batch_number: string | null;
  expiry_date: string | null;
}

export interface PurchaseOut {
  id: string;
  supplier_id: string;
  supplier_name: string;
  purchase_number: string;
  supplier_invoice_no: string | null;
  invoice_date: string;
  payment_status: "paid" | "credit" | "partial";
  paid_amount: string;
  subtotal: string;
  tax_total: string;
  grand_total: string;
  source: string;
  notes: string | null;
  lines: PurchaseLineOut[];
  created_at: string;
}

export interface StockLedgerEntryOut {
  id: string;
  product_id: string;
  batch_id: string | null;
  movement_type: string;
  qty_delta_base: string;
  unit_cost: string;
  reference_type: string;
  reference_id: string | null;
  notes: string | null;
  created_at: string;
}
