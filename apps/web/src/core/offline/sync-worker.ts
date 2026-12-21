"use client";

import { ActiveStoreDetailsResponse, ApiError, apiFetch } from "@/core/auth/client";
import { UnitConversionOut } from "@/core/catalog/types";
import { InvoiceCalcResult, formatPaise, parsePaise, parseScaled, roundHalfUpDiv } from "@/core/money/gst";
import { ApiOrderOut, CartLineItem, deriveDocumentType } from "@/core/pos/cart";
import { generateUuidV7 } from "@/core/pos/uuidv7";
import { InvoiceRecord, buildClientUpiUri, buildClientWhatsAppUrl } from "@/modules/receipts/types";

import { QueuedOutboxOrder, SyncOrderPayloadItem, getOfflineDb } from "./db";
import { allocateNextOfflineInvoiceNumber, ensureLeasedInvoiceBlock } from "./offline-cache";

export interface OfflinePaymentTender {
  method: "cash" | "upi" | "card" | "udhaar";
  amount: string;
  referenceCode: string | null;
}

export interface NegativeStockAlert {
  product_id: string;
  product_name: string;
  qty_on_hand_base: string;
}

export interface SyncFlushSummary {
  syncedCount: number;
  replayedCount: number;
  taxDriftCount: number;
  taxDriftNumbers: string[];
  negativeStockAlerts: NegativeStockAlert[];
}

export interface OutboxStatusSummary {
  pendingCount: number;
  failedCount: number;
  oldestPendingAt: string | null;
  staleOver24h: boolean;
}

interface SyncOrderResultApi {
  client_temp_id: string;
  idempotency_key: string;
  order_id: string;
  invoice_id: string;
  invoice_number: string;
  provisional_number: string | null;
  is_provisional: boolean;
  status: string;
  grand_total: string;
  server_grand_total: string;
  tax_drift: boolean;
  negative_stock_alerts: NegativeStockAlert[];
  idempotent_replay: boolean;
}

interface SyncOrdersResponseApi {
  synced_count: number;
  replayed_count: number;
  results: SyncOrderResultApi[];
  tax_drift_count: number;
  negative_stock_alerts: NegativeStockAlert[];
}

const inflightByStore = new Map<string, Promise<SyncFlushSummary>>();

export function isOfflineNetworkFailure(err: unknown): boolean {
  if (typeof navigator !== "undefined" && navigator.onLine === false) return true;
  if (err instanceof TypeError) return true;
  if (err instanceof ApiError && (err.status === 502 || err.status === 503 || err.status === 504)) {
    return true;
  }
  if (err instanceof Error) {
    const msg = err.message.toLowerCase();
    return (
      msg.includes("failed to fetch") ||
      msg.includes("networkerror") ||
      msg.includes("upstream api unreachable")
    );
  }
  return false;
}

function estimateBaseQtyString(
  line: CartLineItem,
  conversions: UnitConversionOut[]
): string {
  const soldScaled = parseScaled(line.qtySold, 4);
  if (line.saleUnitId === line.product.base_unit_id) {
    return line.qtySold;
  }
  const ordered = [...conversions].sort((a, b) => {
    if (a.product_id === line.product.id && b.product_id !== line.product.id) return -1;
    if (a.product_id !== line.product.id && b.product_id === line.product.id) return 1;
    return 0;
  });
  for (const c of ordered) {
    if (c.product_id !== null && c.product_id !== line.product.id) continue;
    const mult = parseScaled(c.multiplier, 4);
    if (c.from_unit_id === line.saleUnitId && c.to_unit_id === line.product.base_unit_id) {
      const val = roundHalfUpDiv(soldScaled * mult, 10000n);
      return `${val / 10000n}.${(val % 10000n).toString().padStart(4, "0")}`;
    }
    if (c.from_unit_id === line.product.base_unit_id && c.to_unit_id === line.saleUnitId && mult > 0n) {
      const val = roundHalfUpDiv(soldScaled * 10000n, mult);
      return `${val / 10000n}.${(val % 10000n).toString().padStart(4, "0")}`;
    }
  }
  return line.qtySold;
}

