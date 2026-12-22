"use client";

import { KeyRound } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ReactNode, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { t } from "@/core/i18n/messages";
import { moduleRegistry } from "@/core/module-registry/registry";
import { useStoreConfig } from "@/core/store-config/context";
import { PinSwitchModal } from "@/modules/staff/pin-switch-modal";

import "@/modules/registry-init";

export function AppNavHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
}) {
  const pathname = usePathname();
  const { store, stores, config, switchStore, logout } = useStoreConfig();
  const [pinModalOpen, setPinModalOpen] = useState(false);

  const navLinks = useMemo(
    () => (config ? moduleRegistry.getNavLinks(config.modules) : []),
    [config]
  );

  if (!store || !config) return null;

  return (
    <header className="no-print border-b border-border bg-card/95 shadow-2xs backdrop-blur">
      <div className="mx-auto flex max-w-[1440px] flex-col gap-3 px-4 py-3 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-primary" aria-hidden="true" />
            <span className="text-base font-bold tracking-tight text-foreground">{store.name}</span>
            <Badge
              variant="outline"
              className="border-primary/25 bg-primary/5 font-mono text-[11px] text-primary"
            >
              {store.seeded.primary_doc_type.replace(/_/g, " ").toUpperCase()}
            </Badge>
            <Badge variant="secondary" className="text-[11px]">
              {store.role}
            </Badge>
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
                      ? "rounded-md bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground"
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

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>
            {subtitle ? <p className="text-xs text-muted-foreground">{subtitle}</p> : null}
          </div>
          {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
        </div>
      </div>
    </header>
  );
}
