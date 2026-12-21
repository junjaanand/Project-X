import { expect, test } from "@playwright/test";

test("Day 12 Full Business Day: Settings -> Stock-In Purchase -> Staff & PIN Switch -> Cashier POS Sale -> Owner Profit Dashboard & Audit Log", async ({
  page,
}) => {
  const unique = Date.now();
  const ownerEmail = `day12e2e-${unique}@example.com`;
  const cashierEmail = `day12cashier-${unique}@example.com`;
  const password = "Password123!";
  const storeName = `Day12 Bazaar ${unique}`;

  // 1. Register + Onboard Kirana Store -> lands on /workspace
  await page.goto("/register");
  await page.locator("#full_name").fill("Day12 Store Owner");
  await page.locator("#email").fill(ownerEmail);
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: /Create Account & Continue/i }).click();
  await page.waitForURL("**/onboarding");

  await page.locator("#storeName").fill(storeName);
  await page.locator("#upiVpa").fill("day12e2e@okaxis");
  await page.getByRole("button", { name: /^Continue$/i }).click();
  await expect(page.getByText(/Step 2 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /^Continue$/i }).click();
  await expect(page.getByText(/Step 3 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /Launch Configured Store/i }).click();
  await page.waitForURL("**/workspace");

  // 2. Open /settings -> test module dependency warning + valid save
  await page.getByRole("button", { name: /^Settings$/i }).click();
  await page.waitForURL("**/settings");
  await expect(page.getByTestId("module-card-table_kot")).toBeVisible();

  await page.getByTestId("module-switch-table_kot").click();
  await expect(page.getByTestId("settings-dependency-warnings")).toContainText(
    "requires layout: table_floor"
  );
  await page.getByTestId("save-settings-btn").click();
  await expect(page.getByTestId("settings-error")).toContainText("table_floor");

  // Revert invalid module, enable supplier_bill_scan & choose Hindi UI readiness
  await page.getByTestId("module-switch-table_kot").click();
  await expect(page.getByTestId("settings-dependency-warnings")).toBeHidden();
  await page.getByTestId("module-switch-supplier_bill_scan").click();
  await page.getByTestId("ui-language-select").selectOption("hi");
  await page.getByTestId("save-settings-btn").click();
  await expect(page.getByTestId("settings-notice")).toBeVisible({ timeout: 15_000 });

  // 3. Purchase stock-in of Amul Taaza Milk 500ml (10 pcs @ Rs 25.00) on /purchases
  await page.getByRole("link", { name: /Purchases & Stock/i }).click();
  await page.waitForURL("**/purchases");
  await page.getByRole("button", { name: /New Supplier/i }).click();
  await page.getByPlaceholder("e.g. Shree Ganesh Traders").fill("Mahajan Dairy");
  await page.getByPlaceholder("98xxxxxxxx").fill("9822990011");
  await page.getByRole("button", { name: /Save Supplier/i }).click();
  await expect(page.getByTestId("purchases-notice")).toContainText("Mahajan Dairy");

  const prod1Select = page.getByLabel("Purchase product 1");
  const milkValue = await prod1Select.evaluate((el) => {
    const sel = el as HTMLSelectElement;
    const opt = Array.from(sel.options).find((o) => o.text.includes("Amul Taaza Milk 500ml"));
    return opt?.value ?? "";
  });
  expect(milkValue).toBeTruthy();
  await prod1Select.selectOption(milkValue);
  await page.getByLabel("Purchase qty 1").fill("10");
  await page.getByLabel("Purchase cost 1").fill("25.00");
  await page.getByTestId("record-purchase-btn").click();
  await expect(page.getByTestId("purchase-card-PUR-0001")).toBeVisible({ timeout: 15_000 });

  // 4. Open /staff -> set Owner PIN (9999), add Cashier (PIN 1357), switch to Cashier via PIN pad
  await page.getByRole("link", { name: /Staff & Audit/i }).click();
  await page.waitForURL("**/staff");

  await page.getByLabel(/New PIN for Day12 Store Owner/i).fill("9999");
  await page.getByTestId("set-pin-btn-owner").click();
  await expect(page.getByTestId("staff-notice")).toContainText("Day12 Store Owner");

  await page.locator("#staff-name").fill("Raju Cashier");
  await page.locator("#staff-email").fill(cashierEmail);
  await page.locator("#staff-password").fill("CashierPass123!");
  await page.locator("#staff-role").selectOption("cashier");
  await page.locator("#staff-pin").fill("1357");
  await page.getByTestId("add-staff-btn").click();
  await expect(page.getByTestId("staff-row-cashier")).toBeVisible({ timeout: 15_000 });

  await page.getByTestId("staff-page-pin-switch-btn").click();
  const pinModal = page.getByTestId("pin-switch-modal");
  await expect(pinModal).toBeVisible();
  await pinModal.getByTestId("pin-staff-opt-cashier").click();
  await pinModal.getByTestId("pin-key-1").click();
  await pinModal.getByTestId("pin-key-3").click();
  await pinModal.getByTestId("pin-key-5").click();
  await pinModal.getByTestId("pin-key-7").click();
  await pinModal.getByTestId("pin-submit-btn").click();
  await expect(pinModal).toBeHidden({ timeout: 15_000 });

  // Restricted notice proves active terminal switched to Cashier RBAC
  await expect(page.getByTestId("staff-restricted-card")).toBeVisible();

  // 5. Cashier switches to POS Counter -> sells 2 x Amul Taaza Milk 500ml (Rs 54.00 Cash)
  await page.getByRole("button", { name: /Back to POS Counter/i }).click();
  await page.waitForURL("**/pos");

  const milkTile = page.getByRole("button", { name: /Amul Taaza Milk 500ml/i }).first();
  await expect(milkTile).toBeVisible();
  await milkTile.click();
  await milkTile.click();

  await page.getByRole("button", { name: /Pay & Generate Bill \(F9\)/i }).click();
  const payDialog = page.getByRole("dialog", { name: /Split Payment Checkout/i });
  await expect(payDialog).toBeVisible();
  await payDialog.getByRole("button", { name: /Confirm & Print Bill/i }).click();
  const receiptDialog = page.getByRole("dialog", { name: /Generated Invoice Receipt/i });
  await expect(receiptDialog).toBeVisible({ timeout: 15_000 });
  await expect(receiptDialog).toContainText(/₹54\.00/);
  await receiptDialog.getByRole("button", { name: /^New Bill$/i }).click();

  // Switch back from Cashier to Owner via Quick-PIN button in POS header
  await page.getByRole("button", { name: /Switch Staff \(PIN\)/i }).click();
  const headerPinModal = page.getByTestId("pin-switch-modal");
  await expect(headerPinModal).toBeVisible();
  await headerPinModal.getByTestId("pin-staff-opt-owner").click();
  for (const d of ["9", "9", "9", "9"]) {
    await headerPinModal.getByTestId(`pin-key-${d}`).click();
  }
  await headerPinModal.getByTestId("pin-submit-btn").click();
  await expect(headerPinModal).toBeHidden({ timeout: 15_000 });

  // 6. Owner opens /dashboard -> verifies exact Today's Sales (Rs 54), COGS (Rs 50), Gross Profit (Rs 4)
  await page.getByRole("link", { name: /^Dashboard$/i }).click();
  await page.waitForURL("**/dashboard");

  await expect(page.getByTestId("kpi-gross-sales")).toContainText("₹54.00", { timeout: 15_000 });
  await expect(page.getByTestId("kpi-net-sales")).toContainText("₹54.00");
  await expect(page.getByTestId("kpi-gross-profit")).toContainText("₹4.00");
  await expect(page.getByTestId("kpi-gross-profit")).toContainText("₹50.00");
  await expect(page.getByTestId("payment-split-section")).toContainText("Cash");
  await expect(page.getByTestId("payment-split-section")).toContainText("₹54.00");
  await expect(page.getByTestId("top-skus-section")).toContainText("Amul Taaza Milk 500ml");

  // 7. Owner inspects Audit Trail in /staff & filters by PIN switches
  await page.getByRole("link", { name: /Staff & Audit/i }).click();
  await page.waitForURL("**/staff");
  await expect(page.getByTestId("audit-log-section")).toContainText("auth.pin_switched");
  await page.getByLabel("Filter audit action").fill("auth.pin_switched");
  await expect(page.getByTestId("audit-log-section")).toContainText("auth.pin_switched");
});
