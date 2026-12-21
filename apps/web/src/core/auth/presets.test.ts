import { describe, expect, it } from "vitest";
import { defaultModulesForPreset } from "./client";

describe("defaultModulesForPreset", () => {
  it("enables table_kot and recipe_deduction for restaurant preset", () => {
    const mods = defaultModulesForPreset("restaurant");
    expect(mods.table_kot).toBe(true);
    expect(mods.recipe_deduction).toBe(true);
    expect(mods.batch_expiry).toBe(false);
  });

  it("enables batch_expiry and unit_splitting for medical preset", () => {
    const mods = defaultModulesForPreset("medical");
    expect(mods.batch_expiry).toBe(true);
    expect(mods.unit_splitting).toBe(true);
    expect(mods.table_kot).toBe(false);
  });

  it("enables unit_splitting and udhaar_credit for kirana preset", () => {
    const mods = defaultModulesForPreset("kirana");
    expect(mods.unit_splitting).toBe(true);
    expect(mods.udhaar_credit).toBe(true);
    expect(mods.table_kot).toBe(false);
  });
});
