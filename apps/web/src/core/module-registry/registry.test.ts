import { describe, expect, it } from "vitest";

import { ModuleFlags } from "@/core/auth/client";
import { t } from "@/core/i18n/messages";

import { moduleRegistry } from "./registry";

function DummyLayout() {
  return null;
}

function DummyFloorLayout() {
  return null;
}

function DummySlot() {
  return null;
}

const FLAGS_NONE: ModuleFlags = {
  table_kot: false,
  recipe_deduction: false,
  batch_expiry: false,
  unit_splitting: false,
  hostel_wallet: false,
  udhaar_credit: false,
  vision_checkout: false,
  supplier_bill_scan: false,
  owner_ai_copilot: false,
};

describe("config-driven ModuleRegistry", () => {
  it("resolves registered layout and mounts only enabled module slots & nav links", () => {
    moduleRegistry.registerLayout("counter_grid", DummyLayout);
    moduleRegistry.registerModule({
      moduleId: "table_kot",
      label: "Table KOT",
      slots: { header_badges: DummySlot },
      navLinks: [{ href: "/kds", label: "KDS", priority: 30 }],
    });

    expect(moduleRegistry.getLayout("counter_grid")).toBe(DummyLayout);
    expect(moduleRegistry.getSlotComponents("header_badges", FLAGS_NONE)).toHaveLength(0);
    expect(moduleRegistry.getNavLinks(FLAGS_NONE).some((l) => l.href === "/kds")).toBe(false);

    const withKot = { ...FLAGS_NONE, table_kot: true };
    expect(moduleRegistry.getSlotComponents("header_badges", withKot)).toHaveLength(1);
    expect(moduleRegistry.getNavLinks(withKot).some((l) => l.href === "/kds")).toBe(true);

    moduleRegistry.registerLayout("table_floor", DummyFloorLayout);
    expect(moduleRegistry.getLayout("counter_grid")).toBe(DummyLayout);
    expect(moduleRegistry.getLayout("table_floor")).toBe(DummyFloorLayout);

    const coreHrefs = moduleRegistry.getNavLinks(FLAGS_NONE).map((l) => l.href);
    expect(coreHrefs).toContain("/dashboard");
    expect(coreHrefs).toContain("/staff");
    expect(coreHrefs).toContain("/settings");
    expect(coreHrefs).not.toContain("/workspace");

    const cashierHrefs = moduleRegistry.getNavLinks(FLAGS_NONE, "cashier").map((l) => l.href);
    expect(cashierHrefs).toContain("/pos");
    expect(cashierHrefs).not.toContain("/dashboard");
    expect(cashierHrefs).not.toContain("/settings");
    expect(t("dash.title")).toContain("Dashboard");
  });
});
