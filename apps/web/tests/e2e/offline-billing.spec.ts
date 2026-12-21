import { expect, test } from "@playwright/test";

function currentExpectedFy(): string {
  const now = new Date();
  const y = now.getUTCFullYear();
  const m = now.getUTCMonth() + 1;
  const start = m >= 4 ? y : y - 1;
  const end = (start + 1) % 100;
  return `${String(start % 100).padStart(2, "0")}-${String(end).padStart(2, "0")}`;
}

async function ringUpCashBillOffline(
  page: import("@playwright/test").Page,
  itemRegex: RegExp,
  expectedSeq: number,
  expectedFy: string
) {
  await page.getByRole("button", { name: itemRegex }).first().click();
  await page.getByRole("button", { name: /Pay & Generate Bill/i }).click();

  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: /Confirm & Print Bill/i }).click();

  await expect(dialog.getByText(/Saved Offline/i)).toBeVisible();
  const expectedNumber = `D1/${expectedFy}/${String(expectedSeq).padStart(6, "0")}`;
  await expect(dialog.getByRole("heading", { name: new RegExp(expectedNumber) })).toBeVisible();
  await expect(dialog.getByText(expectedNumber, { exact: true })).toBeVisible();

  await dialog.getByRole("button", { name: /New Bill/i }).click();
  await expect(dialog).toBeHidden();
  return expectedNumber;
}

test("Day 8 offline PWA billing: 3 offline bills -> reload offline -> reconnect auto-sync -> reconcile clean", async ({
  page,
  context,
  request,
}) => {
  const swResp = await request.get("/serwist/sw.js");
  expect(swResp.status()).toBe(200);
  const swText = await swResp.text();
  expect(swText.length).toBeGreaterThan(1000);

  const uniqueSuffix = Date.now();
  const email = `offline-e2e-${uniqueSuffix}@projectx.in`;
  const fy = currentExpectedFy();

  await page.goto("/register");
  await page.locator("#full_name").fill("Offline E2E Owner");
  await page.locator("#email").fill(email);
  await page.locator("#password").fill("TestPass123!");
  await page.getByRole("button", { name: /Create Account & Continue/i }).click();
  await page.waitForURL("**/onboarding");

  // Onboarding Step 1
  await page.locator("#storeName").fill(`Offline Kirana ${uniqueSuffix}`);
  await page.getByRole("button", { name: /^Continue$/i }).click();

  // Onboarding Step 2 (Kirana preset is preselected)
  await expect(page.getByText(/Step 2 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /^Continue$/i }).click();

  // Onboarding Step 3 (demo toggle defaults to true)
  await expect(page.getByText(/Step 3 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /Launch Configured Store/i }).click();
  await page.waitForURL("**/workspace");

  await page.goto("/pos");
  await expect(page.getByRole("button", { name: /Tata Salt 1kg/i }).first()).toBeVisible();
  await expect(page.getByTestId("leased-series-badge")).toContainText("Series D1: 50 left");

  // Ensure Serwist SW has installed, activated, and cached /pos before dropping connectivity.
  const swReady = await page.evaluate(async () => {
    if (!("serviceWorker" in navigator)) return false;
    const reg = await navigator.serviceWorker.ready;
    return Boolean(reg.active);
  });
  expect(swReady).toBe(true);

  await page.evaluate(async () => {
    const cache = await caches.open("pages");
    await cache.add("/pos");
  });

  // Drop connectivity via Playwright offline mode
  await context.setOffline(true);
  await expect(page.getByTestId("offline-mode-badge")).toBeVisible();

  // Create 3 official leased-number bills completely offline
  const num1 = await ringUpCashBillOffline(page, /Tata Salt 1kg/i, 1, fy);
  await expect(page.getByTestId("sync-pending-banner")).toContainText("Sync Pending (1 offline bill)");
  await expect(page.getByTestId("leased-series-badge")).toContainText("Series D1: 49 left");

  const num2 = await ringUpCashBillOffline(page, /Thums Up 750ml/i, 2, fy);
  await expect(page.getByTestId("sync-pending-banner")).toContainText("Sync Pending (2 offline bills)");

  const num3 = await ringUpCashBillOffline(page, /Classmate Notebook 172p/i, 3, fy);
  await expect(page.getByTestId("sync-pending-banner")).toContainText("Sync Pending (3 offline bills)");
  await expect(page.getByTestId("leased-series-badge")).toContainText("Series D1: 47 left");

  // Reload /pos while STILL offline to verify SW app shell + IndexedDB snapshot + outbox persistence
  await page.reload();
  await expect(page.getByTestId("offline-mode-badge")).toBeVisible();
  await expect(page.getByTestId("sync-pending-banner")).toContainText("Sync Pending (3 offline bills)");
  await expect(page.getByRole("button", { name: /Tata Salt 1kg/i }).first()).toBeVisible();

  // Reconnect network -> automatic online flush must replay FIFO and alert NEGATIVE_STOCK
  await context.setOffline(false);
  await expect(page.getByTestId("sync-pending-banner")).toBeHidden({ timeout: 30_000 });
  await expect(page.getByTestId("negative-stock-banner")).toBeVisible();
  await expect(page.getByTestId("negative-stock-banner")).toContainText(/Tata Salt 1kg/i);

  // Verify backend has exact 3 non-duplicate official invoices & clean reconcile_stock
  const verification = await page.evaluate(async () => {
    const token = window.sessionStorage.getItem("px_access_token");
    const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    const invRes = await fetch("/api/v1/invoices", { headers, credentials: "include" });
    const invoices = await invRes.json();
    const recRes = await fetch("/api/v1/inventory/reconcile", {
      method: "POST",
      headers,
      credentials: "include",
    });
    const reconcile = await recRes.json();
    return {
      invStatus: invRes.status,
      invoices,
      recStatus: recRes.status,
      reconcile,
    };
  });

  expect(verification.invStatus).toBe(200);
  expect(verification.recStatus).toBe(200);
  const nums = (verification.invoices as Array<{ invoice_number: string }>)
    .map((inv) => inv.invoice_number)
    .sort();
  expect(nums).toEqual([num1, num2, num3].sort());
  expect(verification.reconcile.is_clean).toBe(true);
  expect(verification.reconcile.balance_drifts).toEqual([]);
  expect(verification.reconcile.batch_drifts).toEqual([]);
});
