"use client";

import {
  AlertTriangle,
  Barcode,
  FileWarning,
  Minus,
  PauseCircle,
  Pill,
  Plus,
  ReceiptIndianRupee,
  RefreshCw,
  Search,
  Sparkles,
  Stethoscope,
  Trash2,
  UploadCloud,
  WifiOff,
  X,
} from "lucide-react";
import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { INDIAN_STATES, apiFetch } from "@/core/auth/client";
import { CategoryOut, ProductOut, TaxSlabOut, UnitConversionOut } from "@/core/catalog/types";
import { formatInrDisplay, parsePaise } from "@/core/money/gst";
import { LayoutProps } from "@/core/module-registry/types";
import {
  cacheCatalogSnapshot,
  cacheCustomersSnapshot,
  ensureLeasedInvoiceBlock,
  getRemainingLeasedCount,
  loadCachedCatalogSnapshot,
  loadCachedCustomersSnapshot,
} from "@/core/offline/offline-cache";
import { BatchOut, CustomerOut } from "@/core/parties/types";
import {
  NegativeStockAlert,
  OutboxStatusSummary,
  flushOfflineOutbox,
  getOutboxStatus,
  isOfflineNetworkFailure,
} from "@/core/offline/sync-worker";
import {
  ApiOrderOut,
  CartLineItem,
  StockBalanceRecord,
  addScaledQty4,
  computeCartTotals,
  findBarcodeMatch,
  resolveUnitPriceForUnit,
} from "@/core/pos/cart";
import { SplitPaymentDialog } from "@/modules/layouts/split-payment-dialog";

async function fetchMedicalCounterData() {
  const [products, categories, conversions, balances, batches, drafts, taxSlabs, customers] =
    await Promise.all([
      apiFetch<ProductOut[]>("/api/v1/catalog/products"),
      apiFetch<CategoryOut[]>("/api/v1/catalog/categories"),
      apiFetch<UnitConversionOut[]>("/api/v1/catalog/unit-conversions"),
      apiFetch<StockBalanceRecord[]>("/api/v1/inventory/balances"),
      apiFetch<BatchOut[]>("/api/v1/inventory/batches"),
      apiFetch<ApiOrderOut[]>("/api/v1/orders?status=draft&limit=10"),
      apiFetch<TaxSlabOut[]>("/api/v1/catalog/tax-slabs"),
      apiFetch<CustomerOut[]>("/api/v1/customers"),
    ]);
  return { products, categories, conversions, balances, batches, drafts, taxSlabs, customers };
}

function money(raw: string): string {
  try {
    return formatInrDisplay(parsePaise(raw));
  } catch {
    return `₹${raw}`;
  }
}

