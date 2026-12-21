import { describe, expect, it } from "vitest";

import { ApiError } from "@/core/auth/client";
import { isOfflineNetworkFailure } from "@/core/offline/sync-worker";
import {
  MAX_DOC_NUMBER_LEN,
  currentIndianFinancialYear,
  formatDocNumber,
  formatProvisionalDocNumber,
} from "@/core/pos/doc-number";

describe("Day 8 offline document numbering and failure classification", () => {
  it("computes Indian financial year cleanly across March/April boundary", () => {
    expect(currentIndianFinancialYear(new Date("2026-03-31T23:59:59Z"))).toBe("25-26");
    expect(currentIndianFinancialYear(new Date("2026-04-01T00:00:00Z"))).toBe("26-27");
    expect(currentIndianFinancialYear(new Date("2026-12-20T09:00:00Z"))).toBe("26-27");
  });

  it("formats official GST invoice numbers within the 16-char cap", () => {
    const first = formatDocNumber("D1", "26-27", 1);
    expect(first).toBe("D1/26-27/000001");
    expect(first.length).toBeLessThanOrEqual(MAX_DOC_NUMBER_LEN);

    const prefixed = formatDocNumber("KIRANA", "26-27", 42);
    expect(prefixed.length).toBeLessThanOrEqual(MAX_DOC_NUMBER_LEN);
    expect(prefixed).toBe("KIRANA/26-27/042");

    expect(() => formatDocNumber("!!!", "26-27", 1)).toThrow(/empty/i);
  });

  it("formats provisional offline fallback numbers within the 16-char cap", () => {
    const prov1 = formatProvisionalDocNumber("D1", 1);
    expect(prov1).toBe("OFF-D1-0001");
    expect(prov1.length).toBeLessThanOrEqual(MAX_DOC_NUMBER_LEN);

    const sanitized = formatProvisionalDocNumber("d-2!", 7);
    expect(sanitized).toBe("OFF-D2-0007");
    expect(sanitized.length).toBeLessThanOrEqual(MAX_DOC_NUMBER_LEN);
  });

  it("distinguishes offline/gateway failures from validation 4xx responses", () => {
    expect(isOfflineNetworkFailure(new TypeError("Failed to fetch"))).toBe(true);
    expect(isOfflineNetworkFailure(new ApiError(502, "Bad Gateway"))).toBe(true);
    expect(isOfflineNetworkFailure(new ApiError(503, "Service Unavailable"))).toBe(true);
    expect(isOfflineNetworkFailure(new Error("Upstream API unreachable"))).toBe(true);
    expect(isOfflineNetworkFailure(new ApiError(400, "Validation failed"))).toBe(false);
    expect(isOfflineNetworkFailure(new ApiError(409, "Conflict"))).toBe(false);
  });
});
