"use client";

import { ChefHat, Plus, RefreshCw, Users, Wifi, WifiOff } from "lucide-react";
import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiFetch } from "@/core/auth/client";
import { CategoryOut, ProductOut, UnitConversionOut } from "@/core/catalog/types";
import { LayoutProps } from "@/core/module-registry/types";
import { useStoreWebSocket } from "@/core/realtime/use-store-ws";
import { FloorTableOut, FloorTableStatus } from "@/core/restaurant/types";
import { TableOrderDrawer } from "@/modules/table-kot/table-order-drawer";

async function fetchFloorBundle() {
  const [tbls, prods, cats, convs] = await Promise.all([
    apiFetch<FloorTableOut[]>("/api/v1/tables"),
    apiFetch<ProductOut[]>("/api/v1/catalog/products"),
    apiFetch<CategoryOut[]>("/api/v1/catalog/categories"),
    apiFetch<UnitConversionOut[]>("/api/v1/catalog/unit-conversions"),
  ]);
  return { tbls, prods, cats, convs };
}

function tableCardClasses(tbl: FloorTableOut): {
  card: string;
  badge: string;
  label: string;
} {
  if (tbl.status === "available") {
    return {
      card: "border-emerald-300 bg-emerald-50/70 hover:border-emerald-500",
      badge: "border-emerald-500 bg-emerald-100 text-emerald-900",
      label: "Available",
    };
  }
  if (tbl.status === "occupied") {
    return {
      card: "border-amber-300 bg-amber-50/80 hover:border-amber-500",
      badge: "border-amber-500 bg-amber-100 text-amber-900",
      label: "Occupied",
    };
  }
  if (tbl.status === "bill_printed") {
    return {
      card: "border-yellow-400 bg-yellow-50 hover:border-yellow-600",
      badge: "border-yellow-600 bg-yellow-200/70 text-yellow-950",
      label: "Bill Printed",
    };
  }
  // kot_active
  if (tbl.active_order_status === "ready") {
    return {
      card: "border-sky-400 bg-sky-50 hover:border-sky-600",
      badge: "border-sky-500 bg-sky-100 text-sky-900",
      label: "Ready to Serve",
    };
  }
  return {
    card: "border-rose-300 bg-rose-50/80 hover:border-rose-500",
    badge: "border-rose-500 bg-rose-100 text-rose-900",
    label: "KOT Active",
  };
}

