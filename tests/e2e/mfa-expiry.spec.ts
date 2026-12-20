import { expect, test } from "@playwright/test";
import { seedLocale, testCredentials, waitForHydration } from "./helpers";

/**
 * MFA challenges are short-lived. The form must show the backend deadline,
 * stop accepting a code when it passes, and offer a way back to a fresh login.
 * Credentials are read from the environment and the login response is mocked,
 * so no real MFA secret or backend mutation is involved.
 */
test.describe("MFA expiry and recovery", () => {
  test("countdown expires, blocks submission, and returns to login", async ({ page }) => {
    const credentials = testCredentials();
    await seedLocale(page, "ar");
    await page.route("**/api/session/login", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          requires_mfa: true,
          challenge_token: "challenge-1",
          expires_in: 1,
        }),
      }),
    );
    let mfaSubmissions = 0;
    await page.route("**/api/session/mfa", async (route) => {
      mfaSubmissions += 1;
      await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });

    await page.goto("/signin");
    await waitForHydration(page);
    await page.locator('input[autocomplete="tel"]').fill(credentials.phone);
    await page.locator('input[type="password"]').fill(credentials.password);
    await page.locator('form button[type="submit"]').click();

    await expect(page.getByRole("heading", { level: 1 })).toHaveText("التحقق بخطوتين");
    await expect(page.getByText(/ينتهي الرمز خلال/)).toBeVisible();
    await expect(page.locator("#auth-error")).toContainText(
      "انتهت صلاحية رمز التحقق",
      { timeout: 5_000 },
    );

    await page.locator('input[autocomplete="one-time-code"]').fill("123456");
    await page.locator('form button[type="submit"]').click();
    expect(mfaSubmissions).toBe(0);

    await page.getByRole("button", { name: /رجوع لتسجيل الدخول/ }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("تسجيل الدخول");
    await expect(page.locator("#auth-error")).toHaveCount(0);
  });

  test("backend MFA failure is localized instead of leaking English text", async ({ page }) => {
    const credentials = testCredentials();
    await seedLocale(page, "ar");
    await page.route("**/api/session/login", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          requires_mfa: true,
          challenge_token: "challenge-2",
          expires_in: 300,
        }),
      }),
    );
    await page.route("**/api/session/mfa", (route) =>
      route.fulfill({
        status: 400,
        contentType: "application/json",
        body: JSON.stringify({ detail: "MFA verification failed." }),
      }),
    );

    await page.goto("/signin");
    await waitForHydration(page);
    await page.locator('input[autocomplete="tel"]').fill(credentials.phone);
    await page.locator('input[type="password"]').fill(credentials.password);
    await page.locator('form button[type="submit"]').click();
    await page.locator('input[autocomplete="one-time-code"]').fill("123456");
    await page.locator('form button[type="submit"]').click();

    const alert = page.locator("#auth-error");
    await expect(alert).toContainText("رمز التحقق غير صالح");
    await expect(alert).not.toContainText("MFA verification failed");
  });
});
