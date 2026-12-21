"use client";

import { ActiveStoreDetailsResponse, apiFetch } from "@/core/auth/client";
import { CategoryOut, ProductOut, TaxSlabOut, UnitConversionOut } from "@/core/catalog/types";
import { CustomerOut } from "@/core/parties/types";
import { StockBalanceRecord } from "@/core/pos/cart";
import {
  currentIndianFinancialYear,
  formatDocNumber,
  formatProvisionalDocNumber,
} from "@/core/pos/doc-number";

import { CachedOfflineInvoice, LocalInvoiceBlock, getOfflineDb } from "./db";

export interface ApiInvoiceBlockOut {
  id: string;
  device_id: string;
  device_code: string;
  financial_year: string;
  doc_type: string;
  series_code: string;
  prefix: string;
  start_number: number;
  end_number: number;
  next_unused_number: number;
  remaining: number;
  leased_at: string;
}

const LAST_STORE_KEY = "px_last_store_id";

export function rememberActiveStoreId(storeId: string): void {
  if (typeof window !== "undefined") {
    window.localStorage.setItem(LAST_STORE_KEY, storeId);
  }
}

export function getLastRememberedStoreId(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(LAST_STORE_KEY);
}

export async function cacheStoreSnapshot(store: ActiveStoreDetailsResponse): Promise<void> {
  rememberActiveStoreId(store.store_id);
  const db = getOfflineDb();
  if (!db) return;
  await db.storeSnapshots.put({
    store_id: store.store_id,
    store,
    cached_at: new Date().toISOString(),
  });
}

export async function loadCachedStoreSnapshot(): Promise<{
  store: ActiveStoreDetailsResponse;
  allStores: ActiveStoreDetailsResponse[];
} | null> {
  const db = getOfflineDb();
  if (!db) return null;
  const snapshots = await db.storeSnapshots.toArray();
  if (snapshots.length === 0) return null;
  const preferredId = getLastRememberedStoreId();
  const chosen =
    (preferredId ? snapshots.find((s) => s.store_id === preferredId) : undefined) ?? snapshots[0];
  return {
    store: chosen.store,
    allStores: snapshots.map((s) => s.store),
  };
}

export async function cacheCatalogSnapshot(params: {
  storeId: string;
  products: ProductOut[];
  categories: CategoryOut[];
  unitConversions: UnitConversionOut[];
  balances: StockBalanceRecord[];
  taxSlabs?: TaxSlabOut[];
}): Promise<void> {
  const db = getOfflineDb();
  if (!db) return;
  const { storeId, products, categories, unitConversions, balances, taxSlabs } = params;

  await db.transaction(
    "rw",
    [db.products, db.categories, db.unitConversions, db.stockBalances, db.taxSlabs],
    async () => {
      await db.products.where("store_id").equals(storeId).delete();
      await db.products.bulkPut(products.map((p) => ({ ...p, store_id: storeId })));

      await db.categories.where("store_id").equals(storeId).delete();
      await db.categories.bulkPut(categories.map((c) => ({ ...c, store_id: storeId })));

      await db.unitConversions.where("store_id").equals(storeId).delete();
      await db.unitConversions.bulkPut(unitConversions.map((u) => ({ ...u, store_id: storeId })));

      await db.stockBalances.where("store_id").equals(storeId).delete();
      await db.stockBalances.bulkPut(
        balances.map((b) => ({
          ...b,
          key: `${storeId}:${b.product_id}`,
          store_id: storeId,
        }))
      );

      if (taxSlabs) {
        await db.taxSlabs.where("store_id").equals(storeId).delete();
        await db.taxSlabs.bulkPut(taxSlabs.map((s) => ({ ...s, store_id: storeId })));
      }
    }
  );
}

export async function loadCachedCatalogSnapshot(storeId: string): Promise<{
  products: ProductOut[];
  categories: CategoryOut[];
  unitConversions: UnitConversionOut[];
  balances: StockBalanceRecord[];
}> {
  const db = getOfflineDb();
  if (!db) {
    return { products: [], categories: [], unitConversions: [], balances: [] };
  }
  const [products, categories, unitConversions, balances] = await Promise.all([
    db.products.where("store_id").equals(storeId).toArray(),
    db.categories.where("store_id").equals(storeId).toArray(),
    db.unitConversions.where("store_id").equals(storeId).toArray(),
    db.stockBalances.where("store_id").equals(storeId).toArray(),
  ]);
  return { products, categories, unitConversions, balances };
}

export async function cacheCustomersSnapshot(
  storeId: string,
  customers: CustomerOut[]
): Promise<void> {
  const db = getOfflineDb();
  if (!db) return;
  await db.transaction("rw", db.customers, async () => {
    await db.customers.where("store_id").equals(storeId).delete();
    await db.customers.bulkPut(customers.map((c) => ({ ...c, store_id: storeId })));
  });
}

