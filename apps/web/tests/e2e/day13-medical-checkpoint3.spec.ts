import { expect, test } from "@playwright/test";

function offsetDateIso(days: number): string {
  const d = new Date(Date.now() + days * 24 * 60 * 60 * 1000);
  return d.toISOString().slice(0, 10);
}

test("Day 13 Checkpoint 3: Medical Preset (counter_search) -> Batch/Expiry Stock-In -> Salt Search + FEFO + Split Strip + Schedule H Rx -> Dashboard Expiring Soon", async ({
  page,
}) => {
  const unique = Date.now();
  const email = `day13med-${unique}@example.com`;
  const password = "Password123!";
  const storeName = `HealthPlus Pharma ${unique}`;

  const yesterday = offsetDateIso(-1);
  const soonExp = offsetDateIso(10);
  const laterExp = offsetDateIso(90);

  // 1. Register & Onboard with Medical preset (counter_search + batch_expiry + unit_splitting)
  await page.goto("/register");
  await page.locator("#full_name").fill("Dr. Asha Pharmacist");
  await page.locator("#email").fill(email);
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: /Create Account & Continue/i }).click();
  await page.waitForURL("**/onboarding");

  await page.locator("#storeName").fill(storeName);
  await page.locator("#upiVpa").fill("healthplus@okaxis");
  await page.getByRole("button", { name: /^Continue$/i }).click();

  await expect(page.getByText(/Step 2 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /Medical \/ Pharmacy/i }).click();
  await page.getByRole("button", { name: /^Continue$/i }).click();

  await expect(page.getByText(/Step 3 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /Launch Configured Store/i }).click();
  await page.waitForURL("**/pos");

  await expect(page.getByTestId("medical-catalog-table")).toBeVisible({ timeout: 15_000 });

  // 2. Stock-in Expired + Near-Expiry FEFO Batches for Dolo 650 + Fresh Schedule H Azithral 500
  await page.getByRole("link", { name: /Purchases & Stock/i }).click();
  await page.waitForURL("**/purchases");

  await page.getByRole("button", { name: /New Supplier/i }).click();
  await page.getByPlaceholder("e.g. Shree Ganesh Traders").fill("Apollo Pharma Supply");
  await page.getByPlaceholder("98xxxxxxxx").first().fill("9833001122");
  await page.getByRole("button", { name: /Save Supplier/i }).click();
  await expect(page.getByTestId("purchases-notice")).toContainText("Apollo Pharma Supply");

  // Line 1: Dolo 650 (expired batch DOLO-EXP)
  const p1 = page.getByLabel("Purchase product 1");
  const doloId = await p1.evaluate((el) => {
    const opt = Array.from((el as HTMLSelectElement).options).find((o) =>
      o.text.includes("Dolo 650 Tablet")
    );
    return opt?.value ?? "";
  });
  expect(doloId).toBeTruthy();
  await p1.selectOption(doloId);

  const u1 = page.getByLabel("Purchase unit 1");
  const stripUnitId = await u1.evaluate((el) => {
    const opt = Array.from((el as HTMLSelectElement).options).find(
      (o) => o.text.trim() === "strip"
    );
    return opt?.value ?? "";
  });
  expect(stripUnitId).toBeTruthy();
  await u1.selectOption(stripUnitId);
  await page.getByLabel("Purchase qty 1").fill("1");
  await page.getByLabel("Purchase cost 1").fill("25.00");
  await page.getByLabel("Batch number 1").fill("DOLO-EXP");
  await page.getByLabel("Expiry date 1").fill(yesterday);

  // Line 2: Dolo 650 (near-expiry FEFO batch DOLO-SOON)
  await page.getByRole("button", { name: /Add Line/i }).click();
  await page.getByLabel("Purchase product 2").selectOption(doloId);
  await page.getByLabel("Purchase unit 2").selectOption(stripUnitId);
  await page.getByLabel("Purchase qty 2").fill("1");
  await page.getByLabel("Purchase cost 2").fill("25.00");
  await page.getByLabel("Batch number 2").fill("DOLO-SOON");
  await page.getByLabel("Expiry date 2").fill(soonExp);

  // Line 3: Azithral 500 Tablet (Schedule H, batch AZI-26)
  await page.getByRole("button", { name: /Add Line/i }).click();
  const p3 = page.getByLabel("Purchase product 3");
  const aziId = await p3.evaluate((el) => {
    const opt = Array.from((el as HTMLSelectElement).options).find((o) =>
      o.text.includes("Azithral 500 Tablet")
    );
    return opt?.value ?? "";
  });
  expect(aziId).toBeTruthy();
  await p3.selectOption(aziId);
  await page.getByLabel("Purchase unit 3").selectOption(stripUnitId);
  await page.getByLabel("Purchase qty 3").fill("1");
  await page.getByLabel("Purchase cost 3").fill("95.00");
  await page.getByLabel("Batch number 3").fill("AZI-26");
  await page.getByLabel("Expiry date 3").fill(laterExp);

  await page.getByTestId("record-purchase-btn").click();
  await expect(page.getByTestId("purchase-card-PUR-0001")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("purchase-card-PUR-0001")).toContainText("DOLO-SOON");

  // 3. Open Medical POS (counter_search): salt search -> FEFO lot -> split strip (5 tab) + Sched H Rx
  await page.getByRole("link", { name: /POS Counter/i }).click();
  await page.waitForURL("**/pos");
  await expect(page.getByTestId("medical-catalog-table")).toBeVisible({ timeout: 15_000 });

  // Search by salt composition ("Paracetamol") -> picks FEFO batch DOLO-SOON (skips expired DOLO-EXP)
  const searchInput = page.getByTestId("medical-search-input");
  await searchInput.fill("Paracetamol");
  await expect(page.getByTestId("med-row-MED-001")).toContainText("DOLO-SOON");
  await page.getByTestId("add-tab-MED-001").click();
  await page.getByTestId("med-line-qty-MED-001").fill("5");

  // Search by salt ("Azithromycin") -> adds 1 strip of Schedule H medicine
  await searchInput.fill("Azithromycin");
  await expect(page.getByTestId("med-row-MED-003")).toBeVisible();
  await page.getByTestId("add-sale-MED-003").click();
  await searchInput.fill("");

  // Mandatory Doctor & Patient enforcement for Schedule H drug
  await expect(page.getByTestId("rx-required-banner")).toBeVisible();
  await page.getByTestId("medical-pay-btn").click();
  await expect(page.getByTestId("medical-error-banner")).toContainText(/Doctor Name/i);

  await page.getByTestId("rx-doctor-input").fill("Dr. Kavita Kulkarni");
  await page.getByTestId("rx-patient-input").fill("Meena Deshmukh");
  await expect(page.getByTestId("rx-required-banner")).toBeHidden();

  await page.getByTestId("medical-pay-btn").click();
  const payDialog = page.getByRole("dialog", { name: /Split Payment Checkout/i });
  await expect(payDialog).toBeVisible();
  await payDialog.getByRole("button", { name: /Confirm & Print Bill/i }).click();

  const receiptDialog = page.getByRole("dialog", { name: /Generated Invoice Receipt/i });
  await expect(receiptDialog).toBeVisible({ timeout: 15_000 });
  await expect(receiptDialog).toContainText("Batch DOLO-SOON");
  await expect(receiptDialog).toContainText("5 tab");
  await expect(receiptDialog).toContainText("Batch AZI-26");
  await expect(receiptDialog).toContainText("Dr. Kavita Kulkarni");
  await receiptDialog.getByRole("button", { name: /^New Bill$/i }).click();

  // 4. Open /dashboard -> verify Expiring Soon & Expired Batches panel
  await page.getByRole("link", { name: /^Dashboard$/i }).click();
  await page.waitForURL("**/dashboard");
  await expect(page.getByTestId("expiring-soon-section")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("expiring-soon-section")).toContainText("DOLO-SOON");
  await expect(page.getByTestId("expiring-soon-section")).toContainText("DOLO-EXP");
  await expect(page.getByTestId("expiring-soon-section")).toContainText("EXPIRED");
});
