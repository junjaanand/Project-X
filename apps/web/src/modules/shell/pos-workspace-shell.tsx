"use client";

import { KeyRound } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createElement, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { t } from "@/core/i18n/messages";
import { moduleRegistry } from "@/core/module-registry/registry";
import { SlotName } from "@/core/module-registry/types";
import { useStoreConfig } from "@/core/store-config/context";
import { DeferredSkinCard } from "@/modules/layouts/deferred-skin-card";
import { PinSwitchModal } from "@/modules/staff/pin-switch-modal";

import "@/modules/registry-init";

export function SlotOutlet({
  name,
  extra,
}: {
  name: SlotName;
  extra?: Record<string, string | boolean | undefined>;
}) {
  const { store, config } = useStoreConfig();
  if (!store || !config) return null;

  const components = moduleRegistry.getSlotComponents(name, config.modules);
  if (components.length === 0) return null;

  return (
    <>
      {components.map((Cmp, idx) => createElement(Cmp, { key: `${name}-${idx}`, store, extra }))}
    </>
  );
}

export function PosWorkspaceShell() {
  const pathname = usePathname();
  const { store, stores, config, loading, error, refreshStore, switchStore, logout } =
    useStoreConfig();
  const [pinModalOpen, setPinModalOpen] = useState(false);

  const navLinks = useMemo(
    () => (config ? moduleRegistry.getNavLinks(config.modules) : []),
    [config]
  );

  if (loading) {
    return (
      <main className="mx-auto flex min-h-screen max-w-6xl items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">Loading POS shell configuration...</p>
      </main>
    );
  }

  if (error || !store || !config) {
    return (
      <main className="mx-auto flex min-h-screen max-w-xl flex-col items-center justify-center gap-3 p-6 text-center">
        <p className="text-sm text-destructive">{error ?? "Store configuration not loaded."}</p>
        <Button onClick={() => void refreshStore()} variant="outline">
          Retry
        </Button>
      </main>
    );
  }

  const activeLayout = moduleRegistry.getLayout(config.layout) ?? DeferredSkinCard;

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <header className="no-print border-b border-border bg-card/95 px-4 py-2.5 shadow-2xs backdrop-blur">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-primary" aria-hidden="true" />
            <span className="text-base font-bold tracking-tight text-foreground">{store.name}</span>
            <Badge
              variant="outline"
              className="border-primary/25 bg-primary/5 font-mono text-[11px] text-primary"
            >
              {store.seeded.primary_doc_type.replace(/_/g, " ").toUpperCase()}
            </Badge>
            <Badge variant="secondary" className="font-mono text-[11px]">
              {config.layout}
            </Badge>
            <SlotOutlet name="header_badges" />
          </div>

          <nav className="flex flex-wrap items-center gap-1.5">
            {navLinks.map((item) => {
              const active = pathname === item.href;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={
                    active
                      ? "rounded-md bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground shadow-2xs"
                      : "rounded-md px-2.5 py-1 text-xs font-medium text-muted-foreground transition hover:bg-muted hover:text-foreground"
                  }
                >
                  {item.label}
                </Link>
              );
            })}

            {stores.length > 1 ? (
              <select
                aria-label="Switch active store"
                value={store.store_id}
                onChange={(e) => void switchStore(e.target.value)}
                className="h-8 rounded-md border border-input bg-background px-2 text-xs"
              >
                {stores.map((s) => (
                  <option key={s.store_id} value={s.store_id}>
                    {s.store_name} ({s.role})
                  </option>
                ))}
              </select>
            ) : null}

            <Button
              type="button"
              variant="outline"
              size="sm"
              data-testid="header-pin-switch-btn"
              onClick={() => setPinModalOpen(true)}
            >
              <KeyRound className="mr-1 h-3.5 w-3.5" />
              {t("nav.switchStaffPin")}
            </Button>

            <Button type="button" variant="ghost" size="sm" onClick={() => void logout()}>
              Sign Out
            </Button>
          </nav>
          <PinSwitchModal open={pinModalOpen} onClose={() => setPinModalOpen(false)} />
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1440px] flex-1">
        {createElement(activeLayout, { store })}
      </main>
    </div>
  );
}
