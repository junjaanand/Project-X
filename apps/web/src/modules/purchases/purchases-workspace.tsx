"use client";

import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  PackagePlus,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { AppNavHeader } from "@/components/app-nav-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiFetch } from "@/core/auth/client";
import { ProductOut, UnitConversionOut, UnitOut } from "@/core/catalog/types";
import { formatPaise, parsePaise, parseScaled, roundHalfUpDiv } from "@/core/money/gst";
import { PurchaseOut, StockLedgerEntryOut, SupplierOut } from "@/core/parties/types";
import { StockBalanceRecord } from "@/core/pos/cart";
import { useStoreConfig } from "@/core/store-config/context";

interface DraftPurchaseLine {
  key: string;
  productId: string;
  purchaseUnitId: string;
  qtyPurchased: string;
  unitCost: string;
  taxRate: string;
  batchNumber: string;
  expiryDate: string;
}

interface PurchasesBundle {
  products: ProductOut[];
  units: UnitOut[];
  conversions: UnitConversionOut[];
  suppliers: SupplierOut[];
  balances: StockBalanceRecord[];
  purchases: PurchaseOut[];
  ledger: StockLedgerEntryOut[];
}

async function fetchPurchasesBundle(): Promise<PurchasesBundle> {
  const [products, units, conversions, suppliers, balances, purchases, ledger] = await Promise.all([
    apiFetch<ProductOut[]>("/api/v1/catalog/products"),
    apiFetch<UnitOut[]>("/api/v1/catalog/units"),
    apiFetch<UnitConversionOut[]>("/api/v1/catalog/unit-conversions"),
    apiFetch<SupplierOut[]>("/api/v1/suppliers"),
    apiFetch<StockBalanceRecord[]>("/api/v1/inventory/balances"),
    apiFetch<PurchaseOut[]>("/api/v1/purchases"),
    apiFetch<StockLedgerEntryOut[]>("/api/v1/inventory/ledger?limit=50"),
  ]);
  return { products, units, conversions, suppliers, balances, purchases, ledger };
}

function calcLineTotalsPaise(line: DraftPurchaseLine): {
  subPaise: bigint;
  taxPaise: bigint;
  totalPaise: bigint;
} {
  try {
    const qtyScaled = parseScaled(line.qtyPurchased || "0", 4);
    const costPaise = parsePaise(line.unitCost || "0");
    const rateScaled = parseScaled(line.taxRate || "0", 2);
    if (qtyScaled <= 0n || costPaise < 0n) {
      return { subPaise: 0n, taxPaise: 0n, totalPaise: 0n };
    }
    const subPaise = roundHalfUpDiv(qtyScaled * costPaise, 10000n);
    const taxPaise = rateScaled > 0n ? roundHalfUpDiv(subPaise * rateScaled, 10000n) : 0n;
    return { subPaise, taxPaise, totalPaise: subPaise + taxPaise };
  } catch {
    return { subPaise: 0n, taxPaise: 0n, totalPaise: 0n };
  }
}