export async function getOutboxStatus(storeId: string): Promise<OutboxStatusSummary> {
  const db = getOfflineDb();
  if (!db) {
    return { pendingCount: 0, failedCount: 0, oldestPendingAt: null, staleOver24h: false };
  }
  const rows = await db.outboxOrders
    .where("store_id")
    .equals(storeId)
    .filter((r) => r.status === "pending" || r.status === "syncing" || r.status === "failed")
    .sortBy("client_created_at");

  const pendingCount = rows.filter((r) => r.status !== "failed").length;
  const failedCount = rows.filter((r) => r.status === "failed").length;
  const oldestPendingAt = rows[0]?.client_created_at ?? null;
  const staleOver24h = oldestPendingAt
    ? Date.now() - Date.parse(oldestPendingAt) > 24 * 60 * 60 * 1000
    : false;

  return { pendingCount, failedCount, oldestPendingAt, staleOver24h };
}

async function createOfflineQueuedBill(params: {
  store: ActiveStoreDetailsResponse;
  clientTempId: string;
  idempotencyKey: string;
  lines: CartLineItem[];
  totals: InvoiceCalcResult;
  billDiscount: string;
  customerId?: string | null;
  buyerName: string;
  buyerPhone: string;
  buyerGstin: string;
  placeOfSupplyState: string;
  payments: OfflinePaymentTender[];
  conversions: UnitConversionOut[];
  extraMetadata?: Record<string, unknown>;
}): Promise<{ invoice: InvoiceRecord; negativeStockAlerts: NegativeStockAlert[] }> {
  const {
    store,
    clientTempId,
    idempotencyKey,
    lines,
    totals,
    billDiscount,
    customerId,
    buyerName,
    buyerPhone,
    buyerGstin,
    placeOfSupplyState,
    payments,
    conversions,
    extraMetadata,
  } = params;

  const db = getOfflineDb();
  if (!db) {
    throw new Error("IndexedDB unavailable for offline billing.");
  }

  const deviceCode = "D1";
  const alloc = await allocateNextOfflineInvoiceNumber({
    storeId: store.store_id,
    docType: store.seeded.primary_doc_type,
    deviceCode,
  });

  const nowIso = new Date().toISOString();
  const invDate = nowIso.slice(0, 10);
  const docType = deriveDocumentType(store.registration_type, store.config.billing.gst_enabled);

  let paidPaise = 0n;
  for (const p of payments) {
    paidPaise += parsePaise(p.amount);
  }
  const balancePaise =
    totals.grand_total_paise > paidPaise ? totals.grand_total_paise - paidPaise : 0n;
  const balanceDueStr = formatPaise(balancePaise);
  const paidTotalStr = formatPaise(paidPaise);

  const collectible = balancePaise > 0n ? balanceDueStr : totals.grand_total;
  const upiUri = buildClientUpiUri({
    upiVpa: store.upi_vpa,
    payeeName: store.legal_name ?? store.name,
    invoiceNumber: alloc.invoiceNumber,
    amount: collectible,
  });
  const waUrl = buildClientWhatsAppUrl({
    storeName: store.name,
    docType,
    invoiceNumber: alloc.invoiceNumber,
    invoiceDate: invDate,
    grandTotal: totals.grand_total,
    balanceDue: balanceDueStr,
    buyerPhone: buyerPhone || null,
    upiUri,
  });

  const syncPayload: SyncOrderPayloadItem = {
    client_temp_id: clientTempId,
    idempotency_key: idempotencyKey,
    client_created_at: nowIso,
    order_type: "counter",
    customer_id: customerId ?? null,
    bill_discount: billDiscount || "0.00",
    buyer_name: buyerName.trim() || null,
    buyer_phone: buyerPhone.trim() || null,
    buyer_gstin: buyerGstin.trim().toUpperCase() || null,
    place_of_supply_state: placeOfSupplyState || store.state_code,
    client_tax_total: totals.tax_total,
    client_grand_total: totals.grand_total,
    offline_invoice_number: alloc.invoiceNumber,
    invoice_block_id: alloc.blockId,
    is_provisional: alloc.isProvisional,
    metadata: extraMetadata,
    lines: lines.map((line) => ({
      product_id: line.product.id,
      qty_sold: line.qtySold,
      sale_unit_id: line.saleUnitId,
      unit_price: line.unitPrice ?? line.product.selling_price,
      batch_id: line.batchId ?? null,
      line_discount: line.lineDiscount || "0.00",
      client_tax_rate_percent: line.product.tax_rate_percent,
      tax_inclusive: line.product.tax_inclusive,
      notes: line.notes ?? null,
    })),
    payments: payments.map((p) => ({
      method: p.method,
      amount: p.amount,
      reference_code: p.referenceCode,
    })),
  };

  const offlineInvoice: InvoiceRecord = {
    id: clientTempId,
    order_id: clientTempId,
    invoice_number: alloc.invoiceNumber,
    financial_year: alloc.financialYear,
    series_code: alloc.seriesCode,
    document_type: docType,
    invoice_date: invDate,
    buyer_name: buyerName.trim() || null,
    buyer_phone: buyerPhone.trim() || null,
    buyer_gstin: buyerGstin.trim().toUpperCase() || null,
    doctor_name:
      typeof extraMetadata?.doctor_name === "string" && extraMetadata.doctor_name.trim()
        ? extraMetadata.doctor_name.trim()
        : null,
    patient_name:
      typeof extraMetadata?.patient_name === "string" && extraMetadata.patient_name.trim()
        ? extraMetadata.patient_name.trim()
        : null,
    place_of_supply_state: placeOfSupplyState || store.state_code,
    taxable_total: totals.subtotal_taxable,
    service_charge: totals.service_charge,
    cgst_total: totals.cgst_total,
    sgst_total: totals.sgst_total,
    igst_total: totals.igst_total,
    tax_total: totals.tax_total,
    round_off: totals.round_off,
    grand_total: totals.grand_total,
    paid_total: paidTotalStr,
    balance_due: balanceDueStr,
    status: "issued",
    void_reason: null,
    voided_at: null,
    created_at: nowIso,
    upi_uri: upiUri,
    whatsapp_share_url: waUrl,
    pdf_path: `/api/v1/invoices/${clientTempId}/pdf`,
    store: {
      id: store.store_id,
      name: store.name,
      legal_name: store.legal_name,
      gstin: store.gstin,
      registration_type: store.registration_type,
      state_code: store.state_code,
      phone: null,
      address: null,
      upi_vpa: store.upi_vpa,
      receipt_format: store.config.billing.receipt_format,
    },
    lines: lines.map((line, idx) => {
      const calc = totals.lines[idx];
      return {
        order_line_id: `${clientTempId}-line-${idx}`,
        product_id: line.product.id,
        product_name: line.product.name,
        hsn_sac_code: line.product.hsn_sac_code,
        unit_code: line.unitCode,
        tax_inclusive: line.product.tax_inclusive,
        batch_id: line.batchId ?? null,
        batch_number: line.batchNumber ?? null,
        expiry_date: line.expiryDate ?? null,
        qty_sold: line.qtySold,
        unit_price: line.unitPrice ?? line.product.selling_price,
        discount_amount: calc?.discount_total ?? "0.00",
        tax_rate: line.product.tax_rate_percent,
        cgst_amount: calc?.cgst ?? "0.00",
        sgst_amount: calc?.sgst ?? "0.00",
        igst_amount: calc?.igst ?? "0.00",
        line_total: calc?.line_total ?? "0.00",
      };
    }),
    payments: payments.map((p, idx) => ({
      id: `${clientTempId}-pay-${idx}`,
      method: p.method,
      amount: p.amount,
      reference_code: p.referenceCode,
      paid_at: nowIso,
    })),
    credit_notes: [],
  };

  const negativeAlerts: NegativeStockAlert[] = [];

  await db.transaction("rw", [db.outboxOrders, db.offlineInvoices, db.stockBalances], async () => {
    const outboxRow: QueuedOutboxOrder = {
      client_temp_id: clientTempId,
      store_id: store.store_id,
      idempotency_key: idempotencyKey,
      status: "pending",
      client_created_at: nowIso,
      official_invoice_number: alloc.invoiceNumber,
      is_provisional: alloc.isProvisional,
      payload: syncPayload,
      synced_invoice_id: null,
      synced_invoice_number: null,
      tax_drift: false,
      last_error: null,
      updated_at: nowIso,
    };
    await db.outboxOrders.put(outboxRow);
    await db.offlineInvoices.put({
      id: clientTempId,
      store_id: store.store_id,
      invoice: offlineInvoice,
      created_at: nowIso,
    });

    for (const line of lines) {
      if (!line.product.track_inventory) continue;
      const balKey = `${store.store_id}:${line.product.id}`;
      const existing = await db.stockBalances.get(balKey);
      const prevScaled = existing ? parseScaled(existing.qty_on_hand_base, 4) : 0n;
      const deductScaled = parseScaled(estimateBaseQtyString(line, conversions), 4);
      const nextScaled = prevScaled - deductScaled;
      const sign = nextScaled < 0n ? "-" : "";
      const absScaled = nextScaled < 0n ? -nextScaled : nextScaled;
      const nextStr = `${sign}${absScaled / 10000n}.${(absScaled % 10000n).toString().padStart(4, "0")}`;

      if (existing) {
        existing.qty_on_hand_base = nextStr;
        existing.updated_at = nowIso;
        await db.stockBalances.put(existing);
      } else {
        await db.stockBalances.put({
          key: balKey,
          store_id: store.store_id,
          product_id: line.product.id,
          product_name: line.product.name,
          sku: line.product.sku,
          base_unit_code: line.product.base_unit_code,
          qty_on_hand_base: nextStr,
          avg_cost: line.product.purchase_price,
          low_stock_threshold: line.product.low_stock_threshold,
          is_low_stock: true,
          updated_at: nowIso,
        });
      }
      if (nextScaled < 0n) {
        negativeAlerts.push({
          product_id: line.product.id,
          product_name: line.product.name,
          qty_on_hand_base: nextStr,
        });
      }
    }
  });

  return { invoice: offlineInvoice, negativeStockAlerts: negativeAlerts };
}

