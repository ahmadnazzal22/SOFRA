import { expect, test } from "@playwright/test";

test.describe("courier web interface", () => {
  test("courier page redirects to signin (no redirect loop)", async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    const response = await page.goto("/courier/", { waitUntil: "networkidle", timeout: 30_000 });

    // The courier surface is a standalone interface with its own login
    // (not a redirect to the customer /signin). It must show the courier
    // login and must not redirect-loop.
    expect(response?.status()).toBe(200);
    await expect(page.locator('input[name="username"]')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('input[name="password"]')).toBeVisible({ timeout: 10000 });
    expect(page.url()).toContain("/courier");
    expect(page.url()).not.toContain("/signin");

    // No console errors
    expect(consoleErrors).toEqual([]);
  });

  test("courier page has no redirect loop at root /courier", async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    const response = await page.goto("/courier", { waitUntil: "networkidle", timeout: 30_000 });
    expect(response?.status()).toBe(200);
    // Standalone courier login is shown in place (no redirect to /signin, no loop)
    await expect(page.locator('input[name="username"]')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('input[name="password"]')).toBeVisible({ timeout: 10000 });
    expect(page.url()).toContain("/courier");
    expect(page.url()).not.toContain("/signin");

    expect(consoleErrors).toEqual([]);
  });
});
