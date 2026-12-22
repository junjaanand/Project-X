"use client";

import {
  AlertCircle,
  CheckCircle2,
  Languages,
  LayoutGrid,
  Plus,
  Save,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";

import { AppNavHeader } from "@/components/app-nav-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  ActiveStoreDetailsResponse,
  LayoutId,
  StoreConfigPayload,
  StorePreset,
  apiFetch,
  seedDemoStoreSuite,
} from "@/core/auth/client";
import { t } from "@/core/i18n/messages";
import { parseScaled } from "@/core/money/gst";
import { cacheStoreSnapshot } from "@/core/offline/offline-cache";
import { ModuleRuleOut } from "@/core/reports/types";
import { useStoreConfig } from "@/core/store-config/context";

const LAYOUT_OPTIONS: { id: LayoutId; label: string; desc: string }[] = [
  { id: "counter_grid", label: "Kirana & Retail Counter", desc: "Fast touch product grid & weight splits" },
  { id: "table_floor", label: "Restaurant & Cafe (Tables + KDS)", desc: "Floor table map, KOT rounds & kitchen screen" },
  { id: "counter_search", label: "Pharmacy & Medical", desc: "Keyboard F2 salt search, FEFO batches & strip split" },
];

const UNBUILT_V02_MODULES = new Set([
  "hostel_wallet",
  "vision_checkout",
  "supplier_bill_scan",
  "owner_ai_copilot",
]);