export function TableFloorLayout({ store }: LayoutProps) {
  const [tables, setTables] = useState<FloorTableOut[]>([]);
  const [products, setProducts] = useState<ProductOut[]>([]);
  const [categories, setCategories] = useState<CategoryOut[]>([]);
  const [conversions, setConversions] = useState<UnitConversionOut[]>([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<"all" | FloorTableStatus>("all");
  const [selectedTableId, setSelectedTableId] = useState<string | null>(null);
  const [drawerSyncTick, setDrawerSyncTick] = useState(0);

  const [showAddTable, setShowAddTable] = useState(false);
  const [newTableNumber, setNewTableNumber] = useState("");
  const [newZoneName, setNewZoneName] = useState("Main Hall");
  const [newCapacity, setNewCapacity] = useState("4");
  const [creatingTable, setCreatingTable] = useState(false);

  const canManageTables = ["owner", "manager"].includes(store.role);

  const loadTablesOnly = useCallback(async () => {
    try {
      const nextTables = await apiFetch<FloorTableOut[]>("/api/v1/tables");
      setTables(nextTables);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load floor tables.");
    }
  }, []);

  const loadAll = useCallback(async () => {
    try {
      const { tbls, prods, cats, convs } = await fetchFloorBundle();
      setTables(tbls);
      setProducts(prods);
      setCategories(cats);
      setConversions(convs);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load restaurant workspace.");
    } finally {
      setLoading(false);
    }
  }, []);

  const handleTablesChanged = useCallback(() => {
    void loadTablesOnly();
  }, [loadTablesOnly]);

  useEffect(() => {
    let active = true;
    fetchFloorBundle()
      .then(({ tbls, prods, cats, convs }) => {
        if (!active) return;
        setTables(tbls);
        setProducts(prods);
        setCategories(cats);
        setConversions(convs);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load restaurant workspace.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [store.store_id]);

  const { connected: wsConnected } = useStoreWebSocket({
    storeId: store.store_id,
    onEvent: (evt) => {
      if (
        evt.event_type === "table.status" ||
        evt.event_type === "kot.created" ||
        evt.event_type === "kot.status" ||
        evt.event_type === "order.ready" ||
        evt.event_type === "order.billed" ||
        evt.event_type === "invoice.paid"
      ) {
        void loadTablesOnly();
        setDrawerSyncTick((n) => n + 1);
      }
    },
  });

  // Safety background sync only while WS is temporarily disconnected
  useEffect(() => {
    if (wsConnected) return;
    const timer = setInterval(() => {
      void loadTablesOnly();
    }, 10_000);
    return () => clearInterval(timer);
  }, [wsConnected, loadTablesOnly]);

  const counts = useMemo(() => {
    const map: Record<FloorTableStatus, number> = {
      available: 0,
      occupied: 0,
      kot_active: 0,
      bill_printed: 0,
    };
    for (const t of tables) map[t.status] += 1;
    return map;
  }, [tables]);

  const filteredTables = useMemo(
    () => (statusFilter === "all" ? tables : tables.filter((t) => t.status === statusFilter)),
    [tables, statusFilter]
  );

  const tablesByZone = useMemo(() => {
    const grouped = new Map<string, FloorTableOut[]>();
    for (const tbl of filteredTables) {
      const list = grouped.get(tbl.zone_name) ?? [];
      list.push(tbl);
      grouped.set(tbl.zone_name, list);
    }
    return Array.from(grouped.entries());
  }, [filteredTables]);

  const selectedTable = useMemo(
    () => tables.find((t) => t.id === selectedTableId) ?? null,
    [tables, selectedTableId]
  );

  async function handleCreateTable(e: FormEvent) {
    e.preventDefault();
    if (!newTableNumber.trim()) return;
    setCreatingTable(true);
    setError(null);
    try {
      await apiFetch<FloorTableOut>("/api/v1/tables", {
        method: "POST",
        body: JSON.stringify({
          table_number: newTableNumber.trim(),
          zone_name: newZoneName.trim() || "Main Hall",
          capacity: Number(newCapacity) || 4,
        }),
      });
      setNewTableNumber("");
      setShowAddTable(false);
      await loadTablesOnly();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create table.");
    } finally {
      setCreatingTable(false);
    }
  }

  async function seedStarterRestaurantMenu() {
    await apiFetch("/api/v1/catalog/demo-seed", {
      method: "POST",
      body: JSON.stringify({ preset: "restaurant" }),
    });
    await loadAll();
  }

  return (
    <>
      <div className="no-print mx-auto flex max-w-[1440px] flex-col gap-5 p-5">
        {/* Top Floor Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            {(
              [
                ["all", `All (${tables.length})`],
                ["available", `Available (${counts.available})`],
                ["occupied", `Occupied (${counts.occupied})`],
                ["kot_active", `KOT Active (${counts.kot_active})`],
                ["bill_printed", `Bill Printed (${counts.bill_printed})`],
              ] as const
            ).map(([key, label]) => (
              <Button
                key={key}
                type="button"
                size="sm"
                variant={statusFilter === key ? "default" : "outline"}
                onClick={() => setStatusFilter(key)}
              >
                {label}
              </Button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Badge
              data-testid="floor-ws-status"
              variant="outline"
              className={
                wsConnected
                  ? "border-emerald-500 bg-emerald-50 text-emerald-800"
                  : "border-amber-400 bg-amber-50 text-amber-800"
              }
            >
              {wsConnected ? (
                <>
                  <Wifi className="mr-1 h-3 w-3" />
                  Live WS
                </>
              ) : (
                <>
                  <WifiOff className="mr-1 h-3 w-3" />
                  Reconnecting...
                </>
              )}
            </Badge>

            {canManageTables ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setShowAddTable((v) => !v)}
              >
                <Plus className="mr-1 h-3.5 w-3.5" />
                Add Table
              </Button>
            ) : null}

            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => void loadAll()}
            >
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
              Refresh
            </Button>

            <Button type="button" size="sm" nativeButton={false} render={<Link href="/kds" />}>
              <ChefHat className="mr-1.5 h-3.5 w-3.5" />
              Open Live KDS
            </Button>
          </div>
        </div>

        {showAddTable ? (
          <form
            onSubmit={(e) => void handleCreateTable(e)}
            className="flex flex-wrap items-end gap-2 rounded-lg border bg-card p-3"
          >
            <div>
              <label className="mb-1 block text-xs font-medium">Table Number</label>
              <Input
                value={newTableNumber}
                onChange={(e) => setNewTableNumber(e.target.value)}
                placeholder="e.g. T7 or Patio-1"
                required
                className="h-9 w-40"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium">Zone</label>
              <Input
                value={newZoneName}
                onChange={(e) => setNewZoneName(e.target.value)}
                placeholder="Main Hall"
                className="h-9 w-40"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium">Seats</label>
              <Input
                type="number"
                min={1}
                max={32}
                value={newCapacity}
                onChange={(e) => setNewCapacity(e.target.value)}
                className="h-9 w-24"
              />
            </div>
            <Button type="submit" size="sm" disabled={creatingTable}>
              {creatingTable ? "Adding..." : "Create Table"}
            </Button>
          </form>
        ) : null}

        {error ? (
          <div className="rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
            {error}
          </div>
        ) : null}

        {loading ? (
          <div className="flex h-64 items-center justify-center rounded-lg border text-sm text-muted-foreground">
            Loading floor map...
          </div>
        ) : tables.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-dashed p-12 text-center">
            <p className="text-sm text-muted-foreground">
              No floor tables configured yet for this restaurant store.
            </p>
            {canManageTables ? (
              <Button type="button" onClick={() => setShowAddTable(true)}>
                <Plus className="mr-1.5 h-4 w-4" />
                Add First Table
              </Button>
            ) : null}
          </div>
        ) : (
          <div className="space-y-6">
            {tablesByZone.map(([zoneName, zoneTables]) => (
              <section key={zoneName} className="space-y-3">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  {zoneName} ({zoneTables.length})
                </h2>
                <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-6">
                  {zoneTables.map((tbl) => {
                    const style = tableCardClasses(tbl);
                    return (
                      <button
                        key={tbl.id}
                        type="button"
                        data-testid={`table-card-${tbl.table_number}`}
                        onClick={() => setSelectedTableId(tbl.id)}
                        className={`flex min-h-[138px] flex-col justify-between rounded-xl border-2 p-4 text-left transition shadow-2xs ${style.card}`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <span className="font-mono text-xl font-bold tracking-tight">
                            {tbl.table_number}
                          </span>
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${style.badge}`}
                          >
                            {style.label}
                          </span>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5">
                          {tbl.kot_rounds_count > 0 ? (
                            <Badge variant="secondary" className="font-mono text-[10px]">
                              Round {tbl.kot_rounds_count}
                            </Badge>
                          ) : null}
                          {tbl.active_kots_count > 0 ? (
                            <Badge variant="outline" className="bg-white/80 font-mono text-[10px]">
                              {tbl.active_kots_count} KOT active
                            </Badge>
                          ) : null}
                          {tbl.pending_lines_count > 0 ? (
                            <Badge variant="outline" className="bg-white/80 font-mono text-[10px]">
                              {tbl.pending_lines_count} pending
                            </Badge>
                          ) : null}
                        </div>

                        <div className="flex items-center justify-between pt-2 text-xs">
                          <span className="flex items-center gap-1 text-muted-foreground">
                            <Users className="h-3.5 w-3.5" />
                            {tbl.capacity}
                          </span>
                          {tbl.active_order_grand_total ? (
                            <span className="font-mono font-bold">
                              ₹{tbl.active_order_grand_total}
                            </span>
                          ) : (
                            <span className="text-[11px] text-muted-foreground">Tap to open</span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </section>
            ))}
          </div>
        )}
      </div>

      {selectedTable ? (
        <TableOrderDrawer
          key={selectedTable.id}
          store={store}
          table={selectedTable}
          products={products}
          categories={categories}
          conversions={conversions}
          externalSyncTick={drawerSyncTick}
          onClose={() => setSelectedTableId(null)}
          onTablesChanged={handleTablesChanged}
          onDemoSeedRequested={seedStarterRestaurantMenu}
        />
      ) : null}
    </>
  );
}
