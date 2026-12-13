import { expect, test } from "@playwright/test";
import { testCredentials } from "./helpers";

test.describe("navigation and deep links", () => {
  test("a signed-out deep link resolves to sign-in and then the conversation", async ({ page }) => {
    const { phone, password } = testCredentials();
    const baseURL = test.info().project.use.baseURL as string;
    // Retired entry points are redirected by next.config before the session
    // proxy runs, so they land on sign-in without a `next` parameter.
    await page.goto("/orders");
    await expect(page).toHaveURL(/\/signin/);

    await page.locator('input[autocomplete="tel"]').fill(phone);
    await page.locator('input[type="password"]').fill(password);
    await page.locator('form button[type="submit"]').click();

    // /orders is a retired entry point: sign-in honours it and the app then
    // redirects it to the conversation.
    await page.waitForURL((url) => url.pathname === "/", { timeout: 25_000 });
    expect(new URL(page.url()).origin).toBe(new URL(baseURL).origin);
    await expect(page.locator("#conversation-input")).toBeVisible();
  });

  test("an external next parameter is ignored after sign-in", async ({ page }) => {
    const { phone, password } = testCredentials();
    const baseURL = test.info().project.use.baseURL as string;
    await page.goto("/signin?next=//evil.example/phish");
    await page.locator('input[autocomplete="tel"]').fill(phone);
    await page.locator('input[type="password"]').fill(password);
    await page.locator('form button[type="submit"]').click();

    await page.waitForURL((url) => url.pathname === "/", { timeout: 25_000 });
    expect(new URL(page.url()).origin).toBe(new URL(baseURL).origin);
  });

  test("retired entry points redirect to the conversation", async ({ page }) => {
    const { phone, password } = testCredentials();
    await page.goto("/signin");
    await page.locator('input[autocomplete="tel"]').fill(phone);
    await page.locator('input[type="password"]').fill(password);
    await page.locator('form button[type="submit"]').click();
    await page.waitForURL((url) => url.pathname === "/", { timeout: 25_000 });

    for (const path of ["/restaurants", "/cart", "/assistant"]) {
      await page.goto(path);
      await expect(page).toHaveURL(/\/$/);
      await expect(page.locator("#conversation-input")).toBeVisible();
    }
  });
});