export function CounterSearchLayout({ store }: LayoutProps) {
  const searchInputRef = useRef<HTMLInputElement>(null);

  const [products, setProducts] = useState<ProductOut[]>([]);
  const [categories, setCategories] = useState<CategoryOut[]>([]);
  const [conversions, setConversions] = useState<UnitConversionOut[]>([]);
  const [balances, setBalances] = useState<StockBalanceRecord[]>([]);
  const [batches, setBatches] = useState<BatchOut[]>([]);
  const [heldOrders, setHeldOrders] = useState<ApiOrderOut[]>([]);
  const [customers, setCustomers] = useState<CustomerOut[]>([]);

  const [loadingData, setLoadingData] = useState(true);
  const [dataError, setDataError] = useState<string | null>(null);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);
  const [seedingDemo, setSeedingDemo] = useState(false);

  const [activeCategory, setActiveCategory] = useState<string>("all");
  const [search, setSearch] = useState("");

  const [cartLines, setCartLines] = useState<CartLineItem[]>([]);
  const [billDiscount, setBillDiscount] = useState("0.00");
  const [selectedCustomerId, setSelectedCustomerId] = useState<string | null>(null);
  const [buyerName, setBuyerName] = useState("");
  const [buyerPhone, setBuyerPhone] = useState("");
  const [buyerGstin, setBuyerGstin] = useState("");
  const [placeOfSupplyState, setPlaceOfSupplyState] = useState(store.state_code);
  const [allowNegativeStock, setAllowNegativeStock] = useState(
    Boolean(store.config.billing.allow_negative_stock)
  );

  // Schedule H / H1 Doctor & Patient Rx fields
  const [doctorName, setDoctorName] = useState("");
  const [patientName, setPatientName] = useState("");
  const [patientPhone, setPatientPhone] = useState("");

  const [resumedDraft, setResumedDraft] = useState<{ orderId: string; version: number } | null>(
    null
  );
  const [draftDirty, setDraftDirty] = useState(false);
  const [holdingDraft, setHoldingDraft] = useState(false);
  const [paymentDialogOpen, setPaymentDialogOpen] = useState(false);

  // Offline / PWA outbox status
  const [isOnline, setIsOnline] = useState(true);
  const [outboxStatus, setOutboxStatus] = useState<OutboxStatusSummary>({
    pendingCount: 0,
    failedCount: 0,
    oldestPendingAt: null,
    staleOver24h: false,
  });
  const [syncingNow, setSyncingNow] = useState(false);
  const [leasedInfo, setLeasedInfo] = useState<{ remaining: number; seriesCode: string | null }>({
    remaining: 0,
    seriesCode: null,
  });
  const [negativeAlerts, setNegativeAlerts] = useState<NegativeStockAlert[]>([]);

  const refreshLocalOfflineMeta = useCallback(async () => {
    const [status, leased] = await Promise.all([
      getOutboxStatus(store.store_id),
      getRemainingLeasedCount(store.store_id, store.seeded.primary_doc_type),
    ]);
    setOutboxStatus(status);
    setLeasedInfo(leased);
  }, [store.store_id, store.seeded.primary_doc_type]);

  const reloadData = useCallback(async () => {
    setLoadingData(true);
    setDataError(null);
    try {
      const data = await fetchMedicalCounterData();
      setProducts(data.products);
      setCategories(data.categories);
      setConversions(data.conversions);
      setBalances(data.balances);
      setBatches(data.batches);
      setHeldOrders(data.drafts);
      setCustomers(data.customers);
      await cacheCatalogSnapshot({
        storeId: store.store_id,
        products: data.products,
        categories: data.categories,
        unitConversions: data.conversions,
        balances: data.balances,
        taxSlabs: data.taxSlabs,
      });
      await cacheCustomersSnapshot(store.store_id, data.customers);
      const leased = await ensureLeasedInvoiceBlock(store);
      setLeasedInfo(leased);
    } catch (err) {
      if (isOfflineNetworkFailure(err)) {
        const [cached, cachedCusts] = await Promise.all([
          loadCachedCatalogSnapshot(store.store_id),
          loadCachedCustomersSnapshot(store.store_id),
        ]);
        if (cached.products.length > 0) {
          setProducts(cached.products);
          setCategories(cached.categories);
          setConversions(cached.unitConversions);
          setBalances(cached.balances);
          setCustomers(cachedCusts);
          setStatusBanner("Offline Mode — loaded local medical catalog cache.");
        } else {
          setDataError("Offline and no local medical catalog cached yet.");
        }
      } else {
        setDataError(err instanceof Error ? err.message : "Failed to load pharmacy catalog.");
      }
    } finally {
      setLoadingData(false);
    }
  }, [store]);

  const runOutboxSync = useCallback(async () => {
    if (typeof navigator !== "undefined" && navigator.onLine === false) return;
    setSyncingNow(true);
    try {
      const res = await flushOfflineOutbox(store);
      if (res.syncedCount > 0 || res.replayedCount > 0) {
        setStatusBanner(`Synced ${res.syncedCount} offline pharmacy bill(s).`);
        await reloadData();
      }
      if (res.negativeStockAlerts.length > 0) {
        setNegativeAlerts(res.negativeStockAlerts);
      }
    } catch {
      // Keep queued items safely in IndexedDB
    } finally {
      setSyncingNow(false);
      await refreshLocalOfflineMeta();
    }
  }, [store, reloadData, refreshLocalOfflineMeta]);

  useEffect(() => {
    let active = true;
    const init = async () => {
      if (!active) return;
      setIsOnline(typeof navigator !== "undefined" ? navigator.onLine : true);
      await refreshLocalOfflineMeta();
      await reloadData();
      if (typeof navigator === "undefined" || navigator.onLine !== false) {
        await runOutboxSync();
      }
    };
    void init();
    return () => {
      active = false;
    };
  }, [refreshLocalOfflineMeta, reloadData, runOutboxSync, store.store_id]);

  useEffect(() => {
    const handleOnline = () => {
      setIsOnline(true);
      void runOutboxSync();
    };
    const handleOffline = () => {
      setIsOnline(false);
    };
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [runOutboxSync]);

  const balanceByProduct = useMemo(() => {
    const map = new Map<string, StockBalanceRecord>();
    for (const b of balances) map.set(b.product_id, b);
    return map;
  }, [balances]);

  const batchesByProduct = useMemo(() => {
    const map = new Map<string, BatchOut[]>();
    for (const b of batches) {
      const list = map.get(b.product_id) ?? [];
      list.push(b);
      map.set(b.product_id, list);
    }
    return map;
  }, [batches]);

  const unitSplittingEnabled = store.config.modules.unit_splitting;
  const batchExpiryEnabled = store.config.modules.batch_expiry;

  const filteredProducts = useMemo(() => {
    const term = search.trim().toLowerCase();
    return products.filter((p) => {
      if (!p.is_active) return false;
      if (activeCategory !== "all" && p.category_id !== activeCategory) {
        return false;
      }
      if (!term) return true;
      return (
        p.name.toLowerCase().includes(term) ||
        (p.salt_composition ?? "").toLowerCase().includes(term) ||
        (p.sku ?? "").toLowerCase().includes(term) ||
        (p.barcode ?? "").toLowerCase().includes(term) ||
        (p.hsn_sac_code ?? "").toLowerCase().includes(term)
      );
    });
  }, [products, activeCategory, search]);

  const addMedicineToCart = useCallback(
    (product: ProductOut, mode: "sale" | "base") => {
      const targetUnitId = mode === "base" ? product.base_unit_id : product.sale_unit_id;
      const targetUnitCode = mode === "base" ? product.base_unit_code : product.sale_unit_code;
      const unitPrice = resolveUnitPriceForUnit(product, targetUnitId, conversions);

      const prodBatches = batchesByProduct.get(product.id) ?? [];
      const fefoValid = prodBatches.find((b) => !b.is_expired && Number(b.qty_remaining_base) > 0);
      const anyExpiredOnly =
        prodBatches.length > 0 &&
        !fefoValid &&
        prodBatches.some((b) => b.is_expired && Number(b.qty_remaining_base) > 0);

      if (batchExpiryEnabled && anyExpiredOnly) {
        setDataError(`Cannot add '${product.name}': all stocked batches are expired.`);
        return;
      }

      const lineKey = `${product.id}:${targetUnitId}`;
      setDataError(null);
      if (resumedDraft) setDraftDirty(true);

      setCartLines((prev) => {
        const idx = prev.findIndex((row) => row.lineKey === lineKey);
        if (idx >= 0) {
          const updated = [...prev];
          updated[idx] = {
            ...updated[idx],
            qtySold: addScaledQty4(updated[idx].qtySold, "1.0000"),
          };
          return updated;
        }
        return [
          ...prev,
          {
            lineKey,
            product,
            saleUnitId: targetUnitId,
            unitCode: targetUnitCode,
            qtySold: "1.0000",
            unitPrice,
            batchId: fefoValid?.id ?? null,
            batchNumber: fefoValid?.batch_number ?? null,
            expiryDate: fefoValid?.expiry_date ?? null,
            lineDiscount: "0.00",
          },
        ];
      });
      setStatusBanner(
        fefoValid
          ? `Added ${product.name} (${targetUnitCode}) · FEFO ${fefoValid.batch_number}`
          : `Added ${product.name} (${targetUnitCode})`
      );
    },
    [conversions, batchesByProduct, batchExpiryEnabled, resumedDraft]
  );

  function toggleLineUnit(lineKey: string, mode: "sale" | "base") {
    if (resumedDraft) setDraftDirty(true);
    setCartLines((prev) =>
      prev.map((row) => {
        if (row.lineKey !== lineKey) return row;
        const targetUnitId = mode === "base" ? row.product.base_unit_id : row.product.sale_unit_id;
        const targetUnitCode =
          mode === "base" ? row.product.base_unit_code : row.product.sale_unit_code;
        const nextPrice = resolveUnitPriceForUnit(row.product, targetUnitId, conversions);
        return {
          ...row,
          lineKey: `${row.product.id}:${targetUnitId}`,
          saleUnitId: targetUnitId,
          unitCode: targetUnitCode,
          unitPrice: nextPrice,
        };
      })
    );
  }

  function selectLineBatch(lineKey: string, batchId: string) {
    if (resumedDraft) setDraftDirty(true);
    setCartLines((prev) =>
      prev.map((row) => {
        if (row.lineKey !== lineKey) return row;
        if (!batchId) {
          return { ...row, batchId: null, batchNumber: null, expiryDate: null };
        }
        const matched = (batchesByProduct.get(row.product.id) ?? []).find((b) => b.id === batchId);
        return {
          ...row,
          batchId: matched?.id ?? null,
          batchNumber: matched?.batch_number ?? null,
          expiryDate: matched?.expiry_date ?? null,
        };
      })
    );
  }

  function updateLineQty(lineKey: string, nextQty: string) {
    if (resumedDraft) setDraftDirty(true);
    const trimmed = nextQty.trim();
    if (!trimmed) return;
    const val = Number(trimmed);
    if (!Number.isFinite(val) || val <= 0) {
      setCartLines((prev) => prev.filter((r) => r.lineKey !== lineKey));
      return;
    }
    setCartLines((prev) =>
      prev.map((row) => (row.lineKey === lineKey ? { ...row, qtySold: nextQty } : row))
    );
  }

  function stepLineQty(lineKey: string, delta: string) {
    if (resumedDraft) setDraftDirty(true);
    setCartLines((prev) =>
      prev
        .map((row) => {
          if (row.lineKey !== lineKey) return row;
          const next = addScaledQty4(row.qtySold, delta);
          return next === "0.0000" ? null : { ...row, qtySold: next };
        })
        .filter((row): row is CartLineItem => row !== null)
    );
  }

  const clearCart = useCallback(() => {
    setCartLines([]);
    setBillDiscount("0.00");
    setSelectedCustomerId(null);
    setBuyerName("");
    setBuyerPhone("");
    setBuyerGstin("");
    setDoctorName("");
    setPatientName("");
    setPatientPhone("");
    setPlaceOfSupplyState(store.state_code);
    setResumedDraft(null);
    setDraftDirty(false);
    setDataError(null);
  }, [store.state_code]);

  const cartTotals = useMemo(() => {
    try {
      return computeCartTotals({
        lines: cartLines,
        config: store.config,
        registrationType: store.registration_type,
        storeStateCode: store.state_code,
        billDiscount,
        placeOfSupplyState,
      });
    } catch {
      return computeCartTotals({
        lines: cartLines,
        config: store.config,
        registrationType: store.registration_type,
        storeStateCode: store.state_code,
        billDiscount: "0.00",
        placeOfSupplyState,
      });
    }
  }, [cartLines, store.config, store.registration_type, store.state_code, billDiscount, placeOfSupplyState]);

  const hasScheduledDrugs = useMemo(
    () => cartLines.some((ln) => Boolean(ln.product.drug_schedule)),
    [cartLines]
  );

  const rxValidationMissing =
    batchExpiryEnabled && hasScheduledDrugs && (!doctorName.trim() || !patientName.trim());

  const openCheckoutDialog = useCallback(() => {
    if (cartLines.length === 0) return;
    if (rxValidationMissing) {
      setDataError(
        "Schedule H/H1 drug in cart: enter Doctor Name and Patient Name before generating the bill."
      );
      return;
    }
    setDataError(null);
    setPaymentDialogOpen(true);
  }, [cartLines.length, rxValidationMissing]);

  const holdCurrentCart = useCallback(async () => {
    if (cartLines.length === 0 || holdingDraft) return;
    setHoldingDraft(true);
    setStatusBanner(null);
    try {
      const label =
        patientName.trim() ||
        buyerName.trim() ||
        `Rx Hold ${new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}`;

      if (resumedDraft && draftDirty) {
        await apiFetch(`/api/v1/orders/${resumedDraft.orderId}/discard`, { method: "POST" });
      }
      const order = await apiFetch<ApiOrderOut>("/api/v1/orders", {
        method: "POST",
        body: JSON.stringify({
          order_type: "counter",
          customer_id: selectedCustomerId,
          bill_discount: billDiscount || "0.00",
          metadata: {
            held_label: label,
            buyer_name: patientName.trim() || buyerName.trim() || null,
            buyer_phone: patientPhone.trim() || buyerPhone.trim() || null,
            doctor_name: doctorName.trim() || null,
            patient_name: patientName.trim() || null,
            place_of_supply_state: placeOfSupplyState,
          },
        }),
      });
      let ver = order.version;
      for (const line of cartLines) {
        const updated = await apiFetch<ApiOrderOut>(`/api/v1/orders/${order.id}/lines`, {
          method: "POST",
          body: JSON.stringify({
            expected_version: ver,
            product_id: line.product.id,
            qty_sold: line.qtySold,
            sale_unit_id: line.saleUnitId,
            batch_id: line.batchId ?? null,
            line_discount: line.lineDiscount || "0.00",
          }),
        });
        ver = updated.version;
      }
      clearCart();
      await reloadData();
      setStatusBanner(`Held Rx draft "${label}" (F4).`);
    } catch (err) {
      setDataError(err instanceof Error ? err.message : "Could not hold draft.");
    } finally {
      setHoldingDraft(false);
    }
  }, [
    cartLines,
    holdingDraft,
    patientName,
    patientPhone,
    doctorName,
    buyerName,
    buyerPhone,
    selectedCustomerId,
    billDiscount,
    placeOfSupplyState,
    resumedDraft,
    draftDirty,
    clearCart,
    reloadData,
  ]);

  useEffect(() => {
    function handleKeyDown(ev: KeyboardEvent) {
      if (ev.key === "F2") {
        ev.preventDefault();
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
      } else if (ev.key === "F4") {
        ev.preventDefault();
        void holdCurrentCart();
      } else if (ev.key === "F9") {
        ev.preventDefault();
        if (cartLines.length > 0 && !paymentDialogOpen) {
          openCheckoutDialog();
        }
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [holdCurrentCart, openCheckoutDialog, cartLines.length, paymentDialogOpen]);

  function handleSearchSubmit(ev: FormEvent) {
    ev.preventDefault();
    const matched = findBarcodeMatch(products, search);
    if (matched) {
      addMedicineToCart(matched, "sale");
      setSearch("");
      return;
    }
    if (filteredProducts.length >= 1 && search.trim().length > 0) {
      addMedicineToCart(filteredProducts[0], "sale");
      setSearch("");
    }
  }

  async function seedStarterMedical() {
    setSeedingDemo(true);
    setDataError(null);
    try {
      await apiFetch("/api/v1/catalog/seed-demo", {
        method: "POST",
        body: JSON.stringify({ preset: "medical" }),
      });
      await reloadData();
      setStatusBanner("Seeded 20 realistic Medical items (Dolo 650, Azithral H, strip conversions).");
    } catch (err) {
      setDataError(err instanceof Error ? err.message : "Failed to load Medical demo catalog.");
    } finally {
      setSeedingDemo(false);
    }
  }

  return (
    <>
      <div className="no-print grid min-h-[calc(100vh-56px)] grid-cols-1 gap-4 p-4 lg:grid-cols-12">
        {/* Left: F2 Brand & Salt Search Table + FEFO Batch Status */}
        <section className="flex flex-col gap-3 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <form onSubmit={handleSearchSubmit} className="relative flex-1 min-w-[260px]">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
              <Input
                ref={searchInputRef}
                aria-label="Search medicine by brand, salt composition, or barcode"
                data-testid="medical-search-input"
                placeholder="F2: Search Brand (Dolo), Salt (Paracetamol, Azithromycin), or Barcode..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="pl-9 pr-20 font-medium"
                autoFocus
              />
              <span className="pointer-events-none absolute right-2.5 top-2 flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                <Barcode className="h-3 w-3" /> F2
              </span>
            </form>

            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void reloadData()}
              disabled={loadingData}
            >
              <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${loadingData ? "animate-spin" : ""}`} />
              Sync Catalog &amp; Batches
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span className="rounded bg-muted px-2 py-0.5 font-mono">F2 Brand/Salt Search</span>
            <span className="rounded bg-muted px-2 py-0.5 font-mono">F4 Hold Rx</span>
            <span className="rounded bg-muted px-2 py-0.5 font-mono">F9 Bill &amp; Print</span>
            <Badge
              variant="outline"
              className="text-[10px] font-mono"
              data-testid="leased-series-badge"
            >
              {leasedInfo.seriesCode ?? "D1"}: {leasedInfo.remaining} offline bills
            </Badge>
            {statusBanner ? (
              <span className="text-emerald-700 font-medium">{statusBanner}</span>
            ) : null}
          </div>

          {!isOnline && (
            <div
              data-testid="offline-mode-badge"
              className="flex items-center gap-2 rounded-md border border-amber-400 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950"
            >
              <WifiOff className="h-4 w-4 text-amber-700" />
              <span>Offline Mode — pharmacy bills queued locally using leased numbers.</span>
            </div>
          )}

          {outboxStatus.pendingCount > 0 && isOnline && (
            <div className="flex items-center justify-between rounded-md border border-blue-300 bg-blue-50 px-3 py-2 text-xs text-blue-950">
              <span className="flex items-center gap-2">
                <UploadCloud className="h-4 w-4" />
                {syncingNow
                  ? `Syncing ${outboxStatus.pendingCount} bill(s)...`
                  : `${outboxStatus.pendingCount} offline bill(s) waiting to sync`}
              </span>
              <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => void runOutboxSync()}>
                Sync Now
              </Button>
            </div>
          )}

          {negativeAlerts.length > 0 && (
            <div className="flex items-center justify-between rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
              <span className="flex items-center gap-1.5">
                <AlertTriangle className="h-4 w-4 text-amber-700" />
                Negative stock alerts: {negativeAlerts.map((a) => a.product_name).join(", ")}
              </span>
              <Button size="sm" variant="ghost" className="h-6 px-1.5" onClick={() => setNegativeAlerts([])}>
                <X className="h-3.5 w-3.5" />
              </Button>
            </div>
          )}

          {dataError ? (
            <div
              role="alert"
              data-testid="medical-error-banner"
              className="flex items-center justify-between rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            >
              <span>{dataError}</span>
              <button type="button" onClick={() => setDataError(null)}>
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : null}

          <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
            <Button
              type="button"
              size="sm"
              variant={activeCategory === "all" ? "default" : "outline"}
              onClick={() => setActiveCategory("all")}
            >
              All ({products.filter((p) => p.is_active).length})
            </Button>
            {categories.map((cat) => (
              <Button
                key={cat.id}
                type="button"
                size="sm"
                variant={activeCategory === cat.id ? "default" : "outline"}
                onClick={() => setActiveCategory(cat.id)}
              >
                {cat.name}
              </Button>
            ))}
          </div>

          {products.length === 0 && !loadingData ? (
            <div className="flex flex-col items-center justify-center rounded-xl border border-dashed p-10 text-center">
              <Pill className="mb-3 h-8 w-8 text-muted-foreground" />
              <h2 className="text-base font-semibold">No medicines in catalog yet</h2>
              <p className="mt-1 max-w-sm text-xs text-muted-foreground">
                Load the 20-item Medical starter catalog with salts, Schedule H flags, and strip/tablet
                conversions, or purchase batches first.
              </p>
              <Button
                className="mt-4"
                onClick={() => void seedStarterMedical()}
                disabled={seedingDemo}
              >
                <Sparkles className="mr-1.5 h-4 w-4" />
                {seedingDemo ? "Loading Medicines..." : "Load Starter Medical Catalog"}
              </Button>
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border bg-card">
              <table className="w-full text-left text-xs" data-testid="medical-catalog-table">
                <thead>
                  <tr className="border-b bg-muted/40 text-muted-foreground">
                    <th className="p-2.5">Medicine / Salt Composition</th>
                    <th className="p-2.5">FEFO Batch &amp; Expiry</th>
                    <th className="p-2.5 text-right">Stock</th>
                    <th className="p-2.5 text-right">Strip / Tab Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {filteredProducts.map((p) => {
                    const bal = balanceByProduct.get(p.id);
                    const qtyHand = bal ? Number(bal.qty_on_hand_base) : 0;
                    const prodBatches = batchesByProduct.get(p.id) ?? [];
                    const validFefo = prodBatches.find(
                      (b) => !b.is_expired && Number(b.qty_remaining_base) > 0
                    );
                    const expiredOnly =
                      prodBatches.find((b) => b.is_expired && Number(b.qty_remaining_base) > 0) ??
                      null;
                    const hasSplit =
                      unitSplittingEnabled && p.base_unit_id !== p.sale_unit_id;
                    const tabRate = hasSplit
                      ? resolveUnitPriceForUnit(p, p.base_unit_id, conversions)
                      : null;

                    return (
                      <tr
                        key={p.id}
                        data-testid={`med-row-${p.sku ?? p.id}`}
                        className="hover:bg-muted/30"
                      >
                        <td className="p-2.5">
                          <div className="flex flex-wrap items-center gap-1.5 font-semibold text-sm">
                            <span>{p.name}</span>
                            {p.drug_schedule ? (
                              <Badge variant="destructive" className="text-[10px]">
                                Sched {p.drug_schedule}
                              </Badge>
                            ) : null}
                          </div>
                          {p.salt_composition ? (
                            <div className="text-[11px] font-medium text-emerald-800">
                              {p.salt_composition}
                            </div>
                          ) : null}
                          <div className="text-[10px] text-muted-foreground">
                            {p.sku ?? "—"} · HSN {p.hsn_sac_code ?? "3004"} · GST{" "}
                            {Number(p.tax_rate_percent)}%
                          </div>
                        </td>

                        <td className="p-2.5">
                          {validFefo ? (
                            <Badge
                              variant={validFefo.is_expiring_soon ? "outline" : "secondary"}
                              className={`font-mono text-[10px] ${
                                validFefo.is_expiring_soon
                                  ? "border-amber-500 bg-amber-50 text-amber-900"
                                  : ""
                              }`}
                            >
                              {validFefo.batch_number} · Exp {validFefo.expiry_date ?? "N/A"} (
                              {Number(validFefo.qty_remaining_base)} {validFefo.base_unit_code})
                            </Badge>
                          ) : expiredOnly ? (
                            <Badge variant="destructive" className="font-mono text-[10px]">
                              EXPIRED: {expiredOnly.batch_number} ({expiredOnly.expiry_date})
                            </Badge>
                          ) : (
                            <span className="text-muted-foreground">No active batch</span>
                          )}
                        </td>

                        <td className="p-2.5 text-right font-mono">
                          {qtyHand} {p.base_unit_code}
                        </td>

                        <td className="p-2.5 text-right">
                          <div className="flex flex-wrap justify-end gap-1.5">
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              data-testid={`add-sale-${p.sku ?? p.id}`}
                              onClick={() => addMedicineToCart(p, "sale")}
                            >
                              +1 {p.sale_unit_code} (₹{p.selling_price})
                            </Button>
                            {hasSplit && tabRate ? (
                              <Button
                                type="button"
                                size="sm"
                                variant="secondary"
                                data-testid={`add-tab-${p.sku ?? p.id}`}
                                onClick={() => addMedicineToCart(p, "base")}
                              >
                                +1 {p.base_unit_code} (₹{tabRate})
                              </Button>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {heldOrders.length > 0 ? (
            <div className="rounded-lg border bg-card p-3">
              <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold">
                <PauseCircle className="h-4 w-4 text-amber-600" />
                Held Prescriptions ({heldOrders.length})
              </div>
              <div className="flex flex-wrap gap-2">
                {heldOrders.map((draft) => (
                  <Button
                    key={draft.id}
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const nextLines: CartLineItem[] = [];
                      for (const ln of draft.lines) {
                        const prod = products.find((p) => p.id === ln.product_id);
                        if (!prod) continue;
                        nextLines.push({
                          lineKey: `${prod.id}:${ln.sale_unit_id}`,
                          product: prod,
                          saleUnitId: ln.sale_unit_id,
                          unitCode: ln.unit_code,
                          qtySold: ln.qty_sold,
                          unitPrice: ln.unit_price,
                          batchId: null,
                          lineDiscount: ln.line_discount,
                        });
                      }
                      setCartLines(nextLines);
                      setDoctorName(
                        typeof draft.metadata?.doctor_name === "string"
                          ? draft.metadata.doctor_name
                          : ""
                      );
                      setPatientName(
                        typeof draft.metadata?.patient_name === "string"
                          ? draft.metadata.patient_name
                          : ""
                      );
                      setResumedDraft({ orderId: draft.id, version: draft.version });
                      setDraftDirty(false);
                    }}
                  >
                    {(draft.metadata?.held_label as string) || "Held Rx"} · ₹{draft.grand_total}
                  </Button>
                ))}
              </div>
            </div>
          ) : null}
        </section>

        {/* Right: Tabular Clinical Cart + Mandatory Schedule H Doctor/Patient + Totals */}
        <aside className="flex flex-col gap-3 rounded-xl border bg-card p-4 lg:col-span-5">
          <div className="flex items-center justify-between border-b pb-2.5">
            <div>
              <h2 className="flex items-center gap-1.5 text-base font-bold">
                <Stethoscope className="h-4 w-4 text-emerald-700" />
                Prescription &amp; Dispense Bill
              </h2>
              <p className="text-[11px] text-muted-foreground">
                FEFO auto-lot resolution · {store.seeded.primary_doc_type.replace(/_/g, " ")}
              </p>
            </div>
            {cartLines.length > 0 ? (
              <Button type="button" size="sm" variant="ghost" onClick={clearCart}>
                Clear
              </Button>
            ) : null}
          </div>

          <div
            data-testid="medical-rx-panel"
            className={`space-y-2.5 rounded-lg border p-3 ${
              rxValidationMissing
                ? "border-rose-400 bg-rose-50/70"
                : hasScheduledDrugs
                  ? "border-emerald-300 bg-emerald-50/40"
                  : "bg-muted/20"
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold">Doctor &amp; Patient Details</span>
              {hasScheduledDrugs ? (
                <Badge variant="destructive" className="text-[10px]">
                  Mandatory (Schedule Drug)
                </Badge>
              ) : (
                <Badge variant="outline" className="text-[10px]">
                  Optional (OTC)
                </Badge>
              )}
            </div>
            {rxValidationMissing && (
              <div
                data-testid="rx-required-banner"
                className="flex items-center gap-1.5 text-[11px] font-medium text-rose-800"
              >
                <FileWarning className="h-3.5 w-3.5 shrink-0" />
                Enter both Doctor Name and Patient Name for Schedule H/H1 billing.
              </div>
            )}
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div>
                <Label htmlFor="rx-doctor-name" className="text-[11px]">
                  Prescribing Doctor {hasScheduledDrugs ? "*" : ""}
                </Label>
                <Input
                  id="rx-doctor-name"
                  data-testid="rx-doctor-input"
                  placeholder="e.g. Dr. Deshpande"
                  value={doctorName}
                  onChange={(e) => setDoctorName(e.target.value)}
                  className="mt-1 h-8 text-xs bg-background"
                />
              </div>
              <div>
                <Label htmlFor="rx-patient-name" className="text-[11px]">
                  Patient Name {hasScheduledDrugs ? "*" : ""}
                </Label>
                <Input
                  id="rx-patient-name"
                  data-testid="rx-patient-input"
                  placeholder="e.g. Rohan Joshi"
                  value={patientName}
                  onChange={(e) => {
                    setPatientName(e.target.value);
                    setBuyerName(e.target.value);
                  }}
                  className="mt-1 h-8 text-xs bg-background"
                />
              </div>
              <div>
                <Label htmlFor="rx-patient-phone" className="text-[11px]">
                  Patient Phone (WhatsApp)
                </Label>
                <Input
                  id="rx-patient-phone"
                  placeholder="98xxxxxxxx"
                  value={patientPhone}
                  onChange={(e) => {
                    setPatientPhone(e.target.value);
                    setBuyerPhone(e.target.value);
                  }}
                  className="mt-1 h-8 text-xs bg-background"
                />
              </div>
              <div>
                <Label htmlFor="rx-pos-state" className="text-[11px]">
                  Place of Supply
                </Label>
                <select
                  id="rx-pos-state"
                  value={placeOfSupplyState}
                  onChange={(e) => setPlaceOfSupplyState(e.target.value)}
                  className="mt-1 h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                >
                  {INDIAN_STATES.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>

          <div className="flex-1 overflow-x-auto">
            {cartLines.length === 0 ? (
              <div className="flex h-40 flex-col items-center justify-center rounded-lg border border-dashed text-center text-xs text-muted-foreground">
                Search medicine by Brand or Salt (F2) to add strips or loose tablets.
              </div>
            ) : (
              <table className="w-full text-xs" data-testid="medical-cart-table">
                <thead>
                  <tr className="border-b text-left text-[11px] text-muted-foreground">
                    <th className="pb-1.5">Item &amp; Batch</th>
                    <th className="pb-1.5">Unit Split</th>
                    <th className="pb-1.5 text-center">Qty</th>
                    <th className="pb-1.5 text-right">Amt</th>
                    <th className="pb-1.5" />
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {cartLines.map((line, idx) => {
                    const calc = cartTotals.lines[idx];
                    const hasSplit =
                      unitSplittingEnabled && line.product.base_unit_id !== line.product.sale_unit_id;
                    const validLots = (batchesByProduct.get(line.product.id) ?? []).filter(
                      (b) => !b.is_expired && Number(b.qty_remaining_base) > 0
                    );

                    return (
                      <tr key={line.lineKey} className="align-top">
                        <td className="py-2 pr-2">
                          <div className="font-semibold">
                            {line.product.name}
                            {line.product.drug_schedule ? (
                              <span className="ml-1 rounded bg-rose-100 px-1 text-[9px] text-rose-800">
                                H
                              </span>
                            ) : null}
                          </div>
                          <div className="text-[10px] text-muted-foreground">
                            ₹{line.unitPrice ?? line.product.selling_price}/{line.unitCode} · GST{" "}
                            {Number(line.product.tax_rate_percent)}%
                          </div>
                          {validLots.length > 0 && (
                            <select
                              aria-label={`Batch for ${line.product.name}`}
                              value={line.batchId ?? ""}
                              onChange={(e) => selectLineBatch(line.lineKey, e.target.value)}
                              className="mt-1 h-6 max-w-[190px] rounded border border-input bg-background px-1 font-mono text-[10px]"
                            >
                              {validLots.map((b) => (
                                <option key={b.id} value={b.id}>
                                  {b.batch_number} · Exp {b.expiry_date ?? "N/A"} (
                                  {Number(b.qty_remaining_base)} {b.base_unit_code})
                                </option>
                              ))}
                            </select>
                          )}
                        </td>

                        <td className="py-2 pr-2">
                          {hasSplit ? (
                            <div className="flex flex-col gap-1">
                              <Button
                                type="button"
                                size="sm"
                                className="h-6 px-2 text-[10px]"
                                variant={
                                  line.saleUnitId === line.product.sale_unit_id
                                    ? "default"
                                    : "outline"
                                }
                                data-testid={`line-unit-sale-${line.product.sku ?? line.product.id}`}
                                onClick={() => toggleLineUnit(line.lineKey, "sale")}
                              >
                                {line.product.sale_unit_code}
                              </Button>
                              <Button
                                type="button"
                                size="sm"
                                className="h-6 px-2 text-[10px]"
                                variant={
                                  line.saleUnitId === line.product.base_unit_id
                                    ? "default"
                                    : "outline"
                                }
                                data-testid={`line-unit-base-${line.product.sku ?? line.product.id}`}
                                onClick={() => toggleLineUnit(line.lineKey, "base")}
                              >
                                {line.product.base_unit_code} (split)
                              </Button>
                            </div>
                          ) : (
                            <Badge variant="outline" className="text-[10px]">
                              {line.unitCode}
                            </Badge>
                          )}
                        </td>

                        <td className="py-2 pr-1">
                          <div className="flex items-center justify-center gap-1">
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              className="h-7 w-6 px-0"
                              onClick={() => stepLineQty(line.lineKey, "-1.0000")}
                            >
                              <Minus className="h-3 w-3" />
                            </Button>
                            <Input
                              aria-label={`Line qty ${line.product.name}`}
                              data-testid={`med-line-qty-${line.product.sku ?? line.product.id}`}
                              value={String(Number(line.qtySold))}
                              onChange={(e) => updateLineQty(line.lineKey, e.target.value)}
                              className="h-7 w-12 px-1 text-center font-mono text-xs"
                            />
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              className="h-7 w-6 px-0"
                              onClick={() => stepLineQty(line.lineKey, "1.0000")}
                            >
                              <Plus className="h-3 w-3" />
                            </Button>
                          </div>
                        </td>

                        <td className="py-2 text-right font-mono font-semibold">
                          ₹{calc?.line_total ?? "0.00"}
                        </td>

                        <td className="py-2 pl-1 text-right">
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            className="h-6 w-6 px-0"
                            onClick={() =>
                              setCartLines((prev) => prev.filter((r) => r.lineKey !== line.lineKey))
                            }
                          >
                            <Trash2 className="h-3.5 w-3.5 text-muted-foreground" />
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>

          <div className="space-y-1.5 border-t pt-3 text-xs">
            <div className="flex justify-between text-muted-foreground">
              <span>Taxable Value</span>
              <span className="font-mono">₹{cartTotals.subtotal_taxable}</span>
            </div>
            <div className="flex justify-between text-muted-foreground">
              <span>GST (CGST + SGST / IGST)</span>
              <span className="font-mono">₹{cartTotals.tax_total}</span>
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-muted-foreground">Bill Discount (₹)</span>
              <Input
                value={billDiscount}
                onChange={(e) => setBillDiscount(e.target.value)}
                className="h-7 w-24 text-right font-mono text-xs"
              />
            </div>
            <label className="flex items-center justify-between text-[11px] text-muted-foreground">
              <span>Allow negative stock</span>
              <input
                type="checkbox"
                checked={allowNegativeStock}
                onChange={(e) => setAllowNegativeStock(e.target.checked)}
              />
            </label>
            <div className="flex justify-between border-t pt-2 text-base font-bold">
              <span>Grand Total</span>
              <span className="font-mono" data-testid="medical-grand-total">
                {money(cartTotals.grand_total)}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={cartLines.length === 0 || holdingDraft}
              onClick={() => void holdCurrentCart()}
            >
              Hold Rx (F4)
            </Button>
            <Button
              type="button"
              variant="pay"
              disabled={cartLines.length === 0}
              data-testid="medical-pay-btn"
              onClick={openCheckoutDialog}
            >
              <ReceiptIndianRupee className="mr-1.5 h-4 w-4" />
              Pay &amp; Print Rx (F9)
            </Button>
          </div>
          <div className="text-right">
            <Link href="/purchases" className="text-[11px] text-emerald-700 hover:underline">
              Stock in batches &amp; expiry dates →
            </Link>
          </div>
        </aside>
      </div>

      <SplitPaymentDialog
        key={`${cartTotals.grand_total}-${cartLines.length}-${paymentDialogOpen ? "open" : "closed"}`}
        open={paymentDialogOpen}
        onClose={() => setPaymentDialogOpen(false)}
        onQueuedOffline={(res) => {
          if (res.negativeStockAlerts.length > 0) {
            setNegativeAlerts(res.negativeStockAlerts);
          }
          void refreshLocalOfflineMeta();
        }}
        onCompleted={() => {
          setPaymentDialogOpen(false);
          clearCart();
          void reloadData();
          void refreshLocalOfflineMeta();
          setTimeout(() => searchInputRef.current?.focus(), 60);
        }}
        store={store}
        conversions={conversions}
        lines={cartLines}
        totals={cartTotals}
        billDiscount={billDiscount}
        customerId={selectedCustomerId}
        customers={customers}
        onCustomerSelected={(cust) => {
          setSelectedCustomerId(cust?.id ?? null);
          if (cust) {
            setBuyerName(cust.name);
            if (!patientName.trim()) setPatientName(cust.name);
            setBuyerPhone(cust.phone ?? "");
            setBuyerGstin(cust.gstin ?? "");
          }
        }}
        onCustomerCreated={(cust) => {
          setCustomers((prev) => [cust, ...prev]);
          setSelectedCustomerId(cust.id);
          setBuyerName(cust.name);
          if (!patientName.trim()) setPatientName(cust.name);
          setBuyerPhone(cust.phone ?? "");
          setBuyerGstin(cust.gstin ?? "");
        }}
        buyerName={buyerName || patientName}
        buyerPhone={buyerPhone || patientPhone}
        buyerGstin={buyerGstin}
        placeOfSupplyState={placeOfSupplyState}
        allowNegativeStock={allowNegativeStock}
        udhaarEnabled={store.config.modules.udhaar_credit}
        receiptFormat={store.config.billing.receipt_format}
        resumedDraft={resumedDraft}
        draftDirty={draftDirty}
        extraMetadata={{
          doctor_name: doctorName.trim() || undefined,
          patient_name: (patientName || buyerName).trim() || undefined,
        }}
      />
    </>
  );
}