export function PurchasesWorkspace() {
  const { store, loading, error, refreshStore } = useStoreConfig();

  const [bundle, setBundle] = useState<PurchasesBundle | null>(null);
  const [loadingData, setLoadingData] = useState(true);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"purchase" | "adjust" | "ledger">("purchase");

  // New Supplier inline form
  const [showNewSupplier, setShowNewSupplier] = useState(false);
  const [supName, setSupName] = useState("");
  const [supPhone, setSupPhone] = useState("");
  const [supGstin, setSupGstin] = useState("");
  const [supAddress, setSupAddress] = useState("");
  const [creatingSupplier, setCreatingSupplier] = useState(false);

  // Purchase form
  const [supplierId, setSupplierId] = useState("");
  const [supplierInvNo, setSupplierInvNo] = useState("");
  const [paymentStatus, setPaymentStatus] = useState<"paid" | "credit" | "partial">("paid");
  const [paidAmount, setPaidAmount] = useState("0.00");
  const [purchaseNotes, setPurchaseNotes] = useState("");
  const [lines, setLines] = useState<DraftPurchaseLine[]>([]);
  const [submittingPurchase, setSubmittingPurchase] = useState(false);

  // Stock adjustment / wastage form
  const [adjProductId, setAdjProductId] = useState("");
  const [adjType, setAdjType] = useState<"PURCHASE" | "WASTAGE" | "EXPIRED" | "ADJUSTMENT">("WASTAGE");
  const [adjQty, setAdjQty] = useState("1");
  const [adjDirection, setAdjDirection] = useState<"add" | "deduct">("deduct");
  const [adjUnitCost, setAdjUnitCost] = useState("0.00");
  const [adjNotes, setAdjNotes] = useState("");
  const [adjAllowNeg, setAdjAllowNeg] = useState(false);
  const [submittingAdj, setSubmittingAdj] = useState(false);

  // Reconcile status
  const [reconcileSummary, setReconcileSummary] = useState<string | null>(null);

  const reloadBundle = useCallback(async () => {
    try {
      const next = await fetchPurchasesBundle();
      setBundle(next);
      setActionError(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to load inventory & purchases.");
    } finally {
      setLoadingData(false);
    }
  }, []);

  useEffect(() => {
    if (!store) return;
    let active = true;
    fetchPurchasesBundle()
      .then((next) => {
        if (!active) return;
        setBundle(next);
        if (next.suppliers.length > 0) {
          setSupplierId((prev) => prev || next.suppliers[0].id);
        }
        const firstTrackable = next.products.find((p) => p.track_inventory);
        if (firstTrackable) {
          setAdjProductId((prev) => prev || firstTrackable.id);
          setLines((prev) =>
            prev.length > 0
              ? prev
              : [
                  {
                    key: "line-1",
                    productId: firstTrackable.id,
                    purchaseUnitId: firstTrackable.base_unit_id,
                    qtyPurchased: "10",
                    unitCost: firstTrackable.purchase_price || "0.00",
                    taxRate: "0.00",
                    batchNumber: "",
                    expiryDate: "",
                  },
                ]
          );
        }
        setActionError(null);
      })
      .catch((err) => {
        if (!active) return;
        setActionError(err instanceof Error ? err.message : "Failed to load inventory & purchases.");
      })
      .finally(() => {
        if (active) setLoadingData(false);
      });
    return () => {
      active = false;
    };
  }, [store]);

  const productById = useMemo(() => {
    const map = new Map<string, ProductOut>();
    for (const p of bundle?.products ?? []) map.set(p.id, p);
    return map;
  }, [bundle?.products]);

  const unitById = useMemo(() => {
    const map = new Map<string, UnitOut>();
    for (const u of bundle?.units ?? []) map.set(u.id, u);
    return map;
  }, [bundle?.units]);

  const lowStockItems = useMemo(
    () => (bundle?.balances ?? []).filter((b) => b.is_low_stock),
    [bundle?.balances]
  );

  function unitOptionsForProduct(prodId: string): UnitOut[] {
    const prod = productById.get(prodId);
    if (!prod || !bundle) return bundle?.units ?? [];
    const allowedIds = new Set<string>([prod.base_unit_id, prod.sale_unit_id]);
    for (const c of bundle.conversions) {
      if (c.product_id === null || c.product_id === prod.id) {
        if (c.from_unit_id === prod.base_unit_id) allowedIds.add(c.to_unit_id);
        if (c.to_unit_id === prod.base_unit_id) allowedIds.add(c.from_unit_id);
      }
    }
    return bundle.units.filter((u) => allowedIds.has(u.id));
  }

  const purchaseTotals = useMemo(() => {
    let sub = 0n;
    let tax = 0n;
    let grand = 0n;
    for (const ln of lines) {
      const t = calcLineTotalsPaise(ln);
      sub += t.subPaise;
      tax += t.taxPaise;
      grand += t.totalPaise;
    }
    return {
      subtotal: formatPaise(sub),
      taxTotal: formatPaise(tax),
      grandTotal: formatPaise(grand),
    };
  }, [lines]);

  function addLineForProduct(prodId?: string) {
    const fallback = prodId
      ? productById.get(prodId)
      : bundle?.products.find((p) => p.track_inventory) ?? bundle?.products[0];
    if (!fallback) return;
    setLines((prev) => [
      ...prev,
      {
        key: `line-${Date.now()}-${prev.length + 1}`,
        productId: fallback.id,
        purchaseUnitId: fallback.base_unit_id,
        qtyPurchased: "10",
        unitCost: fallback.purchase_price || "0.00",
        taxRate: "0.00",
        batchNumber: "",
        expiryDate: "",
      },
    ]);
    setActiveTab("purchase");
  }

  function updateDraftLine(key: string, patch: Partial<DraftPurchaseLine>) {
    setLines((prev) =>
      prev.map((row) => {
        if (row.key !== key) return row;
        const next = { ...row, ...patch };
        if (patch.productId && patch.productId !== row.productId) {
          const p = productById.get(patch.productId);
          if (p) {
            next.purchaseUnitId = p.base_unit_id;
            next.unitCost = p.purchase_price || "0.00";
          }
        }
        return next;
      })
    );
  }

  async function handleCreateSupplier(e: FormEvent) {
    e.preventDefault();
    if (!supName.trim()) return;
    setCreatingSupplier(true);
    setActionError(null);
    try {
      const created = await apiFetch<SupplierOut>("/api/v1/suppliers", {
        method: "POST",
        body: JSON.stringify({
          name: supName.trim(),
          phone: supPhone.trim() || null,
          gstin: supGstin.trim().toUpperCase() || null,
          address: supAddress.trim() || null,
        }),
      });
      setSupName("");
      setSupPhone("");
      setSupGstin("");
      setSupAddress("");
      setShowNewSupplier(false);
      setSupplierId(created.id);
      setNotice(`Supplier "${created.name}" created.`);
      await reloadBundle();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to create supplier.");
    } finally {
      setCreatingSupplier(false);
    }
  }

  async function handleRecordPurchase(e: FormEvent) {
    e.preventDefault();
    if (!supplierId) {
      setActionError("Select or create a supplier before recording a purchase.");
      return;
    }
    if (lines.length === 0) {
      setActionError("Add at least one item line to stock in.");
      return;
    }
    setSubmittingPurchase(true);
    setActionError(null);
    setNotice(null);
    try {
      const created = await apiFetch<PurchaseOut>("/api/v1/purchases", {
        method: "POST",
        body: JSON.stringify({
          supplier_id: supplierId,
          supplier_invoice_no: supplierInvNo.trim() || null,
          payment_status: paymentStatus,
          paid_amount: paymentStatus === "partial" ? paidAmount || "0.00" : "0.00",
          notes: purchaseNotes.trim() || null,
          lines: lines.map((ln) => ({
            product_id: ln.productId,
            purchase_unit_id: ln.purchaseUnitId || null,
            qty_purchased: ln.qtyPurchased,
            unit_cost: ln.unitCost || "0.00",
            tax_rate: ln.taxRate || "0.00",
            batch_number: ln.batchNumber.trim() || null,
            expiry_date: ln.expiryDate || null,
          })),
        }),
      });
      setNotice(
        `Recorded ${created.purchase_number} from ${created.supplier_name} (₹${created.grand_total}) and raised stock balances.`
      );
      setSupplierInvNo("");
      setPurchaseNotes("");
      await reloadBundle();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Purchase entry failed.");
    } finally {
      setSubmittingPurchase(false);
    }
  }

  async function handleStockAdjustment(e: FormEvent) {
    e.preventDefault();
    if (!adjProductId) return;
    const rawNum = Number(adjQty);
    if (!Number.isFinite(rawNum) || rawNum <= 0) {
      setActionError("Enter a positive quantity magnitude.");
      return;
    }
    const signedDelta =
      adjType === "WASTAGE" || adjType === "EXPIRED"
        ? `-${Math.abs(rawNum).toFixed(4)}`
        : adjType === "PURCHASE"
          ? `${Math.abs(rawNum).toFixed(4)}`
          : adjDirection === "deduct"
            ? `-${Math.abs(rawNum).toFixed(4)}`
            : `${Math.abs(rawNum).toFixed(4)}`;

    setSubmittingAdj(true);
    setActionError(null);
    setNotice(null);
    try {
      const entry = await apiFetch<StockLedgerEntryOut>("/api/v1/inventory/adjust", {
        method: "POST",
        body: JSON.stringify({
          product_id: adjProductId,
          movement_type: adjType,
          qty_delta_base: signedDelta,
          unit_cost: adjUnitCost || "0.00",
          notes: adjNotes.trim() || `${adjType} recorded via Stock Operations`,
          allow_negative_stock: adjAllowNeg,
        }),
      });
      const prod = productById.get(adjProductId);
      setNotice(
        `Recorded ${entry.movement_type} (${entry.qty_delta_base}) for ${prod?.name ?? "product"}.`
      );
      setAdjNotes("");
      await reloadBundle();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Stock adjustment failed.");
    } finally {
      setSubmittingAdj(false);
    }
  }

  async function handleReconcile() {
    setActionError(null);
    try {
      const rep = await apiFetch<{
        is_clean: boolean;
        checked_products: number;
        balance_drifts: unknown[];
      }>("/api/v1/inventory/reconcile", { method: "POST" });
      setReconcileSummary(
        rep.is_clean
          ? `Ledger verified clean across ${rep.checked_products} products (zero drift).`
          : `Drift detected on ${rep.balance_drifts.length} products!`
      );
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Stock reconcile check failed.");
    }
  }

  if (loading || loadingData) {
    return (
      <main className="mx-auto flex min-h-screen max-w-6xl items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">Loading Purchases &amp; Stock Operations...</p>
      </main>
    );
  }

  if (error || !store || !bundle) {
    return (
      <main className="mx-auto flex min-h-screen max-w-xl flex-col items-center justify-center gap-3 p-6">
        <p className="text-sm text-destructive">{error ?? actionError ?? "Store unavailable."}</p>
        <Button type="button" variant="outline" onClick={() => void refreshStore()}>
          Retry
        </Button>
      </main>
    );
  }

  const canWrite = ["owner", "manager", "inventory_clerk"].includes(store.role);

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <AppNavHeader
        title="Purchases, Stock-In & Adjustments"
        subtitle="Supplier restocking (PURCHASE ledger), wastage/expiry write-offs, low-stock alerts & ledger audit"
        actions={
          <div className="flex flex-wrap gap-2">
            <Button type="button" size="sm" variant="outline" onClick={() => void handleReconcile()}>
              <CheckCircle2 className="mr-1.5 h-3.5 w-3.5" />
              Reconcile Ledger
            </Button>
            <Button type="button" size="sm" variant="outline" onClick={() => void reloadBundle()}>
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
              Refresh
            </Button>
          </div>
        }
      />

      <main className="mx-auto flex w-full max-w-[1440px] flex-1 flex-col gap-5 px-4 py-6 sm:px-6">
        {notice ? (
          <div
            data-testid="purchases-notice"
            className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-900"
          >
            {notice}
          </div>
        ) : null}
        {reconcileSummary ? (
          <div className="rounded-md border border-sky-400/50 bg-sky-50 px-4 py-2.5 text-sm text-sky-900">
            {reconcileSummary}
          </div>
        ) : null}
        {actionError ? (
          <div className="rounded-md border border-destructive/40 bg-destructive/10 px-4 py-2.5 text-sm text-destructive">
            {actionError}
          </div>
        ) : null}

        {/* Low Stock Alert Strip */}
        <Card className={lowStockItems.length > 0 ? "border-amber-400 bg-amber-50/40" : ""}>
          <CardHeader className="pb-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <AlertTriangle
                  className={`h-4 w-4 ${lowStockItems.length > 0 ? "text-amber-600" : "text-emerald-600"}`}
                />
                <CardTitle className="text-base">
                  Low-Stock Alerts ({lowStockItems.length})
                </CardTitle>
              </div>
              <CardDescription>
                Items whose on-hand base balance is at or below threshold
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            {lowStockItems.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                All tracked SKUs are above their low-stock thresholds.
              </p>
            ) : (
              <div className="flex max-h-36 flex-wrap gap-2 overflow-y-auto">
                {lowStockItems.map((item) => (
                  <div
                    key={item.product_id}
                    data-testid={`low-stock-pill-${item.sku ?? item.product_id}`}
                    className="flex items-center gap-2 rounded-md border border-amber-300 bg-background px-2.5 py-1.5 text-xs"
                  >
                    <span className="font-medium">{item.product_name}</span>
                    <Badge variant="outline" className="font-mono text-[10px] text-amber-800">
                      {item.qty_on_hand_base} {item.base_unit_code} (min {item.low_stock_threshold})
                    </Badge>
                    {canWrite ? (
                      <Button
                        type="button"
                        size="sm"
                        variant="secondary"
                        className="h-6 px-2 text-[10px]"
                        onClick={() => addLineForProduct(item.product_id)}
                      >
                        + Stock In
                      </Button>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Mode Tabs */}
        <div className="flex flex-wrap gap-2 border-b pb-2">
          <Button
            type="button"
            size="sm"
            variant={activeTab === "purchase" ? "default" : "outline"}
            onClick={() => setActiveTab("purchase")}
          >
            <PackagePlus className="mr-1.5 h-3.5 w-3.5" />
            Supplier Purchase Stock-In
          </Button>
          <Button
            type="button"
            size="sm"
            variant={activeTab === "adjust" ? "default" : "outline"}
            onClick={() => setActiveTab("adjust")}
          >
            Wastage &amp; Stock Adjustment
          </Button>
          <Button
            type="button"
            size="sm"
            variant={activeTab === "ledger" ? "default" : "outline"}
            onClick={() => setActiveTab("ledger")}
          >
            Balances ({bundle.balances.length}) &amp; Ledger History
          </Button>
        </div>

        {activeTab === "purchase" ? (
          <div className="grid gap-5 lg:grid-cols-12">
            <Card className="lg:col-span-7">
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle>Record Purchase Invoice (Stock-In)</CardTitle>
                    <CardDescription>
                      Writes atomic PURCHASE rows to append-only stock_ledger &amp; updates weighted avg cost
                    </CardDescription>
                  </div>
                  {canWrite ? (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => setShowNewSupplier((v) => !v)}
                    >
                      <Plus className="mr-1 h-3.5 w-3.5" />
                      {showNewSupplier ? "Hide New Supplier" : "New Supplier"}
                    </Button>
                  ) : null}
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                {showNewSupplier ? (
                  <form
                    onSubmit={(e) => void handleCreateSupplier(e)}
                    className="grid gap-2.5 rounded-lg border bg-muted/30 p-3 sm:grid-cols-2"
                  >
                    <div>
                      <Label className="text-xs">Supplier Name *</Label>
                      <Input
                        value={supName}
                        onChange={(e) => setSupName(e.target.value)}
                        placeholder="e.g. Shree Ganesh Traders"
                        required
                        className="mt-1 h-8 text-xs"
                      />
                    </div>
                    <div>
                      <Label className="text-xs">Phone</Label>
                      <Input
                        value={supPhone}
                        onChange={(e) => setSupPhone(e.target.value)}
                        placeholder="98xxxxxxxx"
                        className="mt-1 h-8 text-xs"
                      />
                    </div>
                    <div>
                      <Label className="text-xs">GSTIN (optional)</Label>
                      <Input
                        value={supGstin}
                        onChange={(e) => setSupGstin(e.target.value)}
                        placeholder="27XXXXX..."
                        className="mt-1 h-8 text-xs uppercase"
                      />
                    </div>
                    <div>
                      <Label className="text-xs">Address</Label>
                      <Input
                        value={supAddress}
                        onChange={(e) => setSupAddress(e.target.value)}
                        placeholder="Market Yard"
                        className="mt-1 h-8 text-xs"
                      />
                    </div>
                    <div className="sm:col-span-2 flex justify-end">
                      <Button type="submit" size="sm" disabled={creatingSupplier}>
                        {creatingSupplier ? "Saving..." : "Save Supplier"}
                      </Button>
                    </div>
                  </form>
                ) : null}

                <form onSubmit={(e) => void handleRecordPurchase(e)} className="space-y-4">
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="sm:col-span-2">
                      <Label className="text-xs">Supplier *</Label>
                      <select
                        aria-label="Supplier"
                        value={supplierId}
                        onChange={(e) => setSupplierId(e.target.value)}
                        className="mt-1 h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                      >
                        <option value="">Select supplier...</option>
                        {bundle.suppliers.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.name}
                            {s.phone ? ` (${s.phone})` : ""}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <Label className="text-xs">Supplier Invoice #</Label>
                      <Input
                        value={supplierInvNo}
                        onChange={(e) => setSupplierInvNo(e.target.value)}
                        placeholder="e.g. SGT-088"
                        className="mt-1 h-9 text-sm"
                      />
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <Label className="text-xs font-semibold">Purchase Items</Label>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => addLineForProduct()}
                      >
                        <Plus className="mr-1 h-3.5 w-3.5" />
                        Add Line
                      </Button>
                    </div>

                    {lines.map((ln, idx) => {
                      const opts = unitOptionsForProduct(ln.productId);
                      const lineTotal = formatPaise(calcLineTotalsPaise(ln).totalPaise);
                      return (
                        <div
                          key={ln.key}
                          className="grid grid-cols-12 items-end gap-2 rounded-md border bg-card p-2.5"
                        >
                          <div className="col-span-12 sm:col-span-4">
                            <Label className="text-[11px]">Product #{idx + 1}</Label>
                            <select
                              aria-label={`Purchase product ${idx + 1}`}
                              value={ln.productId}
                              onChange={(e) =>
                                updateDraftLine(ln.key, { productId: e.target.value })
                              }
                              className="mt-1 h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                            >
                              {bundle.products.map((p) => (
                                <option key={p.id} value={p.id}>
                                  {p.name} ({p.base_unit_code})
                                </option>
                              ))}
                            </select>
                          </div>

                          <div className="col-span-4 sm:col-span-2">
                            <Label className="text-[11px]">Unit</Label>
                            <select
                              aria-label={`Purchase unit ${idx + 1}`}
                              value={ln.purchaseUnitId}
                              onChange={(e) =>
                                updateDraftLine(ln.key, { purchaseUnitId: e.target.value })
                              }
                              className="mt-1 h-8 w-full rounded-md border border-input bg-background px-1.5 text-xs"
                            >
                              {opts.map((u) => (
                                <option key={u.id} value={u.id}>
                                  {u.code}
                                </option>
                              ))}
                            </select>
                          </div>

                          <div className="col-span-4 sm:col-span-2">
                            <Label className="text-[11px]">Qty</Label>
                            <Input
                              aria-label={`Purchase qty ${idx + 1}`}
                              inputMode="decimal"
                              value={ln.qtyPurchased}
                              onChange={(e) =>
                                updateDraftLine(ln.key, { qtyPurchased: e.target.value })
                              }
                              className="mt-1 h-8 font-mono text-xs"
                            />
                          </div>

                          <div className="col-span-4 sm:col-span-2">
                            <Label className="text-[11px]">Cost / Unit (₹)</Label>
                            <Input
                              aria-label={`Purchase cost ${idx + 1}`}
                              inputMode="decimal"
                              value={ln.unitCost}
                              onChange={(e) =>
                                updateDraftLine(ln.key, { unitCost: e.target.value })
                              }
                              className="mt-1 h-8 font-mono text-xs"
                            />
                          </div>

                          <div className="col-span-8 sm:col-span-1 text-right">
                            <span className="block text-[10px] text-muted-foreground">Total</span>
                            <span className="font-mono text-xs font-semibold">₹{lineTotal}</span>
                          </div>

                          <div className="col-span-4 sm:col-span-1 flex justify-end">
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              disabled={lines.length <= 1}
                              onClick={() =>
                                setLines((prev) => prev.filter((r) => r.key !== ln.key))
                              }
                            >
                              <Trash2 className="h-3.5 w-3.5 text-muted-foreground" />
                            </Button>
                          </div>

                          <div className="col-span-6 sm:col-span-4">
                            <Label className="text-[11px]">Batch # (Pharma/FMCG)</Label>
                            <Input
                              aria-label={`Batch number ${idx + 1}`}
                              placeholder="e.g. DOLO-26A"
                              value={ln.batchNumber}
                              onChange={(e) =>
                                updateDraftLine(ln.key, { batchNumber: e.target.value })
                              }
                              className="mt-1 h-8 font-mono text-xs uppercase"
                            />
                          </div>

                          <div className="col-span-6 sm:col-span-4">
                            <Label className="text-[11px]">Expiry Date</Label>
                            <Input
                              type="date"
                              aria-label={`Expiry date ${idx + 1}`}
                              value={ln.expiryDate}
                              onChange={(e) =>
                                updateDraftLine(ln.key, { expiryDate: e.target.value })
                              }
                              className="mt-1 h-8 text-xs"
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  <div className="grid gap-3 rounded-lg border bg-muted/20 p-3 sm:grid-cols-3">
                    <div>
                      <Label className="text-xs">Supplier Payment Status</Label>
                      <select
                        aria-label="Payment status"
                        value={paymentStatus}
                        onChange={(e) =>
                          setPaymentStatus(e.target.value as "paid" | "credit" | "partial")
                        }
                        className="mt-1 h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                      >
                        <option value="paid">Paid in Full</option>
                        <option value="credit">On Credit (Payable)</option>
                        <option value="partial">Partial Payment</option>
                      </select>
                    </div>
                    {paymentStatus === "partial" ? (
                      <div>
                        <Label className="text-xs">Paid Now (₹)</Label>
                        <Input
                          inputMode="decimal"
                          value={paidAmount}
                          onChange={(e) => setPaidAmount(e.target.value)}
                          className="mt-1 h-8 font-mono text-xs"
                        />
                      </div>
                    ) : (
                      <div>
                        <Label className="text-xs">Notes</Label>
                        <Input
                          value={purchaseNotes}
                          onChange={(e) => setPurchaseNotes(e.target.value)}
                          placeholder="Optional remarks"
                          className="mt-1 h-8 text-xs"
                        />
                      </div>
                    )}
                    <div className="flex flex-col justify-end text-right text-xs">
                      <span className="text-muted-foreground">
                        Subtotal ₹{purchaseTotals.subtotal} · Tax ₹{purchaseTotals.taxTotal}
                      </span>
                      <span className="text-base font-bold font-mono">
                        Total: ₹{purchaseTotals.grandTotal}
                      </span>
                    </div>
                  </div>

                  <Button
                    type="submit"
                    className="w-full"
                    disabled={!canWrite || submittingPurchase || !supplierId || lines.length === 0}
                    data-testid="record-purchase-btn"
                  >
                    {submittingPurchase ? "Recording Stock-In..." : "Save Purchase & Raise Stock"}
                  </Button>
                </form>
              </CardContent>
            </Card>

            <Card className="lg:col-span-5">
              <CardHeader>
                <CardTitle>Recent Purchase Bills ({bundle.purchases.length})</CardTitle>
                <CardDescription>Immutable inward purchase register</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2.5 max-h-[540px] overflow-y-auto">
                {bundle.purchases.length === 0 ? (
                  <p className="py-8 text-center text-xs text-muted-foreground">
                    No purchase bills recorded yet. Create a supplier and record your first stock-in.
                  </p>
                ) : (
                  bundle.purchases.map((p) => (
                    <div
                      key={p.id}
                      data-testid={`purchase-card-${p.purchase_number}`}
                      className="rounded-lg border p-3 text-xs space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-bold">{p.purchase_number}</span>
                        <Badge variant="outline">{p.payment_status}</Badge>
                      </div>
                      <div className="flex items-center justify-between text-muted-foreground">
                        <span>{p.supplier_name}</span>
                        <span className="font-mono font-semibold text-foreground">
                          ₹{p.grand_total}
                        </span>
                      </div>
                      <div className="space-y-0.5 border-t pt-1 text-[11px] text-muted-foreground">
                        {p.lines.map((ln) => (
                          <div key={ln.id} className="flex justify-between gap-2">
                            <span>
                              {ln.product_name} × {Number(ln.qty_purchased)} {ln.unit_code}
                              {ln.batch_number ? ` · Batch ${ln.batch_number}` : ""}
                              {ln.expiry_date ? ` (Exp ${ln.expiry_date})` : ""}
                            </span>
                            <span className="font-mono">
                              +{Number(ln.qty_base)} base · ₹{ln.line_total}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
          </div>
        ) : null}

        {activeTab === "adjust" ? (
          <Card className="max-w-2xl">
            <CardHeader>
              <CardTitle>Wastage, Expiry &amp; Manual Stock Adjustment</CardTitle>
              <CardDescription>
                Appends immutable WASTAGE, EXPIRED, PURCHASE, or ADJUSTMENT rows into stock_ledger
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void handleStockAdjustment(e)} className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <Label className="text-xs">Product</Label>
                    <select
                      aria-label="Adjustment product"
                      value={adjProductId}
                      onChange={(e) => setAdjProductId(e.target.value)}
                      className="mt-1 h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                    >
                      {bundle.products
                        .filter((p) => p.track_inventory)
                        .map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name} (base: {p.base_unit_code})
                          </option>
                        ))}
                    </select>
                  </div>
                  <div>
                    <Label className="text-xs">Movement Type</Label>
                    <select
                      aria-label="Movement type"
                      value={adjType}
                      onChange={(e) =>
                        setAdjType(
                          e.target.value as "PURCHASE" | "WASTAGE" | "EXPIRED" | "ADJUSTMENT"
                        )
                      }
                      className="mt-1 h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                    >
                      <option value="WASTAGE">WASTAGE (Spillage / Damage)</option>
                      <option value="EXPIRED">EXPIRED (Write-off)</option>
                      <option value="ADJUSTMENT">ADJUSTMENT (Audit Count)</option>
                      <option value="PURCHASE">PURCHASE (Quick Manual Stock-In)</option>
                    </select>
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <Label className="text-xs">
                      Quantity (in {unitById.get(productById.get(adjProductId)?.base_unit_id ?? "")?.code ?? "base"})
                    </Label>
                    <Input
                      aria-label="Adjustment quantity"
                      inputMode="decimal"
                      value={adjQty}
                      onChange={(e) => setAdjQty(e.target.value)}
                      required
                      className="mt-1 h-9 font-mono text-sm"
                    />
                  </div>
                  {adjType === "ADJUSTMENT" ? (
                    <div>
                      <Label className="text-xs">Direction</Label>
                      <select
                        aria-label="Adjustment direction"
                        value={adjDirection}
                        onChange={(e) => setAdjDirection(e.target.value as "add" | "deduct")}
                        className="mt-1 h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                      >
                        <option value="deduct">Deduct (-)</option>
                        <option value="add">Add (+)</option>
                      </select>
                    </div>
                  ) : null}
                  <div>
                    <Label className="text-xs">Unit Cost (optional ₹)</Label>
                    <Input
                      inputMode="decimal"
                      value={adjUnitCost}
                      onChange={(e) => setAdjUnitCost(e.target.value)}
                      className="mt-1 h-9 font-mono text-sm"
                    />
                  </div>
                </div>

                <div>
                  <Label className="text-xs">Reason / Audit Notes</Label>
                  <Input
                    value={adjNotes}
                    onChange={(e) => setAdjNotes(e.target.value)}
                    placeholder="e.g. Torn sack / Physical count variance"
                    className="mt-1 h-9 text-sm"
                  />
                </div>

                <label className="flex items-center gap-2 text-xs text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={adjAllowNeg}
                    onChange={(e) => setAdjAllowNeg(e.target.checked)}
                  />
                  Allow negative balance (emergency override)
                </label>

                <Button
                  type="submit"
                  className="w-full"
                  disabled={!canWrite || submittingAdj || !adjProductId}
                  data-testid="record-adjustment-btn"
                >
                  {submittingAdj ? "Saving..." : `Record ${adjType}`}
                </Button>
              </form>
            </CardContent>
          </Card>
        ) : null}

        {activeTab === "ledger" ? (
          <div className="grid gap-5 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Stock On Hand ({bundle.balances.length})</CardTitle>
                <CardDescription>Live transactional balances in base units</CardDescription>
              </CardHeader>
              <CardContent className="max-h-[500px] overflow-y-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b text-left text-muted-foreground">
                      <th className="py-2">Product</th>
                      <th className="py-2 text-right">On Hand</th>
                      <th className="py-2 text-right">Avg Cost</th>
                      <th className="py-2 text-right">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bundle.balances.map((b) => (
                      <tr key={b.product_id} className="border-b">
                        <td className="py-2 font-medium">{b.product_name}</td>
                        <td className="py-2 text-right font-mono">
                          {b.qty_on_hand_base} {b.base_unit_code}
                        </td>
                        <td className="py-2 text-right font-mono">₹{b.avg_cost}</td>
                        <td className="py-2 text-right">
                          {b.is_low_stock ? (
                            <Badge variant="outline" className="border-amber-400 text-amber-800 text-[10px]">
                              Low Stock
                            </Badge>
                          ) : (
                            <Badge variant="secondary" className="text-[10px]">OK</Badge>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Append-Only Stock Ledger (Latest 50)</CardTitle>
                <CardDescription>Single source of truth across sales, purchases, returns &amp; wastage</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 max-h-[500px] overflow-y-auto">
                {bundle.ledger.map((ev) => {
                  const prod = productById.get(ev.product_id);
                  const positive = Number(ev.qty_delta_base) > 0;
                  return (
                    <div
                      key={ev.id}
                      className="flex items-center justify-between rounded border px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 font-medium">
                          {positive ? (
                            <ArrowUpRight className="h-3.5 w-3.5 text-emerald-600" />
                          ) : (
                            <ArrowDownRight className="h-3.5 w-3.5 text-rose-600" />
                          )}
                          <span>{prod?.name ?? ev.product_id.slice(0, 8)}</span>
                          <Badge variant="outline" className="text-[10px]">
                            {ev.movement_type}
                          </Badge>
                        </div>
                        {ev.notes ? (
                          <p className="truncate text-[11px] text-muted-foreground">{ev.notes}</p>
                        ) : null}
                      </div>
                      <span
                        className={`font-mono font-semibold ${
                          positive ? "text-emerald-700" : "text-rose-700"
                        }`}
                      >
                        {positive ? `+${ev.qty_delta_base}` : ev.qty_delta_base}
                      </span>
                    </div>
                  );
                })}
              </CardContent>
            </Card>
          </div>
        ) : null}
      </main>
    </div>
  );
}
