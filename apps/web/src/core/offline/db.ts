"use client";

import Dexie, { Table } from "dexie";

import { ActiveStoreDetailsResponse } from "@/core/auth/client";
import { CategoryOut, ProductOut, TaxSlabOut, UnitConversionOut } from "@/core/catalog/types";
import { CustomerOut } from "@/core/parties/types";
import { StockBalanceRecord } from "@/core/pos/cart";
import { InvoiceRecord } from "@/modules/receipts/types";

export interface CachedStoreSnapshot {
  store_id: string;
  store: ActiveStoreDetailsResponse;
  cached_at: string;
}

export interface CachedProduct extends ProductOut {
  store_id: string;
}

export interface CachedCategory extends CategoryOut {
  store_id: string;
}

export interface CachedTaxSlab extends TaxSlabOut {
  store_id: string;
}

export interface CachedUnitConversion extends UnitConversionOut {
  store_id: string;
}

export interface CachedStockBalance extends StockBalanceRecord {
  key: string; // `${store_id}:${product_id}`
  store_id: string;
}

export interface CachedCustomer extends CustomerOut {
  store_id: string;
}

export interface LocalInvoiceBlock {
  id: string;
  store_id: string;
  device_id: string;
  device_code: string;
  financial_year: string;
  doc_type: string;
  series_code: string;
  prefix: string;
  start_number: number;
  end_number: number;
  next_number: number;
  leased_at: string;
}

export interface LocalProvisionalCounter {
  key: string; // `${store_id}:${device_code}`
  last_seq: number;
}

export interface SyncOrderPayloadItem {
  client_temp_id: string;
  idempotency_key: string;
  client_created_at: string;
  order_type: "counter" | "dine_in" | "takeaway";
  customer_id: string | null;
  bill_discount: string;
  buyer_name: string | null;
  buyer_phone: string | null;
  buyer_gstin: string | null;
  place_of_supply_state: string | null;
  client_tax_total: string;
  client_grand_total: string;
  offline_invoice_number: string | null;
  invoice_block_id: string | null;
  is_provisional: boolean;
  metadata?: Record<string, unknown>;
  lines: Array<{
    product_id: string;
    qty_sold: string;
    sale_unit_id: string;
    unit_price: string;
    batch_id?: string | null;
    line_discount: string;
    client_tax_rate_percent: string;
    tax_inclusive: boolean;
    notes: string | null;
  }>;
  payments: Array<{
    method: "cash" | "upi" | "card" | "udhaar" | "hostel_wallet";
    amount: string;
    reference_code: string | null;
  }>;
}

export interface QueuedOutboxOrder {
  client_temp_id: string;
  store_id: string;
  idempotency_key: string;
  status: "pending" | "syncing" | "synced" | "failed";
  client_created_at: string;
  official_invoice_number: string;
  is_provisional: boolean;
  payload: SyncOrderPayloadItem;
  synced_invoice_id: string | null;
  synced_invoice_number: string | null;
  tax_drift: boolean;
  last_error: string | null;
  updated_at: string;
}

export interface CachedOfflineInvoice {
  id: string;
  store_id: string;
  invoice: InvoiceRecord;
  created_at: string;
}

class ProjectXOfflineDb extends Dexie {
  storeSnapshots!: Table<CachedStoreSnapshot, string>;
  products!: Table<CachedProduct, string>;
  categories!: Table<CachedCategory, string>;
  taxSlabs!: Table<CachedTaxSlab, string>;
  unitConversions!: Table<CachedUnitConversion, string>;
  stockBalances!: Table<CachedStockBalance, string>;
  invoiceBlocks!: Table<LocalInvoiceBlock, string>;
  provisionalCounters!: Table<LocalProvisionalCounter, string>;
  outboxOrders!: Table<QueuedOutboxOrder, string>;
  offlineInvoices!: Table<CachedOfflineInvoice, string>;
  customers!: Table<CachedCustomer, string>;

  constructor() {
    super("projectx_offline_v1");
    this.version(1).stores({
      storeSnapshots: "store_id",
      products: "id, store_id, barcode, sku",
      categories: "id, store_id",
      taxSlabs: "id, store_id",
      unitConversions: "id, store_id",
      stockBalances: "key, store_id, product_id",
      invoiceBlocks: "id, store_id, [store_id+doc_type], start_number",
      provisionalCounters: "key",
      outboxOrders: "client_temp_id, store_id, [store_id+status], client_created_at",
      offlineInvoices: "id, store_id, created_at",
    });
    this.version(2).stores({
      storeSnapshots: "store_id",
      products: "id, store_id, barcode, sku",
      categories: "id, store_id",
      taxSlabs: "id, store_id",
      unitConversions: "id, store_id",
      stockBalances: "key, store_id, product_id",
      invoiceBlocks: "id, store_id, [store_id+doc_type], start_number",
      provisionalCounters: "key",
      outboxOrders: "client_temp_id, store_id, [store_id+status], client_created_at",
      offlineInvoices: "id, store_id, created_at",
      customers: "id, store_id, phone, name",
    });
  }
}

let dbInstance: ProjectXOfflineDb | null = null;

export function getOfflineDb(): ProjectXOfflineDb | null {
  if (typeof window === "undefined") return null;
  if (!dbInstance) {
    dbInstance = new ProjectXOfflineDb();
  }
  return dbInstance;
}
