import { expect, test } from "@playwright/test";

test("Day 10 Checkpoint 2: live Kirana -> Restaurant switch + multi-tab Waiter & Chef KDS -> Settle frees table", async ({
  page,
  browser,
}) => {
  const uniqueSuffix = Date.now();
  const ownerEmail = `owner-day10-${uniqueSuffix}@projectx.in`;
  const chefEmail = `chef-day10-${uniqueSuffix}@projectx.in`;
  const password = "Password123!";

  // 1. Register Owner & Onboard initially as KIRANA (counter_grid)
  await page.goto("/register");
  await page.locator("#full_name").fill("Day 10 Owner");
  await page.locator("#email").fill(ownerEmail);
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: /Create Account & Continue/i }).click();
  await page.waitForURL("**/onboarding");

  await page.locator("#storeName").fill(`Switcher Mart ${uniqueSuffix}`);
  await page.getByRole("button", { name: /^Continue$/i }).click();
  await expect(page.getByText(/Step 2 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /^Continue$/i }).click();
  await expect(page.getByText(/Step 3 of 3/i)).toBeVisible();
  await page.getByRole("button", { name: /Launch Configured Store/i }).click();
  await page.waitForURL("**/pos");

  // Confirm Kirana counter layout loads initially
  await expect(page.getByRole("button", { name: /Pay & Generate Bill/i })).toBeVisible();

  // 2. Switch LIVE from Kirana -> Restaurant + KDS via Store Settings
  await page.getByRole("link", { name: /^Settings$/i }).click();
  await page.waitForURL("**/settings");
  await page.getByTestId("layout-opt-table_floor").click();
  await page.locator("#store-preset").selectOption("restaurant");
  await page.getByTestId("module-switch-table_kot").click();
  await page.getByTestId("module-switch-recipe_deduction").click();
  await page.locator("#gst-mode").selectOption("exclusive");
  await page.locator("#receipt-fmt").selectOption("thermal_80mm");
  await page.locator("#svc-charge").fill("5.00");
  await page.getByTestId("save-settings-btn").click();
  await expect(page.getByTestId("settings-notice")).toBeVisible({ timeout: 15_000 });

  // Stock up restaurant raw ingredients + provision a real kitchen_chef staff user via API
  const setupSummary = await page.evaluate(
    async ({ chefEmailArg, chefPasswordArg }) => {
      const token = window.sessionStorage.getItem("px_access_token");
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      };

      await fetch("/api/v1/catalog/seed-demo", {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({ preset: "restaurant" }),
      });

      const prodsRes = await fetch("/api/v1/catalog/products", {
        headers,
        credentials: "include",
      });
      const prods = (await prodsRes.json()) as Array<{
        id: string;
        sku: string | null;
        purchase_price: string;
      }>;
      const bySku = new Map(prods.filter((p) => p.sku).map((p) => [p.sku!, p]));

      const initialStock: Record<string, string> = {
        "ING-BATTER": "2000.0000",
        "ING-POTATO": "1000.0000",
        "ING-OIL": "1000.0000",
        "ING-MILK": "2000.0000",
        "ING-TEA": "500.0000",
        "ING-SUGAR": "500.0000",
      };
      for (const [sku, qty] of Object.entries(initialStock)) {
        const prod = bySku.get(sku);
        if (!prod) continue;
        await fetch("/api/v1/inventory/adjust", {
          method: "POST",
          headers,
          credentials: "include",
          body: JSON.stringify({
            product_id: prod.id,
            movement_type: "PURCHASE",
            qty_delta_base: qty,
            unit_cost: prod.purchase_price,
          }),
        });
      }

      const staffRes = await fetch("/api/v1/stores/staff", {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({
          full_name: "KDS Chef",
          email: chefEmailArg,
          password: chefPasswordArg,
          role: "kitchen_chef",
          pin: "2233",
        }),
      });
      return {
        staffStatus: staffRes.status,
        batterId: bySku.get("ING-BATTER")?.id ?? null,
        milkId: bySku.get("ING-MILK")?.id ?? null,
      };
    },
    { chefEmailArg: chefEmail, chefPasswordArg: password }
  );
  expect(setupSummary.staffStatus).toBe(201);
  expect(setupSummary.batterId).toBeTruthy();
  expect(setupSummary.milkId).toBeTruthy();

  // 3. Tab 1 (Waiter / Counter Owner): Open /pos -> confirms table_floor mounted cleanly with T1..T6!
  await page.goto("/pos");
  await expect(page.getByTestId("table-card-T1")).toBeVisible();
  await expect(page.getByTestId("table-card-T1")).toContainText("Available");
  await expect(page.getByTestId("floor-ws-status")).toContainText("Live WS", { timeout: 15_000 });

  // 4. Tab 2 (Separate Browser Context logged in as kitchen_chef): Open /kds live!
  const chefContext = await browser.newContext();
  const chefPage = await chefContext.newPage();
  try {
    await chefPage.goto("/login");
    await chefPage.locator("#identifier").fill(chefEmail);
    await chefPage.locator("#password").fill(password);
    await chefPage.getByRole("button", { name: /^Sign In$/i }).click();
    await chefPage.waitForURL("**/pos");

    await chefPage.goto("/kds");
    await expect(chefPage.getByText(/Role: kitchen_chef/i)).toBeVisible();
    await expect(chefPage.getByTestId("kds-ws-status")).toContainText("Live WS", {
      timeout: 15_000,
    });
    await expect(chefPage.getByText(/No kitchen tickets in this queue/i)).toBeVisible();

    // 5. Waiter (Tab 1) opens T1 -> adds Masala Dosa (main_kitchen) + Cutting Chai (beverages) -> Send to Kitchen
    await page.getByTestId("table-card-T1").click();
    const drawer = page.getByRole("dialog", { name: /Table T1 Order Drawer/i });
    await expect(drawer).toBeVisible();

    await drawer.getByRole("button", { name: /Masala Dosa/i }).first().click();
    await expect(drawer.getByText(/Pending KOT Items \(1\)/i)).toBeVisible();
    await drawer.getByRole("button", { name: /Cutting Chai/i }).first().click();
    await expect(drawer.getByText(/Pending KOT Items \(2\)/i)).toBeVisible();

    await drawer.getByTestId("send-kot-btn").click();
    await expect(drawer.getByTestId("table-kot-banner")).toContainText("Sent Round 1");
    await expect(drawer.getByTestId("table-kot-KOT-0001")).toBeVisible();
    await expect(drawer.getByTestId("table-kot-KOT-0002")).toBeVisible();

    // 6. Chef (Tab 2, ZERO page reload!) receives both station tickets live via WebSocket and marks Ready
    const k1Card = chefPage.getByTestId("kds-kot-card-KOT-0001");
    const k2Card = chefPage.getByTestId("kds-kot-card-KOT-0002");
    await expect(k1Card).toBeVisible({ timeout: 15_000 });
    await expect(k2Card).toBeVisible({ timeout: 15_000 });
    await expect(k1Card).toContainText("Table T1");
    await expect(k1Card).toContainText("R1");

    await k1Card.getByRole("button", { name: /Start Preparing/i }).click();
    await expect(k1Card.getByRole("button", { name: /Mark Ready/i })).toBeVisible();
    await k1Card.getByRole("button", { name: /Mark Ready/i }).click();
    await expect(k1Card).toContainText(/ready/i);

    await k2Card.getByRole("button", { name: /Start Preparing/i }).click();
    await expect(k2Card.getByRole("button", { name: /Mark Ready/i })).toBeVisible();
    await k2Card.getByRole("button", { name: /Mark Ready/i }).click();
    await expect(k2Card).toContainText(/ready/i);

    // 7. Counter/Waiter (Tab 1) sees Ready updates in drawer, settles Table T1 -> Table frees back to Available
    await expect(drawer.getByTestId("table-kot-KOT-0001")).toContainText(/ready/i, {
      timeout: 15_000,
    });
    await expect(drawer.getByTestId("table-kot-KOT-0002")).toContainText(/ready/i, {
      timeout: 15_000,
    });

    await drawer.getByTestId("settle-table-btn").click();
    const payDialog = page.getByRole("dialog", { name: /Split Payment Checkout/i });
    await expect(payDialog).toBeVisible();
    await payDialog.getByRole("button", { name: /50\/50 Cash \+ UPI/i }).click();
    await payDialog.getByRole("button", { name: /Confirm & Print Bill/i }).click();

    const receiptDialog = page.getByRole("dialog", { name: /Generated Invoice Receipt/i });
    await expect(receiptDialog).toBeVisible();
    await expect(receiptDialog).toContainText(/Service Charge/i);
    await expect(receiptDialog).toContainText(/₹127\.00/);
    await receiptDialog.getByRole("button", { name: /Done & Free Table/i }).click();

    // T1 is now Available (green) again!
    await expect(page.getByTestId("table-card-T1")).toContainText("Available", { timeout: 15_000 });

    // 8. Verify recipe ingredient stock deducted & reconcile_stock is completely clean
    const finalCheck = await page.evaluate(
      async ({ batterId, milkId }) => {
        const token = window.sessionStorage.getItem("px_access_token");
        const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
        const balRes = await fetch("/api/v1/inventory/balances", {
          headers,
          credentials: "include",
        });
        const balances = (await balRes.json()) as Array<{
          product_id: string;
          qty_on_hand_base: string;
        }>;
        const recRes = await fetch("/api/v1/inventory/reconcile", {
          method: "POST",
          headers,
          credentials: "include",
        });
        const reconcile = await recRes.json();
        return {
          batterQty: balances.find((b) => b.product_id === batterId)?.qty_on_hand_base,
          milkQty: balances.find((b) => b.product_id === milkId)?.qty_on_hand_base,
          reconcile,
        };
      },
      { batterId: setupSummary.batterId, milkId: setupSummary.milkId }
    );

    expect(Number(finalCheck.batterQty)).toBeCloseTo(1800, 3);
    expect(Number(finalCheck.milkQty)).toBeCloseTo(1900, 3);
    expect(finalCheck.reconcile.is_clean).toBe(true);
    expect(finalCheck.reconcile.balance_drifts).toEqual([]);
  } finally {
    await chefContext.close();
  }
});
