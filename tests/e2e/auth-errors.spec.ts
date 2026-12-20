import { expect, test } from "@playwright/test";
import { seedLocale, waitForHydration } from "./helpers";

/**
 * The BFF must never let an upstream failure reach the form as a raw 500 or as
 * English developer text:
 *
 * * a crashed/unreachable backend becomes `502 {detail: "SOFRA service is
 *   unavailable."}` and the Arabic UI translates it;
 * * FastAPI's sanitised 422 array (`[{type, loc, msg}]`) is mapped to the
 *   offending field and localised;
 * * none of it echoes the submitted password.
 */
test.describe("auth error mapping", () => {
  test("login turns an upstream 502 into a localized message", async ({ page }) => {
    await seedLocale(page, "ar");
    await page.route("**/api/session/login", (route) =>
      route.fulfill({
        status: 502,
        contentType: "application/json",
        body: JSON.stringify({ detail: "SOFRA service is unavailable." }),
      }),
    );

    await page.goto("/signin");
    await waitForHydration(page);
    await page.locator('input[autocomplete="tel"]').fill("+962790000004");
    await page.locator('input[type="password"]').fill("Sofra-test-2026!");
    await page.locator('form button[type="submit"]').click();

    const alert = page.locator("#auth-error");
    await expect(alert).toBeVisible();
    await expect(alert).toHaveText("خدمة سُفرة غير متاحة الآن.");
    await expect(page).toHaveURL(/\/signin$/);
  });

  test("login maps a 422 field array to an Arabic field message", async ({ page }) => {
    await seedLocale(page, "ar");
    await page.route("**/api/session/login", (route) =>
      route.fulfill({
        status: 422,
        contentType: "application/json",
        body: JSON.stringify({
          detail: [
            {
              type: "string_too_short",
              loc: ["body", "password"],
              msg: "String should have at least 12 characters",
            },
          ],
        }),
      }),
    );

    await page.goto("/signin");
    await waitForHydration(page);
    await page.locator('input[autocomplete="tel"]').fill("+962790000004");
    await page.locator('input[type="password"]').fill("short-pass");
    await page.locator('form button[type="submit"]').click();

    const alert = page.locator("#auth-error");
    await expect(alert).toBeVisible();
    await expect(alert).toContainText("كلمة المرور");
    await expect(alert).toContainText("12");
    // The English pydantic message must not leak through.
    await expect(alert).not.toContainText("should have");
    await expect(page).toHaveURL(/\/signin$/);
  });

  test("register shows a field-level Arabic message for an invalid phone", async ({
    page,
  }) => {
    await seedLocale(page, "ar");
    await page.route("**/api/auth/register", (route) =>
      route.fulfill({
        status: 422,
        contentType: "application/json",
        body: JSON.stringify({
          detail: [
            {
              type: "value_error.phone",
              loc: ["body", "phone"],
              msg: "phone number must be in international format",
            },
          ],
        }),
      }),
    );
    await page.goto("/signin");
    await waitForHydration(page);
    await page.getByRole("button", { name: /أنشئ واحداً/ }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("إنشاء حساب");

    await page.locator('input[autocomplete="tel"]').fill("123");
    await page.locator('input[type="password"]').fill("Sofra-test-2026!");
    await page.locator('form button[type="submit"]').click();

    const alert = page.locator("#auth-error");
    await expect(alert).toBeVisible();
    await expect(alert).toContainText("رقم الهاتف");
    await expect(alert).toContainText("الصيغة الدولية");
  });

  test("register validation message follows the interface locale", async ({
    page,
  }) => {
    await seedLocale(page, "en");
    await page.route("**/api/auth/register", (route) =>
      route.fulfill({
        status: 422,
        contentType: "application/json",
        body: JSON.stringify({
          detail: [
            {
              type: "value_error.phone",
              loc: ["body", "phone"],
              msg: "phone number must be in international format",
            },
          ],
        }),
      }),
    );
    await page.goto("/signin");
    await waitForHydration(page);
    await page.getByRole("button", { name: /Create one/ }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "Create an account",
    );

    await page.locator('input[autocomplete="tel"]').fill("123");
    await page.locator('input[type="password"]').fill("Sofra-test-2026!");
    await page.locator('form button[type="submit"]').click();

    const alert = page.locator("#auth-error");
    await expect(alert).toBeVisible();
    await expect(alert).toContainText("Phone number");
    await expect(alert).toContainText("international format");
  });
});
