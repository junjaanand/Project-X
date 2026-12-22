import { ComponentType } from "react";

import { LayoutId, ModuleFlags } from "@/core/auth/client";

import { LayoutProps, ModuleRegistration, NavLinkSpec, SlotName, SlotProps } from "./types";

class Registry {
  private layouts = new Map<LayoutId, ComponentType<LayoutProps>>();
  private modules = new Map<keyof ModuleFlags, ModuleRegistration>();

  registerLayout(layoutId: LayoutId, component: ComponentType<LayoutProps>): void {
    this.layouts.set(layoutId, component);
  }

  registerModule(registration: ModuleRegistration): void {
    this.modules.set(registration.moduleId, registration);
  }

  getLayout(layoutId: LayoutId): ComponentType<LayoutProps> | null {
    return this.layouts.get(layoutId) ?? null;
  }

  getSlotComponents(slot: SlotName, enabledModules: ModuleFlags): ComponentType<SlotProps>[] {
    const out: ComponentType<SlotProps>[] = [];
    for (const [modId, reg] of this.modules.entries()) {
      if (!enabledModules[modId]) continue;
      const cmp = reg.slots?.[slot];
      if (cmp) out.push(cmp);
    }
    return out;
  }

  getNavLinks(enabledModules: ModuleFlags, role?: string): NavLinkSpec[] {
    const isAdmin = !role || role === "owner" || role === "manager";
    const canManageStock = isAdmin || role === "inventory_clerk";
    const links: NavLinkSpec[] = [
      { href: "/pos", label: "POS Counter", priority: 10 },
      { href: "/catalog", label: "Catalog", priority: 20 },
      ...(canManageStock
        ? [{ href: "/purchases", label: "Purchases & Stock", priority: 40 }]
        : []),
      { href: "/returns", label: "Returns & Bills", priority: 50 },
      { href: "/parties", label: "Parties & Udhaar", priority: 60 },
      ...(isAdmin
        ? [
            { href: "/dashboard", label: "Dashboard", priority: 70 },
            { href: "/staff", label: "Staff & Audit", priority: 75 },
            { href: "/settings", label: "Settings", priority: 80 },
          ]
        : []),
    ];
    for (const [modId, reg] of this.modules.entries()) {
      if (!enabledModules[modId] || !reg.navLinks) continue;
      links.push(...reg.navLinks);
    }
    return links.sort((a, b) => a.priority - b.priority);
  }
}

export const moduleRegistry = new Registry();
