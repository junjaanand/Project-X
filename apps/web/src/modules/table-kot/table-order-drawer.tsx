"use client";

import {
  ChefHat,
  Flame,
  Minus,
  Plus,
  ReceiptIndianRupee,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Utensils,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ActiveStoreDetailsResponse, ApiError, apiFetch } from "@/core/auth/client";
import { CategoryOut, ProductOut, UnitConversionOut } from "@/core/catalog/types";
import { formatInrDisplay } from "@/core/money/gst";
import { ApiOrderOut, CartLineItem, addScaledQty4, computeCartTotals } from "@/core/pos/cart";
import { FloorTableOut, KotOut, SendKotResponse } from "@/core/restaurant/types";
import { SplitPaymentDialog } from "@/modules/layouts/split-payment-dialog";

function inferStationLabel(prod: ProductOut, categoryName?: string | null): string {
  if (prod.kitchen_station && prod.kitchen_station.trim()) {
    return prod.kitchen_station.trim().toLowerCase();
  }
  const cat = (categoryName ?? prod.category_name ?? "").toLowerCase();
  if (/(beverage|drink|tea|coffee|juice|lassi|bar)/.test(cat)) return "beverages";
  if (/(bread|naan|roti|tandoor|paratha|kebab)/.test(cat)) return "tandoor";
  return "main_kitchen";
}

function stationBadgeClass(station: string): string {
  if (station === "beverages" || station === "bar") {
    return "border-sky-300 bg-sky-50 text-sky-800";
  }
  if (station === "tandoor") {
    return "border-orange-300 bg-orange-50 text-orange-800";
  }
  return "border-violet-300 bg-violet-50 text-violet-800";
}

function kotStatusBadgeClass(status: string): string {
  if (status === "queued") return "border-amber-400 bg-amber-50 text-amber-800";
  if (status === "preparing") return "border-blue-400 bg-blue-50 text-blue-800";
  if (status === "ready") return "border-emerald-500 bg-emerald-50 text-emerald-800";
  if (status === "served") return "border-slate-300 bg-slate-100 text-slate-700";
  return "border-slate-300 bg-slate-50 text-slate-600";
}

