import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

const SCREENSHOTS_DIR = path.resolve(__dirname, "../../../../docs/demo/screenshots");

test("Day 15 Showcase: 1-Click Load Demo Store Data -> Switch All 3 Skins (Kirana, Spice Kitchen + KDS, MedPlus FEFO) & Capture Demo Screenshots", async ({
  page,
}) => {
  test.setTimeout(240_000);
  fs.mkdirSync(SCREENSHOTS_DIR, { recursive: true });
  await page.setViewportSize({ width: 1280, height: 800 });

  const unique = Date.now();
  const email = `day15demo-${unique}@example.com`;
  const password = "Password123!";

  // 1. Register fresh owner -> click 1-click "Load Demo Store Data" on /onboarding
  await page.goto("/register");
  await page.locator("#full_name").fill("Day 15 Presenter");
  await page.locator("#email").fill(email);
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: /Create Account & Continue/i }).click();
  await page.waitForURL("**/onboarding");

  await page.getByTestId("load-demo-suite-btn").click();
  await page.waitForURL("**/workspace", { timeout: 120_000 });
  await expect(page.getByRole("heading", { name: "Demo Kirana Store" })).toBeVisible({
    timeout: 15_000,
  });

  const storeSwitcher = page.getByLabel("Switch active store");
  await expect(storeSwitcher).toBeVisible();
  const storeOptions = await storeSwitcher.locator("option").allTextContents();
  expect(storeOptions.some((t) => t.includes("Demo Kirana Store"))).toBe(true);
  expect(storeOptions.some((t) => t.includes("Demo Spice Kitchen"))).toBe(true);
  expect(storeOptions.some((t) => t.includes("Demo MedPlus Pharmacy"))).toBe(true);

  // 2. Skin 1 — Demo Kirana Store (counter_grid) -> populate cart & capture screenshot
  await page.goto("/pos");
  await expect(page.getByRole("button", { name: /Pay & Generate Bill \(F9\)/i })).toBeVisible({
    timeout: 15_000,
  });
  const milkTile = page.getByRole("button", { name: /Amul Taaza Milk 500ml/i }).first();
  await expect(milkTile).toBeVisible({ timeout: 15_000 });
  await milkTile.click();
  await milkTile.click();
  const dalTile = page.getByRole("button", { name: /Toor Dal/i }).first();
  if (await dalTile.isVisible()) {
    await dalTile.click();
  }
  await page.screenshot({ path: path.join(SCREENSHOTS_DIR, "01_kirana_counter.png") });

  // 3. Switch to Skin 2 — Demo Spice Kitchen (table_floor + live Table T2 KOT)
  await page.goto("/workspace");
  const switcherR = page.getByLabel("Switch active store");
  const spiceValue = await switcherR.evaluate((el) => {
    const opt = Array.from((el as HTMLSelectElement).options).find((o) =>
      o.text.includes("Demo Spice Kitchen")
    );
    return opt?.value ?? "";
  });
  expect(spiceValue).toBeTruthy();
  await switcherR.selectOption(spiceValue);
  await expect(page.getByRole("heading", { name: "Demo Spice Kitchen" })).toBeVisible({
    timeout: 15_000,
  });
  await expect(page.getByText("Skin: table_floor")).toBeVisible();

  await page.goto("/pos");
  await expect(page.getByTestId("table-card-T2")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("table-card-T2")).toContainText(/KOT active/i);
  await page.getByTestId("table-card-T2").click();
  const drawer = page.getByRole("dialog", { name: /Table T2 Order Drawer/i });
  await expect(drawer).toBeVisible({ timeout: 15_000 });
  await expect(drawer).toContainText(/KOT-/);
  await page.screenshot({ path: path.join(SCREENSHOTS_DIR, "02_restaurant_tables_kds.png") });

  // Confirm live KDS view also renders active station tickets
  await page.goto("/kds");
  await expect(page.getByText(/KOT-/).first()).toBeVisible({ timeout: 15_000 });

  // 4. Switch to Skin 3 — Demo MedPlus Pharmacy (counter_search + FEFO + Schedule H)
  await page.goto("/workspace");
  const switcherM = page.getByLabel("Switch active store");
  const medValue = await switcherM.evaluate((el) => {
    const opt = Array.from((el as HTMLSelectElement).options).find((o) =>
      o.text.includes("Demo MedPlus Pharmacy")
    );
    return opt?.value ?? "";
  });
  expect(medValue).toBeTruthy();
  await switcherM.selectOption(medValue);
  await expect(page.getByRole("heading", { name: "Demo MedPlus Pharmacy" })).toBeVisible({
    timeout: 15_000,
  });
  await expect(page.getByText("Skin: counter_search")).toBeVisible();

  await page.goto("/pos");
  await expect(page.getByTestId("medical-catalog-table")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("med-row-MED-001")).toContainText("DL-FEFO-14D");
  await page.getByTestId("add-tab-MED-001").click();
  await page.getByTestId("add-sale-MED-003").click();
  await expect(page.getByTestId("rx-required-banner")).toBeVisible();
  await page.screenshot({ path: path.join(SCREENSHOTS_DIR, "03_medical_fefo_dashboard.png") });

  // Confirm /dashboard expiring-soon alert renders near-expiry seeded batches
  await page.goto("/dashboard");
  await expect(page.getByTestId("expiring-soon-section")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("expiring-soon-section")).toContainText("DL-FEFO-14D");
  await expect(page.getByTestId("expiring-soon-section")).toContainText("AU-WARN-20D");
});
