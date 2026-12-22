"use client";

import {
  CheckCircle2,
  ChefHat,
  Clock,
  Flame,
  RefreshCw,
  UtensilsCrossed,
  Wifi,
  WifiOff,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/core/auth/client";
import { useStoreWebSocket } from "@/core/realtime/use-store-ws";
import { KotOut, KotStatus } from "@/core/restaurant/types";
import { useStoreConfig } from "@/core/store-config/context";

function formatElapsedMmSs(
  createdIso: string,
  nowMs: number | null
): { label: string; seconds: number } {
  if (nowMs === null) {
    return { label: "00:00", seconds: 0 };
  }
  const started = Date.parse(createdIso);
  const diffSec = Number.isNaN(started) ? 0 : Math.max(0, Math.floor((nowMs - started) / 1000));
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  return {
    label: `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`,
    seconds: diffSec,
  };
}

function timerToneClasses(seconds: number): string {
  if (seconds >= 720) return "border-red-500 bg-red-100 text-red-900";
  if (seconds >= 300) return "border-amber-500 bg-amber-100 text-amber-900";
  return "border-slate-300 bg-slate-100 text-slate-800";
}

function stationPillClasses(station: string): string {
  if (station === "beverages" || station === "bar") {
    return "border-sky-300 bg-sky-50 text-sky-900";
  }
  if (station === "tandoor") {
    return "border-orange-300 bg-orange-50 text-orange-900";
  }
  return "border-violet-300 bg-violet-50 text-violet-900";
}

function statusCardBorder(status: KotStatus): string {
  if (status === "queued") return "border-amber-400 bg-amber-50/40";
  if (status === "preparing") return "border-blue-500 bg-blue-50/40";
  if (status === "ready") return "border-emerald-500 bg-emerald-50/40";
  return "border-slate-300 bg-card";
}

async function fetchKdsQueue(
  selectedStation: string,
  statusFilter: "active" | KotStatus
): Promise<KotOut[]> {
  const qs = new URLSearchParams();
  if (selectedStation !== "all") {
    qs.set("station", selectedStation);
  }
  if (statusFilter === "served") {
    qs.set("status", "served");
    qs.set("active_only", "false");
  } else if (statusFilter !== "active") {
    qs.set("status", statusFilter);
  } else {
    qs.set("active_only", "true");
  }
  return apiFetch<KotOut[]>(`/api/v1/kds/kots?${qs.toString()}`);
}

export function KdsBoard() {
  const { store, config, loading, error, refreshStore, logout } = useStoreConfig();

  const [kots, setKots] = useState<KotOut[]>([]);
  const [loadingKots, setLoadingKots] = useState(true);
  const [kdsError, setKdsError] = useState<string | null>(null);
  const [busyKotId, setBusyKotId] = useState<string | null>(null);
  const [selectedStation, setSelectedStation] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<"active" | KotStatus>("active");
  const [nowMs, setNowMs] = useState<number | null>(null);

  const loadKots = useCallback(async () => {
    if (!store) return;
    try {
      const rows = await fetchKdsQueue(selectedStation, statusFilter);
      setKots(rows);
      setKdsError(null);
    } catch (err) {
      setKdsError(err instanceof Error ? err.message : "Failed to load KDS queue.");
    } finally {
      setLoadingKots(false);
    }
  }, [selectedStation, statusFilter, store]);

  useEffect(() => {
    if (!store) return;
    let active = true;
    fetchKdsQueue(selectedStation, statusFilter)
      .then((rows) => {
        if (!active) return;
        setKots(rows);
        setKdsError(null);
      })
      .catch((err) => {
        if (!active) return;
        setKdsError(err instanceof Error ? err.message : "Failed to load KDS queue.");
      })
      .finally(() => {
        if (active) setLoadingKots(false);
      });
    return () => {
      active = false;
    };
  }, [selectedStation, statusFilter, store]);

  useEffect(() => {
    const kick = setTimeout(() => setNowMs(Date.now()), 0);
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => {
      clearTimeout(kick);
      clearInterval(id);
    };
  }, []);

  const { connected: wsConnected } = useStoreWebSocket({
    storeId: store?.store_id ?? null,
    station: selectedStation === "all" ? null : selectedStation,
    enabled: Boolean(store && config?.modules.table_kot),
    onEvent: (evt) => {
      if (
        evt.event_type === "ws.connected" ||
        evt.event_type === "kot.created" ||
        evt.event_type === "kot.status" ||
        evt.event_type === "order.ready" ||
        evt.event_type === "table.status"
      ) {
        void loadKots();
      }
    },
  });

  useEffect(() => {
    if (wsConnected || !store) return;
    const timer = setInterval(() => {
      void loadKots();
    }, 10_000);
    return () => clearInterval(timer);
  }, [loadKots, store, wsConnected]);

  const stationOptions = useMemo(() => {
    const set = new Set<string>(config?.ui.kitchen_stations ?? []);
    for (const k of kots) set.add(k.station);
    if (set.size === 0) {
      set.add("main_kitchen");
      set.add("tandoor");
      set.add("beverages");
    }
    return ["all", ...Array.from(set)];
  }, [config?.ui.kitchen_stations, kots]);

  async function advanceKot(kotId: string, nextStatus: "preparing" | "ready" | "served") {
    setBusyKotId(kotId);
    setKdsError(null);
    try {
      await apiFetch<KotOut>(`/api/v1/kds/kots/${kotId}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      await loadKots();
    } catch (err) {
      setKdsError(err instanceof Error ? err.message : "Failed to update KOT status.");
    } finally {
      setBusyKotId(null);
    }
  }

  if (loading) {
    return (
      <main className="mx-auto flex min-h-screen max-w-6xl items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">Loading Kitchen Display System...</p>
      </main>
    );
  }

  if (error || !store || !config) {
    return (
      <main className="mx-auto flex min-h-screen max-w-xl flex-col items-center justify-center gap-3 p-6 text-center">
        <p className="text-sm text-destructive">{error ?? "Store context unavailable."}</p>
        <Button onClick={() => void refreshStore()} variant="outline">
          Retry
        </Button>
      </main>
    );
  }

  const canActKds = ["owner", "manager", "captain", "kitchen_chef"].includes(store.role);

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <header className="border-b border-border bg-card/95 px-4 py-3 shadow-2xs backdrop-blur">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <ChefHat className="h-5 w-5 text-primary" />
            <span className="text-base font-bold tracking-tight">{store.name} · Live KDS</span>
            <Badge variant="outline" className="font-mono text-[11px]">
              Role: {store.role}
            </Badge>
            <Badge
              data-testid="kds-ws-status"
              variant="outline"
              className={
                wsConnected
                  ? "border-emerald-500 bg-emerald-50 text-emerald-800 text-[11px]"
                  : "border-amber-400 bg-amber-50 text-amber-800 text-[11px]"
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
          </div>

          <nav className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              nativeButton={false}
              render={<Link href="/pos" />}
            >
              Floor Map / POS
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              nativeButton={false}
              render={<Link href="/workspace" />}
            >
              Workspace
            </Button>
            <Button type="button" size="sm" variant="outline" onClick={() => void loadKots()}>
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
              Refresh
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => void logout()}>
              Sign Out
            </Button>
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1440px] flex-1 space-y-4 p-5">
        {!config.modules.table_kot ? (
          <div className="rounded-xl border border-dashed p-10 text-center">
            <p className="text-sm text-muted-foreground">
              The <code>table_kot</code> module is currently turned off for this store.
            </p>
            <Button
              className="mt-3"
              nativeButton={false}
              render={<Link href="/workspace" />}
            >
              Enable Restaurant Skin in Workspace
            </Button>
          </div>
        ) : (
          <>
            {/* Station & Status Controls */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-1.5">
                {stationOptions.map((st) => (
                  <Button
                    key={st}
                    type="button"
                    size="sm"
                    variant={selectedStation === st ? "default" : "outline"}
                    onClick={() => setSelectedStation(st)}
                    className="capitalize"
                  >
                    {st === "all" ? "All Stations" : st.replace(/_/g, " ")}
                  </Button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                {(
                  [
                    ["active", "Active Queue"],
                    ["queued", "Queued"],
                    ["preparing", "Preparing"],
                    ["ready", "Ready"],
                    ["served", "Served"],
                  ] as const
                ).map(([key, label]) => (
                  <Button
                    key={key}
                    type="button"
                    size="sm"
                    variant={statusFilter === key ? "secondary" : "ghost"}
                    onClick={() => setStatusFilter(key)}
                  >
                    {label}
                  </Button>
                ))}
              </div>
            </div>

            {kdsError ? (
              <div className="rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
                {kdsError}
              </div>
            ) : null}

            {loadingKots ? (
              <div className="flex h-56 items-center justify-center rounded-lg border text-sm text-muted-foreground">
                Loading kitchen tickets...
              </div>
            ) : kots.length === 0 ? (
              <div className="flex h-56 flex-col items-center justify-center gap-2 rounded-xl border border-dashed text-center">
                <UtensilsCrossed className="h-8 w-8 text-muted-foreground/60" />
                <p className="text-sm font-medium">No kitchen tickets in this queue.</p>
                <p className="text-xs text-muted-foreground">
                  New KOT rounds sent from the floor map appear here automatically.
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                {kots.map((kot) => {
                  const elapsed = formatElapsedMmSs(kot.created_at, nowMs);
                  const isBusy = busyKotId === kot.id;
                  return (
                    <article
                      key={kot.id}
                      data-testid={`kds-kot-card-${kot.kot_number}`}
                      className={`flex flex-col justify-between rounded-xl border-2 p-4 shadow-xs ${statusCardBorder(kot.status)}`}
                    >
                      <div className="space-y-3">
                        <div className="flex items-start justify-between gap-2 border-b pb-2.5">
                          <div>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-mono text-base font-bold">
                                {kot.kot_number}
                              </span>
                              <Badge variant="secondary" className="font-mono text-[10px]">
                                R{kot.round_number}
                              </Badge>
                              {kot.table_number ? (
                                <Badge className="font-mono text-[11px]">
                                  Table {kot.table_number}
                                </Badge>
                              ) : null}
                            </div>
                            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                              <span
                                className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium ${stationPillClasses(kot.station)}`}
                              >
                                {kot.station}
                              </span>
                              <span className="text-[11px] font-semibold uppercase text-muted-foreground">
                                {kot.status}
                              </span>
                            </div>
                          </div>

                          <div
                            className={`flex items-center gap-1 rounded border px-2 py-1 font-mono text-xs font-semibold ${timerToneClasses(elapsed.seconds)}`}
                            title="Elapsed time since KOT sent"
                          >
                            <Clock className="h-3 w-3" />
                            {elapsed.label}
                          </div>
                        </div>

                        <ul className="space-y-1.5 text-sm">
                          {kot.items.map((item) => (
                            <li
                              key={item.id}
                              className="rounded border bg-card/80 px-2.5 py-1.5"
                            >
                              <div className="flex items-baseline justify-between gap-2">
                                <span className="font-semibold">{item.product_name}</span>
                                <span className="shrink-0 font-mono text-xs font-bold">
                                  ×{Number(item.qty_sold)} {item.unit_code}
                                </span>
                              </div>
                              {item.notes ? (
                                <div className="mt-0.5 text-xs italic text-amber-800">
                                  Note: {item.notes}
                                </div>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      </div>

                      {canActKds ? (
                        <div className="mt-4 flex flex-wrap gap-2 border-t pt-3">
                          {kot.status === "queued" ? (
                            <Button
                              type="button"
                              size="sm"
                              className="w-full"
                              disabled={isBusy}
                              onClick={() => void advanceKot(kot.id, "preparing")}
                            >
                              <Flame className="mr-1.5 h-3.5 w-3.5" />
                              {isBusy ? "Updating..." : "Start Preparing"}
                            </Button>
                          ) : null}

                          {kot.status === "preparing" ? (
                            <Button
                              type="button"
                              size="sm"
                              className="w-full bg-emerald-600 hover:bg-emerald-700"
                              disabled={isBusy}
                              onClick={() => void advanceKot(kot.id, "ready")}
                            >
                              <CheckCircle2 className="mr-1.5 h-3.5 w-3.5" />
                              {isBusy ? "Updating..." : "Mark Ready"}
                            </Button>
                          ) : null}

                          {kot.status === "ready" ? (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              className="w-full"
                              disabled={isBusy}
                              onClick={() => void advanceKot(kot.id, "served")}
                            >
                              {isBusy ? "Updating..." : "Mark Served"}
                            </Button>
                          ) : null}
                        </div>
                      ) : (
                        <div className="mt-3 border-t pt-2 text-center text-[11px] text-muted-foreground">
                          Read-only view ({store.role})
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}