export async function checkoutWithOfflineFallback(params: {
  store: ActiveStoreDetailsResponse;
  lines: CartLineItem[];
  totals: InvoiceCalcResult;
  billDiscount: string;
  customerId?: string | null;
  buyerName: string;
  buyerPhone: string;
  buyerGstin: string;
  placeOfSupplyState: string;
  allowNegativeStock: boolean;
  payments: OfflinePaymentTender[];
  conversions: UnitConversionOut[];
  resumedDraft: { orderId: string; version: number } | null;
  draftDirty: boolean;
  existingInvoiceId?: string | null;
  waiveServiceCharge?: boolean;
  extraMetadata?: Record<string, unknown>;
}): Promise<{
  invoice: InvoiceRecord;
  queuedOffline: boolean;
  isProvisionalOffline: boolean;
  negativeStockAlerts: NegativeStockAlert[];
}> {
  const {
    store,
    lines,
    totals,
    billDiscount,
    customerId,
    buyerName,
    buyerPhone,
    buyerGstin,
    placeOfSupplyState,
    allowNegativeStock,
    payments,
    conversions,
    resumedDraft,
    draftDirty,
    existingInvoiceId,
    waiveServiceCharge,
    extraMetadata,
  } = params;

  const clientTempId = generateUuidV7();
  const idempotencyKey = `pos-${clientTempId}`;

  const tryOffline = async () => {
    const res = await createOfflineQueuedBill({
      store,
      clientTempId,
      idempotencyKey,
      lines,
      totals,
      billDiscount,
      customerId,
      buyerName,
      buyerPhone,
      buyerGstin,
      placeOfSupplyState,
      payments,
      conversions,
      extraMetadata,
    });
    return {
      invoice: res.invoice,
      queuedOffline: true,
      isProvisionalOffline: Boolean(
        (await getOfflineDb()?.outboxOrders.get(clientTempId))?.is_provisional
      ),
      negativeStockAlerts: res.negativeStockAlerts,
    };
  };

  if (typeof navigator !== "undefined" && navigator.onLine === false && !resumedDraft && !existingInvoiceId) {
    return tryOffline();
  }

  try {
    let invoiceId: string | null = existingInvoiceId ?? null;

    if (invoiceId) {
      // Invoice already exists (e.g. restaurant bill_printed awaiting payment settlement)
    } else if (resumedDraft && !draftDirty) {
      const billed = await apiFetch<ApiOrderOut>(`/api/v1/orders/${resumedDraft.orderId}/bill`, {
        method: "POST",
        body: JSON.stringify({
          expected_version: resumedDraft.version,
          bill_discount: billDiscount || "0.00",
          allow_negative_stock: allowNegativeStock,
          customer_id: customerId ?? null,
          buyer_name: buyerName.trim() || null,
          buyer_phone: buyerPhone.trim() || null,
          buyer_gstin: buyerGstin.trim().toUpperCase() || null,
          place_of_supply_state: placeOfSupplyState || null,
          waive_service_charge: waiveServiceCharge ?? null,
          metadata: extraMetadata ?? null,
        }),
      });
      invoiceId = billed.invoice_id;
    } else {
      const checkedOut = await apiFetch<ApiOrderOut>("/api/v1/orders/checkout", {
        method: "POST",
        body: JSON.stringify({
          order_type: "counter",
          customer_id: customerId ?? null,
          client_temp_id: clientTempId,
          idempotency_key: idempotencyKey,
          bill_discount: billDiscount || "0.00",
          allow_negative_stock: allowNegativeStock,
          buyer_name: buyerName.trim() || null,
          buyer_phone: buyerPhone.trim() || null,
          buyer_gstin: buyerGstin.trim().toUpperCase() || null,
          place_of_supply_state: placeOfSupplyState || null,
          metadata: extraMetadata ?? {},
          lines: lines.map((line) => ({
            product_id: line.product.id,
            qty_sold: line.qtySold,
            sale_unit_id: line.saleUnitId,
            line_discount: line.lineDiscount || "0.00",
            batch_id: line.batchId ?? null,
            notes: line.notes ?? null,
          })),
        }),
      });
      invoiceId = checkedOut.invoice_id;

      if (resumedDraft) {
        void apiFetch(`/api/v1/orders/${resumedDraft.orderId}/discard`, {
          method: "POST",
        }).catch(() => {});
      }
    }

    if (!invoiceId) {
      throw new Error("Invoice ID missing after checkout.");
    }

    const finalInvoice =
      payments.length > 0
        ? await apiFetch<InvoiceRecord>(`/api/v1/invoices/${invoiceId}/payments`, {
            method: "POST",
            body: JSON.stringify({
              payments: payments.map((p) => ({
                method: p.method,
                amount: p.amount,
                reference_code: p.referenceCode,
              })),
            }),
          })
        : await apiFetch<InvoiceRecord>(`/api/v1/invoices/${invoiceId}`);

    return {
      invoice: finalInvoice,
      queuedOffline: false,
      isProvisionalOffline: false,
      negativeStockAlerts: [],
    };
  } catch (err) {
    if (isOfflineNetworkFailure(err) && !resumedDraft && !existingInvoiceId) {
      return tryOffline();
    }
    throw err;
  }
}