export function SettingsWorkspace() {
  const { store, config, loading, error, refreshStore } = useStoreConfig();

  const [rules, setRules] = useState<ModuleRuleOut[]>([]);
  const [draft, setDraft] = useState<StoreConfigPayload | null>(null);
  const [seedTables, setSeedTables] = useState(true);
  const [saving, setSaving] = useState(false);
  const [seedingDemo, setSeedingDemo] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const canConfigure = store?.role === "owner" || store?.role === "manager";
  const current = draft ?? config;

  useEffect(() => {
    if (!store?.store_id) return;
    let active = true;
    void apiFetch<ModuleRuleOut[]>("/api/v1/stores/current/module-rules")
      .then((list) => {
        if (active) setRules(list);
      })
      .catch(() => {
        // Non-blocking fallback: UI remains editable and backend enforces validation
      });
    return () => {
      active = false;
    };
  }, [store?.store_id]);

  const dependencyWarnings = useMemo(() => {
    if (!current) return [] as string[];
    const warnings: string[] = [];
    for (const rule of rules) {
      if (!current.modules[rule.id]) continue;
      if (rule.requires_layouts.length > 0 && !rule.requires_layouts.includes(current.layout)) {
        warnings.push(
          `Module '${rule.id}' requires layout: ${rule.requires_layouts.join(", ")}.`
        );
      }
      for (const reqMod of rule.requires_modules) {
        if (!current.modules[reqMod]) {
          warnings.push(`Module '${rule.id}' requires '${reqMod}' to be enabled.`);
        }
      }
      for (const confMod of rule.conflicts_modules) {
        if (current.modules[confMod] && rule.id < confMod) {
          warnings.push(`Modules '${rule.id}' and '${confMod}' conflict with each other.`);
        }
      }
    }
    let svcBps = 0n;
    try {
      svcBps = parseScaled(current.billing.service_charge_percent || "0", 2);
    } catch {
      warnings.push("Service charge percentage must be a valid decimal number.");
    }
    if (svcBps > 0n && !current.modules.table_kot) {
      warnings.push("Non-zero service_charge_percent requires 'table_kot' to be enabled.");
    }
    return warnings;
  }, [current, rules]);

  function updateDraft(updater: (prev: StoreConfigPayload) => StoreConfigPayload) {
    if (!current) return;
    setNotice(null);
    setActionError(null);
    setDraft(updater(structuredClone(current)));
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!current || !canConfigure) return;
    setSaving(true);
    setNotice(null);
    setActionError(null);
    try {
      const updated = await apiFetch<ActiveStoreDetailsResponse>("/api/v1/stores/current/config", {
        method: "PATCH",
        body: JSON.stringify({
          config: current,
          seed_tables_if_empty: current.modules.table_kot && seedTables ? 6 : 0,
        }),
      });
      await cacheStoreSnapshot(updated);
      setDraft(null);
      await refreshStore();
      setNotice(t("settings.savedNotice"));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to save store configuration.");
    } finally {
      setSaving(false);
    }
  }

  async function handleLoadDemoSuite() {
    setSeedingDemo(true);
    setNotice(null);
    setActionError(null);
    try {
      const res = await seedDemoStoreSuite();
      await refreshStore();
      setNotice(
        `Loaded ${res.stores_seeded.length} demo stores (Kirana, Spice Kitchen & MedPlus). Use the top-bar store switcher to switch stores.`
      );
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to load demo store data.");
    } finally {
      setSeedingDemo(false);
    }
  }

  if (loading) {
    return (
      <div className="min-h-screen bg-background">
        <AppNavHeader title={t("settings.title")} subtitle={t("settings.subtitle")} />
        <main className="mx-auto max-w-6xl p-6 text-sm text-muted-foreground">
          {t("state.loading")}
        </main>
      </div>
    );
  }

  if (error || !store || !current) {
    return (
      <div className="min-h-screen bg-background">
        <AppNavHeader title={t("settings.title")} subtitle={t("settings.subtitle")} />
        <main className="mx-auto max-w-4xl p-6">
          <Card>
            <CardContent className="flex items-center justify-between py-6">
              <span>{error ?? "Store configuration unavailable."}</span>
              <Button onClick={() => void refreshStore()}>{t("state.retry")}</Button>
            </CardContent>
          </Card>
        </main>
      </div>
    );
  }

  if (!canConfigure) {
    return (
      <div className="min-h-screen bg-background">
        <AppNavHeader title={t("settings.title")} subtitle={t("settings.subtitle")} />
        <main className="mx-auto max-w-3xl p-6">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-amber-800">
                <ShieldAlert className="h-5 w-5" />
                Settings Restricted
              </CardTitle>
              <CardDescription>
                Only Owner or Manager roles can alter store modules and billing settings.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Button nativeButton={false} variant="outline" render={<Link href="/pos" />}>
                {t("state.backToPos")}
              </Button>
            </CardContent>
          </Card>
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-background">
      <AppNavHeader title={t("settings.title")} subtitle={t("settings.subtitle")} />

      <main className="mx-auto max-w-6xl space-y-6 p-4 md:p-6">
        {notice && (
          <div
            data-testid="settings-notice"
            className="flex items-center gap-2 rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-900"
          >
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{notice}</span>
          </div>
        )}

        {actionError && (
          <div
            role="alert"
            data-testid="settings-error"
            className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-2.5 text-sm text-destructive"
          >
            {actionError}
          </div>
        )}

        {dependencyWarnings.length > 0 && (
          <div
            data-testid="settings-dependency-warnings"
            className="space-y-1 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950"
          >
            <div className="flex items-center gap-2 font-semibold">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{t("settings.conflictWarning")}</span>
            </div>
            <ul className="list-disc pl-6 text-xs">
              {dependencyWarnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </div>
        )}

        <form onSubmit={(e) => void handleSave(e)} className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <LayoutGrid className="h-4 w-4 text-primary" />
                Store Billing Mode
              </CardTitle>
              <CardDescription>
                Choose how the POS terminal is arranged for {store.name}.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                {LAYOUT_OPTIONS.map((opt) => {
                  const selected = current.layout === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      data-testid={`layout-opt-${opt.id}`}
                      onClick={() =>
                        updateDraft((prev) => ({
                          ...prev,
                          layout: opt.id,
                        }))
                      }
                      className={`rounded-lg border p-3.5 text-left transition-colors ${
                        selected
                          ? "border-primary bg-primary/5 ring-2 ring-primary/20"
                          : "border-border hover:bg-muted/40"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-semibold">{opt.label}</span>
                      </div>
                      <p className="mt-1 text-xs text-muted-foreground">{opt.desc}</p>
                    </button>
                  );
                })}
              </div>

              <div className="flex flex-wrap items-center gap-4 pt-2">
                <div className="space-y-1">
                  <Label htmlFor="store-preset">Business Category</Label>
                  <select
                    id="store-preset"
                    className="h-9 rounded-md border border-input bg-background px-3 text-sm"
                    value={current.store_type}
                    onChange={(e) =>
                      updateDraft((prev) => ({
                        ...prev,
                        store_type: e.target.value as StorePreset,
                      }))
                    }
                  >
                    <option value="kirana">Kirana / General Retail</option>
                    <option value="restaurant">Restaurant / Cafe</option>
                    <option value="medical">Medical / Pharmacy</option>
                  </select>
                </div>

                {current.modules.table_kot && (
                  <label className="flex items-center gap-2 pt-5 text-xs text-muted-foreground">
                    <input
                      type="checkbox"
                      checked={seedTables}
                      onChange={(e) => setSeedTables(e.target.checked)}
                    />
                    Seed 6 dining floor tables automatically if empty
                  </label>
                )}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <SlidersHorizontal className="h-4 w-4 text-primary" />
                Store Features
              </CardTitle>
              <CardDescription>
                Turn retail, kitchen, or pharmacy tools on or off for this store.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {rules
                .filter((rule) => !UNBUILT_V02_MODULES.has(rule.id))
                .map((rule) => {
                  const checked = Boolean(current.modules[rule.id]);
                  return (
                    <div
                      key={rule.id}
                      data-testid={`module-card-${rule.id}`}
                      className="flex items-start justify-between gap-3 rounded-lg border p-3.5"
                    >
                      <div className="space-y-1">
                        <span className="text-sm font-medium">{rule.label}</span>
                        <p className="text-xs text-muted-foreground">{rule.description}</p>
                      </div>
                      <Switch
                        aria-label={rule.label}
                        data-testid={`module-switch-${rule.id}`}
                        checked={checked}
                        onCheckedChange={(nextChecked) =>
                          updateDraft((prev) => ({
                            ...prev,
                            modules: {
                              ...prev.modules,
                              [rule.id]: nextChecked,
                            },
                          }))
                        }
                      />
                    </div>
                  );
                })}
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Billing, GST & Stock Rules</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="gst-mode">GST Pricing Mode</Label>
                    <select
                      id="gst-mode"
                      className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                      value={current.billing.gst_mode}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          billing: {
                            ...prev.billing,
                            gst_mode: e.target.value as "inclusive" | "exclusive",
                          },
                        }))
                      }
                    >
                      <option value="inclusive">Tax Inclusive (MRP)</option>
                      <option value="exclusive">Tax Exclusive</option>
                    </select>
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor="receipt-fmt">Receipt Format</Label>
                    <select
                      id="receipt-fmt"
                      className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                      value={current.billing.receipt_format}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          billing: {
                            ...prev.billing,
                            receipt_format: e.target.value as
                              | "thermal_58mm"
                              | "thermal_80mm"
                              | "a4_pdf",
                          },
                        }))
                      }
                    >
                      <option value="thermal_58mm">Thermal 58mm</option>
                      <option value="thermal_80mm">Thermal 80mm</option>
                      <option value="a4_pdf">A4 PDF Tax Invoice</option>
                    </select>
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor="inv-prefix">Invoice Prefix</Label>
                    <Input
                      id="inv-prefix"
                      maxLength={8}
                      value={current.billing.invoice_prefix}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          billing: {
                            ...prev.billing,
                            invoice_prefix: e.target.value.toUpperCase(),
                          },
                        }))
                      }
                    />
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor="svc-charge">Service Charge % (Restaurant)</Label>
                    <Input
                      id="svc-charge"
                      value={current.billing.service_charge_percent}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          billing: {
                            ...prev.billing,
                            service_charge_percent: e.target.value,
                          },
                        }))
                      }
                    />
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor="svc-gst-rate">Service Charge GST Rate</Label>
                    <select
                      id="svc-gst-rate"
                      className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                      value={current.billing.service_charge_tax_rate_percent ?? "5.00"}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          billing: {
                            ...prev.billing,
                            service_charge_tax_rate_percent: e.target.value,
                          },
                        }))
                      }
                    >
                      <option value="5.00">5% — Restaurant (SAC 996331, no ITC)</option>
                      <option value="18.00">18% — Specified Hotel Premises</option>
                      <option value="0.00">0% — Exempt / Composition</option>
                    </select>
                  </div>
                </div>

                <div className="space-y-2 border-t pt-3">
                  <div className="flex items-center justify-between">
                    <Label htmlFor="sw-roundoff">Auto Round-Off to Nearest Rupee</Label>
                    <Switch
                      id="sw-roundoff"
                      checked={current.billing.round_off_enabled}
                      onCheckedChange={(val) =>
                        updateDraft((prev) => ({
                          ...prev,
                          billing: { ...prev.billing, round_off_enabled: val },
                        }))
                      }
                    />
                  </div>
                  <div className="flex items-center justify-between">
                    <Label htmlFor="sw-negstock">Allow Negative Stock Checkout</Label>
                    <Switch
                      id="sw-negstock"
                      checked={Boolean(current.billing.allow_negative_stock)}
                      onCheckedChange={(val) =>
                        updateDraft((prev) => ({
                          ...prev,
                          billing: { ...prev.billing, allow_negative_stock: val },
                        }))
                      }
                    />
                  </div>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <Languages className="h-4 w-4 text-emerald-700" />
                  UI Language & Quick Preferences
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="space-y-1">
                  <Label htmlFor="ui-lang">Preferred Interface Language</Label>
                  <select
                    id="ui-lang"
                    data-testid="ui-language-select"
                    className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                    value={current.ui.language}
                    onChange={(e) =>
                      updateDraft((prev) => ({
                        ...prev,
                        ui: {
                          ...prev.ui,
                          language: e.target.value as "en" | "hi" | "mr",
                        },
                      }))
                    }
                  >
                    <option value="en">English (Default)</option>
                    <option value="hi">Hindi (Ready via i18n catalog)</option>
                    <option value="mr">Marathi (Ready via i18n catalog)</option>
                  </select>
                </div>

                <div className="space-y-1">
                  <Label htmlFor="currency-sym">Currency Symbol</Label>
                  <Input
                    id="currency-sym"
                    maxLength={4}
                    value={current.ui.currency_symbol}
                    onChange={(e) =>
                      updateDraft((prev) => ({
                        ...prev,
                        ui: { ...prev.ui, currency_symbol: e.target.value },
                      }))
                    }
                  />
                </div>
              </CardContent>
            </Card>
          </div>

          <div className="flex justify-end gap-3">
            {draft && (
              <Button type="button" variant="outline" onClick={() => setDraft(null)}>
                Discard Unsaved Changes
              </Button>
            )}
            <Button type="submit" disabled={saving} data-testid="save-settings-btn">
              <Save className="mr-1.5 h-4 w-4" />
              {saving ? t("settings.saving") : t("settings.save")}
            </Button>
          </div>
        </form>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Sparkles className="h-4 w-4 text-primary" />
              Stores &amp; Sample Data
            </CardTitle>
            <CardDescription>
              Add another shop branch or load the 3 sample demo stores (Kirana, Restaurant + KOT,
              Pharmacy).
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Button nativeButton={false} variant="outline" render={<Link href="/onboarding" />}>
              <Plus className="mr-1.5 h-4 w-4" />
              Add New Store
            </Button>
            <Button
              type="button"
              variant="secondary"
              data-testid="load-demo-suite-btn"
              disabled={seedingDemo || saving}
              onClick={() => void handleLoadDemoSuite()}
            >
              {seedingDemo ? "Seeding Demo Stores..." : "Load Demo Store Data"}
            </Button>
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
