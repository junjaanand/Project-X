"use client";

import {
  CheckCircle2,
  MessageCircle,
  Plus,
  Printer,
  RefreshCw,
  Search,
  Users,
  Wallet,
} from "lucide-react";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { AppNavHeader } from "@/components/app-nav-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiFetch } from "@/core/auth/client";
import { formatPaise, parsePaise } from "@/core/money/gst";
import {
  CollectionReceiptOut,
  CustomerLedgerDetailOut,
  CustomerOut,
  SupplierOut,
} from "@/core/parties/types";
import { useStoreConfig } from "@/core/store-config/context";

interface PartiesBundle {
  customers: CustomerOut[];
  suppliers: SupplierOut[];
}

async function fetchPartiesBundle(): Promise<PartiesBundle> {
  const [customers, suppliers] = await Promise.all([
    apiFetch<CustomerOut[]>("/api/v1/customers"),
    apiFetch<SupplierOut[]>("/api/v1/suppliers"),
  ]);
  return { customers, suppliers };
}

export function PartiesWorkspace() {
  const { store, config, loading, error, refreshStore } = useStoreConfig();

  const [bundle, setBundle] = useState<PartiesBundle | null>(null);
  const [loadingData, setLoadingData] = useState(true);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tab, setTab] = useState<"customers" | "suppliers">("customers");

  // Search & filter
  const [custSearch, setCustSearch] = useState("");
  const [udhaarOnly, setUdhaarOnly] = useState(false);

  // Add Customer form
  const [showAddCust, setShowAddCust] = useState(false);
  const [custName, setCustName] = useState("");
  const [custPhone, setCustPhone] = useState("");
  const [custGstin, setCustGstin] = useState("");
  const [custLimit, setCustLimit] = useState("");
  const [savingCust, setSavingCust] = useState(false);

  // Selected customer ledger detail
  const [selectedCustId, setSelectedCustId] = useState<string | null>(null);
  const [ledgerDetail, setLedgerDetail] = useState<CustomerLedgerDetailOut | null>(null);
  const [loadingLedger, setLoadingLedger] = useState(false);

  // Collection form & receipt
  const [collectAmount, setCollectAmount] = useState("");
  const [collectMode, setCollectMode] = useState<"cash" | "upi" | "card">("cash");
  const [collectRef, setCollectRef] = useState("");
  const [collectNotes, setCollectNotes] = useState("");
  const [collecting, setCollecting] = useState(false);
  const [receipt, setReceipt] = useState<CollectionReceiptOut | null>(null);

  // Add supplier
  const [supName, setSupName] = useState("");
  const [supPhone, setSupPhone] = useState("");
  const [supGstin, setSupGstin] = useState("");
  const [savingSup, setSavingSup] = useState(false);

  const reloadBundle = useCallback(async () => {
    try {
      const next = await fetchPartiesBundle();
      setBundle(next);
      setActionError(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to load parties.");
    } finally {
      setLoadingData(false);
    }
  }, []);

  const loadLedger = useCallback(async (customerId: string) => {
    setLoadingLedger(true);
    try {
      const detail = await apiFetch<CustomerLedgerDetailOut>(
        `/api/v1/customers/${customerId}/ledger`
      );
      setLedgerDetail(detail);
      setCollectAmount(
        Number(detail.customer.balance_due) > 0 ? detail.customer.balance_due : ""
      );
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to load customer khata.");
    } finally {
      setLoadingLedger(false);
    }
  }, []);

  useEffect(() => {
    if (!store) return;
    let active = true;
    fetchPartiesBundle()
      .then((next) => {
        if (!active) return;
        setBundle(next);
        setActionError(null);
      })
      .catch((err) => {
        if (!active) return;
        setActionError(err instanceof Error ? err.message : "Failed to load parties.");
      })
      .finally(() => {
        if (active) setLoadingData(false);
      });
    return () => {
      active = false;
    };
  }, [store]);

  useEffect(() => {
    if (!selectedCustId) {
      return;
    }
    let active = true;
    apiFetch<CustomerLedgerDetailOut>(`/api/v1/customers/${selectedCustId}/ledger`)
      .then((detail) => {
        if (!active) return;
        setLedgerDetail(detail);
        setCollectAmount(
          Number(detail.customer.balance_due) > 0 ? detail.customer.balance_due : ""
        );
      })
      .catch((err) => {
        if (!active) return;
        setActionError(err instanceof Error ? err.message : "Failed to load customer khata.");
      })
      .finally(() => {
        if (active) setLoadingLedger(false);
      });
    return () => {
      active = false;
    };
  }, [selectedCustId]);

  const filteredCustomers = useMemo(() => {
    const q = custSearch.trim().toLowerCase();
    return (bundle?.customers ?? []).filter((c) => {
      if (udhaarOnly && Number(c.balance_due) <= 0) return false;
      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        (c.phone?.toLowerCase().includes(q) ?? false) ||
        (c.gstin?.toLowerCase().includes(q) ?? false)
      );
    });
  }, [bundle?.customers, custSearch, udhaarOnly]);

  const udhaarSummary = useMemo(() => {
    let totalDuePaise = 0n;
    let activeDebtors = 0;
    for (const c of bundle?.customers ?? []) {
      const due = parsePaise(c.balance_due || "0");
      if (due > 0n) {
        totalDuePaise += due;
        activeDebtors += 1;
      }
    }
    return {
      totalDue: formatPaise(totalDuePaise),
      activeDebtors,
      totalCustomers: bundle?.customers.length ?? 0,
    };
  }, [bundle?.customers]);

  async function handleCreateCustomer(e: FormEvent) {
    e.preventDefault();
    if (!custName.trim()) return;
    setSavingCust(true);
    setActionError(null);
    setNotice(null);
    try {
      const created = await apiFetch<CustomerOut>("/api/v1/customers", {
        method: "POST",
        body: JSON.stringify({
          name: custName.trim(),
          phone: custPhone.trim() || null,
          gstin: custGstin.trim().toUpperCase() || null,
          credit_limit: custLimit.trim() || null,
        }),
      });
      setCustName("");
      setCustPhone("");
      setCustGstin("");
      setCustLimit("");
      setShowAddCust(false);
      setNotice(`Customer "${created.name}" added.`);
      await reloadBundle();
      setSelectedCustId(created.id);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to create customer.");
    } finally {
      setSavingCust(false);
    }
  }

  async function handleCollectUdhaar(e: FormEvent) {
    e.preventDefault();
    if (!ledgerDetail) return;
    setCollecting(true);
    setActionError(null);
    setNotice(null);
    try {
      const col = await apiFetch<CollectionReceiptOut>(
        `/api/v1/customers/${ledgerDetail.customer.id}/collections`,
        {
          method: "POST",
          body: JSON.stringify({
            amount: collectAmount,
            payment_mode: collectMode,
            reference_code: collectRef.trim() || null,
            notes: collectNotes.trim() || null,
          }),
        }
      );
      setReceipt(col);
      setCollectRef("");
      setCollectNotes("");
      setNotice(
        `Collected ₹${col.amount_collected} (${col.receipt_number}). Remaining balance: ₹${col.new_balance}`
      );
      await reloadBundle();
      await loadLedger(ledgerDetail.customer.id);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Udhaar collection failed.");
    } finally {
      setCollecting(false);
    }
  }

  async function handleCreateSupplier(e: FormEvent) {
    e.preventDefault();
    if (!supName.trim()) return;
    setSavingSup(true);
    setActionError(null);
    try {
      const created = await apiFetch<SupplierOut>("/api/v1/suppliers", {
        method: "POST",
        body: JSON.stringify({
          name: supName.trim(),
          phone: supPhone.trim() || null,
          gstin: supGstin.trim().toUpperCase() || null,
        }),
      });
      setSupName("");
      setSupPhone("");
      setSupGstin("");
      setNotice(`Supplier "${created.name}" added.`);
      await reloadBundle();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to create supplier.");
    } finally {
      setSavingSup(false);
    }
  }

  if (loading || loadingData) {
    return (
      <main className="mx-auto flex min-h-screen max-w-6xl items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">Loading Parties &amp; Udhaar Khata...</p>
      </main>
    );
  }

  if (error || !store || !config || !bundle) {
    return (
      <main className="mx-auto flex min-h-screen max-w-xl flex-col items-center justify-center gap-3 p-6">
        <p className="text-sm text-destructive">{error ?? actionError ?? "Store unavailable."}</p>
        <Button type="button" variant="outline" onClick={() => void refreshStore()}>
          Retry
        </Button>
      </main>
    );
  }

  const canCollect = ["owner", "manager", "cashier"].includes(store.role);

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <AppNavHeader
        title="Parties & Udhaar Khata"
        subtitle="Customer credit balances, collection receipts (COL-xxxx), WhatsApp UPI reminders & suppliers"
        actions={
          <Button type="button" size="sm" variant="outline" onClick={() => void reloadBundle()}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            Refresh
          </Button>
        }
      />

      <main className="mx-auto flex w-full max-w-[1440px] flex-1 flex-col gap-5 px-4 py-6 sm:px-6">
        {notice ? (
          <div
            data-testid="parties-notice"
            className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-900"
          >
            {notice}
          </div>
        ) : null}
        {actionError ? (
          <div className="rounded-md border border-destructive/40 bg-destructive/10 px-4 py-2.5 text-sm text-destructive">
            {actionError}
          </div>
        ) : null}

        {!config.modules.udhaar_credit ? (
          <div className="rounded-md border border-amber-400 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
            Notice: Udhaar Credit module is currently OFF for this store (directory remains active; enable{" "}
            <code>udhaar_credit</code> in Workspace Settings to accept credit sales).
          </div>
        ) : null}

        {/* Summary KPI Strip */}
        <section className="grid gap-4 sm:grid-cols-3">
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Total Udhaar Receivable</CardDescription>
              <CardTitle className="font-mono text-2xl text-amber-700" data-testid="total-udhaar-due">
                ₹{udhaarSummary.totalDue}
              </CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Customers with Pending Balance</CardDescription>
              <CardTitle className="text-2xl">{udhaarSummary.activeDebtors}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Saved Customers / Suppliers</CardDescription>
              <CardTitle className="text-2xl">
                {udhaarSummary.totalCustomers} / {bundle.suppliers.length}
              </CardTitle>
            </CardHeader>
          </Card>
        </section>

        <div className="flex flex-wrap gap-2 border-b pb-2">
          <Button
            type="button"
            size="sm"
            variant={tab === "customers" ? "default" : "outline"}
            onClick={() => setTab("customers")}
          >
            <Wallet className="mr-1.5 h-3.5 w-3.5" />
            Customers &amp; Udhaar Khata
          </Button>
          <Button
            type="button"
            size="sm"
            variant={tab === "suppliers" ? "default" : "outline"}
            onClick={() => setTab("suppliers")}
          >
            <Users className="mr-1.5 h-3.5 w-3.5" />
            Suppliers Directory ({bundle.suppliers.length})
          </Button>
        </div>

        {tab === "customers" ? (
          <div className="grid gap-5 lg:grid-cols-12">
            {/* Customer List */}
            <Card className="lg:col-span-6">
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle>Customers ({filteredCustomers.length})</CardTitle>
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => setShowAddCust((v) => !v)}
                  >
                    <Plus className="mr-1 h-3.5 w-3.5" />
                    {showAddCust ? "Cancel" : "Add Customer"}
                  </Button>
                </div>

                {showAddCust ? (
                  <form
                    onSubmit={(e) => void handleCreateCustomer(e)}
                    className="mt-3 grid gap-2 rounded-lg border bg-muted/30 p-3 sm:grid-cols-2"
                  >
                    <Input
                      value={custName}
                      onChange={(e) => setCustName(e.target.value)}
                      placeholder="Full Name *"
                      required
                      className="h-8 text-xs"
                    />
                    <Input
                      value={custPhone}
                      onChange={(e) => setCustPhone(e.target.value)}
                      placeholder="WhatsApp Mobile"
                      className="h-8 text-xs"
                    />
                    <Input
                      value={custLimit}
                      onChange={(e) => setCustLimit(e.target.value)}
                      placeholder="Credit Limit ₹ (optional)"
                      className="h-8 text-xs"
                    />
                    <Input
                      value={custGstin}
                      onChange={(e) => setCustGstin(e.target.value)}
                      placeholder="GSTIN (optional)"
                      className="h-8 text-xs uppercase"
                    />
                    <div className="sm:col-span-2 flex justify-end">
                      <Button type="submit" size="sm" disabled={savingCust}>
                        {savingCust ? "Saving..." : "Save Customer"}
                      </Button>
                    </div>
                  </form>
                ) : null}

                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <div className="relative flex-1 min-w-[200px]">
                    <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
                    <Input
                      value={custSearch}
                      onChange={(e) => setCustSearch(e.target.value)}
                      placeholder="Search by name, phone..."
                      className="h-8 pl-8 text-xs"
                    />
                  </div>
                  <label className="flex items-center gap-1.5 text-xs">
                    <input
                      type="checkbox"
                      checked={udhaarOnly}
                      onChange={(e) => setUdhaarOnly(e.target.checked)}
                    />
                    <span>Pending Dues Only</span>
                  </label>
                </div>
              </CardHeader>

              <CardContent className="space-y-2 max-h-[540px] overflow-y-auto">
                {filteredCustomers.length === 0 ? (
                  <p className="py-8 text-center text-xs text-muted-foreground">
                    No customers match your filter. Add a customer above or during billing.
                  </p>
                ) : (
                  filteredCustomers.map((c) => {
                    const due = Number(c.balance_due);
                    const isSelected = c.id === selectedCustId;
                    return (
                      <div
                        key={c.id}
                        data-testid={`customer-row-${c.name}`}
                        className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 text-xs transition ${
                          isSelected ? "border-primary bg-primary/5" : "hover:border-primary/40"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            setReceipt(null);
                            setSelectedCustId(c.id);
                          }}
                          className="flex-1 text-left"
                        >
                          <div className="font-medium text-sm">{c.name}</div>
                          <div className="text-muted-foreground">
                            {c.phone ?? "No phone"}
                            {c.credit_limit ? ` · Limit ₹${c.credit_limit}` : ""}
                          </div>
                        </button>

                        <div className="flex items-center gap-2">
                          <Badge
                            variant={due > 0 ? "outline" : "secondary"}
                            className={`font-mono ${
                              due > 0 ? "border-amber-500 bg-amber-50 text-amber-900" : ""
                            }`}
                          >
                            {due > 0 ? `Due ₹${c.balance_due}` : "Settled"}
                          </Badge>

                          {c.whatsapp_reminder_url ? (
                            <a
                              href={c.whatsapp_reminder_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              data-testid={`wa-remind-${c.name}`}
                              className="inline-flex h-7 items-center gap-1 rounded-md border border-emerald-500 bg-emerald-50 px-2 text-[11px] font-medium text-emerald-800 hover:bg-emerald-100"
                            >
                              <MessageCircle className="h-3 w-3" />
                              Remind
                            </a>
                          ) : null}

                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            className="h-7 px-2 text-[11px]"
                            onClick={() => {
                              setReceipt(null);
                              setSelectedCustId(c.id);
                            }}
                          >
                            Open Khata
                          </Button>
                        </div>
                      </div>
                    );
                  })
                )}
              </CardContent>
            </Card>

            {/* Right: Khata Ledger + Collection Form + Receipt */}
            <div className="space-y-4 lg:col-span-6">
              {loadingLedger ? (
                <Card>
                  <CardContent className="py-12 text-center text-xs text-muted-foreground">
                    Loading customer khata...
                  </CardContent>
                </Card>
              ) : ledgerDetail ? (
                <>
                  <Card>
                    <CardHeader>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <CardTitle>{ledgerDetail.customer.name} — Khata Ledger</CardTitle>
                          <CardDescription>
                            {ledgerDetail.customer.phone ?? "No phone"} · Debited ₹
                            {ledgerDetail.customer.total_debited} · Collected/Credited ₹
                            {ledgerDetail.customer.total_credited}
                          </CardDescription>
                        </div>
                        <Badge
                          variant="outline"
                          data-testid="selected-customer-due"
                          className="font-mono text-sm border-amber-500 bg-amber-50 text-amber-900"
                        >
                          Balance Due: ₹{ledgerDetail.customer.balance_due}
                        </Badge>
                      </div>
                    </CardHeader>
                    <CardContent className="space-y-4">
                      {canCollect && Number(ledgerDetail.customer.balance_due) > 0 ? (
                        <form
                          onSubmit={(e) => void handleCollectUdhaar(e)}
                          className="space-y-3 rounded-lg border bg-muted/20 p-3"
                        >
                          <div className="flex items-center justify-between">
                            <span className="text-xs font-semibold">Collect Udhaar Payment</span>
                            {ledgerDetail.customer.whatsapp_reminder_url ? (
                              <a
                                href={ledgerDetail.customer.whatsapp_reminder_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 hover:underline"
                              >
                                <MessageCircle className="h-3.5 w-3.5" />
                                Send WhatsApp UPI Reminder
                              </a>
                            ) : null}
                          </div>

                          <div className="grid gap-2 sm:grid-cols-3">
                            <div>
                              <Label className="text-[11px]">Amount (₹) *</Label>
                              <Input
                                aria-label="Collection amount"
                                inputMode="decimal"
                                value={collectAmount}
                                onChange={(e) => setCollectAmount(e.target.value)}
                                required
                                className="mt-1 h-8 font-mono text-xs"
                              />
                            </div>
                            <div>
                              <Label className="text-[11px]">Mode</Label>
                              <select
                                aria-label="Collection mode"
                                value={collectMode}
                                onChange={(e) =>
                                  setCollectMode(e.target.value as "cash" | "upi" | "card")
                                }
                                className="mt-1 h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                              >
                                <option value="cash">Cash</option>
                                <option value="upi">UPI</option>
                                <option value="card">Card</option>
                              </select>
                            </div>
                            <div>
                              <Label className="text-[11px]">UTR / Ref</Label>
                              <Input
                                value={collectRef}
                                onChange={(e) => setCollectRef(e.target.value)}
                                placeholder="Optional ref"
                                className="mt-1 h-8 text-xs"
                              />
                            </div>
                          </div>

                          <div className="flex items-center gap-2">
                            <Input
                              value={collectNotes}
                              onChange={(e) => setCollectNotes(e.target.value)}
                              placeholder="Collection note (optional)"
                              className="h-8 flex-1 text-xs"
                            />
                            <Button
                              type="submit"
                              size="sm"
                              disabled={collecting}
                              data-testid="collect-udhaar-btn"
                            >
                              {collecting ? "Recording..." : "Collect & Issue Receipt"}
                            </Button>
                          </div>
                        </form>
                      ) : null}

                      {receipt ? (
                        <div
                          data-testid="collection-receipt-card"
                          className="rounded-lg border-2 border-emerald-500 bg-emerald-50/40 p-4 text-xs space-y-2"
                        >
                          <div className="flex items-center justify-between">
                            <div className="flex items-center gap-1.5 font-semibold text-emerald-900">
                              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                              Collection Receipt · {receipt.receipt_number}
                            </div>
                            <div className="no-print flex gap-1.5">
                              {receipt.whatsapp_url ? (
                                <a
                                  href={receipt.whatsapp_url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-flex h-7 items-center gap-1 rounded border border-emerald-600 bg-white px-2 text-[11px] font-medium text-emerald-800"
                                >
                                  <MessageCircle className="h-3 w-3" />
                                  WhatsApp Receipt
                                </a>
                              ) : null}
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                className="h-7 px-2 text-[11px]"
                                onClick={() => window.print()}
                              >
                                <Printer className="mr-1 h-3 w-3" />
                                Print
                              </Button>
                            </div>
                          </div>
                          <div className="grid grid-cols-2 gap-1 text-[11px]">
                            <span>Customer: {receipt.customer_name}</span>
                            <span className="text-right font-mono">
                              Mode: {receipt.payment_mode.toUpperCase()}
                            </span>
                            <span>Previous Balance: ₹{receipt.previous_balance}</span>
                            <span className="text-right font-mono font-bold text-emerald-800">
                              Collected: ₹{receipt.amount_collected}
                            </span>
                            <span className="font-semibold">
                              New Balance Due: ₹{receipt.new_balance}
                            </span>
                          </div>
                        </div>
                      ) : null}

                      {/* Append-Only Ledger Entries */}
                      <div className="space-y-1.5 max-h-[340px] overflow-y-auto">
                        {ledgerDetail.entries.length === 0 ? (
                          <p className="py-6 text-center text-xs text-muted-foreground">
                            No credit or collection transactions recorded yet for this customer.
                          </p>
                        ) : (
                          ledgerDetail.entries.map((e) => (
                            <div
                              key={e.id}
                              className="flex items-center justify-between rounded border px-3 py-2 text-xs"
                            >
                              <div>
                                <div className="flex items-center gap-1.5 font-medium">
                                  <Badge
                                    variant={e.entry_type === "debit" ? "outline" : "secondary"}
                                    className="text-[10px]"
                                  >
                                    {e.entry_type === "debit" ? "SALE (+DUE)" : "CREDIT (-DUE)"}
                                  </Badge>
                                  {e.receipt_number ? (
                                    <span className="font-mono text-[11px]">{e.receipt_number}</span>
                                  ) : null}
                                  {e.payment_mode ? (
                                    <span className="text-muted-foreground uppercase text-[10px]">
                                      {e.payment_mode}
                                    </span>
                                  ) : null}
                                </div>
                                <p className="text-[11px] text-muted-foreground">
                                  {e.notes ?? e.reference_type}
                                </p>
                              </div>
                              <span
                                className={`font-mono font-bold ${
                                  e.entry_type === "debit" ? "text-amber-700" : "text-emerald-700"
                                }`}
                              >
                                {e.entry_type === "debit" ? `+₹${e.amount}` : `-₹${e.amount}`}
                              </span>
                            </div>
                          ))
                        )}
                      </div>
                    </CardContent>
                  </Card>
                </>
              ) : (
                <Card>
                  <CardContent className="py-16 text-center text-sm text-muted-foreground">
                    Select any customer on the left to inspect their Udhaar Khata, send a WhatsApp
                    payment reminder, or record a collection receipt.
                  </CardContent>
                </Card>
              )}
            </div>
          </div>
        ) : (
          <div className="grid gap-5 lg:grid-cols-12">
            <Card className="lg:col-span-4">
              <CardHeader>
                <CardTitle>Add Supplier</CardTitle>
                <CardDescription>Wholesale distributors &amp; vendors</CardDescription>
              </CardHeader>
              <CardContent>
                <form onSubmit={(e) => void handleCreateSupplier(e)} className="space-y-3">
                  <div>
                    <Label className="text-xs">Supplier Name *</Label>
                    <Input
                      value={supName}
                      onChange={(e) => setSupName(e.target.value)}
                      required
                      className="mt-1 h-8 text-xs"
                    />
                  </div>
                  <div>
                    <Label className="text-xs">Phone</Label>
                    <Input
                      value={supPhone}
                      onChange={(e) => setSupPhone(e.target.value)}
                      className="mt-1 h-8 text-xs"
                    />
                  </div>
                  <div>
                    <Label className="text-xs">GSTIN</Label>
                    <Input
                      value={supGstin}
                      onChange={(e) => setSupGstin(e.target.value)}
                      className="mt-1 h-8 text-xs uppercase"
                    />
                  </div>
                  <Button type="submit" size="sm" className="w-full" disabled={savingSup}>
                    {savingSup ? "Saving..." : "Create Supplier"}
                  </Button>
                </form>
              </CardContent>
            </Card>

            <Card className="lg:col-span-8">
              <CardHeader>
                <CardTitle>Suppliers ({bundle.suppliers.length})</CardTitle>
                <CardDescription>Total purchases &amp; outstanding payable balance</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {bundle.suppliers.length === 0 ? (
                  <p className="py-8 text-center text-xs text-muted-foreground">
                    No suppliers added yet.
                  </p>
                ) : (
                  bundle.suppliers.map((s) => (
                    <div
                      key={s.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 text-xs"
                    >
                      <div>
                        <div className="font-medium text-sm">{s.name}</div>
                        <div className="text-muted-foreground">
                          {s.phone ?? "No phone"} · {s.purchase_count} bills · Purchased ₹
                          {s.total_purchased}
                        </div>
                      </div>
                      <Badge
                        variant={Number(s.balance_payable) > 0 ? "outline" : "secondary"}
                        className="font-mono"
                      >
                        Payable: ₹{s.balance_payable}
                      </Badge>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
          </div>
        )}
      </main>
    </div>
  );
}
