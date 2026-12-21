"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  ActiveStoreDetailsResponse,
  ApiError,
  AuthTokenResponse,
  StoreConfigPayload,
  StoreMembershipSummary,
  apiFetch,
  defaultModulesForPreset,
  getAccessToken,
  refreshAccessToken,
  seedDemoStoreSuite,
  setAccessToken,
} from "@/core/auth/client";
import { cacheStoreSnapshot } from "@/core/offline/offline-cache";

async function fetchWorkspaceData(): Promise<
  | { redirectTo: "/login" | "/onboarding" }
  | { store: ActiveStoreDetailsResponse; stores: StoreMembershipSummary[] }
> {
  if (!getAccessToken()) {
    const refreshed = await refreshAccessToken();
    if (!refreshed) {
      return { redirectTo: "/login" };
    }
  }
  const myStores = await apiFetch<StoreMembershipSummary[]>("/api/v1/stores");
  if (myStores.length === 0) {
    return { redirectTo: "/onboarding" };
  }
  const current = await apiFetch<ActiveStoreDetailsResponse>("/api/v1/stores/current");
  return { store: current, stores: myStores };
}

export default function WorkspacePage() {
  const router = useRouter();
  const [store, setStore] = useState<ActiveStoreDetailsResponse | null>(null);
  const [stores, setStores] = useState<StoreMembershipSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [switchingSkin, setSwitchingSkin] = useState(false);
  const [seedingDemoSuite, setSeedingDemoSuite] = useState(false);
  const [seedMenuOnSwitch, setSeedMenuOnSwitch] = useState(true);
  const [switchBanner, setSwitchBanner] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await fetchWorkspaceData();
      if ("redirectTo" in result) {
        router.replace(result.redirectTo);
        return;
      }
      setStores(result.stores);
      setStore(result.store);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Unable to load store workspace.");
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    let active = true;
    void fetchWorkspaceData()
      .then((result) => {
        if (!active) return;
        if ("redirectTo" in result) {
          router.replace(result.redirectTo);
          return;
        }
        setStores(result.stores);
        setStore(result.store);
        setLoading(false);
      })
      .catch((err) => {
        if (!active) return;
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/login");
          return;
        }
        setError(err instanceof Error ? err.message : "Unable to load store workspace.");
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  async function switchStore(storeId: string) {
    const res = await apiFetch<AuthTokenResponse>("/api/v1/auth/select-store", {
      method: "POST",
      body: JSON.stringify({ store_id: storeId }),
    });
    setAccessToken(res.access_token);
    await loadWorkspace();
  }

  async function handleLogout() {
    await fetch("/api/v1/auth/logout", { method: "POST", credentials: "include" });
    setAccessToken(null);
    router.push("/login");
  }

  async function switchStoreSkin(targetPreset: "kirana" | "restaurant") {
    if (!store) return;
    setSwitchingSkin(true);
    setSwitchBanner(null);
    setError(null);
    try {
      const nextModules = defaultModulesForPreset(targetPreset);
      const nextConfig: StoreConfigPayload = {
        store_type: targetPreset,
        layout: targetPreset === "restaurant" ? "table_floor" : "counter_grid",
        modules: nextModules,
        billing: {
          ...store.config.billing,
          gst_mode: targetPreset === "restaurant" ? "exclusive" : "inclusive",
          receipt_format: targetPreset === "restaurant" ? "thermal_80mm" : "thermal_58mm",
          service_charge_percent: targetPreset === "restaurant" ? "5.00" : "0.00",
        },
        ui: {
          ...store.config.ui,
          quick_buttons:
            targetPreset === "restaurant"
              ? ["chai", "masala_dosa", "filter_coffee"]
              : ["milk", "bread", "sugar_1kg"],
          kitchen_stations:
            targetPreset === "restaurant"
              ? store.config.ui.kitchen_stations.length > 0
                ? store.config.ui.kitchen_stations
                : ["main_kitchen", "tandoor", "beverages"]
              : [],
        },
      };

      const updated = await apiFetch<ActiveStoreDetailsResponse>("/api/v1/stores/current/config", {
        method: "PATCH",
        body: JSON.stringify({
          config: nextConfig,
          seed_tables_if_empty: targetPreset === "restaurant" ? 6 : 0,
          load_demo_catalog: seedMenuOnSwitch,
        }),
      });
      await cacheStoreSnapshot(updated);
      setStore(updated);
      setSwitchBanner(
        targetPreset === "restaurant"
          ? "Switched live to Restaurant + KDS (table_floor)."
          : "Switched live to Kirana Counter (counter_grid)."
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to switch store skin.");
    } finally {
      setSwitchingSkin(false);
    }
  }

  async function handleLoadDemoSuite() {
    setSeedingDemoSuite(true);
    setSwitchBanner(null);
    setError(null);
    try {
      const res = await seedDemoStoreSuite();
      await loadWorkspace();
      setSwitchBanner(
        `Loaded ${res.stores_seeded.length} demo stores (Kirana, Spice Kitchen with live KOT, MedPlus with FEFO batches). Switch stores from the top bar.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load demo store suite.");
    } finally {
      setSeedingDemoSuite(false);
    }
  }

  if (loading) {
    return (
      <main className="mx-auto flex min-h-screen max-w-5xl items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">Loading configured store...</p>
      </main>
    );
  }

  if (error || !store) {
    return (
      <main className="mx-auto flex min-h-screen max-w-2xl flex-col items-center justify-center gap-4 p-6">
        <p className="text-sm text-destructive">{error ?? "Store context unavailable."}</p>
        <div className="flex gap-3">
          <Button onClick={() => void loadWorkspace()} variant="outline">
            Retry
          </Button>
          <Button nativeButton={false} render={<Link href="/onboarding" />}>
            Set Up Store
          </Button>
        </div>
      </main>
    );
  }

  const enabledModules = Object.entries(store.config.modules)
    .filter(([, enabled]) => enabled)
    .map(([name]) => name);

  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b pb-5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge>{store.config.store_type}</Badge>
            <Badge variant="outline">Skin: {store.config.layout}</Badge>
            <Badge variant="secondary">Role: {store.role}</Badge>
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">{store.name}</h1>
          <p className="text-sm text-muted-foreground">
            Doc mode: <code className="font-mono">{store.seeded.primary_doc_type}</code> · FY{" "}
            <code className="font-mono">{store.seeded.financial_year}</code> · State{" "}
            <code className="font-mono">{store.state_code}</code>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {stores.length > 1 && (
            <select
              aria-label="Switch active store"
              value={store.store_id}
              onChange={(e) => void switchStore(e.target.value)}
              className="h-9 rounded-md border border-input bg-background px-3 text-sm"
            >
              {stores.map((s) => (
                <option key={s.store_id} value={s.store_id}>
                  {s.store_name} ({s.role})
                </option>
              ))}
            </select>
          )}
          <Button nativeButton={false} size="sm" render={<Link href="/pos" />}>
            Open POS Counter
          </Button>
          {store.config.modules.table_kot ? (
            <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/kds" />}>
              Open Live KDS
            </Button>
          ) : null}
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/catalog" />}>
            Open Catalog
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/purchases" />}>
            Purchases &amp; Stock
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/returns" />}>
            Returns &amp; Bills
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/parties" />}>
            Parties &amp; Udhaar
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/dashboard" />}>
            Dashboard
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/staff" />}>
            Staff &amp; Audit
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/settings" />}>
            Settings
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/onboarding" />}>
            + New Store
          </Button>
          <Button variant="destructive" size="sm" onClick={() => void handleLogout()}>
            Sign Out
          </Button>
        </div>
      </header>

      <section className="grid gap-4 sm:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Seeded Units</CardDescription>
            <CardTitle className="text-2xl">{store.seeded.units_count}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            pcs, g, kg, ml, l, strip, tab, plate
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>GST 2.0 Slabs</CardDescription>
            <CardTitle className="text-2xl">{store.seeded.tax_slabs_count}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            0%, 5%, 18%, 40% (eff. 22 Sep 2025)
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Invoice Counters</CardDescription>
            <CardTitle className="text-2xl">{store.seeded.invoice_counters_count}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            Prefix: {store.config.billing.invoice_prefix} + CN series
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Floor Tables</CardDescription>
            <CardTitle className="text-2xl">{store.seeded.floor_tables_count}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {store.config.modules.table_kot ? "KOT floor active" : "Counter mode (no tables)"}
          </CardContent>
        </Card>
      </section>

      <Card>
        <CardHeader>
          <CardTitle>Active Modules &amp; Billing Config</CardTitle>
          <CardDescription>
            Driven dynamically by PostgreSQL <code className="font-mono">store_configs</code> with
            strict <code className="font-mono">FORCE RLS</code> tenant isolation.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {enabledModules.map((mod) => (
              <Badge key={mod} variant="secondary">
                {mod}
              </Badge>
            ))}
          </div>
          <div className="grid gap-2 text-sm text-muted-foreground sm:grid-cols-3">
            <div>Tax mode: {store.config.billing.gst_mode}</div>
            <div>Receipt: {store.config.billing.receipt_format}</div>
            <div>Service charge: {store.config.billing.service_charge_percent}%</div>
          </div>

          {["owner", "manager"].includes(store.role) ? (
            <div className="mt-4 space-y-3 rounded-lg border bg-muted/20 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold">
                    Live Engine Skin Switcher (Zero Code Change)
                  </h2>
                  <p className="text-xs text-muted-foreground">
                    Switch this store between Kirana Counter and Restaurant Table + KDS live using{" "}
                    <code className="font-mono">store_configs</code>.
                  </p>
                </div>
                <label className="flex items-center gap-1.5 text-xs">
                  <input
                    type="checkbox"
                    checked={seedMenuOnSwitch}
                    onChange={(e) => setSeedMenuOnSwitch(e.target.checked)}
                  />
                  <span>Also ensure demo catalog items</span>
                </label>
              </div>

              {switchBanner ? (
                <div
                  data-testid="skin-switch-banner"
                  className="rounded border border-emerald-400 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-900"
                >
                  {switchBanner}
                </div>
              ) : null}

              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  size="sm"
                  data-testid="switch-kirana-btn"
                  variant={store.config.layout === "counter_grid" ? "default" : "outline"}
                  disabled={switchingSkin}
                  onClick={() => void switchStoreSkin("kirana")}
                >
                  Use Kirana Counter (counter_grid)
                </Button>
                <Button
                  type="button"
                  size="sm"
                  data-testid="switch-restaurant-btn"
                  variant={store.config.layout === "table_floor" ? "default" : "outline"}
                  disabled={switchingSkin}
                  onClick={() => void switchStoreSkin("restaurant")}
                >
                  Switch to Restaurant + KDS (table_floor)
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  data-testid="load-demo-suite-btn"
                  disabled={seedingDemoSuite || switchingSkin}
                  onClick={() => void handleLoadDemoSuite()}
                >
                  {seedingDemoSuite ? "Seeding Demo Suite..." : "Load Demo Store Data"}
                </Button>
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </main>
  );
}