export async function loadCachedCustomersSnapshot(storeId: string): Promise<CustomerOut[]> {
  const db = getOfflineDb();
  if (!db) return [];
  return db.customers.where("store_id").equals(storeId).toArray();
}

function toLocalBlock(storeId: string, block: ApiInvoiceBlockOut, localNext?: number): LocalInvoiceBlock {
  return {
    id: block.id,
    store_id: storeId,
    device_id: block.device_id,
    device_code: block.device_code,
    financial_year: block.financial_year,
    doc_type: block.doc_type,
    series_code: block.series_code,
    prefix: block.prefix,
    start_number: block.start_number,
    end_number: block.end_number,
    next_number: Math.max(localNext ?? block.next_unused_number, block.next_unused_number),
    leased_at: block.leased_at,
  };
}

export async function getRemainingLeasedCount(
  storeId: string,
  docType: string
): Promise<{ remaining: number; seriesCode: string | null }> {
  const db = getOfflineDb();
  if (!db) return { remaining: 0, seriesCode: null };
  const fy = currentIndianFinancialYear();
  const blocks = await db.invoiceBlocks
    .where("[store_id+doc_type]")
    .equals([storeId, docType])
    .filter((b) => b.financial_year === fy && b.next_number <= b.end_number)
    .toArray();

  const remaining = blocks.reduce((acc, b) => acc + Math.max(0, b.end_number - b.next_number + 1), 0);
  return {
    remaining,
    seriesCode: blocks[0]?.series_code ?? null,
  };
}

export async function ensureLeasedInvoiceBlock(
  store: ActiveStoreDetailsResponse
): Promise<{ remaining: number; seriesCode: string | null }> {
  const db = getOfflineDb();
  const docType = store.seeded.primary_doc_type;
  if (!db) return { remaining: 0, seriesCode: null };

  const serverBlocks = await apiFetch<ApiInvoiceBlockOut[]>("/api/v1/sync/invoice-blocks");
  await db.transaction("rw", db.invoiceBlocks, async () => {
    for (const srv of serverBlocks) {
      const existing = await db.invoiceBlocks.get(srv.id);
      await db.invoiceBlocks.put(toLocalBlock(store.store_id, srv, existing?.next_number));
    }
  });

  const before = await getRemainingLeasedCount(store.store_id, docType);
  if (before.remaining < 10) {
    const leased = await apiFetch<ApiInvoiceBlockOut>("/api/v1/sync/invoice-blocks/lease", {
      method: "POST",
      body: JSON.stringify({
        device_id: store.device_id,
        block_size: 50,
        min_remaining: 10,
      }),
    });
    const existing = await db.invoiceBlocks.get(leased.id);
    await db.invoiceBlocks.put(toLocalBlock(store.store_id, leased, existing?.next_number));
  }

  return getRemainingLeasedCount(store.store_id, docType);
}

export async function allocateNextOfflineInvoiceNumber(params: {
  storeId: string;
  docType: string;
  deviceCode: string;
}): Promise<{
  invoiceNumber: string;
  blockId: string | null;
  seriesCode: string;
  financialYear: string;
  isProvisional: boolean;
}> {
  const db = getOfflineDb();
  const fy = currentIndianFinancialYear();
  if (!db) {
    return {
      invoiceNumber: formatProvisionalDocNumber(params.deviceCode, 1),
      blockId: null,
      seriesCode: params.deviceCode,
      financialYear: fy,
      isProvisional: true,
    };
  }

  return db.transaction("rw", db.invoiceBlocks, db.provisionalCounters, async () => {
    const blocks = await db.invoiceBlocks
      .where("[store_id+doc_type]")
      .equals([params.storeId, params.docType])
      .filter((b) => b.financial_year === fy && b.next_number <= b.end_number)
      .sortBy("start_number");

    if (blocks.length > 0) {
      const block = blocks[0];
      const seq = block.next_number;
      block.next_number = seq + 1;
      await db.invoiceBlocks.put(block);
      return {
        invoiceNumber: formatDocNumber(block.prefix, block.financial_year, seq),
        blockId: block.id,
        seriesCode: block.series_code,
        financialYear: block.financial_year,
        isProvisional: false,
      };
    }

    const counterKey = `${params.storeId}:${params.deviceCode}`;
    const prev = await db.provisionalCounters.get(counterKey);
    const nextSeq = (prev?.last_seq ?? 0) + 1;
    await db.provisionalCounters.put({ key: counterKey, last_seq: nextSeq });
    return {
      invoiceNumber: formatProvisionalDocNumber(params.deviceCode, nextSeq),
      blockId: null,
      seriesCode: params.deviceCode,
      financialYear: fy,
      isProvisional: true,
    };
  });
}

export async function loadCachedOfflineInvoice(invoiceId: string): Promise<CachedOfflineInvoice | null> {
  const db = getOfflineDb();
  if (!db) return null;
  const row = await db.offlineInvoices.get(invoiceId);
  return row ?? null;
}
