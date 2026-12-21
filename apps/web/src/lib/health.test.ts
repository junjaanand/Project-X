import { describe, expect, it } from "vitest";
import { formatDbStatusLabel } from "./health";

describe("formatDbStatusLabel", () => {
  it("reports enforced RLS when db is ok and rls_enforced is true", () => {
    expect(
      formatDbStatusLabel({
        status: "ok",
        service: "project-x-api",
        db: "ok",
        db_role: "app_user",
        rls_enforced: true,
      })
    ).toBe("Connected (app_user, RLS enforced)");
  });

  it("reports unconfigured database clearly", () => {
    expect(
      formatDbStatusLabel({
        status: "ok",
        service: "project-x-api",
        db: "unconfigured",
        rls_enforced: false,
      })
    ).toContain("apps/api/.env");
  });
});
