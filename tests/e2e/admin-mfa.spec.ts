import { expect, test } from "@playwright/test";
import {
  adminCredentials,
  assertAuthenticated,
  assertNotAuthenticated,
  completeMfaChallenge,
  signInAs,
  signOut,
  totpCode,
  waitForNextTotpWindow,
  ADMIN_TOTP_SECRET,
} from "./helpers";

/**
 * Administrator login and MFA browser tests.
 *
 * Flow: sign in with admin phone/password → MFA challenge page → enter TOTP
 * code → authenticated admin session → access admin pages → log out.
 *
 * Never bypasses MFA. The TOTP secret comes from SOFRA_ADMIN_TOTP_SECRET
 * (git-ignored, never committed).
 */
test.describe("administrator login and MFA", () => {
  test("admin login requires MFA challenge, then TOTP verification creates session", async ({
    page,
  }) => {
    const creds = adminCredentials();
    test.skip(!ADMIN_TOTP_SECRET, "Set SOFRA_ADMIN_TOTP_SECRET for admin MFA tests.");

    // Manual sign-in flow so we can observe the MFA challenge step.
    await page.goto("/signin");
    await page.locator('input[autocomplete="tel"]').fill(creds.phone);
    await page.locator('input[type="password"]').fill(creds.password);
    await page.locator('form button[type="submit"]').click();

    // Wait for the login API response so the MFA challenge step can render.
    await page.waitForResponse((response) =>
      response.url().includes("/api/session/login"),
    );

    // MFA challenge should appear.
    const codeInput = page.locator('input[inputmode="numeric"], input[pattern="[0-9]{6}"]');
    await expect(codeInput).toBeVisible({ timeout: 10_000 });

    // Enter valid TOTP code. Wait for a fresh counter so sequential suite
    // runs never reuse a previously accepted TOTP code.
    await waitForNextTotpWindow();
    const code = totpCode(ADMIN_TOTP_SECRET);
    await codeInput.fill(code);
    await page.locator('form button[type="submit"]').click();

    await page.waitForURL((url) => url.pathname !== "/signin", { timeout: 25_000 });
    await assertAuthenticated(page);
  });

  test("admin MFA rejects invalid TOTP code", async ({ page }) => {
    const creds = adminCredentials();
    test.skip(!ADMIN_TOTP_SECRET, "Set SOFRA_ADMIN_TOTP_SECRET for admin MFA tests.");

    await page.goto("/signin");
    await page.locator('input[autocomplete="tel"]').fill(creds.phone);
    await page.locator('input[type="password"]').fill(creds.password);
    await page.locator('form button[type="submit"]').click();

    await page.waitForResponse((response) =>
      response.url().includes("/api/session/login"),
    );

    // MFA challenge should be displayed.
    const codeInput = page.locator('input[inputmode="numeric"], input[pattern="[0-9]{6}"]');
    await expect(codeInput).toBeVisible({ timeout: 10_000 });

    // Enter an invalid code.
    await codeInput.fill("000000");
    await page.locator('form button[type="submit"]').click();

    // Should still be on sign-in (MFA rejected), not authenticated.
    await expect(page).toHaveURL(/signin/);
    await assertNotAuthenticated(page);
  });

  test("admin can access admin console after MFA session", async ({ page }) => {
    const creds = adminCredentials();
    test.skip(!ADMIN_TOTP_SECRET, "Set SOFRA_ADMIN_TOTP_SECRET for admin MFA tests.");

    await page.goto("/signin");
    await page.locator('input[autocomplete="tel"]').fill(creds.phone);
    await page.locator('input[type="password"]').fill(creds.password);
    await page.locator('form button[type="submit"]').click();

    await page.waitForResponse((response) =>
      response.url().includes("/api/session/login"),
    );

    const codeInput = page.locator('input[inputmode="numeric"], input[pattern="[0-9]{6}"]');
    await expect(codeInput).toBeVisible({ timeout: 10_000 });
    await waitForNextTotpWindow();
    const code = totpCode(ADMIN_TOTP_SECRET);
    await codeInput.fill(code);
    await page.locator('form button[type="submit"]').click();
    await page.waitForURL((url) => url.pathname !== "/signin", { timeout: 25_000 });
    await assertAuthenticated(page);

    // Navigate to admin console.
    await page.goto("/admin/manage");
    await expect(page.locator("h1")).toBeVisible({ timeout: 10_000 });

    await signOut(page);
  });

  test("admin session is cleared on logout", async ({ page }) => {
    const creds = adminCredentials();
    test.skip(!ADMIN_TOTP_SECRET, "Set SOFRA_ADMIN_TOTP_SECRET for admin MFA tests.");

    await page.goto("/signin");
    await page.locator('input[autocomplete="tel"]').fill(creds.phone);
    await page.locator('input[type="password"]').fill(creds.password);
    await page.locator('form button[type="submit"]').click();

    await page.waitForResponse((response) =>
      response.url().includes("/api/session/login"),
    );

    const codeInput = page.locator('input[inputmode="numeric"], input[pattern="[0-9]{6}"]');
    await expect(codeInput).toBeVisible({ timeout: 10_000 });
    await waitForNextTotpWindow();
    const code = totpCode(ADMIN_TOTP_SECRET);
    await codeInput.fill(code);
    await page.locator('form button[type="submit"]').click();
    await page.waitForURL((url) => url.pathname !== "/signin", { timeout: 25_000 });
    await assertAuthenticated(page);

    await signOut(page);
    await assertNotAuthenticated(page);
  });
});
