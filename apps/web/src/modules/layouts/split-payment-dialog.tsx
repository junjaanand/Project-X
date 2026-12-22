"use client";

import { ActiveStoreDetailsResponse, apiFetch } from "@/core/auth/client";
import { UnitConversionOut } from "@/core/catalog/types";
import {
  NegativeStockAlert,
  checkoutWithOfflineFallback,
} from "@/core/offline/sync-worker";

import { CheckCircle2, Plus, Trash2, WifiOff, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { InvoiceCalcResult, formatInrDisplay, formatPaise, parsePaise } from "@/core/money/gst";
import { CustomerOut } from "@/core/parties/types";
import { CartLineItem } from "@/core/pos/cart";
import { CustomerPicker } from "@/modules/parties/customer-picker";
import { ThermalReceiptView } from "@/modules/receipts/thermal-receipt";
import { InvoiceRecord } from "@/modules/receipts/types";

type PaymentMethod = "cash" | "upi" | "card" | "udhaar";

interface TenderRow {
  id: string;
  method: PaymentMethod;
  amount: string;
  referenceCode: string;
}

function safePaise(raw: string): bigint {
  try {
    const val = parsePaise(raw || "0");
    return val > 0n ? val : 0n;
  } catch {
    return 0n;
  }
}

export function SplitPaymentDialog({
  open,
  onClose,
  onCompleted,
  onQueuedOffline,
  store,
  conversions,
  lines,
  totals,
  billDiscount,
  customerId,
  customers,
  onCustomerSelected,
  onCustomerCreated,
  buyerName,
  buyerPhone,
  buyerGstin,
  placeOfSupplyState,
  allowNegativeStock,
  udhaarEnabled,
  receiptFormat,
  resumedDraft,
  draftDirty,
  existingInvoiceId,
  waiveServiceCharge,
  extraMetadata,
  doneButtonLabel = "New Bill",
}: {
  open: boolean;
  onClose: () => void;
  onCompleted: () => void;
  onQueuedOffline?: (result: {
    invoice: InvoiceRecord;
    queuedOffline: boolean;
    isProvisionalOffline: boolean;
    negativeStockAlerts: NegativeStockAlert[];
  }) => void;
  store: ActiveStoreDetailsResponse;
  conversions: UnitConversionOut[];
  lines: CartLineItem[];
  totals: InvoiceCalcResult;
  billDiscount: string;
  customerId?: string | null;
  customers?: CustomerOut[];
  onCustomerSelected?: (customer: CustomerOut | null) => void;
  onCustomerCreated?: (customer: CustomerOut) => void;
  buyerName: string;
  buyerPhone: string;
  buyerGstin: string;
  placeOfSupplyState: string;
  allowNegativeStock: boolean;
  udhaarEnabled: boolean;
  receiptFormat: "thermal_58mm" | "thermal_80mm" | "a4_pdf";
  resumedDraft: { orderId: string; version: number } | null;
  draftDirty: boolean;
  existingInvoiceId?: string | null;
  waiveServiceCharge?: boolean;
  extraMetadata?: Record<string, unknown>;
  doneButtonLabel?: string;
}) {
  const [tenders, setTenders] = useState<TenderRow[]>(() => [
    { id: "t-1", method: "cash", amount: totals.grand_total, referenceCode: "" },
  ]);
  const [cashTenderedInput, setCashTenderedInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [issuedInvoice, setIssuedInvoice] = useState<InvoiceRecord | null>(null);
  const [issuedMeta, setIssuedMeta] = useState<{
    queuedOffline: boolean;
    isProvisionalOffline: boolean;
    negativeStockAlerts: NegativeStockAlert[];
  } | null>(null);
  const [localCustomerId, setLocalCustomerId] = useState<string | null>(customerId ?? null);
  const [localCustomers, setLocalCustomers] = useState<CustomerOut[]>(customers ?? []);

  useEffect(() => {
    if (!open || !udhaarEnabled || customers !== undefined) return;
    let active = true;
    apiFetch<CustomerOut[]>("/api/v1/customers")
      .then((rows) => {
        if (active) setLocalCustomers(rows);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [open, udhaarEnabled, customers]);

  const effectiveCustomerId = customerId !== undefined ? customerId : localCustomerId;
  const effectiveCustomers = customers && customers.length > 0 ? customers : localCustomers;
  const hasUdhaarTender = useMemo(() => tenders.some((t) => t.method === "udhaar"), [tenders]);

  const grandTotalPaise = totals.grand_total_paise;

  const { sumPaise, remainingPaise, cashTenderPaise } = useMemo(() => {
    let sum = 0n;
    let cashSum = 0n;
    for (const t of tenders) {
      const p = safePaise(t.amount);
      sum += p;
      if (t.method === "cash") cashSum += p;
    }
    return {
      sumPaise: sum,
      remainingPaise: grandTotalPaise - sum,
      cashTenderPaise: cashSum,
    };
  }, [tenders, grandTotalPaise]);

  const cashChangePaise = useMemo(() => {
    if (!cashTenderedInput.trim()) return 0n;
    const given = safePaise(cashTenderedInput);
    return given > cashTenderPaise ? given - cashTenderPaise : 0n;
  }, [cashTenderedInput, cashTenderPaise]);

  if (!open) return null;

  const thermalWidth: "58mm" | "80mm" = receiptFormat === "thermal_58mm" ? "58mm" : "80mm";

  function applyPresetSplit(mode: "cash" | "upi" | "card" | "cash_upi") {
    setError(null);
    if (mode === "cash_upi") {
      const half = grandTotalPaise / 2n;
      const other = grandTotalPaise - half;
      setTenders([
        { id: "t-1", method: "cash", amount: formatPaise(half), referenceCode: "" },
        { id: "t-2", method: "upi", amount: formatPaise(other), referenceCode: "" },
      ]);
      return;
    }
    setTenders([{ id: "t-1", method: mode, amount: totals.grand_total, referenceCode: "" }]);
  }

  function addTenderRow() {
    const fill = remainingPaise > 0n ? formatPaise(remainingPaise) : "0.00";
    setTenders((prev) => [
      ...prev,
      {
        id: `t-${prev.length + 1}-${Date.now()}`,
        method: "upi",
        amount: fill,
        referenceCode: "",
      },
    ]);
  }

  function updateTender(id: string, patch: Partial<TenderRow>) {
    setTenders((prev) => prev.map((row) => (row.id === id ? { ...row, ...patch } : row)));
  }

  function removeTender(id: string) {
    setTenders((prev) => (prev.length > 1 ? prev.filter((r) => r.id !== id) : prev));
  }

  async function finalizeOrderAndPay(skipPayment: boolean) {
    setError(null);

    if (!skipPayment) {
      if (sumPaise <= 0n) {
        setError("Enter payment amounts or choose Bill Unpaid.");
        return;
      }
      if (sumPaise > grandTotalPaise) {
        setError("Total payment cannot exceed invoice grand total.");
        return;
      }
      if (hasUdhaarTender && !effectiveCustomerId && !buyerName.trim() && !buyerPhone.trim()) {
        setError("Select or create a Customer account before recording an Udhaar (Credit) sale.");
        return;
      }
    }

    setSubmitting(true);
    try {
      const validTenders = skipPayment
        ? []
        : tenders.filter((t) => safePaise(t.amount) > 0n);

      const pickedCust = effectiveCustomers.find((c) => c.id === effectiveCustomerId) ?? null;
      const res = await checkoutWithOfflineFallback({
        store,
        lines,
        totals,
        billDiscount,
        customerId: effectiveCustomerId,
        buyerName: buyerName.trim() || pickedCust?.name || "",
        buyerPhone: buyerPhone.trim() || pickedCust?.phone || "",
        buyerGstin: buyerGstin.trim() || pickedCust?.gstin || "",
        placeOfSupplyState,
        allowNegativeStock,
        payments: validTenders.map((t) => ({
          method: t.method,
          amount: formatPaise(safePaise(t.amount)),
          referenceCode: t.referenceCode.trim() || null,
        })),
        conversions,
        resumedDraft,
        draftDirty,
        existingInvoiceId,
        waiveServiceCharge,
        extraMetadata,
      });

      setIssuedMeta({
        queuedOffline: res.queuedOffline,
        isProvisionalOffline: res.isProvisionalOffline,
        negativeStockAlerts: res.negativeStockAlerts,
      });
      setIssuedInvoice(res.invoice);
      onQueuedOffline?.(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Checkout failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-black/55 p-4 print:static print:block print:bg-white print:p-0"
      role="dialog"
      aria-modal="true"
      aria-label={issuedInvoice ? "Generated Invoice Receipt" : "Split Payment Checkout"}
    >
      <div className="w-full max-w-xl rounded-xl border bg-background p-5 shadow-2xl print:max-w-none print:border-0 print:p-0 print:shadow-none">
        {issuedInvoice ? (
          <div className="space-y-4">
            <div className="no-print flex items-center justify-between border-b pb-3">
              <div className="flex items-center gap-2">
                {issuedMeta?.queuedOffline ? (
                  <WifiOff className="h-5 w-5 text-amber-600" />
                ) : (
                  <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                )}
                <div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <h2 className="text-base font-semibold">
                      Bill Ready · {issuedInvoice.invoice_number}
                    </h2>
                    {issuedMeta?.queuedOffline ? (
                      <Badge variant="outline" className="border-amber-500 text-amber-700 text-[10px]">
                        Saved Offline
                      </Badge>
                    ) : null}
                    {issuedMeta?.isProvisionalOffline ? (
                      <Badge variant="outline" className="border-red-500 text-red-700 text-[10px]">
                        Provisional #
                      </Badge>
                    ) : null}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {issuedMeta?.queuedOffline ? "Offline Grand Total" : "Server Grand Total"}: ₹
                    {issuedInvoice.grand_total} · Paid: ₹{issuedInvoice.paid_total}
                  </p>
                </div>
              </div>
              <Button
                type="button"
                onClick={() => {
                  setIssuedInvoice(null);
                  setIssuedMeta(null);
                  onCompleted();
                }}
                size="sm"
              >
                {doneButtonLabel}
              </Button>
            </div>

            {issuedMeta && issuedMeta.negativeStockAlerts.length > 0 ? (
              <div className="no-print rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                Negative stock warning:{" "}
                {issuedMeta.negativeStockAlerts
                  .map((a) => `${a.product_name} (${a.qty_on_hand_base})`)
                  .join(", ")}
              </div>
            ) : null}

            <ThermalReceiptView invoice={issuedInvoice} width={thermalWidth} />
          </div>
        ) : (
          <div className="no-print space-y-4">
            <div className="flex items-center justify-between border-b pb-3">
              <div>
                <h2 className="text-lg font-semibold">Split Payment &amp; Bill</h2>
                <p className="text-xs text-muted-foreground">
                  {lines.length} item(s) · Payable {formatInrDisplay(grandTotalPaise)}
                </p>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={onClose}
                aria-label="Close payment dialog"
              >
                <X className="h-4 w-4" />
              </Button>
            </div>

            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="outline" size="sm" onClick={() => applyPresetSplit("cash")}>
                Exact Cash
              </Button>
              <Button type="button" variant="outline" size="sm" onClick={() => applyPresetSplit("upi")}>
                Full UPI
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => applyPresetSplit("cash_upi")}
              >
                50/50 Cash + UPI
              </Button>
              <Button type="button" variant="outline" size="sm" onClick={() => applyPresetSplit("card")}>
                Full Card
              </Button>
            </div>

            <div className="space-y-2">
              {tenders.map((row) => (
                <div key={row.id} className="grid grid-cols-12 items-center gap-2">
                  <div className="col-span-4">
                    <select
                      aria-label="Payment method"
                      value={row.method}
                      onChange={(e) =>
                        updateTender(row.id, { method: e.target.value as PaymentMethod })
                      }
                      className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                    >
                      <option value="cash">Cash</option>
                      <option value="upi">UPI</option>
                      <option value="card">Card</option>
                      {udhaarEnabled ? <option value="udhaar">Udhaar (Credit)</option> : null}
                    </select>
                  </div>
                  <div className="col-span-3">
                    <Input
                      type="text"
                      inputMode="decimal"
                      aria-label="Payment amount"
                      value={row.amount}
                      onChange={(e) => updateTender(row.id, { amount: e.target.value })}
                      placeholder="0.00"
                    />
                  </div>
                  <div className="col-span-4">
                    <Input
                      type="text"
                      aria-label="Reference code"
                      value={row.referenceCode}
                      onChange={(e) => updateTender(row.id, { referenceCode: e.target.value })}
                      placeholder={row.method === "upi" ? "UTR / Ref" : "Note (optional)"}
                    />
                  </div>
                  <div className="col-span-1 flex justify-end">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      disabled={tenders.length <= 1}
                      onClick={() => removeTender(row.id)}
                      aria-label="Remove tender"
                    >
                      <Trash2 className="h-4 w-4 text-muted-foreground" />
                    </Button>
                  </div>
                </div>
              ))}

              <Button type="button" variant="outline" size="sm" onClick={addTenderRow}>
                <Plus className="mr-1 h-3.5 w-3.5" />
                Add Split Tender
              </Button>
            </div>

            {udhaarEnabled && hasUdhaarTender ? (
              <CustomerPicker
                compact
                label="Udhaar Khata Customer *"
                customers={effectiveCustomers}
                selectedCustomerId={effectiveCustomerId}
                onSelectCustomer={(cust) => {
                  setLocalCustomerId(cust?.id ?? null);
                  onCustomerSelected?.(cust);
                }}
                onCustomerCreated={(cust) => {
                  setLocalCustomers((prev) => [cust, ...prev]);
                  setLocalCustomerId(cust.id);
                  onCustomerCreated?.(cust);
                  onCustomerSelected?.(cust);
                }}
              />
            ) : null}

            {cashTenderPaise > 0n ? (
              <div className="grid grid-cols-2 items-end gap-3 rounded-md border bg-muted/30 p-3">
                <div>
                  <Label htmlFor="cash-given" className="text-xs">
                    Cash Given by Customer (for Change Calc)
                  </Label>
                  <Input
                    id="cash-given"
                    inputMode="decimal"
                    value={cashTenderedInput}
                    onChange={(e) => setCashTenderedInput(e.target.value)}
                    placeholder={formatPaise(cashTenderPaise)}
                    className="mt-1 h-8"
                  />
                </div>
                <div className="text-right">
                  <div className="text-xs text-muted-foreground">Change to Return</div>
                  <div className="font-mono text-base font-bold text-emerald-700">
                    {formatInrDisplay(cashChangePaise)}
                  </div>
                </div>
              </div>
            ) : null}

            <div className="flex items-center justify-between rounded-md border bg-muted/30 px-3 py-2 text-sm">
              <span>Tendered: {formatInrDisplay(sumPaise)}</span>
              <Badge variant={remainingPaise === 0n ? "default" : "secondary"}>
                {remainingPaise === 0n
                  ? "Exact Match"
                  : remainingPaise > 0n
                    ? `Balance Due: ${formatInrDisplay(remainingPaise)}`
                    : `Over by ${formatInrDisplay(-remainingPaise)}`}
              </Badge>
            </div>

            {error ? (
              <div className="rounded-md border border-destructive/30 bg-destructive/10 p-2.5 text-sm text-destructive">
                {error}
              </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <Button
                type="button"
                variant="outline"
                disabled={submitting}
                onClick={() => void finalizeOrderAndPay(true)}
              >
                Bill Unpaid (Pay Later)
              </Button>
              <div className="flex gap-2">
                <Button type="button" variant="ghost" disabled={submitting} onClick={onClose}>
                  Cancel
                </Button>
                <Button
                  type="button"
                  variant="pay"
                  disabled={submitting}
                  onClick={() => void finalizeOrderAndPay(false)}
                >
                  {submitting ? "Generating Bill..." : "Confirm & Print Bill"}
                </Button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
