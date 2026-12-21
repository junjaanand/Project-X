import { expect, test } from "@playwright/test";

test("Day 11 Business Flows: Stock-In + Wastage -> Udhaar Sale -> Khata Collection & WhatsApp -> Partial Return", async ({
  page,
}) => {
  const unique = Date.now();
  const email = `day11e2e-${unique}@example.com`;
  const password = "Password123!";
  const storeName = `Day11 Mart ${unique}`;

  // 1. Register + Onboard Kirana Store (UPI VPA set for reminder URI)
  await page.goto("/register");
  await page.locator("#full_name").fill("Day11 Owner");
  await page.locator("#email").fill(email);
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: /Create Account & Continue/i }).click();
  await page.waitForURL("**/onboarding");

  await page.locator("#storeName").fill(storeName);
  await page.locator("#upiVpa").fill("day11e2e@okaxis");
  await page.getByRole("button", { name: /^Continue$/i }).click();
  await expect(page.getByText(/Step 2 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /^Continue$/i }).click();
  await expect(page.getByText(/Step 3 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /Launch Configured Store/i }).click();
  await page.waitForURL("**/workspace");

  // 2. Purchases & Stock-In + Wastage via /purchases
  await page.getByRole("button", { name: /Purchases & Stock/i }).click();
  await page.waitForURL("**/purchases");
  await expect(page.getByText(/Low-Stock Alerts \(\d+\)/i)).toBeVisible();
  await expect(page.getByTestId("low-stock-pill-KIR-005")).toBeVisible();

  await page.getByRole("button", { name: /New Supplier/i }).click();
  await page.getByPlaceholder("e.g. Shree Ganesh Traders").fill("Ganesh Wholesale");
  await page.getByPlaceholder("98xxxxxxxx").fill("9822001122");
  await page.getByRole("button", { name: /Save Supplier/i }).click();
  await expect(page.getByTestId("purchases-notice")).toContainText("Ganesh Wholesale");

  // Line 1: Refined Sugar Loose (5 kg = 5000 g base)
  const sugarProdSelect = page.getByLabel("Purchase product 1");
  const sugarValue = await sugarProdSelect.evaluate((el) => {
    const sel = el as HTMLSelectElement;
    const opt = Array.from(sel.options).find((o) => o.text.includes("Refined Sugar Loose"));
    return opt?.value ?? "";
  });
  expect(sugarValue).toBeTruthy();
  await sugarProdSelect.selectOption(sugarValue);

  const unit1Select = page.getByLabel("Purchase unit 1");
  const kgValue = await unit1Select.evaluate((el) => {
    const sel = el as HTMLSelectElement;
    const opt = Array.from(sel.options).find((o) => o.text.trim() === "kg");
    return opt?.value ?? "";
  });
  expect(kgValue).toBeTruthy();
  await unit1Select.selectOption(kgValue);
  await page.getByLabel("Purchase qty 1").fill("5");
  await page.getByLabel("Purchase cost 1").fill("42.00");

  // Line 2: Parle-G Gold 100g (40 pcs @ Rs 8.00)
  await page.getByRole("button", { name: /Add Line/i }).click();
  const prod2Select = page.getByLabel("Purchase product 2");
  const parleValue = await prod2Select.evaluate((el) => {
    const sel = el as HTMLSelectElement;
    const opt = Array.from(sel.options).find((o) => o.text.includes("Parle-G Gold 100g"));
    return opt?.value ?? "";
  });
  expect(parleValue).toBeTruthy();
  await prod2Select.selectOption(parleValue);
  await page.getByLabel("Purchase qty 2").fill("40");
  await page.getByLabel("Purchase cost 2").fill("8.00");

  await page.getByTestId("record-purchase-btn").click();
  await expect(page.getByTestId("purchase-card-PUR-0001")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("purchases-notice")).toContainText("PUR-0001");

  // Record 200 g Wastage on Refined Sugar Loose
  await page.getByRole("button", { name: /Wastage & Stock Adjustment/i }).click();
  await page.getByLabel("Adjustment product").selectOption(sugarValue);
  await page.getByLabel("Adjustment quantity").fill("200");
  await page.getByPlaceholder(/Torn sack/i).fill("Damaged sack");
  await page.getByTestId("record-adjustment-btn").click();
  await expect(page.getByTestId("purchases-notice")).toContainText("WASTAGE");

  // 3. Sell 3 x Parle-G on /pos via Udhaar (Credit) with inline Quick-Add Customer
  await page.getByRole("link", { name: /POS Counter/i }).click();
  await page.waitForURL("**/pos");

  const parleTile = page.getByRole("button", { name: /Parle-G Gold 100g/i }).first();
  await expect(parleTile).toBeVisible();
  await parleTile.click();
  await parleTile.click();
  await parleTile.click();

  await page.getByRole("button", { name: /Pay & Generate Bill \(F9\)/i }).click();
  const payDialog = page.getByRole("dialog", { name: /Split Payment Checkout/i });
  await expect(payDialog).toBeVisible();

  await payDialog.getByLabel("Payment method").selectOption("udhaar");
  await payDialog.getByRole("button", { name: /\+ New Customer/i }).click();
  await payDialog.getByPlaceholder("Customer name *").fill("Suresh Patil");
  await payDialog.getByPlaceholder("Phone (WhatsApp)").fill("9811223344");
  await payDialog.getByPlaceholder("Credit limit ₹ (optional)").fill("500.00");
  await payDialog.getByRole("button", { name: /Save Customer/i }).click();
  await expect(payDialog.getByTestId("selected-customer-pill")).toContainText("Suresh Patil");

  await payDialog.getByRole("button", { name: /Confirm & Print Bill/i }).click();
  const receiptDialog = page.getByRole("dialog", { name: /Generated Invoice Receipt/i });
  await expect(receiptDialog).toBeVisible({ timeout: 15_000 });
  await expect(receiptDialog).toContainText(/₹30\.00/);
  await receiptDialog.getByRole("button", { name: /^New Bill$/i }).click();

  // 4. Verify Udhaar Khata & Collect Rs 18.00 partial payment on /parties
  await page.getByRole("link", { name: /Parties & Udhaar/i }).click();
  await page.waitForURL("**/parties");
  await expect(page.getByTestId("total-udhaar-due")).toContainText("₹30.00");
  await expect(page.getByTestId("wa-remind-Suresh Patil")).toHaveAttribute(
    "href",
    /https:\/\/wa\.me\/919811223344\?text=/
  );

  await page.getByTestId("customer-row-Suresh Patil").getByRole("button", { name: /Open Khata/i }).click();
  await expect(page.getByTestId("selected-customer-due")).toContainText("₹30.00");

  await page.getByLabel("Collection amount").fill("18.00");
  await page.getByLabel("Collection mode").selectOption("upi");
  await page.getByTestId("collect-udhaar-btn").click();

  await expect(page.getByTestId("collection-receipt-card")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("collection-receipt-card")).toContainText("COL-0001");
  await expect(page.getByTestId("collection-receipt-card")).toContainText("New Balance Due: ₹12.00");
  await expect(page.getByTestId("selected-customer-due")).toContainText("₹12.00");

  // 5. Partial Return on /returns (1 Parle-G, restock=true, refund_method=udhaar_adjust -> due becomes Rs 2.00!)
  await page.getByRole("link", { name: /Returns & Bills/i }).click();
  await page.waitForURL("**/returns");
  const invRow = page.getByTestId(/invoice-row-/).first();
  await expect(invRow).toBeVisible();
  await invRow.click();

  await page.getByLabel(/Return qty Parle-G Gold 100g/i).fill("1");
  await page.getByLabel("Refund method").selectOption("udhaar_adjust");
  await page.getByPlaceholder(/Damaged pack/i).fill("Wrapper torn return");
  await page.getByTestId("issue-credit-note-btn").click();
  await expect(page.getByTestId("returns-notice")).toContainText(/Credit Note/i, {
    timeout: 15_000,
  });

  // 6. Verify Suresh Patil khata balance decreased cleanly to Rs 2.00 + reconcile_stock is 100% clean
  await page.getByRole("link", { name: /Parties & Udhaar/i }).click();
  await page.waitForURL("**/parties");
  await expect(page.getByTestId("total-udhaar-due")).toContainText("₹2.00");

  const finalVerify = await page.evaluate(
    async ({ sugarId, parleId }) => {
      const token = window.sessionStorage.getItem("px_access_token");
      const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
      const [balRes, recRes] = await Promise.all([
        fetch("/api/v1/inventory/balances", { headers, credentials: "include" }),
        fetch("/api/v1/inventory/reconcile", { method: "POST", headers, credentials: "include" }),
      ]);
      const balances = (await balRes.json()) as Array<{ product_id: string; qty_on_hand_base: string }>;
      const reconcile = (await recRes.json()) as { is_clean: boolean; balance_drifts: unknown[] };
      return {
        sugarQty: balances.find((b) => b.product_id === sugarId)?.qty_on_hand_base ?? null,
        parleQty: balances.find((b) => b.product_id === parleId)?.qty_on_hand_base ?? null,
        reconcile,
      };
    },
    { sugarId: sugarValue, parleId: parleValue }
  );
  // Sugar: 5000g purchase - 200g wastage = 4800.0000g; Parle-G: 40 purchase - 3 sold + 1 returned = 38.0000 pcs
  expect(finalVerify.sugarQty).toBe("4800.0000");
  expect(finalVerify.parleQty).toBe("38.0000");
  expect(finalVerify.reconcile.is_clean).toBe(true);
  expect(finalVerify.reconcile.balance_drifts).toEqual([]);
});