export async function flushOfflineOutbox(store: ActiveStoreDetailsResponse): Promise<SyncFlushSummary> {
  const existingPromise = inflightByStore.get(store.store_id);
  if (existingPromise) return existingPromise;

  const runner = (async (): Promise<SyncFlushSummary> => {
    const db = getOfflineDb();
    if (!db || (typeof navigator !== "undefined" && navigator.onLine === false)) {
      return {
        syncedCount: 0,
        replayedCount: 0,
        taxDriftCount: 0,
        taxDriftNumbers: [],
        negativeStockAlerts: [],
      };
    }

    const queued = await db.outboxOrders
      .where("store_id")
      .equals(store.store_id)
      .filter((r) => r.status === "pending" || r.status === "failed")
      .sortBy("client_created_at");

    if (queued.length === 0) {
      return {
        syncedCount: 0,
        replayedCount: 0,
        taxDriftCount: 0,
        taxDriftNumbers: [],
        negativeStockAlerts: [],
      };
    }

    const nowIso = new Date().toISOString();
    await db.outboxOrders.bulkPut(queued.map((q) => ({ ...q, status: "syncing", updated_at: nowIso })));

    try {
      const resp = await apiFetch<SyncOrdersResponseApi>("/api/v1/sync/orders", {
        method: "POST",
        body: JSON.stringify({
          device_id: store.device_id,
          orders: queued.map((q) => q.payload),
        }),
      });

      const resultByTempId = new Map(resp.results.map((r) => [r.client_temp_id, r]));
      const taxDriftNumbers: string[] = [];

      await db.transaction("rw", db.outboxOrders, async () => {
        for (const item of queued) {
          const matched = resultByTempId.get(item.client_temp_id);
          if (matched?.tax_drift) {
            taxDriftNumbers.push(matched.invoice_number);
          }
          await db.outboxOrders.put({
            ...item,
            status: "synced",
            synced_invoice_id: matched?.invoice_id ?? item.synced_invoice_id,
            synced_invoice_number: matched?.invoice_number ?? item.synced_invoice_number,
            tax_drift: Boolean(matched?.tax_drift),
            last_error: null,
            updated_at: new Date().toISOString(),
          });
        }
      });

      await ensureLeasedInvoiceBlock(store).catch(() => {});

      return {
        syncedCount: resp.synced_count,
        replayedCount: resp.replayed_count,
        taxDriftCount: resp.tax_drift_count,
        taxDriftNumbers,
        negativeStockAlerts: resp.negative_stock_alerts,
      };
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Sync failed";
      const nextStatus: "pending" | "failed" = isOfflineNetworkFailure(err) ? "pending" : "failed";
      await db.outboxOrders.bulkPut(
        queued.map((q) => ({
          ...q,
          status: nextStatus,
          last_error: msg,
          updated_at: new Date().toISOString(),
        }))
      );
      throw err;
    }
  })();

  inflightByStore.set(store.store_id, runner);
  try {
    return await runner;
  } finally {
    inflightByStore.delete(store.store_id);
  }
}
