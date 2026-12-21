"use client";

import { Badge } from "@/components/ui/badge";
import { moduleRegistry } from "@/core/module-registry/registry";
import { CounterGridLayout } from "@/modules/layouts/counter-grid";
import { CounterSearchLayout } from "@/modules/layouts/counter-search";
import { DeferredSkinCard } from "@/modules/layouts/deferred-skin-card";
import { TableFloorLayout } from "@/modules/layouts/table-floor";

function UnitSplitBadge() {
  return (
    <Badge variant="outline" className="text-[10px]">
      Weights Active
    </Badge>
  );
}

function UdhaarBadge() {
  return (
    <Badge variant="outline" className="text-[10px]">
      Udhaar Enabled
    </Badge>
  );
}

function BatchExpiryBadge() {
  return (
    <Badge variant="outline" className="text-[10px]">
      Batch &amp; Expiry
    </Badge>
  );
}

let initialized = false;

export function ensureModulesRegistered(): void {
  if (initialized) return;
  initialized = true;

  moduleRegistry.registerLayout("counter_grid", CounterGridLayout);
  moduleRegistry.registerLayout("table_floor", TableFloorLayout);
  moduleRegistry.registerLayout("counter_search", CounterSearchLayout);
  moduleRegistry.registerLayout("counter_quick", DeferredSkinCard);

  moduleRegistry.registerModule({
    moduleId: "unit_splitting",
    label: "Unit Splitting",
    slots: { header_badges: UnitSplitBadge },
  });

  moduleRegistry.registerModule({
    moduleId: "udhaar_credit",
    label: "Udhaar Khata",
    slots: { header_badges: UdhaarBadge },
  });

  moduleRegistry.registerModule({
    moduleId: "batch_expiry",
    label: "Batch & Expiry",
    slots: { header_badges: BatchExpiryBadge },
  });

  moduleRegistry.registerModule({
    moduleId: "table_kot",
    label: "Restaurant Tables & KDS",
    navLinks: [{ href: "/kds", label: "KDS", priority: 30 }],
  });
}

ensureModulesRegistered();
