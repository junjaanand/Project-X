"use client";

import {
  Ban,
  ExternalLink,
  FileText,
  RefreshCw,
  RotateCcw,
  Search,
} from "lucide-react";
import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { AppNavHeader } from "@/components/app-nav-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiFetch } from "@/core/auth/client";
import { parseScaled } from "@/core/money/gst";
import { useStoreConfig } from "@/core/store-config/context";
import { CreditNoteRecord, InvoiceRecord } from "@/modules/receipts/types";

function formatScaled4(val: bigint): string {
  const abs = val < 0n ? -val : val;
  return `${val < 0n ? "-" : ""}${abs / 10000n}.${(abs % 10000n).toString().padStart(4, "0")}`;
}

interface ReturnDraftLine {
  order_line_id: string;
  product_name: string;
  unit_code: string;
  max_qty: string;
  qty_returned: string;
  restock: boolean;
}

function buildReturnDraftLines(inv: InvoiceRecord): ReturnDraftLine[] {
  const alreadyReturnedByLine = new Map<string, bigint>();
  for (const cn of inv.credit_notes ?? []) {
    for (const line of cn.lines) {
      const prev = alreadyReturnedByLine.get(line.order_line_id) ?? 0n;
      alreadyReturnedByLine.set(
        line.order_line_id,
        prev + parseScaled(line.qty_returned || "0", 4)
      );
    }
  }

  return inv.lines.map((ln) => {
    const origScaled = parseScaled(ln.qty_sold || "0", 4);
    const retScaled = alreadyReturnedByLine.get(ln.order_line_id) ?? 0n;
    const remScaled = origScaled > retScaled ? origScaled - retScaled : 0n;
    return {
      order_line_id: ln.order_line_id,
      product_name: ln.product_name,
      unit_code: ln.unit_code,
      max_qty: formatScaled4(remScaled),
      qty_returned: "0",
      restock: true,
    };
  });
}

