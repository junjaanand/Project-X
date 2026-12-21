"use client";

import {
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  IndianRupee,
  Lock,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { AppNavHeader } from "@/components/app-nav-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiFetch } from "@/core/auth/client";
import { t } from "@/core/i18n/messages";
import { formatInrDisplay, parsePaise } from "@/core/money/gst";
import { DashboardReportResponse } from "@/core/reports/types";
import { useStoreConfig } from "@/core/store-config/context";
import { PinSwitchModal } from "@/modules/staff/pin-switch-modal";

function money(raw: string | null | undefined): string {
  if (!raw) return "₹0.00";
  try {
    return formatInrDisplay(parsePaise(raw));
  } catch {
    return `₹${raw}`;
  }
}

const PAYMENT_LABELS: Record<string, string> = {
  cash: "Cash",
  upi: "UPI / QR",
  card: "Card",
  udhaar: "Udhaar (Khata)",
  hostel_wallet: "Hostel Wallet",
};

export function DashboardWorkspace() {
  const { store, loading, error, refreshStore } = useStoreConfig();

  const [report, setReport] = useState<DashboardReportResponse | null>(null);
  const [loadingData, setLoadingData] = useState(true);
  const [fetching, setFetching] = useState(false);
  const [dataError, setDataError] = useState<string | null>(null);
  const [selectedDate, setSelectedDate] = useState<string>("");
  const [pinModalOpen, setPinModalOpen] = useState(false);

  const canViewAnalytics = store?.role === "owner" || store?.role === "manager";
  const storeId = store?.store_id ?? "";
  const storeRole = store?.role ?? "";

  useEffect(() => {
    if (!storeId || !canViewAnalytics) {
      return;
    }
    let active = true;
    const qs = selectedDate ? `?target_date=${encodeURIComponent(selectedDate)}` : "";
    void apiFetch<DashboardReportResponse>(`/api/v1/reports/dashboard${qs}`)
      .then((res) => {
        if (!active) return;
        setReport(res);
        setDataError(null);
      })
      .catch((err) => {
        if (!active) return;
        setDataError(err instanceof Error ? err.message : "Failed to load dashboard report.");
      })
      .finally(() => {
        if (!active) return;
        setLoadingData(false);
        setFetching(false);
      });

    return () => {
      active = false;
    };
  }, [storeId, storeRole, canViewAnalytics, selectedDate]);

  async function handleRefresh() {
    if (!canViewAnalytics) return;
    setFetching(true);
    setDataError(null);
    try {
      const qs = selectedDate ? `?target_date=${encodeURIComponent(selectedDate)}` : "";
      const res = await apiFetch<DashboardReportResponse>(`/api/v1/reports/dashboard${qs}`);
      setReport(res);
    } catch (err) {
      setDataError(err instanceof Error ? err.message : "Failed to refresh analytics.");
    } finally {
      setFetching(false);
      setLoadingData(false);
    }
  }

  function handleDateChange(nextDate: string) {
    setFetching(true);
    setSelectedDate(nextDate);
  }

  if (loading) {
    return (
      <div className="min-h-screen bg-background">
        <AppNavHeader title={t("dash.title")} subtitle={t("dash.subtitle")} />
        <main className="mx-auto max-w-7xl p-6 text-sm text-muted-foreground">
          {t("state.loading")}
        </main>
      </div>
    );
  }

  if (error || !store) {
    return (
      <div className="min-h-screen bg-background">
        <AppNavHeader title={t("dash.title")} subtitle={t("dash.subtitle")} />
        <main className="mx-auto max-w-4xl p-6">
          <Card>
            <CardHeader>
              <CardTitle>Unable to load store</CardTitle>
              <CardDescription>{error ?? "Store context missing."}</CardDescription>
            </CardHeader>
            <CardContent>
              <Button onClick={() => void refreshStore()}>{t("state.retry")}</Button>
            </CardContent>
          </Card>
        </main>
      </div>
    );
  }

  if (!canViewAnalytics) {
    return (
      <div className="min-h-screen bg-background">
        <AppNavHeader title={t("dash.title")} subtitle={t("dash.subtitle")} />
        <main className="mx-auto max-w-3xl p-6">
          <Card data-testid="dashboard-restricted-card">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-amber-800">
                <ShieldAlert className="h-5 w-5" />
                {t("dash.restrictedTitle")}
              </CardTitle>
              <CardDescription>{t("dash.restrictedDesc")}</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap gap-2">
              <Button nativeButton={false} variant="outline" render={<Link href="/pos" />}>
                {t("state.backToPos")}
              </Button>
              <Button onClick={() => setPinModalOpen(true)}>{t("nav.switchStaffPin")}</Button>
            </CardContent>
          </Card>
          <PinSwitchModal open={pinModalOpen} onClose={() => setPinModalOpen(false)} />
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-background">
      <AppNavHeader title={t("dash.title")} subtitle={t("dash.subtitle")} />

      <main className="mx-auto max-w-7xl space-y-6 p-4 md:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-card p-4">
          <div className="flex items-center gap-2 text-sm">
            <BarChart3 className="h-4 w-4 text-emerald-700" />
            <span className="font-medium">Business Date:</span>
            <Input
              type="date"
              aria-label="Business date"
              className="h-8 w-44"
              value={selectedDate || report?.business_date || ""}
              onChange={(e) => handleDateChange(e.target.value)}
            />
            {selectedDate && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => handleDateChange("")}
              >
                Today (UTC)
              </Button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <Badge variant="outline" className="capitalize">
              Viewer: {report?.viewer_role ?? store.role}
            </Badge>
            <Button
              type="button"
              variant="outline"
              size="sm"
              data-testid="refresh-dashboard-btn"
              disabled={fetching}
              onClick={() => void handleRefresh()}
            >
              <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${fetching ? "animate-spin" : ""}`} />
              {t("state.refresh")}
            </Button>
          </div>
        </div>

        {report?.cost_hidden && (
          <div
            data-testid="manager-cost-mask"
            className="flex items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 px-4 py-2.5 text-sm text-amber-950"
          >
            <Lock className="h-4 w-4 shrink-0" />
            <span>{t("dash.managerMaskNotice")}</span>
          </div>
        )}

        {dataError && (
          <Card className="border-destructive/40 bg-destructive/5">
            <CardContent className="flex items-center justify-between gap-4 py-4 text-sm text-destructive">
              <span>{dataError}</span>
              <Button size="sm" variant="outline" onClick={() => void handleRefresh()}>
                {t("state.retry")}
              </Button>
            </CardContent>
          </Card>
        )}

        {loadingData && !report ? (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[1, 2, 3, 4].map((idx) => (
              <Card key={idx} className="animate-pulse">
                <CardHeader className="pb-2">
                  <div className="h-4 w-28 rounded bg-muted" />
                </CardHeader>
                <CardContent>
                  <div className="h-8 w-36 rounded bg-muted" />
                </CardContent>
              </Card>
            ))}
          </div>
        ) : report ? (
          <>
            <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Card data-testid="kpi-gross-sales">
                <CardHeader className="pb-1">
                  <CardDescription>{t("dash.grossSales")}</CardDescription>
                  <CardTitle className="text-2xl font-bold">{money(report.gross_sales)}</CardTitle>
                </CardHeader>
                <CardContent className="text-xs text-muted-foreground">
                  {report.invoice_count} issued bill{report.invoice_count === 1 ? "" : "s"}
                  {report.voided_count > 0 ? ` · ${report.voided_count} voided` : ""}
                </CardContent>
              </Card>

              <Card data-testid="kpi-returns">
                <CardHeader className="pb-1">
                  <CardDescription className="flex items-center gap-1">
                    <RotateCcw className="h-3.5 w-3.5" />
                    {t("dash.returns")}
                  </CardDescription>
                  <CardTitle className="text-2xl font-bold">{money(report.returns_total)}</CardTitle>
                </CardHeader>
                <CardContent className="text-xs text-muted-foreground">
                  {report.credit_note_count} credit note{report.credit_note_count === 1 ? "" : "s"}
                </CardContent>
              </Card>

              <Card data-testid="kpi-net-sales">
                <CardHeader className="pb-1">
                  <CardDescription className="flex items-center gap-1">
                    <IndianRupee className="h-3.5 w-3.5" />
                    {t("dash.netSales")}
                  </CardDescription>
                  <CardTitle className="text-2xl font-bold text-emerald-700">
                    {money(report.net_sales)}
                  </CardTitle>
                </CardHeader>
                <CardContent className="text-xs text-muted-foreground">
                  Ex-tax revenue: {money(report.taxable_revenue)} · GST:{" "}
                  {money(report.tax_collected)}
                </CardContent>
              </Card>

              <Card data-testid="kpi-gross-profit">
                <CardHeader className="pb-1">
                  <CardDescription className="flex items-center gap-1">
                    <TrendingUp className="h-3.5 w-3.5" />
                    {t("dash.grossProfit")}
                  </CardDescription>
                  {report.cost_hidden ? (
                    <CardTitle data-testid="profit-masked" className="flex items-center gap-2 text-lg text-muted-foreground">
                      <Lock className="h-4 w-4" />
                      Owner Only
                    </CardTitle>
                  ) : (
                    <CardTitle className="text-2xl font-bold text-emerald-800">
                      {money(report.gross_profit)}
                    </CardTitle>
                  )}
                </CardHeader>
                <CardContent className="text-xs text-muted-foreground">
                  {report.cost_hidden ? (
                    "COGS and margin hidden for Manager role"
                  ) : (
                    <>
                      {t("dash.cogs")}: {money(report.cogs)} · Margin:{" "}
                      {report.gross_margin_percent ?? "0.00"}%
                    </>
                  )}
                </CardContent>
              </Card>
            </section>

            <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <Card>
                <CardContent className="flex items-center justify-between py-4">
                  <div>
                    <div className="text-xs text-muted-foreground">{t("dash.udhaarCollected")}</div>
                    <div className="text-lg font-semibold">
                      {money(report.udhaar_collected_today)}
                    </div>
                  </div>
                  <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/parties" />}>
                    Open Khata
                    <ArrowUpRight className="ml-1 h-3.5 w-3.5" />
                  </Button>
                </CardContent>
              </Card>

              <Card>
                <CardContent className="flex items-center justify-between py-4">
                  <div>
                    <div className="text-xs text-muted-foreground">{t("dash.purchasesToday")}</div>
                    <div className="text-lg font-semibold">
                      {report.cost_hidden ? "Owner Only" : money(report.purchases_today)}
                    </div>
                  </div>
                  <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/purchases" />}>
                    {t("dash.restockAction")}
                    <ArrowUpRight className="ml-1 h-3.5 w-3.5" />
                  </Button>
                </CardContent>
              </Card>
            </section>

            <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <Card data-testid="payment-split-section">
                <CardHeader>
                  <CardTitle className="text-base">{t("dash.paymentSplit")}</CardTitle>
                  <CardDescription>Issued invoice tender breakdown</CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  {report.payment_split.length === 0 ? (
                    <p className="py-6 text-center text-sm text-muted-foreground">
                      {t("dash.noSalesYet")}
                    </p>
                  ) : (
                    report.payment_split.map((row) => (
                      <div key={row.method} className="space-y-1">
                        <div className="flex items-center justify-between text-sm">
                          <span className="font-medium">
                            {PAYMENT_LABELS[row.method] ?? row.method}
                            <span className="ml-1.5 text-xs text-muted-foreground">
                              ({row.count} tx)
                            </span>
                          </span>
                          <span className="font-semibold">
                            {money(row.amount)} ({row.share_percent}%)
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                          <div
                            className="h-full bg-emerald-600 transition-all"
                            style={{
                              width: `${Math.min(100, Math.max(2, Number(row.share_percent) || 0))}%`,
                            }}
                          />
                        </div>
                      </div>
                    ))
                  )}
                </CardContent>
              </Card>

              <Card data-testid="top-skus-section">
                <CardHeader>
                  <CardTitle className="text-base">{t("dash.topSkus")}</CardTitle>
                  <CardDescription>Ranked by net revenue on selected date</CardDescription>
                </CardHeader>
                <CardContent>
                  {report.top_skus.length === 0 ? (
                    <p className="py-6 text-center text-sm text-muted-foreground">
                      {t("dash.noSalesYet")}
                    </p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <thead>
                          <tr className="border-b text-left text-xs text-muted-foreground">
                            <th className="pb-2">Product</th>
                            <th className="pb-2 text-right">Qty Sold</th>
                            <th className="pb-2 text-right">Bills</th>
                            <th className="pb-2 text-right">Revenue</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y">
                          {report.top_skus.map((sku) => (
                            <tr key={`${sku.product_id}-${sku.unit_code}`}>
                              <td className="py-2 font-medium">{sku.product_name}</td>
                              <td className="py-2 text-right tabular-nums">
                                {Number(sku.qty_sold).toFixed(2).replace(/\.00$/, "")}{" "}
                                {sku.unit_code}
                              </td>
                              <td className="py-2 text-right tabular-nums">{sku.invoice_count}</td>
                              <td className="py-2 text-right font-semibold tabular-nums">
                                {money(sku.revenue)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </CardContent>
              </Card>
            </section>

            <Card data-testid="low-stock-section">
              <CardHeader className="flex flex-row items-center justify-between gap-2">
                <div>
                  <CardTitle className="flex items-center gap-2 text-base">
                    <AlertTriangle className="h-4 w-4 text-amber-600" />
                    {t("dash.lowStock")} ({report.low_stock_count})
                  </CardTitle>
                  <CardDescription>
                    Tracked products at or below configured reorder threshold
                  </CardDescription>
                </div>
                <Button nativeButton={false} size="sm" variant="outline" render={<Link href="/purchases" />}>
                  {t("dash.restockAction")}
                </Button>
              </CardHeader>
              <CardContent>
                {report.low_stock_items.length === 0 ? (
                  <p className="py-4 text-center text-sm text-muted-foreground">
                    {t("dash.noLowStock")}
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b text-left text-xs text-muted-foreground">
                          <th className="pb-2">SKU</th>
                          <th className="pb-2">Product</th>
                          <th className="pb-2 text-right">On Hand</th>
                          <th className="pb-2 text-right">Threshold</th>
                          {!report.cost_hidden && <th className="pb-2 text-right">Avg Cost</th>}
                        </tr>
                      </thead>
                      <tbody className="divide-y">
                        {report.low_stock_items.map((item) => (
                          <tr key={item.product_id}>
                            <td className="py-2 font-mono text-xs text-muted-foreground">
                              {item.sku ?? "—"}
                            </td>
                            <td className="py-2 font-medium">{item.product_name}</td>
                            <td className="py-2 text-right font-semibold text-amber-700 tabular-nums">
                              {Number(item.qty_on_hand_base).toFixed(2).replace(/\.00$/, "")}{" "}
                              {item.base_unit_code}
                            </td>
                            <td className="py-2 text-right tabular-nums">
                              {Number(item.low_stock_threshold).toFixed(2).replace(/\.00$/, "")}{" "}
                              {item.base_unit_code}
                            </td>
                            {!report.cost_hidden && (
                              <td className="py-2 text-right tabular-nums">
                                {money(item.avg_cost)}
                              </td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </CardContent>
            </Card>

            {(store.config.modules.batch_expiry || report.expiring_soon_count > 0) && (
              <Card data-testid="expiring-soon-section">
                <CardHeader className="flex flex-row items-center justify-between gap-2">
                  <div>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <AlertTriangle className="h-4 w-4 text-rose-600" />
                      Expiring Soon &amp; Expired Batches ({report.expiring_soon_count})
                    </CardTitle>
                    <CardDescription>
                      Batches in stock expiring within 30 days or already past expiry date
                    </CardDescription>
                  </div>
                  <Button nativeButton={false} size="sm" variant="outline" render={<Link href="/purchases" />}>
                    Manage Stock &amp; Write-Offs
                  </Button>
                </CardHeader>
                <CardContent>
                  {report.expiring_soon_batches.length === 0 ? (
                    <p className="py-4 text-center text-sm text-muted-foreground">
                      No stocked batches expiring within the next 30 days.
                    </p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <thead>
                          <tr className="border-b text-left text-xs text-muted-foreground">
                            <th className="pb-2">Product</th>
                            <th className="pb-2">Batch #</th>
                            <th className="pb-2">Expiry Date</th>
                            <th className="pb-2 text-right">Qty Left</th>
                            <th className="pb-2 text-right">Status</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y">
                          {report.expiring_soon_batches.map((b) => (
                            <tr key={b.batch_id}>
                              <td className="py-2 font-medium">{b.product_name}</td>
                              <td className="py-2 font-mono text-xs">{b.batch_number}</td>
                              <td className="py-2 tabular-nums">{b.expiry_date}</td>
                              <td className="py-2 text-right tabular-nums">
                                {Number(b.qty_remaining_base).toFixed(2).replace(/\.00$/, "")}{" "}
                                {b.base_unit_code}
                              </td>
                              <td className="py-2 text-right">
                                {b.is_expired ? (
                                  <Badge variant="destructive" className="text-[10px]">
                                    EXPIRED
                                  </Badge>
                                ) : (
                                  <Badge variant="outline" className="border-amber-500 text-amber-800 text-[10px]">
                                    {b.days_to_expiry}d left
                                  </Badge>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </CardContent>
              </Card>
            )}
          </>
        ) : null}
      </main>
    </div>
  );
}
