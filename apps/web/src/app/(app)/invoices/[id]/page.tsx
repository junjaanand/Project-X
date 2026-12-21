"use client";

import { loadCachedOfflineInvoice } from "@/core/offline/offline-cache";
import { isOfflineNetworkFailure } from "@/core/offline/sync-worker";

import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { apiFetch } from "@/core/auth/client";
import { ThermalReceiptView } from "@/modules/receipts/thermal-receipt";
import { InvoiceRecord } from "@/modules/receipts/types";

function InvoiceDetailContent() {
  const params = useParams<{ id: string }>();
  const invoiceId = params?.id;

  const [invoice, setInvoice] = useState<InvoiceRecord | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [width, setWidth] = useState<"80mm" | "58mm">("80mm");

  useEffect(() => {
    if (!invoiceId) return;
    let active = true;

    const loadInvoice = async () => {
      if (typeof navigator !== "undefined" && navigator.onLine === false) {
        const offline = await loadCachedOfflineInvoice(invoiceId);
        if (!active) return;
        if (offline) {
          setInvoice(offline.invoice);
          if (offline.invoice.store.receipt_format === "thermal_58mm") {
            setWidth("58mm");
          }
          return;
        }
      }

      try {
        const data = await apiFetch<InvoiceRecord>(`/api/v1/invoices/${invoiceId}`);
        if (!active) return;
        setInvoice(data);
        if (data.store.receipt_format === "thermal_58mm") {
          setWidth("58mm");
        }
      } catch (err) {
        if (!active) return;
        const offline = await loadCachedOfflineInvoice(invoiceId);
        if (!active) return;
        if (offline && (isOfflineNetworkFailure(err) || err instanceof Error)) {
          setInvoice(offline.invoice);
          if (offline.invoice.store.receipt_format === "thermal_58mm") {
            setWidth("58mm");
          }
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load invoice.");
      }
    };

    void loadInvoice();
    return () => {
      active = false;
    };
  }, [invoiceId]);

  return (
    <main className="mx-auto max-w-2xl px-4 py-6">
      <div className="no-print mb-6 flex items-center justify-between border-b pb-3">
        <div>
          <h1 className="text-lg font-semibold">Invoice &amp; Thermal Print</h1>
          <p className="text-xs text-muted-foreground">
            80mm / 58mm thermal print stylesheet, A4 GST PDF, UPI QR &amp; WhatsApp share
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setWidth((w) => (w === "80mm" ? "58mm" : "80mm"))}
            className="rounded border px-2.5 py-1 text-xs font-medium hover:bg-muted"
          >
            Width: {width}
          </button>
          <Link
            href="/workspace"
            className="rounded border px-2.5 py-1 text-xs font-medium hover:bg-muted"
          >
            Back to Workspace
          </Link>
        </div>
      </div>

      {error ? (
        <div className="rounded-md border border-destructive/30 bg-destructive/10 p-4 text-sm text-destructive">
          {error}
        </div>
      ) : null}

      {!invoice && !error ? (
        <div className="py-12 text-center text-sm text-muted-foreground">
          Loading invoice...
        </div>
      ) : null}

      {invoice ? (
        <ThermalReceiptView key={`${invoice.id}-${width}`} invoice={invoice} width={width} />
      ) : null}
    </main>
  );
}

export default function InvoiceDetailPage() {
  return (
    <Suspense
      fallback={
        <main className="mx-auto max-w-2xl px-4 py-12 text-center text-sm text-muted-foreground">
          Loading invoice...
        </main>
      }
    >
      <InvoiceDetailContent />
    </Suspense>
  );
}