export function ReturnsWorkspace() {
  const { store, loading, error, refreshStore } = useStoreConfig();

  const [invoices, setInvoices] = useState<InvoiceRecord[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  // Return draft state
  const [draftLines, setDraftLines] = useState<ReturnDraftLine[]>([]);
  const [returnReason, setReturnReason] = useState("");
  const [refundMethod, setRefundMethod] = useState<"cash" | "upi" | "card" | "udhaar_adjust">("cash");
  const [submittingReturn, setSubmittingReturn] = useState(false);

  // Void state (for unpaid bills)
  const [voidReason, setVoidReason] = useState("");
  const [voiding, setVoiding] = useState(false);

  const reloadInvoices = useCallback(async (keepSelectedId?: string | null) => {
    try {
      const rows = await apiFetch<InvoiceRecord[]>("/api/v1/invoices?limit=100");
      setInvoices(rows);
      if (keepSelectedId) {
        const updated = rows.find((r) => r.id === keepSelectedId);
        if (updated) {
          setDraftLines(buildReturnDraftLines(updated));
        }
      }
      setActionError(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to load invoices.");
    } finally {
      setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    if (!store) return;
    let active = true;
    apiFetch<InvoiceRecord[]>("/api/v1/invoices?limit=100")
      .then((rows) => {
        if (!active) return;
        setInvoices(rows);
        if (rows.length > 0) {
          setSelectedId((prev) => {
            const targetId = prev || rows[0].id;
            const target = rows.find((r) => r.id === targetId) ?? rows[0];
            setDraftLines(buildReturnDraftLines(target));
            return target.id;
          });
        }
        setActionError(null);
      })
      .catch((err) => {
        if (!active) return;
        setActionError(err instanceof Error ? err.message : "Failed to load invoices.");
      })
      .finally(() => {
        if (active) setLoadingList(false);
      });
    return () => {
      active = false;
    };
  }, [store]);

  const filteredInvoices = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return invoices;
    return invoices.filter(
      (inv) =>
        inv.invoice_number.toLowerCase().includes(q) ||
        (inv.buyer_name?.toLowerCase().includes(q) ?? false) ||
        (inv.buyer_phone?.toLowerCase().includes(q) ?? false)
    );
  }, [invoices, search]);

  const selectedInvoice = useMemo(
    () => invoices.find((inv) => inv.id === selectedId) ?? null,
    [invoices, selectedId]
  );

  function selectInvoice(inv: InvoiceRecord) {
    setSelectedId(inv.id);
    setActionError(null);
    setNotice(null);
    setDraftLines(buildReturnDraftLines(inv));
    setReturnReason("");
    setRefundMethod("cash");
  }

  async function handleIssueCreditNote(e: FormEvent) {
    e.preventDefault();
    if (!selectedInvoice) return;
    const chosen = draftLines.filter((d) => Number(d.qty_returned) > 0);
    if (chosen.length === 0) {
      setActionError("Set a positive return quantity on at least one item.");
      return;
    }
    if (returnReason.trim().length < 3) {
      setActionError("Enter a clear return reason (at least 3 characters).");
      return;
    }
    setSubmittingReturn(true);
    setActionError(null);
    setNotice(null);
    try {
      const cn = await apiFetch<CreditNoteRecord>(
        `/api/v1/invoices/${selectedInvoice.id}/credit-notes`,
        {
          method: "POST",
          body: JSON.stringify({
            reason: returnReason.trim(),
            refund_method: refundMethod,
            lines: chosen.map((c) => ({
              order_line_id: c.order_line_id,
              qty_returned: c.qty_returned,
              restock: c.restock,
            })),
          }),
        }
      );
      setNotice(
        `Issued Credit Note ${cn.credit_note_number} (Refund ₹${cn.refund_total} via ${cn.refund_method}).`
      );
      setReturnReason("");
      await reloadInvoices(selectedInvoice.id);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to issue credit note.");
    } finally {
      setSubmittingReturn(false);
    }
  }

  async function handleVoidUnpaid(e: FormEvent) {
    e.preventDefault();
    if (!selectedInvoice) return;
    if (voidReason.trim().length < 3) {
      setActionError("Enter a void reason (at least 3 characters).");
      return;
    }
    setVoiding(true);
    setActionError(null);
    setNotice(null);
    try {
      const inv = await apiFetch<InvoiceRecord>(`/api/v1/invoices/${selectedInvoice.id}/void`, {
        method: "POST",
        body: JSON.stringify({ reason: voidReason.trim() }),
      });
      setNotice(`Voided unpaid invoice ${inv.invoice_number} and restored stock.`);
      setVoidReason("");
      await reloadInvoices();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to void invoice.");
    } finally {
      setVoiding(false);
    }
  }

  if (loading || loadingList) {
    return (
      <main className="mx-auto flex min-h-screen max-w-6xl items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">Loading Bills &amp; Returns...</p>
      </main>
    );
  }

  if (error || !store) {
    return (
      <main className="mx-auto flex min-h-screen max-w-xl flex-col items-center justify-center gap-3 p-6">
        <p className="text-sm text-destructive">{error ?? "Store unavailable."}</p>
        <Button type="button" variant="outline" onClick={() => void refreshStore()}>
          Retry
        </Button>
      </main>
    );
  }

  const canManageReturns = ["owner", "manager"].includes(store.role);

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <AppNavHeader
        title="Sales Returns, Credit Notes & Bills"
        subtitle="Partial item returns with restock option, Credit Note PDFs & GST bill lookup"
        actions={
          <Button type="button" size="sm" variant="outline" onClick={() => void reloadInvoices()}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            Refresh
          </Button>
        }
      />

      <main className="mx-auto flex w-full max-w-[1440px] flex-1 flex-col gap-5 px-4 py-6 sm:px-6">
        {notice ? (
          <div
            data-testid="returns-notice"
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

        <div className="grid gap-5 lg:grid-cols-12">
          {/* Left: Invoice list */}
          <Card className="lg:col-span-5">
            <CardHeader>
              <CardTitle>Issued Bills ({filteredInvoices.length})</CardTitle>
              <div className="relative mt-2">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
                <Input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search invoice #, buyer name, phone..."
                  className="h-9 pl-8 text-xs"
                />
              </div>
            </CardHeader>
            <CardContent className="space-y-2 max-h-[600px] overflow-y-auto">
              {filteredInvoices.length === 0 ? (
                <p className="py-8 text-center text-xs text-muted-foreground">
                  No invoices found yet. Create a bill on POS Counter first.
                </p>
              ) : (
                filteredInvoices.map((inv) => {
                  const active = inv.id === selectedInvoice?.id;
                  return (
                    <button
                      key={inv.id}
                      type="button"
                      data-testid={`invoice-row-${inv.invoice_number}`}
                      onClick={() => selectInvoice(inv)}
                      className={`w-full rounded-lg border p-3 text-left text-xs transition ${
                        active ? "border-primary bg-primary/5" : "hover:border-primary/40"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-bold">{inv.invoice_number}</span>
                        <div className="flex items-center gap-1">
                          {(inv.credit_notes?.length ?? 0) > 0 ? (
                            <Badge variant="outline" className="text-[10px]">
                              {inv.credit_notes?.length} CN
                            </Badge>
                          ) : null}
                          <Badge
                            variant={inv.status === "voided" ? "destructive" : "secondary"}
                            className="text-[10px]"
                          >
                            {inv.status}
                          </Badge>
                        </div>
                      </div>
                      <div className="mt-1 flex items-center justify-between text-muted-foreground">
                        <span>{inv.buyer_name ?? "Walk-in Customer"}</span>
                        <span className="font-mono font-semibold text-foreground">
                          ₹{inv.grand_total}
                        </span>
                      </div>
                    </button>
                  );
                })
              )}
            </CardContent>
          </Card>

          {/* Right: Selected Invoice + Partial Return / Void */}
          <div className="space-y-5 lg:col-span-7">
            {selectedInvoice ? (
              <>
                <Card>
                  <CardHeader>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <CardTitle className="font-mono">{selectedInvoice.invoice_number}</CardTitle>
                        <CardDescription>
                          {selectedInvoice.invoice_date} ·{" "}
                          {selectedInvoice.buyer_name ?? "Walk-in"} · Total ₹
                          {selectedInvoice.grand_total} (Paid ₹{selectedInvoice.paid_total})
                        </CardDescription>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          nativeButton={false}
                          render={<Link href={`/invoices/${selectedInvoice.id}`} />}
                        >
                          <FileText className="mr-1 h-3.5 w-3.5" />
                          View Receipt
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            window.open(`/api/v1/invoices/${selectedInvoice.id}/pdf`, "_blank")
                          }
                        >
                          <ExternalLink className="mr-1 h-3.5 w-3.5" />
                          A4 PDF
                        </Button>
                      </div>
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    {selectedInvoice.status === "voided" ? (
                      <div className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive">
                        This invoice was voided: {selectedInvoice.void_reason}
                      </div>
                    ) : !canManageReturns ? (
                      <div className="rounded-md border bg-muted/40 p-3 text-xs text-muted-foreground">
                        Owner or Manager role required to issue Credit Notes or void unpaid bills.
                      </div>
                    ) : (
                      <form onSubmit={(e) => void handleIssueCreditNote(e)} className="space-y-4">
                        <div className="space-y-2">
                          <Label className="text-xs font-semibold">
                            Partial Return Quantities (select items &amp; restock choice)
                          </Label>
                          {draftLines.map((ln) => {
                            const maxNum = Number(ln.max_qty);
                            return (
                              <div
                                key={ln.order_line_id}
                                className="grid grid-cols-12 items-center gap-2 rounded-md border p-2.5 text-xs"
                              >
                                <div className="col-span-5">
                                  <div className="font-medium">{ln.product_name}</div>
                                  <div className="text-[11px] text-muted-foreground">
                                    Returnable: {Number(ln.max_qty)} {ln.unit_code}
                                  </div>
                                </div>
                                <div className="col-span-3">
                                  <Input
                                    aria-label={`Return qty ${ln.product_name}`}
                                    inputMode="decimal"
                                    disabled={maxNum <= 0}
                                    value={ln.qty_returned}
                                    onChange={(e) =>
                                      setDraftLines((prev) =>
                                        prev.map((r) =>
                                          r.order_line_id === ln.order_line_id
                                            ? { ...r, qty_returned: e.target.value }
                                            : r
                                        )
                                      )
                                    }
                                    className="h-8 font-mono text-xs"
                                  />
                                </div>
                                <label className="col-span-4 flex items-center gap-1.5">
                                  <input
                                    type="checkbox"
                                    checked={ln.restock}
                                    onChange={(e) =>
                                      setDraftLines((prev) =>
                                        prev.map((r) =>
                                          r.order_line_id === ln.order_line_id
                                            ? { ...r, restock: e.target.checked }
                                            : r
                                        )
                                      )
                                    }
                                  />
                                  <span>Restock (+stock)</span>
                                </label>
                              </div>
                            );
                          })}
                        </div>

                        <div className="grid gap-3 sm:grid-cols-2">
                          <div>
                            <Label className="text-xs">Refund Method</Label>
                            <select
                              aria-label="Refund method"
                              value={refundMethod}
                              onChange={(e) =>
                                setRefundMethod(
                                  e.target.value as "cash" | "upi" | "card" | "udhaar_adjust"
                                )
                              }
                              className="mt-1 h-9 w-full rounded-md border border-input bg-background px-2 text-xs"
                            >
                              <option value="cash">Cash Refund</option>
                              <option value="upi">UPI Refund</option>
                              <option value="card">Card Refund</option>
                              <option value="udhaar_adjust">Udhaar Khata Adjust (Customer Credit)</option>
                            </select>
                          </div>
                          <div>
                            <Label className="text-xs">Return Reason *</Label>
                            <Input
                              value={returnReason}
                              onChange={(e) => setReturnReason(e.target.value)}
                              placeholder="e.g. Damaged pack / Excess qty"
                              required
                              className="mt-1 h-9 text-xs"
                            />
                          </div>
                        </div>

                        <Button
                          type="submit"
                          disabled={submittingReturn}
                          data-testid="issue-credit-note-btn"
                        >
                          <RotateCcw className="mr-1.5 h-3.5 w-3.5" />
                          {submittingReturn ? "Issuing Credit Note..." : "Issue Credit Note"}
                        </Button>
                      </form>
                    )}

                    {/* Credit Notes History */}
                    {(selectedInvoice.credit_notes?.length ?? 0) > 0 ? (
                      <div className="space-y-2 border-t pt-3">
                        <h3 className="text-xs font-semibold">Issued Credit Notes</h3>
                        {selectedInvoice.credit_notes?.map((cn) => (
                          <div
                            key={cn.id}
                            data-testid={`cn-card-${cn.credit_note_number}`}
                            className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-muted/20 p-2.5 text-xs"
                          >
                            <div>
                              <span className="font-mono font-bold">{cn.credit_note_number}</span>
                              <span className="ml-2 text-muted-foreground">
                                ₹{cn.refund_total} · {cn.refund_method} · {cn.reason}
                              </span>
                            </div>
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              className="h-7 px-2 text-[11px]"
                              onClick={() =>
                                window.open(`/api/v1/credit-notes/${cn.id}/pdf`, "_blank")
                              }
                            >
                              Credit Note PDF
                            </Button>
                          </div>
                        ))}
                      </div>
                    ) : null}

                    {/* Cancel Unpaid Invoice */}
                    {canManageReturns &&
                    selectedInvoice.status === "issued" &&
                    Number(selectedInvoice.paid_total) === 0 ? (
                      <form
                        onSubmit={(e) => void handleVoidUnpaid(e)}
                        className="flex flex-wrap items-end gap-2 border-t pt-3"
                      >
                        <div className="flex-1 min-w-[220px]">
                          <Label className="text-xs">Cancel / Void Unpaid Bill Reason</Label>
                          <Input
                            value={voidReason}
                            onChange={(e) => setVoidReason(e.target.value)}
                            placeholder="Reason to void unpaid invoice"
                            className="mt-1 h-8 text-xs"
                          />
                        </div>
                        <Button type="submit" size="sm" variant="destructive" disabled={voiding}>
                          <Ban className="mr-1 h-3.5 w-3.5" />
                          {voiding ? "Voiding..." : "Void Unpaid Bill"}
                        </Button>
                      </form>
                    ) : null}
                  </CardContent>
                </Card>
              </>
            ) : (
              <Card>
                <CardContent className="py-12 text-center text-sm text-muted-foreground">
                  Select an invoice on the left to process partial returns or view receipt details.
                </CardContent>
              </Card>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
