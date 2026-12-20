import { expect, test } from "@playwright/test";
import {
  assertAuthenticated,
  assertNotAuthenticated,
  signInAs,
  signOut,
  testCredentials,
} from "./helpers";

/**
 * Session persistence, logout, and access-control browser tests.
 *
 * Covers: cookie persistence across page reload, logout clearing cookies,
 * protected API routes rejecting unauthenticated access.
 */
test.describe("session lifecycle and access control", () => {
  test("session cookies are HttpOnly and persist across page reload", async ({
    page,
  }) => {
    const creds = testCredentials();
    test.skip(!creds.phone || !creds.password, "Set customer credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);

    // Reload the page: session should persist via HttpOnly cookies.
    await page.reload();
    await assertAuthenticated(page);
  });

  test("logout clears session cookies", async ({ page }) => {
    const creds = testCredentials();
    test.skip(!creds.phone || !creds.password, "Set customer credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);

    await signOut(page);

    // After logout, cookies are cleared.
    await assertNotAuthenticated(page);
  });

  test("logout button click via UI clears session and redirects", async ({
    page,
  }) => {
    const creds = testCredentials();
    test.skip(!creds.phone || !creds.password, "Set customer credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);

    // Open the account panel via the avatar button.
    await page.locator("button.acct-button").click();
    await expect(page.locator("button.acct-logout")).toBeVisible();

    // Click the logout button (this was previously blocked by a stacking-context overlay).
    await page.locator("button.acct-logout").click();

    // Should redirect to sign-in and clear session cookies.
    await expect(page).toHaveURL(/signin/, { timeout: 15_000 });
    await assertNotAuthenticated(page);
  });

  test("protected API routes reject unauthenticated requests", async ({
    page,
  }) => {
    // Direct API call to a protected backend route without session cookies.
    const res = await page.request.post("http://127.0.0.1:8002/auth/refresh", {
      headers: { "content-type": "application/json" },
      data: JSON.stringify({ refresh_token: "invalid" }),
    });
    // Refresh with invalid token should be rejected (not 500).
    expect([400, 401, 403, 422]).toContain(res.status());
  });
});