export function TableOrderDrawer({
  store,
  table,
  products,
  categories,
  conversions,
  externalSyncTick,
  onClose,
  onTablesChanged,
  onDemoSeedRequested,
}: {
  store: ActiveStoreDetailsResponse;
  table: FloorTableOut;
  products: ProductOut[];
  categories: CategoryOut[];
  conversions: UnitConversionOut[];
  externalSyncTick: number;
  onClose: () => void;
  onTablesChanged: () => void;
  onDemoSeedRequested: () => Promise<void>;
}) {
  const [order, setOrder] = useState<ApiOrderOut | null>(null);
  const [kots, setKots] = useState<KotOut[]>([]);
  const [loadingOrder, setLoadingOrder] = useState(true);
  const [busyAction, setBusyAction] = useState(false);
  const [seedingMenu, setSeedingMenu] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [recipePreview, setRecipePreview] = useState<SendKotResponse["recipe_consumption_preview"]>(
    []
  );

  const [activeCategory, setActiveCategory] = useState<string>("all");
  const [search, setSearch] = useState("");
  const [noteInput, setNoteInput] = useState("");
  const [billDiscount, setBillDiscount] = useState("0.00");
  const [waiveServiceCharge, setWaiveServiceCharge] = useState(false);
  const [allowNegativeStock, setAllowNegativeStock] = useState(
    Boolean(store.config.billing.allow_negative_stock)
  );
  const [paymentDialogOpen, setPaymentDialogOpen] = useState(false);

  const canBill = ["owner", "manager", "cashier"].includes(store.role);

  const orderIdRef = useRef<string | null>(null);

  const applySnapshot = useCallback((ord: ApiOrderOut, tableKots: KotOut[]) => {
    orderIdRef.current = ord.id;
    setOrder(ord);
    setKots(tableKots);
    setBillDiscount(ord.bill_discount || "0.00");
    if (ord.metadata && ord.metadata.waive_service_charge === true) {
      setWaiveServiceCharge(true);
    }
    setError(null);
  }, []);

  const fetchSnapshot = useCallback(
    async (openIfNeeded: boolean) => {
      const existingOrderId = orderIdRef.current;
      const ord = openIfNeeded
        ? await apiFetch<ApiOrderOut>(`/api/v1/tables/${table.id}/open`, {
            method: "POST",
            body: JSON.stringify({}),
          })
        : existingOrderId
          ? await apiFetch<ApiOrderOut>(`/api/v1/orders/${existingOrderId}`)
          : await apiFetch<ApiOrderOut>(`/api/v1/tables/${table.id}/open`, {
              method: "POST",
              body: JSON.stringify({}),
            });
      const tableKots = await apiFetch<KotOut[]>(`/api/v1/tables/${table.id}/kots`);
      return { ord, tableKots };
    },
    [table.id]
  );

  const refreshTableState = useCallback(
    async (openIfNeeded: boolean) => {
      try {
        const { ord, tableKots } = await fetchSnapshot(openIfNeeded);
        applySnapshot(ord, tableKots);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load table order.");
      } finally {
        setLoadingOrder(false);
      }
    },
    [applySnapshot, fetchSnapshot]
  );

  useEffect(() => {
    let active = true;
    fetchSnapshot(true)
      .then(({ ord, tableKots }) => {
        if (!active) return;
        applySnapshot(ord, tableKots);
        onTablesChanged();
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load table order.");
      })
      .finally(() => {
        if (active) setLoadingOrder(false);
      });
    return () => {
      active = false;
    };
  }, [applySnapshot, fetchSnapshot, onTablesChanged]);

  useEffect(() => {
    if (externalSyncTick <= 0) return;
    let active = true;
    fetchSnapshot(false)
      .then(({ ord, tableKots }) => {
        if (!active) return;
        applySnapshot(ord, tableKots);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load table order.");
      });
    return () => {
      active = false;
    };
  }, [applySnapshot, externalSyncTick, fetchSnapshot]);

  const sellableMenu = useMemo(
    () =>
      products.filter(
        (p) => p.is_active && (p.is_composite_recipe || Number(p.selling_price) > 0)
      ),
    [products]
  );

  const productById = useMemo(() => {
    const map = new Map<string, ProductOut>();
    for (const p of products) map.set(p.id, p);
    return map;
  }, [products]);

  const filteredMenu = useMemo(() => {
    const term = search.trim().toLowerCase();
    return sellableMenu.filter((p) => {
      if (activeCategory !== "all" && p.category_id !== activeCategory) return false;
      if (!term) return true;
      return (
        p.name.toLowerCase().includes(term) ||
        (p.sku?.toLowerCase().includes(term) ?? false) ||
        (p.category_name?.toLowerCase().includes(term) ?? false)
      );
    });
  }, [sellableMenu, activeCategory, search]);

  const menuCategoryIds = useMemo(
    () => new Set(sellableMenu.map((p) => p.category_id).filter(Boolean)),
    [sellableMenu]
  );
  const visibleCategories = useMemo(
    () => categories.filter((c) => menuCategoryIds.has(c.id)),
    [categories, menuCategoryIds]
  );

  const cartLinesForBilling = useMemo<CartLineItem[]>(() => {
    if (!order) return [];
    return order.lines.map((line) => {
      const prod = productById.get(line.product_id);
      const fallbackProd: ProductOut = prod ?? {
        id: line.product_id,
        category_id: null,
        category_name: null,
        sku: null,
        barcode: null,
        name: line.product_name,
        hsn_sac_code: line.hsn_sac_code,
        salt_composition: null,
        drug_schedule: null,
        base_unit_id: line.sale_unit_id,
        base_unit_code: line.unit_code,
        sale_unit_id: line.sale_unit_id,
        sale_unit_code: line.unit_code,
        purchase_price: "0.00",
        mrp: null,
        selling_price: line.unit_price,
        wholesale_price: null,
        tax_slab_id: "",
        tax_slab_name: "",
        tax_rate_percent: "5.00",
        tax_inclusive: false,
        track_inventory: false,
        has_batches: false,
        is_composite_recipe: false,
        low_stock_threshold: "0.000",
        image_url: null,
        is_active: true,
        updated_at: order.created_at,
        recipe: null,
      };
      return {
        lineKey: line.id,
        product: fallbackProd,
        saleUnitId: line.sale_unit_id,
        unitCode: line.unit_code,
        qtySold: line.qty_sold,
        lineDiscount: line.line_discount || "0.00",
        notes: line.notes ?? undefined,
      };
    });
  }, [order, productById]);

  const billingTotals = useMemo(() => {
    const cleanDisc = /^\d+(\.\d{1,2})?$/.test(billDiscount.trim()) ? billDiscount.trim() : "0.00";
    try {
      return computeCartTotals({
        lines: cartLinesForBilling,
        config: store.config,
        registrationType: store.registration_type,
        storeStateCode: store.state_code,
        billDiscount: cleanDisc,
        placeOfSupplyState: store.state_code,
        waiveServiceCharge,
      });
    } catch {
      return computeCartTotals({
        lines: [],
        config: store.config,
        registrationType: store.registration_type,
        storeStateCode: store.state_code,
      });
    }
  }, [billDiscount, cartLinesForBilling, store, waiveServiceCharge]);

  const pendingLines = useMemo(
    () => (order?.lines ?? []).filter((l) => (l.kot_status ?? "pending") === "pending"),
    [order]
  );
  const sentLines = useMemo(
    () => (order?.lines ?? []).filter((l) => (l.kot_status ?? "pending") !== "pending"),
    [order]
  );

  async function handleConflictRefresh(err: unknown): Promise<boolean> {
    if (err instanceof ApiError && err.status === 409) {
      setBanner("Order updated on another screen — loaded latest table state.");
      await refreshTableState(false);
      onTablesChanged();
      return true;
    }
    return false;
  }

  async function addDishToTable(prod: ProductOut) {
    if (!order || order.status === "billed" || order.status === "closed") return;
    setBusyAction(true);
    setError(null);
    setBanner(null);
    try {
      const updated = await apiFetch<ApiOrderOut>(`/api/v1/orders/${order.id}/lines`, {
        method: "POST",
        body: JSON.stringify({
          expected_version: order.version,
          product_id: prod.id,
          qty_sold: "1.0000",
          sale_unit_id: prod.sale_unit_id,
          notes: noteInput.trim() || null,
        }),
      });
      setOrder(updated);
      setNoteInput("");
      onTablesChanged();
    } catch (err) {
      if (!(await handleConflictRefresh(err))) {
        setError(err instanceof Error ? err.message : "Failed to add dish.");
      }
    } finally {
      setBusyAction(false);
    }
  }

  async function adjustPendingLineQty(lineId: string, currentQty: string, delta: string) {
    if (!order || order.status === "billed" || order.status === "closed") return;
    setBusyAction(true);
    setError(null);
    try {
      const nextQty = addScaledQty4(currentQty, delta);
      const updated = await apiFetch<ApiOrderOut>(
        `/api/v1/orders/${order.id}/lines/${lineId}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            expected_version: order.version,
            qty_sold: nextQty,
          }),
        }
      );
      setOrder(updated);
      onTablesChanged();
    } catch (err) {
      if (!(await handleConflictRefresh(err))) {
        setError(err instanceof Error ? err.message : "Failed to update item quantity.");
      }
    } finally {
      setBusyAction(false);
    }
  }

  async function sendKotRound() {
    if (!order || pendingLines.length === 0) return;
    setBusyAction(true);
    setError(null);
    setBanner(null);
    try {
      const resp = await apiFetch<SendKotResponse>(`/api/v1/orders/${order.id}/kot`, {
        method: "POST",
        body: JSON.stringify({
          expected_version: order.version,
        }),
      });
      setOrder(resp.order);
      const tableKots = await apiFetch<KotOut[]>(`/api/v1/tables/${table.id}/kots`);
      setKots(tableKots);
      setRecipePreview(resp.recipe_consumption_preview ?? []);
      setBanner(
        `Sent Round ${resp.round_number} (${resp.kots.map((k) => `${k.kot_number} → ${k.station}`).join(", ")})`
      );
      onTablesChanged();
    } catch (err) {
      if (!(await handleConflictRefresh(err))) {
        setError(err instanceof Error ? err.message : "Failed to send KOT to kitchen.");
      }
    } finally {
      setBusyAction(false);
    }
  }

  async function markKotServed(kotId: string) {
    setBusyAction(true);
    setError(null);
    try {
      await apiFetch<KotOut>(`/api/v1/kds/kots/${kotId}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: "served" }),
      });
      await refreshTableState(false);
      onTablesChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to mark KOT served.");
    } finally {
      setBusyAction(false);
    }
  }

  async function discardUnusedDraft() {
    if (!order || order.status !== "draft") return;
    setBusyAction(true);
    setError(null);
    try {
      await apiFetch(`/api/v1/orders/${order.id}/discard?expected_version=${order.version}`, {
        method: "POST",
      });
      onTablesChanged();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to discard draft.");
    } finally {
      setBusyAction(false);
    }
  }

  const orderLocked = order?.status === "billed" || order?.status === "closed";

  return (
    <>
      <div
        className="no-print fixed inset-0 z-40 flex justify-end bg-black/40 backdrop-blur-[1px]"
        role="dialog"
        aria-modal="true"
        aria-label={`Table ${table.table_number} Order Drawer`}
      >
        <div className="flex h-full w-full max-w-5xl flex-col bg-background shadow-2xl">
          {/* Drawer Header */}
          <header className="flex flex-wrap items-center justify-between gap-3 border-b bg-card px-5 py-3.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <Badge className="font-mono text-sm">Table {table.table_number}</Badge>
              <span className="text-xs text-muted-foreground">
                {table.zone_name} · {table.capacity} seats
              </span>
              {order ? (
                <>
                  <Badge variant="outline" className="font-mono text-[11px]">
                    {order.status.replace(/_/g, " ").toUpperCase()} · v{order.version}
                  </Badge>
                  {kots.length > 0 ? (
                    <Badge variant="secondary" className="font-mono text-[11px]">
                      Rounds: {Math.max(...kots.map((k) => k.round_number))} · KOTs: {kots.length}
                    </Badge>
                  ) : null}
                </>
              ) : null}
            </div>

            <div className="flex items-center gap-2">
              {order && order.status === "draft" && kots.length === 0 ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={busyAction}
                  onClick={() => void discardUnusedDraft()}
                >
                  Release Empty Table
                </Button>
              ) : null}
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busyAction || loadingOrder}
                onClick={() => void refreshTableState(false)}
              >
                <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
                Refresh
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={onClose}
                aria-label="Close table drawer"
              >
                <X className="h-4 w-4" />
              </Button>
            </div>
          </header>

          {error ? (
            <div className="mx-5 mt-3 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {error}
            </div>
          ) : null}
          {banner ? (
            <div
              data-testid="table-kot-banner"
              className="mx-5 mt-3 rounded-md border border-emerald-400/50 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-900"
            >
              {banner}
            </div>
          ) : null}

          {loadingOrder ? (
            <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">
              Opening table {table.table_number}...
            </div>
          ) : (
            <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-12">
              {/* Left: Menu Picker */}
              <section className="flex min-h-0 flex-col gap-3 border-b p-4 lg:col-span-7 lg:border-b-0 lg:border-r">
                <div className="flex flex-wrap gap-2">
                  <div className="relative flex-1 min-w-[200px]">
                    <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
                    <Input
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder="Search menu dishes..."
                      className="h-9 pl-8 text-sm"
                    />
                  </div>
                  <Input
                    value={noteInput}
                    onChange={(e) => setNoteInput(e.target.value)}
                    placeholder="Kitchen note for next tap (e.g. Less spicy)"
                    className="h-9 w-full sm:w-64 text-xs"
                  />
                </div>

                <div className="flex flex-wrap gap-1.5">
                  <Button
                    type="button"
                    size="sm"
                    variant={activeCategory === "all" ? "default" : "outline"}
                    onClick={() => setActiveCategory("all")}
                  >
                    All Dishes ({sellableMenu.length})
                  </Button>
                  {visibleCategories.map((cat) => (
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

                <div className="min-h-0 flex-1 overflow-y-auto pr-1">
                  {sellableMenu.length === 0 ? (
                    <div className="flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed p-8 text-center">
                      <p className="text-sm text-muted-foreground">
                        No restaurant dishes found in catalog yet.
                      </p>
                      <Button
                        type="button"
                        disabled={seedingMenu}
                        onClick={async () => {
                          setSeedingMenu(true);
                          try {
                            await onDemoSeedRequested();
                          } finally {
                            setSeedingMenu(false);
                          }
                        }}
                      >
                        <Sparkles className="mr-1.5 h-4 w-4" />
                        {seedingMenu ? "Loading Menu..." : "Load 20 Starter Restaurant Items"}
                      </Button>
                    </div>
                  ) : (
                    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                      {filteredMenu.map((dish) => {
                        const station = inferStationLabel(dish, dish.category_name);
                        return (
                          <button
                            key={dish.id}
                            type="button"
                            disabled={busyAction || orderLocked}
                            onClick={() => void addDishToTable(dish)}
                            className="flex flex-col justify-between rounded-lg border bg-card p-3 text-left transition hover:border-primary hover:shadow-xs disabled:opacity-50"
                          >
                            <div>
                              <div className="line-clamp-2 text-sm font-semibold leading-snug">
                                {dish.name}
                              </div>
                              <div className="mt-1.5 flex flex-wrap items-center gap-1">
                                <span
                                  className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${stationBadgeClass(station)}`}
                                >
                                  {station}
                                </span>
                                <Badge variant="outline" className="text-[10px]">
                                  {Number(dish.tax_rate_percent)}%
                                </Badge>
                              </div>
                            </div>
                            <div className="mt-2.5 flex items-baseline justify-between">
                              <span className="font-mono text-sm font-bold">
                                ₹{dish.selling_price}
                              </span>
                              <span className="text-[11px] text-muted-foreground">
                                / {dish.sale_unit_code}
                              </span>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              </section>

              {/* Right: Running KOT Lines, Round History & Billing */}
              <aside className="flex min-h-0 flex-col justify-between bg-muted/15 p-4 lg:col-span-5">
                <div className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
                  {/* Unsent Pending Items */}
                  <div className="rounded-lg border bg-card p-3">
                    <div className="mb-2 flex items-center justify-between">
                      <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide">
                        <Utensils className="h-3.5 w-3.5 text-amber-600" />
                        Pending KOT Items ({pendingLines.length})
                      </span>
                      <Button
                        type="button"
                        size="sm"
                        className="bg-amber-600 text-white shadow-xs hover:bg-amber-700"
                        disabled={busyAction || pendingLines.length === 0 || orderLocked}
                        onClick={() => void sendKotRound()}
                        data-testid="send-kot-btn"
                      >
                        <Flame className="mr-1.5 h-3.5 w-3.5" />
                        Send to Kitchen
                      </Button>
                    </div>

                    {pendingLines.length === 0 ? (
                      <p className="text-xs text-muted-foreground">
                        Tap dishes from the menu to queue items for the next KOT round.
                      </p>
                    ) : (
                      <div className="space-y-2">
                        {pendingLines.map((line) => (
                          <div
                            key={line.id}
                            className="flex items-center justify-between gap-2 rounded border bg-background px-2.5 py-1.5 text-xs"
                          >
                            <div className="min-w-0 flex-1">
                              <div className="truncate font-semibold">{line.product_name}</div>
                              <div className="text-[11px] text-muted-foreground">
                                ₹{line.unit_price} · {line.notes || "No note"}
                              </div>
                            </div>
                            <div className="flex items-center gap-1">
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-6 w-6 p-0"
                                disabled={busyAction || orderLocked}
                                onClick={() =>
                                  void adjustPendingLineQty(line.id, line.qty_sold, "-1.0000")
                                }
                                aria-label={`Decrease ${line.product_name}`}
                              >
                                <Minus className="h-3 w-3" />
                              </Button>
                              <span className="w-8 text-center font-mono font-semibold">
                                {Number(line.qty_sold)}
                              </span>
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-6 w-6 p-0"
                                disabled={busyAction || orderLocked}
                                onClick={() =>
                                  void adjustPendingLineQty(line.id, line.qty_sold, "1.0000")
                                }
                                aria-label={`Increase ${line.product_name}`}
                              >
                                <Plus className="h-3 w-3" />
                              </Button>
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                className="h-6 w-6 p-0 text-destructive"
                                disabled={busyAction || orderLocked}
                                onClick={() =>
                                  void adjustPendingLineQty(
                                    line.id,
                                    line.qty_sold,
                                    `-${line.qty_sold}`
                                  )
                                }
                                aria-label={`Remove ${line.product_name}`}
                              >
                                <Trash2 className="h-3 w-3" />
                              </Button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {recipePreview.length > 0 ? (
                    <div className="rounded-lg border border-sky-200 bg-sky-50/70 p-2.5 text-[11px] text-sky-950">
                      <span className="font-semibold">Recipe Stock Preview (on settle): </span>
                      {recipePreview
                        .map((r) => `${r.ingredient_name}: ${Number(r.qty_consumed_base)}`)
                        .join(" · ")}
                    </div>
                  ) : null}

                  {/* KOT Round History */}
                  <div className="rounded-lg border bg-card p-3">
                    <div className="mb-2 flex items-center justify-between">
                      <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide">
                        <ChefHat className="h-3.5 w-3.5 text-emerald-700" />
                        Kitchen KOT Rounds ({kots.length})
                      </span>
                      <span className="text-[11px] text-muted-foreground">
                        {sentLines.length} sent item(s)
                      </span>
                    </div>

                    {kots.length === 0 ? (
                      <p className="text-xs text-muted-foreground">No KOT rounds fired yet.</p>
                    ) : (
                      <div className="space-y-2">
                        {kots.map((kot) => (
                          <div
                            key={kot.id}
                            data-testid={`table-kot-${kot.kot_number}`}
                            className="rounded border bg-background p-2 text-xs"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-1.5">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-mono font-bold">{kot.kot_number}</span>
                                <Badge variant="secondary" className="font-mono text-[10px]">
                                  R{kot.round_number}
                                </Badge>
                                <span
                                  className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${stationBadgeClass(kot.station)}`}
                                >
                                  {kot.station}
                                </span>
                              </div>
                              <div className="flex items-center gap-1.5">
                                <span
                                  className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${kotStatusBadgeClass(kot.status)}`}
                                >
                                  {kot.status}
                                </span>
                                {kot.status === "ready" ? (
                                  <Button
                                    type="button"
                                    size="sm"
                                    variant="outline"
                                    className="h-6 px-2 text-[10px]"
                                    disabled={busyAction}
                                    onClick={() => void markKotServed(kot.id)}
                                  >
                                    Mark Served
                                  </Button>
                                ) : null}
                              </div>
                            </div>
                            <ul className="mt-1.5 space-y-0.5 text-[11px] text-muted-foreground">
                              {kot.items.map((it) => (
                                <li key={it.id} className="flex justify-between">
                                  <span>
                                    {Number(it.qty_sold)} {it.unit_code} × {it.product_name}
                                    {it.notes ? ` (${it.notes})` : ""}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                {/* Settlement Summary Footer */}
                <div className="mt-3 space-y-2.5 border-t pt-3">
                  <div className="flex flex-wrap items-center gap-3 text-xs">
                    <label className="flex items-center gap-1.5">
                      <span className="text-muted-foreground">Disc ₹</span>
                      <Input
                        type="text"
                        inputMode="decimal"
                        disabled={orderLocked}
                        value={billDiscount}
                        onChange={(e) => setBillDiscount(e.target.value)}
                        className="h-7 w-20 font-mono text-xs"
                      />
                    </label>

                    {Number(store.config.billing.service_charge_percent) > 0 ? (
                      <label className="flex items-center gap-1.5">
                        <input
                          type="checkbox"
                          disabled={orderLocked}
                          checked={waiveServiceCharge}
                          onChange={(e) => setWaiveServiceCharge(e.target.checked)}
                        />
                        <span>Waive {store.config.billing.service_charge_percent}% SC</span>
                      </label>
                    ) : null}

                    <label className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={allowNegativeStock}
                        onChange={(e) => setAllowNegativeStock(e.target.checked)}
                      />
                      <span>Allow negative stock</span>
                    </label>
                  </div>

                  <div className="space-y-1 rounded-md border bg-card px-3 py-2 text-xs">
                    <div className="flex justify-between text-muted-foreground">
                      <span>Taxable Subtotal</span>
                      <span className="font-mono">
                        ₹
                        {orderLocked && order?.subtotal
                          ? order.subtotal
                          : billingTotals.subtotal_taxable}
                      </span>
                    </div>
                    {Number(
                      orderLocked && order?.service_charge
                        ? order.service_charge
                        : billingTotals.service_charge
                    ) > 0 ? (
                      <div className="flex justify-between text-muted-foreground">
                        <span>Service Charge</span>
                        <span className="font-mono">
                          ₹
                          {orderLocked && order?.service_charge
                            ? order.service_charge
                            : billingTotals.service_charge}
                        </span>
                      </div>
                    ) : null}
                    <div className="flex justify-between text-muted-foreground">
                      <span>GST</span>
                      <span className="font-mono">
                        ₹{orderLocked && order?.tax_total ? order.tax_total : billingTotals.tax_total}
                      </span>
                    </div>
                    <div className="flex justify-between border-t pt-1 text-sm font-bold">
                      <span>Grand Total</span>
                      <span className="font-mono">
                        {orderLocked && order
                          ? `₹${order.grand_total}`
                          : formatInrDisplay(billingTotals.grand_total_paise)}
                      </span>
                    </div>
                  </div>

                  <Button
                    type="button"
                    variant="pay"
                    size="lg"
                    className="h-11 w-full text-sm font-bold"
                    data-testid="settle-table-btn"
                    disabled={
                      busyAction ||
                      !order ||
                      order.lines.length === 0 ||
                      order.status === "closed" ||
                      !canBill
                    }
                    onClick={() => setPaymentDialogOpen(true)}
                  >
                    <ReceiptIndianRupee className="mr-2 h-4 w-4" />
                    {!canBill
                      ? "Counter Role Required to Settle"
                      : order?.invoice_id
                        ? `Collect Payment · ${order.invoice_number ?? ""}`
                        : "Settle & Bill Table"}
                  </Button>
                </div>
              </aside>
            </div>
          )}
        </div>
      </div>

      {order ? (
        <SplitPaymentDialog
          key={`${order.id}-${paymentDialogOpen ? "open" : "closed"}`}
          open={paymentDialogOpen}
          onClose={() => setPaymentDialogOpen(false)}
          onCompleted={() => {
            setPaymentDialogOpen(false);
            onTablesChanged();
            onClose();
          }}
          store={store}
          conversions={conversions}
          lines={cartLinesForBilling}
          totals={billingTotals}
          billDiscount={billDiscount}
          buyerName=""
          buyerPhone=""
          buyerGstin=""
          placeOfSupplyState={store.state_code}
          allowNegativeStock={allowNegativeStock}
          udhaarEnabled={store.config.modules.udhaar_credit}
          receiptFormat={store.config.billing.receipt_format}
          resumedDraft={{ orderId: order.id, version: order.version }}
          draftDirty={false}
          existingInvoiceId={order.invoice_id}
          waiveServiceCharge={waiveServiceCharge}
          doneButtonLabel="Done & Free Table"
        />
      ) : null}
    </>
  );
}
