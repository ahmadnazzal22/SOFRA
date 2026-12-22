import { test, expect } from "@playwright/test";

test.use({ baseURL: "http://127.0.0.1:3102" });

test("SOFRA - Natural login flow via browser fetch, then open /customer", async ({ page }) => {
  const consoleErrors: string[] = [];
  const failedRequests: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("requestfailed", (req) => failedRequests.push(req.url()));
  page.on("response", (res) => {
    if (res.status() >= 500) failedRequests.push(`${res.url()} -> ${res.status()}`);
  });

  // 1. Open signin page first
  await page.goto("/signin?next=/customer");
  await expect(page).toHaveURL(/.*\/signin/);

  // 2. Do login via browser-native fetch (sets cookies naturally via Set-Cookie)
  const loginResult = await page.evaluate(async () => {
    const resp = await fetch("/api/session/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ phone: "+962790000100", password: "TestCustomer123!" }),
      credentials: "include",
    });
    const body = await resp.json();
    return { status: resp.status, body };
  });
  console.log(`Login via browser fetch: ${JSON.stringify(loginResult)}`);
  expect(loginResult.status).toBe(200);
  expect(loginResult.body.authenticated).toBe(true);

  // 3. Verify cookies were set by the browser
  const cookiesAfterLogin = await page.evaluate(() => document.cookie);
  console.log(`Cookies after login: ${cookiesAfterLogin}`);

  // 4. Verify BFF auth/me works from browser
  const authCheck = await page.evaluate(async () => {
    const resp = await fetch("/api/console/auth/me", { credentials: "include" });
    const body = await resp.text();
    return { status: resp.status, body: body.slice(0, 300) };
  });
  console.log(`BFF /api/console/auth/me: ${JSON.stringify(authCheck)}`);
  expect(authCheck.status).toBe(200);

  // 5. Navigate to /customer - should NOT redirect
  await page.goto("/customer");
  await expect(page).toHaveURL(/.*\/customer/, { timeout: 15000 });

  // Wait extra to catch any delayed client-side redirect after hydration
  await page.waitForTimeout(3000);
  const urlAfterDelay = page.url();
  console.log(`URL after 3s delay: ${urlAfterDelay}`);
  expect(urlAfterDelay).toContain("/customer");

  // 6. Log actual page content to see what's rendered
  const pageText = await page.evaluate(() => document.body.innerText);
  console.log(`Page content (first 500 chars): ${pageText.slice(0, 500)}`);

  // Look for key elements
  const composerVisible = await page.locator('textarea[id="conversation-input"]').isVisible();
  const sendButtonVisible = await page.locator('button[type="submit"]').isVisible();
  console.log(`Composer visible: ${composerVisible}, Send button visible: ${sendButtonVisible}`);

  // Look for any text containing "مطعم" or "قائمة" or "فرع"
  const restaurantText = await page.locator('text=/مطعم|قائمة|فرع|سلتي|طلبات/').count();
  console.log(`Elements with restaurant/menu/branch/cart text: ${restaurantText}`);

  // 6. Verify branches are visible - look for branch cards
  const viewMenuButtons = page.locator('button:has-text("عرض القائمة")');
  const buttonCount = await viewMenuButtons.count();
  console.log(`View menu buttons found: ${buttonCount}`);

  if (buttonCount > 0) {
    await expect(viewMenuButtons.first()).toBeVisible({ timeout: 5000 });
  } else {
    // Maybe branches are shown differently - look for any cards
    const cards = page.locator('.card');
    const cardCount = await cards.count();
    console.log(`Card elements found: ${cardCount}`);
    if (cardCount > 0) {
      await expect(cards.first()).toBeVisible({ timeout: 5000 });
    } else {
      throw new Error("No branch cards or view menu buttons found on /customer page");
    }
  }

  // 7. Refresh page - should stay authenticated
  await page.reload();
  await expect(page).toHaveURL(/.*\/customer/, { timeout: 15000 });
  await expect(page.locator('text=/المطاعم المتاحة/')).toBeVisible({ timeout: 10000 });

  // 8. Check no console errors or failed requests
  const realConsoleErrors = consoleErrors.filter(
    (e) => !e.includes("favicon") && !e.includes("404")
  );
  const realFailedRequests = failedRequests.filter(
    (u) => !u.includes("favicon") && !u.includes("404")
  );
  console.log(`Console errors: ${realConsoleErrors.length}`);
  console.log(`Failed requests: ${realFailedRequests.length}`);
  expect(realConsoleErrors.length).toBe(0);
  expect(realFailedRequests.length).toBe(0);
});
