"use client";

import {
  AlertTriangle,
  Barcode,
  Minus,
  PauseCircle,
  Play,
  Plus,
  ReceiptIndianRupee,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  UploadCloud,
  UserPlus,
  WifiOff,
  X,
} from "lucide-react";
import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { INDIAN_STATES, apiFetch } from "@/core/auth/client";
import { CategoryOut, ProductOut, TaxSlabOut, UnitConversionOut } from "@/core/catalog/types";
import { formatInrDisplay, formatPaise, formatScaled, parsePaise, parseScaled } from "@/core/money/gst";
import { LayoutProps } from "@/core/module-registry/types";
import {
  cacheCatalogSnapshot,
  cacheCustomersSnapshot,
  ensureLeasedInvoiceBlock,
  getRemainingLeasedCount,
  loadCachedCatalogSnapshot,
  loadCachedCustomersSnapshot,
} from "@/core/offline/offline-cache";
import { CustomerOut } from "@/core/parties/types";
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
} from "@/core/pos/cart";
import { WeightPill, getWeightPillsForProduct } from "@/core/pos/weights";
import { NumpadPanel, NumpadTargetMode } from "@/modules/layouts/numpad-panel";
import { SplitPaymentDialog } from "@/modules/layouts/split-payment-dialog";
import { CustomerPicker } from "@/modules/parties/customer-picker";

async function fetchCounterData() {
  const [products, categories, conversions, balances, drafts, taxSlabs, customers] =
    await Promise.all([
      apiFetch<ProductOut[]>("/api/v1/catalog/products"),
      apiFetch<CategoryOut[]>("/api/v1/catalog/categories"),
      apiFetch<UnitConversionOut[]>("/api/v1/catalog/unit-conversions"),
      apiFetch<StockBalanceRecord[]>("/api/v1/inventory/balances"),
      apiFetch<ApiOrderOut[]>("/api/v1/orders?status=draft&limit=10"),
      apiFetch<TaxSlabOut[]>("/api/v1/catalog/tax-slabs"),
      apiFetch<CustomerOut[]>("/api/v1/customers"),
    ]);
  return { products, categories, conversions, balances, drafts, taxSlabs, customers };
}

