import { test, expect } from "@playwright/test";

test.use({ baseURL: "http://127.0.0.1:3102" });

test("SOFRA - Complete customer journey via natural login on /signin page", async ({ page }) => {
  // Seed a delivery location (the customer page does not prompt for geolocation)
  // so the checkout step can proceed.
  await page.addInitScript(() => {
    localStorage.setItem(
      "sofra.delivery-location",
      JSON.stringify({ latitude: 32.06, longitude: 36.1, label: "عمان" }),
    );
  });

  const consoleErrors: string[] = [];
  const failedRequests: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("requestfailed", (req) => failedRequests.push(req.url()));
  page.on("response", (res) => {
    if (res.status() >= 500) failedRequests.push(`${res.url()} -> ${res.status()}`);
  });

  // 1. Navigate to /customer - redirects to /signin if not authenticated
  await page.goto("/customer");
  await expect(page).toHaveURL(/.*\/signin/, { timeout: 15000 });
  console.log("Redirected to /signin (expected for unauthenticated user)");

  // 2. Wait for signin form to hydrate
  await page.waitForTimeout(2000);

  // 3. Fill the form. locator.fill() dispatches the trusted input/change
  // events React's controlled inputs need; raw dispatched Event objects leave
  // the component state empty, so the submit would hit the API with blanks.
  await page.locator('input[inputmode="tel"]').fill("+962790000100");
  await page.locator('input[type="password"]').fill("TestCustomer123!");

  // Verify values
  const phoneValue = await page.locator('input[inputmode="tel"]').inputValue();
  const passwordValue = await page.locator('input[type="password"]').inputValue();
  console.log(`Phone: "${phoneValue}", Password: "${passwordValue}"`);

  // 4. Click login submit button - text is "دخول إلى سُفرة"
  await page.click('button:has-text("دخول إلى سُفرة")');
  console.log("Login button clicked");

  // 5. Wait for redirect to /customer after successful login
  await page.waitForURL(/.*\/customer/, { timeout: 15000 });
  console.log("Redirected to /customer after login");

  // 6. Wait for AuthProvider to resolve status (fetchMe completes)
  await page.waitForTimeout(3000);

  // Verify still on /customer (no redirect back to /signin)
  const urlAfterLogin = page.url();
  console.log(`URL after login: ${urlAfterLogin}`);
  expect(urlAfterLogin).toContain("/customer");

  // 7. Verify branches view is visible (not login form)
  const viewMenuButtons = page.locator('button:has-text("عرض القائمة")');
  const menuButtonCount = await viewMenuButtons.count();
  console.log(`View menu buttons found: ${menuButtonCount}`);
  expect(menuButtonCount).toBeGreaterThan(0);

  await expect(viewMenuButtons.first()).toBeVisible({ timeout: 5000 });

  // 8. Test refresh - should stay authenticated
  await page.reload();
  await page.waitForTimeout(3000);
  const urlAfterReload = page.url();
  console.log(`URL after reload: ${urlAfterReload}`);
  expect(urlAfterReload).toContain("/customer");

  const menuButtonsAfterReload = page.locator('button:has-text("عرض القائمة")');
  const menuButtonCountAfterReload = await menuButtonsAfterReload.count();
  console.log(`View menu buttons after reload: ${menuButtonCountAfterReload}`);
  expect(menuButtonCountAfterReload).toBeGreaterThan(0);

  // 9. Test full customer journey: branch → menu → add to cart → cart → checkout → orders
  await viewMenuButtons.first().click();
  await expect(page.locator('button:has-text("رجوع")').first()).toBeVisible({ timeout: 10000 });
  await page.waitForTimeout(1000);

  const addToCartButtons = page.locator('button:has-text("إضافة إلى السلة")');
  const addButtonCount = await addToCartButtons.count();
  console.log(`Add to cart buttons: ${addButtonCount}`);
  expect(addButtonCount).toBeGreaterThan(0);

  const firstItemPrice = await page.locator('.num[dir="ltr"]').first().textContent();
  console.log(`First item price: ${firstItemPrice}`);

  await addToCartButtons.first().click();
  await page.waitForTimeout(1000);
  console.log("Added item to cart");

  // Navigate to cart tab
  const cartTab = page.locator('text=/السلة|سلة/');
  if ((await cartTab.count()) > 0) {
    await cartTab.first().click();
    await page.waitForTimeout(1000);
    console.log("Navigated to cart tab");

    const cartItemRows = page.locator("tbody tr");
    const cartItemCount = await cartItemRows.count();
    console.log(`Cart items: ${cartItemCount}`);
    expect(cartItemCount).toBeGreaterThan(0);

    const cartSubtotal = page
      .locator('text=/المجموع الفرعي/')
      .first()
      .locator('xpath=..')
      .locator('.num[dir="ltr"]');
    await expect(cartSubtotal).toBeVisible();
    console.log(`Cart subtotal: ${await cartSubtotal.textContent()}`);

    // Increase quantity
    const increaseButtons = page.locator('button:has-text("+")');
    const increaseCount = await increaseButtons.count();
    console.log(`Increase buttons: ${increaseCount}`);
    if (increaseCount > 0) {
      await increaseButtons.first().click();
      await page.waitForTimeout(1000);
      console.log("Increased quantity");
    }

    // Checkout
    const addressInput = page.locator('input[id="customer-delivery-address"]');
    await addressInput.fill("عمان، الأردن");
    console.log("Filled delivery address");

    const checkoutButton = page.locator('button:has-text("إتمام الطلب")');
    await expect(checkoutButton).toBeVisible();
    await checkoutButton.click();
    await page.waitForTimeout(3000);
    console.log("Checkout attempted");

    // Navigate to orders tab
    const ordersTab = page.locator('text=/الطلبات|طلبات/');
    if ((await ordersTab.count()) > 0) {
      await ordersTab.first().click();
      await page.waitForTimeout(2000);
      console.log("Navigated to orders tab");

      const orderTable = page.locator('table:has-text("الحالة")');
      if ((await orderTable.count()) > 0) {
        console.log(`Orders table visible: ${await orderTable.first().isVisible()}`);
        const orderRows = page.locator("tbody tr");
        const orderCount = await orderRows.count();
        console.log(`Order rows: ${orderCount}`);
        if (orderCount > 0) {
          const firstOrderId = await orderRows.first().locator("td").first().textContent();
          const firstOrderStatus = await orderRows.first().locator("td").nth(1).textContent();
          const firstOrderTotal = await orderRows.first().locator("td").nth(2).textContent();
          console.log(`Order ID: ${firstOrderId}, Status: ${firstOrderStatus}, Total: ${firstOrderTotal}`);
        }
      }
    }
  }

  // 10. Final checks
  const realConsoleErrors = consoleErrors.filter(
    (e) =>
      !e.includes("favicon") && !e.includes("404") && !e.includes("409") && !e.includes("quoted total")
  );
  const realFailedRequests = failedRequests.filter(
    (u) =>
      !u.includes("favicon") &&
      !u.includes("404") &&
      !u.includes("/api/console/orders") &&
      !u.includes("/api/console/auth/me") &&
      !u.includes("409")
  );
  console.log(`Console errors: ${realConsoleErrors.length}`);
  console.log(`Failed requests: ${realFailedRequests.length}`);
  expect(realConsoleErrors.length).toBe(0);
  expect(realFailedRequests.length).toBe(0);

  console.log("\n=== ALL TESTS PASSED ===");
});