export function CounterGridLayout({ store }: LayoutProps) {
  const searchInputRef = useRef<HTMLInputElement>(null);

  const [products, setProducts] = useState<ProductOut[]>([]);
  const [categories, setCategories] = useState<CategoryOut[]>([]);
  const [conversions, setConversions] = useState<UnitConversionOut[]>([]);
  const [balances, setBalances] = useState<StockBalanceRecord[]>([]);
  const [heldOrders, setHeldOrders] = useState<ApiOrderOut[]>([]);
  const [customers, setCustomers] = useState<CustomerOut[]>([]);

  const [loadingData, setLoadingData] = useState(true);
  const [dataError, setDataError] = useState<string | null>(null);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);
  const [seedingDemo, setSeedingDemo] = useState(false);

  const [activeCategory, setActiveCategory] = useState<string>("all");
  const [search, setSearch] = useState("");

  const [cartLines, setCartLines] = useState<CartLineItem[]>([]);
  const [selectedLineKey, setSelectedLineKey] = useState<string | null>(null);
  const [billDiscount, setBillDiscount] = useState("0.00");
  const [showBuyerFields, setShowBuyerFields] = useState(false);
  const [selectedCustomerId, setSelectedCustomerId] = useState<string | null>(null);
  const [buyerName, setBuyerName] = useState("");
  const [buyerPhone, setBuyerPhone] = useState("");
  const [buyerGstin, setBuyerGstin] = useState("");
  const [placeOfSupplyState, setPlaceOfSupplyState] = useState(store.state_code);
  const [allowNegativeStock, setAllowNegativeStock] = useState(
    Boolean(store.config.billing.allow_negative_stock)
  );

  const [resumedDraft, setResumedDraft] = useState<{ orderId: string; version: number } | null>(
    null
  );
  const [draftDirty, setDraftDirty] = useState(false);
  const [holdingDraft, setHoldingDraft] = useState(false);

  const [numpadMode, setNumpadMode] = useState<NumpadTargetMode>("qty");
  const [numpadBuffer, setNumpadBuffer] = useState("");
  const [paymentDialogOpen, setPaymentDialogOpen] = useState(false);

  const [isOnline, setIsOnline] = useState(() =>
    typeof navigator === "undefined" ? true : navigator.onLine
  );
  const [outboxStatus, setOutboxStatus] = useState<OutboxStatusSummary>({
    pendingCount: 0,
    failedCount: 0,
    oldestPendingAt: null,
    staleOver24h: false,
  });
  const [leasedBlockInfo, setLeasedBlockInfo] = useState<{
    remaining: number;
    seriesCode: string | null;
  }>({ remaining: 0, seriesCode: null });
  const [syncingOutbox, setSyncingOutbox] = useState(false);
  const [negativeAlerts, setNegativeAlerts] = useState<NegativeStockAlert[]>([]);
  const [taxDriftNumbers, setTaxDriftNumbers] = useState<string[]>([]);

  const refreshLocalOfflineMeta = useCallback(async () => {
    const [outbox, leased] = await Promise.all([
      getOutboxStatus(store.store_id),
      getRemainingLeasedCount(store.store_id, store.seeded.primary_doc_type),
    ]);
    setOutboxStatus(outbox);
    setLeasedBlockInfo(leased);
    return { outbox, leased };
  }, [store.store_id, store.seeded.primary_doc_type]);

  const reloadData = useCallback(async () => {
    setDataError(null);

    const applyOfflineCatalog = async (fallbackErr?: unknown) => {
      const [cached, cachedCusts] = await Promise.all([
        loadCachedCatalogSnapshot(store.store_id),
        loadCachedCustomersSnapshot(store.store_id),
      ]);
      if (cached && cached.products.length > 0) {
        setProducts(cached.products);
        setCategories(cached.categories);
        setConversions(cached.unitConversions);
        setBalances(cached.balances);
        setCustomers(cachedCusts);
        await refreshLocalOfflineMeta();
        return true;
      }
      if (fallbackErr) {
        setDataError(
          fallbackErr instanceof Error ? fallbackErr.message : "Failed to load counter catalog."
        );
      }
      return false;
    };

    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      await applyOfflineCatalog();
      setLoadingData(false);
      return;
    }

    try {
      const data = await fetchCounterData();
      setProducts(data.products);
      setCategories(data.categories);
      setConversions(data.conversions);
      setBalances(data.balances);
      setHeldOrders(data.drafts);
      setCustomers(data.customers);

      await Promise.all([
        cacheCatalogSnapshot({
          storeId: store.store_id,
          products: data.products,
          categories: data.categories,
          unitConversions: data.conversions,
          balances: data.balances,
          taxSlabs: data.taxSlabs,
        }),
        cacheCustomersSnapshot(store.store_id, data.customers),
      ]);
      await ensureLeasedInvoiceBlock(store).catch(() => {});
      await refreshLocalOfflineMeta();
    } catch (err) {
      if (isOfflineNetworkFailure(err)) {
        await applyOfflineCatalog(err);
      } else {
        setDataError(err instanceof Error ? err.message : "Failed to load counter catalog.");
      }
    } finally {
      setLoadingData(false);
    }
  }, [refreshLocalOfflineMeta, store]);

  const runOutboxSync = useCallback(async () => {
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      await refreshLocalOfflineMeta();
      return;
    }
    setSyncingOutbox(true);
    try {
      const summary = await flushOfflineOutbox(store);
      await refreshLocalOfflineMeta();
      if (summary.syncedCount > 0) {
        setStatusBanner(
          `Synced ${summary.syncedCount} offline bill(s)${
            summary.replayedCount > 0 ? ` (${summary.replayedCount} replayed)` : ""
          }.`
        );
        if (summary.negativeStockAlerts.length > 0) {
          setNegativeAlerts(summary.negativeStockAlerts);
        }
        if (summary.taxDriftNumbers.length > 0) {
          setTaxDriftNumbers(summary.taxDriftNumbers);
        }
        await reloadData();
      }
    } catch (err) {
      await refreshLocalOfflineMeta();
      if (!isOfflineNetworkFailure(err)) {
        setDataError(err instanceof Error ? err.message : "Offline sync failed.");
      }
    } finally {
      setSyncingOutbox(false);
    }
  }, [refreshLocalOfflineMeta, reloadData, store]);

  useEffect(() => {
    let active = true;
    const init = async () => {
      await reloadData();
      if (!active) return;
      const meta = await refreshLocalOfflineMeta();
      if (!active) return;
      if (
        (typeof navigator === "undefined" || navigator.onLine) &&
        meta.outbox.pendingCount > 0
      ) {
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

  const productById = useMemo(() => {
    const map = new Map<string, ProductOut>();
    for (const p of products) map.set(p.id, p);
    return map;
  }, [products]);

  const unitSplittingEnabled = store.config.modules.unit_splitting;
  const quickTokens = useMemo(
    () => store.config.ui.quick_buttons.map((q) => q.toLowerCase().replace(/_/g, " ")),
    [store.config.ui.quick_buttons]
  );

  const filteredProducts = useMemo(() => {
    const term = search.trim().toLowerCase();
    return products.filter((p) => {
      if (!p.is_active) return false;
      if (activeCategory === "quick") {
        const hay = `${p.name} ${p.sku ?? ""}`.toLowerCase();
        if (!quickTokens.some((tok) => hay.includes(tok))) return false;
      } else if (activeCategory !== "all" && p.category_id !== activeCategory) {
        return false;
      }
      if (!term) return true;
      return (
        p.name.toLowerCase().includes(term) ||
        (p.sku ?? "").toLowerCase().includes(term) ||
        (p.barcode ?? "").toLowerCase().includes(term) ||
        (p.hsn_sac_code ?? "").toLowerCase().includes(term)
      );
    });
  }, [products, activeCategory, quickTokens, search]);

  const addProductToCart = useCallback(
    (product: ProductOut, opts?: { qtySold?: string; pill?: WeightPill }) => {
      const qtyToAdd = opts?.pill?.qtySold ?? opts?.qtySold ?? "1.0000";
      const saleUnitId = opts?.pill?.saleUnitId ?? product.sale_unit_id;
      const lineKey = `${product.id}:${saleUnitId}`;

      if (resumedDraft) setDraftDirty(true);

      setCartLines((prev) => {
        const idx = prev.findIndex((row) => row.lineKey === lineKey);
        if (idx >= 0) {
          const updated = [...prev];
          updated[idx] = {
            ...updated[idx],
            qtySold: addScaledQty4(updated[idx].qtySold, qtyToAdd),
          };
          return updated;
        }
        return [
          ...prev,
          {
            lineKey,
            product,
            saleUnitId,
            unitCode: product.sale_unit_code,
            qtySold: qtyToAdd,
            lineDiscount: "0.00",
          },
        ];
      });
      setSelectedLineKey(lineKey);
      setNumpadBuffer("");
      setStatusBanner(
        opts?.pill
          ? `Added ${product.name} (${opts.pill.label})`
          : `Added ${product.name}`
      );
    },
    [resumedDraft]
  );

  function updateLineQty(lineKey: string, nextQty: string) {
    if (resumedDraft) setDraftDirty(true);
    try {
      const trimmed = nextQty.trim();
      if (!trimmed) return;
      const normalized = Number(trimmed);
      if (!Number.isFinite(normalized) || normalized <= 0) {
        removeCartLine(lineKey);
        return;
      }
    } catch {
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

  function removeCartLine(lineKey: string) {
    if (resumedDraft) setDraftDirty(true);
    setCartLines((prev) => prev.filter((row) => row.lineKey !== lineKey));
    if (selectedLineKey === lineKey) {
      setSelectedLineKey(null);
      setNumpadBuffer("");
    }
  }

  const clearCart = useCallback(() => {
    setCartLines([]);
    setSelectedLineKey(null);
    setBillDiscount("0.00");
    setSelectedCustomerId(null);
    setBuyerName("");
    setBuyerPhone("");
    setBuyerGstin("");
    setPlaceOfSupplyState(store.state_code);
    setResumedDraft(null);
    setDraftDirty(false);
    setNumpadBuffer("");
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

  const holdCurrentCart = useCallback(async () => {
    if (cartLines.length === 0 || holdingDraft) return;
    setHoldingDraft(true);
    setStatusBanner(null);
    try {
      const label =
        buyerName.trim() ||
        `Hold ${new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}`;

      if (resumedDraft && !draftDirty) {
        setStatusBanner("Bill already held in draft queue.");
        clearCart();
        return;
      }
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
            buyer_name: buyerName.trim() || null,
            buyer_phone: buyerPhone.trim() || null,
            buyer_gstin: buyerGstin.trim().toUpperCase() || null,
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
            line_discount: line.lineDiscount || "0.00",
          }),
        });
        ver = updated.version;
      }
      clearCart();
      await reloadData();
      setStatusBanner(`Held bill "${label}" in draft queue (F4).`);
    } catch (err) {
      setDataError(err instanceof Error ? err.message : "Could not hold bill.");
    } finally {
      setHoldingDraft(false);
    }
  }, [
    cartLines,
    holdingDraft,
    selectedCustomerId,
    buyerName,
    buyerPhone,
    buyerGstin,
    billDiscount,
    placeOfSupplyState,
    resumedDraft,
    draftDirty,
    clearCart,
    reloadData,
  ]);

  function resumeHeldOrder(draft: ApiOrderOut) {
    const reconstructed: CartLineItem[] = [];
    for (const ln of draft.lines) {
      const prod = productById.get(ln.product_id);
      if (!prod) continue;
      reconstructed.push({
        lineKey: `${prod.id}:${ln.sale_unit_id}`,
        product: prod,
        saleUnitId: ln.sale_unit_id,
        unitCode: ln.unit_code,
        qtySold: ln.qty_sold,
        lineDiscount: ln.line_discount,
      });
    }
    setCartLines(reconstructed);
    setBillDiscount(draft.bill_discount || "0.00");
    setBuyerName(typeof draft.metadata?.buyer_name === "string" ? draft.metadata.buyer_name : "");
    setBuyerPhone(typeof draft.metadata?.buyer_phone === "string" ? draft.metadata.buyer_phone : "");
    setResumedDraft({ orderId: draft.id, version: draft.version });
    setDraftDirty(false);
    setSelectedLineKey(reconstructed[0]?.lineKey ?? null);
    setStatusBanner(`Resumed held bill (${reconstructed.length} lines).`);
  }

  async function discardHeldOrder(draft: ApiOrderOut) {
    await apiFetch(`/api/v1/orders/${draft.id}/discard`, { method: "POST" });
    if (resumedDraft?.orderId === draft.id) {
      clearCart();
    }
    await reloadData();
  }

  // Global keyboard shortcuts: F2 search/barcode, F4 hold, F9 pay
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
          setPaymentDialogOpen(true);
        }
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [holdCurrentCart, cartLines.length, paymentDialogOpen]);

  function handleSearchSubmit(ev: FormEvent) {
    ev.preventDefault();
    const matched = findBarcodeMatch(products, search);
    if (matched) {
      addProductToCart(matched);
      setSearch("");
      return;
    }
    if (filteredProducts.length === 1) {
      addProductToCart(filteredProducts[0]);
      setSearch("");
    }
  }

  async function seedStarterKirana() {
    setSeedingDemo(true);
    setDataError(null);
    try {
      await apiFetch("/api/v1/catalog/seed-demo", {
        method: "POST",
        body: JSON.stringify({ preset: "kirana" }),
      });
      await reloadData();
      setStatusBanner("Seeded 20 realistic Kirana items with unit conversions.");
    } catch (err) {
      setDataError(err instanceof Error ? err.message : "Failed to load demo catalog.");
    } finally {
      setSeedingDemo(false);
    }
  }

  function applyNumpadBuffer() {
    if (!selectedLineKey || !numpadBuffer) return;
    if (numpadMode === "qty") {
      try {
        const qtyScaled = parseScaled(numpadBuffer, 4);
        if (qtyScaled > 0n) {
          updateLineQty(selectedLineKey, formatScaled(qtyScaled, 4));
        }
      } catch {
        return;
      }
    } else {
      try {
        const discPaise = parsePaise(numpadBuffer);
        const formatted = formatPaise(discPaise < 0n ? 0n : discPaise);
        if (resumedDraft) setDraftDirty(true);
        setCartLines((prev) =>
          prev.map((row) =>
            row.lineKey === selectedLineKey ? { ...row, lineDiscount: formatted } : row
          )
        );
      } catch {
        return;
      }
    }
    setNumpadBuffer("");
  }

  const selectedCartLine = cartLines.find((row) => row.lineKey === selectedLineKey) ?? null;

  return (
    <>
      <div className="no-print grid min-h-[calc(100vh-56px)] grid-cols-1 gap-4 p-4 lg:grid-cols-12">
        {/* Left/Center: Barcode search, category tabs, item tiles */}
        <section className="flex flex-col gap-3 lg:col-span-7 xl:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <form onSubmit={handleSearchSubmit} className="relative flex-1 min-w-[240px]">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
              <Input
                ref={searchInputRef}
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Scan barcode, enter SKU, or search item (F2)..."
                className="h-10 pl-9 pr-24 font-medium"
                aria-label="Barcode or item search"
              />
              <span className="pointer-events-none absolute right-2.5 top-2.5 flex items-center gap-1 text-[11px] text-muted-foreground">
                <Barcode className="h-3.5 w-3.5" />
                Enter
              </span>
            </form>

            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void reloadData()}
              className="h-10"
            >
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
              Sync Catalog
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
            <Badge variant="outline" className="font-mono">F2 Scan/Search</Badge>
            <Badge variant="outline" className="font-mono">F4 Hold Bill</Badge>
            <Badge variant="outline" className="font-mono">F9 Pay &amp; Print</Badge>
            {!isOnline ? (
              <Badge
                data-testid="offline-mode-badge"
                variant="outline"
                className="border-amber-500 bg-amber-50 text-amber-800"
              >
                <WifiOff className="mr-1 h-3 w-3" />
                Offline Mode
              </Badge>
            ) : null}
            {leasedBlockInfo.seriesCode ? (
              <Badge data-testid="leased-series-badge" variant="outline" className="font-mono">
                Series {leasedBlockInfo.seriesCode}: {leasedBlockInfo.remaining} left
              </Badge>
            ) : null}
            {statusBanner ? (
              <span className="ml-2 rounded bg-emerald-500/15 px-2 py-0.5 font-medium text-emerald-700">
                {statusBanner}
              </span>
            ) : null}
          </div>

          {outboxStatus.pendingCount > 0 || outboxStatus.failedCount > 0 ? (
            <div
              data-testid="sync-pending-banner"
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/40 bg-amber-50 px-3 py-2 text-xs text-amber-950"
            >
              <div className="flex flex-wrap items-center gap-2">
                <UploadCloud className="h-4 w-4 text-amber-700" />
                <span className="font-semibold">
                  Sync Pending ({outboxStatus.pendingCount} offline bill
                  {outboxStatus.pendingCount === 1 ? "" : "s"})
                </span>
                {outboxStatus.staleOver24h ? (
                  <Badge variant="outline" className="border-red-500 bg-red-50 text-red-700">
                    Pending &gt;24h — reconnect soon
                  </Badge>
                ) : null}
                {outboxStatus.failedCount > 0 ? (
                  <span className="text-red-700">
                    ({outboxStatus.failedCount} failed — check store state)
                  </span>
                ) : null}
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!isOnline || syncingOutbox}
                onClick={() => void runOutboxSync()}
                className="h-7 bg-white"
              >
                {syncingOutbox ? "Syncing..." : "Sync Now"}
              </Button>
            </div>
          ) : null}

          {negativeAlerts.length > 0 ? (
            <div
              data-testid="negative-stock-banner"
              className="flex items-start justify-between gap-2 rounded-lg border border-red-400/50 bg-red-50 px-3 py-2 text-xs text-red-900"
            >
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
                <div>
                  <span className="font-semibold">NEGATIVE_STOCK Alert: </span>
                  {negativeAlerts
                    .map((a) => `${a.product_name} (${a.qty_on_hand_base})`)
                    .join(", ")}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setNegativeAlerts([])}
                className="text-red-700 hover:text-red-950"
                aria-label="Dismiss negative stock alert"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : null}

          {taxDriftNumbers.length > 0 ? (
            <div
              data-testid="tax-drift-banner"
              className="flex items-start justify-between gap-2 rounded-lg border border-amber-400 bg-amber-50 px-3 py-2 text-xs text-amber-950"
            >
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <div>
                  <span className="font-semibold">TAX_DRIFT Flagged: </span>
                  Rate/price changed between offline print &amp; sync on{" "}
                  {taxDriftNumbers.join(", ")}. Customer-printed totals preserved.
                </div>
              </div>
              <button
                type="button"
                onClick={() => setTaxDriftNumbers([])}
                className="text-amber-700 hover:text-amber-950"
                aria-label="Dismiss tax drift alert"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : null}

          {heldOrders.length > 0 ? (
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs">
              <span className="font-semibold text-amber-800">
                Held Bills ({heldOrders.length}):
              </span>
              {heldOrders.map((draft) => {
                const label =
                  typeof draft.metadata?.held_label === "string"
                    ? draft.metadata.held_label
                    : `Draft ₹${draft.grand_total}`;
                return (
                  <div
                    key={draft.id}
                    className="flex items-center gap-1 rounded border bg-background px-2 py-1"
                  >
                    <button
                      type="button"
                      onClick={() => resumeHeldOrder(draft)}
                      className="flex items-center gap-1 font-medium hover:text-primary"
                    >
                      <Play className="h-3 w-3" />
                      {label} (₹{draft.grand_total})
                    </button>
                    <button
                      type="button"
                      onClick={() => void discardHeldOrder(draft)}
                      aria-label={`Discard ${label}`}
                      className="ml-1 text-muted-foreground hover:text-destructive"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                );
              })}
            </div>
          ) : null}

          <div className="flex flex-wrap gap-1.5">
            <Button
              type="button"
              size="sm"
              variant={activeCategory === "all" ? "default" : "outline"}
              onClick={() => setActiveCategory("all")}
            >
              All ({products.filter((p) => p.is_active).length})
            </Button>
            {quickTokens.length > 0 ? (
              <Button
                type="button"
                size="sm"
                variant={activeCategory === "quick" ? "default" : "outline"}
                onClick={() => setActiveCategory("quick")}
              >
                Quick Picks
              </Button>
            ) : null}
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

          {dataError ? (
            <div className="rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
              {dataError}
            </div>
          ) : null}

          {loadingData ? (
            <div className="flex h-64 items-center justify-center rounded-lg border text-sm text-muted-foreground">
              Loading store items...
            </div>
          ) : products.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-dashed p-10 text-center">
              <p className="text-sm text-muted-foreground">
                This store catalog has no products yet.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button type="button" disabled={seedingDemo} onClick={() => void seedStarterKirana()}>
                  <Sparkles className="mr-1.5 h-4 w-4" />
                  {seedingDemo ? "Loading Demo Items..." : "Load 20 Starter Kirana Items"}
                </Button>
                <Button type="button" variant="outline" nativeButton={false} render={<Link href="/catalog" />}>
                  Add Products Manually
                </Button>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 xl:grid-cols-4">
              {filteredProducts.map((prod) => {
                const bal = balanceByProduct.get(prod.id);
                const qtyAvail = bal ? Number(bal.qty_on_hand_base) : 0;
                const weightPills = unitSplittingEnabled
                  ? getWeightPillsForProduct(prod, conversions)
                  : [];

                return (
                  <div
                    key={prod.id}
                    onClick={() => addProductToCart(prod)}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        addProductToCart(prod);
                      }
                    }}
                    className="flex cursor-pointer flex-col justify-between rounded-lg border bg-card p-3 text-left transition hover:border-primary hover:shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-1">
                        <span className="line-clamp-2 text-sm font-semibold leading-tight">
                          {prod.name}
                        </span>
                        <Badge variant="outline" className="shrink-0 text-[10px]">
                          {Number(prod.tax_rate_percent)}%
                        </Badge>
                      </div>
                      <div className="mt-1 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                        <span>{prod.sku ?? "NO-SKU"}</span>
                        {prod.track_inventory ? (
                          <span
                            className={
                              qtyAvail <= 0
                                ? "font-semibold text-destructive"
                                : bal?.is_low_stock
                                  ? "font-medium text-amber-600"
                                  : ""
                            }
                          >
                            · Stock: {bal ? Number(bal.qty_on_hand_base) : 0} {prod.base_unit_code}
                          </span>
                        ) : null}
                      </div>
                    </div>

                    <div className="mt-3 space-y-2">
                      <div className="flex items-baseline justify-between">
                        <span className="font-mono text-base font-bold">
                          ₹{prod.selling_price}
                        </span>
                        <span className="text-[11px] text-muted-foreground">
                          / {prod.sale_unit_code}
                        </span>
                      </div>

                      {weightPills.length > 0 ? (
                        <div className="flex flex-wrap gap-1 pt-0.5">
                          {weightPills.map((pill) => (
                            <button
                              key={pill.label}
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                addProductToCart(prod, { pill });
                              }}
                              className="rounded border bg-secondary px-1.5 py-0.5 text-[10px] font-semibold text-secondary-foreground hover:bg-primary hover:text-primary-foreground"
                            >
                              {pill.label}
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* Right Sidebar: Live Cart + Money Preview + Touch Numpad */}
        <aside className="flex flex-col gap-3 rounded-xl border bg-card p-3.5 shadow-xs lg:col-span-5 xl:col-span-4">
          <div className="flex items-center justify-between border-b pb-2.5">
            <div>
              <h2 className="text-sm font-bold uppercase tracking-wide">
                Active Cart ({cartLines.length})
              </h2>
              {resumedDraft ? (
                <p className="text-[11px] font-medium text-amber-600">
                  Resumed Draft {draftDirty ? "(Modified)" : "(Synced)"}
                </p>
              ) : null}
            </div>
            <div className="flex items-center gap-1.5">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={cartLines.length === 0 || holdingDraft}
                onClick={() => void holdCurrentCart()}
                title="Hold Bill (F4)"
              >
                <PauseCircle className="mr-1 h-3.5 w-3.5" />
                Hold
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={cartLines.length === 0}
                onClick={clearCart}
              >
                Clear
              </Button>
            </div>
          </div>

          <div className="flex-1 space-y-2 overflow-y-auto pr-0.5 max-h-[340px]">
            {cartLines.length === 0 ? (
              <div className="flex h-36 items-center justify-center rounded-lg border border-dashed text-center text-xs text-muted-foreground">
                Tap items, choose a weight pill, or scan a barcode (F2) to start billing.
              </div>
            ) : (
              cartLines.map((line, idx) => {
                const calcLine = cartTotals.lines[idx];
                const isSelected = selectedLineKey === line.lineKey;
                return (
                  <div
                    key={line.lineKey}
                    onClick={() => {
                      setSelectedLineKey(line.lineKey);
                      setNumpadBuffer("");
                    }}
                    className={`cursor-pointer rounded-lg border p-2.5 transition ${
                      isSelected ? "border-primary bg-primary/5" : "bg-background hover:bg-muted/30"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-sm font-semibold">{line.product.name}</div>
                        <div className="text-[11px] text-muted-foreground">
                          ₹{line.product.selling_price}/{line.unitCode} · GST{" "}
                          {Number(line.product.tax_rate_percent)}%
                          {Number(line.lineDiscount) > 0
                            ? ` · Disc ₹${line.lineDiscount}`
                            : ""}
                        </div>
                      </div>
                      <div className="text-right font-mono text-sm font-bold">
                        ₹{calcLine?.line_total ?? "0.00"}
                      </div>
                    </div>

                    <div className="mt-2 flex items-center justify-between gap-2">
                      <div
                        className="flex items-center gap-1"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          className="h-7 w-7 p-0"
                          onClick={() => stepLineQty(line.lineKey, "-1.0000")}
                          aria-label="Decrease quantity"
                        >
                          <Minus className="h-3 w-3" />
                        </Button>
                        <Input
                          type="text"
                          value={line.qtySold}
                          onChange={(e) => updateLineQty(line.lineKey, e.target.value)}
                          className="h-7 w-20 text-center font-mono text-xs"
                          aria-label={`Quantity for ${line.product.name}`}
                        />
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          className="h-7 w-7 p-0"
                          onClick={() => stepLineQty(line.lineKey, "1.0000")}
                          aria-label="Increase quantity"
                        >
                          <Plus className="h-3 w-3" />
                        </Button>
                        <span className="ml-1 text-[11px] text-muted-foreground">
                          {line.unitCode}
                        </span>
                      </div>

                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        className="h-7 w-7 p-0 text-muted-foreground hover:text-destructive"
                        onClick={(e) => {
                          e.stopPropagation();
                          removeCartLine(line.lineKey);
                        }}
                        aria-label={`Remove ${line.product.name}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                );
              })
            )}
          </div>

          {/* Buyer & Billing Adjustments */}
          <div className="space-y-2 border-t pt-2.5 text-xs">
            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => setShowBuyerFields((v) => !v)}
                className="flex items-center gap-1 font-medium text-primary hover:underline"
              >
                <UserPlus className="h-3.5 w-3.5" />
                {showBuyerFields ? "Hide Customer / GSTIN" : "Customer / B2B GSTIN"}
              </button>
              <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                <input
                  type="checkbox"
                  checked={allowNegativeStock}
                  onChange={(e) => setAllowNegativeStock(e.target.checked)}
                />
                Allow negative stock
              </label>
            </div>

            {showBuyerFields ? (
              <div className="space-y-2 rounded-md border bg-muted/20 p-2">
                <CustomerPicker
                  compact
                  customers={customers}
                  selectedCustomerId={selectedCustomerId}
                  onSelectCustomer={(cust) => {
                    setSelectedCustomerId(cust?.id ?? null);
                    if (cust) {
                      setBuyerName(cust.name);
                      setBuyerPhone(cust.phone ?? "");
                      setBuyerGstin(cust.gstin ?? "");
                    }
                  }}
                  onCustomerCreated={(cust) => {
                    setCustomers((prev) => [cust, ...prev]);
                    setSelectedCustomerId(cust.id);
                    setBuyerName(cust.name);
                    setBuyerPhone(cust.phone ?? "");
                    setBuyerGstin(cust.gstin ?? "");
                  }}
                />
                <div className="grid grid-cols-2 gap-1.5">
                  <Input
                    value={buyerName}
                    onChange={(e) => setBuyerName(e.target.value)}
                    placeholder="Buyer Name"
                    className="h-8 text-xs"
                  />
                  <Input
                    value={buyerPhone}
                    onChange={(e) => setBuyerPhone(e.target.value)}
                    placeholder="Mobile (WhatsApp)"
                    className="h-8 text-xs"
                  />
                  <Input
                    value={buyerGstin}
                    onChange={(e) => setBuyerGstin(e.target.value)}
                    placeholder="Buyer GSTIN (optional)"
                    className="h-8 text-xs uppercase"
                  />
                  <select
                    aria-label="Place of supply state"
                    value={placeOfSupplyState}
                    onChange={(e) => setPlaceOfSupplyState(e.target.value)}
                    className="h-8 rounded-md border border-input bg-background px-2 text-xs"
                  >
                    {INDIAN_STATES.map((st) => (
                      <option key={st.code} value={st.code}>
                        {st.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            ) : null}

            <div className="flex items-center justify-between">
              <span className="text-muted-foreground">Bill Discount (₹)</span>
              <Input
                type="text"
                inputMode="decimal"
                value={billDiscount}
                onChange={(e) => setBillDiscount(e.target.value)}
                className="h-7 w-24 text-right font-mono text-xs"
                aria-label="Bill discount"
              />
            </div>
          </div>

          {/* Exact BigInt Paise Totals Breakdown */}
          <div className="space-y-1 rounded-lg border bg-muted/30 p-3 text-xs">
            <div className="flex justify-between text-muted-foreground">
              <span>Taxable Subtotal</span>
              <span className="font-mono">₹{cartTotals.subtotal_taxable}</span>
            </div>
            {placeOfSupplyState !== store.state_code ? (
              <div className="flex justify-between text-muted-foreground">
                <span>IGST</span>
                <span className="font-mono">₹{cartTotals.igst_total}</span>
              </div>
            ) : (
              <>
                <div className="flex justify-between text-muted-foreground">
                  <span>CGST + SGST</span>
                  <span className="font-mono">
                    ₹{cartTotals.cgst_total} + ₹{cartTotals.sgst_total}
                  </span>
                </div>
              </>
            )}
            {Number(cartTotals.round_off) !== 0 ? (
              <div className="flex justify-between text-muted-foreground">
                <span>Round Off</span>
                <span className="font-mono">₹{cartTotals.round_off}</span>
              </div>
            ) : null}
            <div className="flex items-baseline justify-between border-t pt-1.5 text-base font-bold">
              <span>Grand Total</span>
              <span className="font-mono">{formatInrDisplay(cartTotals.grand_total_paise)}</span>
            </div>
          </div>

          <Button
            type="button"
            variant="pay"
            size="lg"
            disabled={cartLines.length === 0}
            onClick={() => setPaymentDialogOpen(true)}
            className="h-11 w-full text-sm font-bold"
          >
            <ReceiptIndianRupee className="mr-2 h-4 w-4" />
            Pay &amp; Generate Bill (F9)
          </Button>

          <NumpadPanel
            mode={numpadMode}
            onModeChange={(next) => {
              setNumpadMode(next);
              setNumpadBuffer("");
            }}
            buffer={numpadBuffer}
            selectedLabel={selectedCartLine?.product.name ?? null}
            onKeyPress={(k) =>
              setNumpadBuffer((prev) =>
                k === "." && prev.includes(".") ? prev : `${prev}${k}`.slice(0, 8)
              )
            }
            onBackspace={() => setNumpadBuffer((prev) => prev.slice(0, -1))}
            onClear={() => setNumpadBuffer("")}
            onApply={applyNumpadBuffer}
          />
        </aside>
      </div>

      <SplitPaymentDialog
        key={`${cartTotals.grand_total}-${cartLines.length}-${paymentDialogOpen ? "open" : "closed"}`}
        open={paymentDialogOpen}
        onClose={() => setPaymentDialogOpen(false)}
        onQueuedOffline={(res) => {
          if (res.negativeStockAlerts.length > 0) {
            setNegativeAlerts((prev) => {
              const map = new Map(prev.map((a) => [a.product_id, a]));
              for (const alert of res.negativeStockAlerts) {
                map.set(alert.product_id, alert);
              }
              return Array.from(map.values());
            });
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
            setBuyerPhone(cust.phone ?? "");
            setBuyerGstin(cust.gstin ?? "");
          }
        }}
        onCustomerCreated={(cust) => {
          setCustomers((prev) => [cust, ...prev]);
          setSelectedCustomerId(cust.id);
          setBuyerName(cust.name);
          setBuyerPhone(cust.phone ?? "");
          setBuyerGstin(cust.gstin ?? "");
        }}
        buyerName={buyerName}
        buyerPhone={buyerPhone}
        buyerGstin={buyerGstin}
        placeOfSupplyState={placeOfSupplyState}
        allowNegativeStock={allowNegativeStock}
        udhaarEnabled={store.config.modules.udhaar_credit}
        receiptFormat={store.config.billing.receipt_format}
        resumedDraft={resumedDraft}
        draftDirty={draftDirty}
      />
    </>
  );
}
