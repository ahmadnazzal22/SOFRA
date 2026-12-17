import { expect, test } from "@playwright/test";
import {
  assertAuthenticated,
  assertNotAuthenticated,
  courierCredentials,
  signInAs,
  signOut,
} from "./helpers";

/**
 * Courier login and role enforcement browser tests.
 *
 * Flow: sign in with courier phone/password → authenticated session →
 * role isolation (cannot access admin pages) → log out.
 */
test.describe("courier login and role restrictions", () => {
  test("courier login creates authenticated session", async ({ page }) => {
    const creds = courierCredentials();
    test.skip(!creds.phone || !creds.password, "Set courier credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);
  });

  test("courier cannot access admin console (role isolation)", async ({ page }) => {
    const creds = courierCredentials();
    test.skip(!creds.phone || !creds.password, "Set courier credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);

    await page.goto("/admin");
    // Role isolation: admin content must not be accessible to courier users.
    await expect(page.locator("h1")).not.toHaveText(/إدارة|لوحة الإدارة/);

    await signOut(page);
  });

  test("courier session is cleared on logout", async ({ page }) => {
    const creds = courierCredentials();
    test.skip(!creds.phone || !creds.password, "Set courier credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);

    await signOut(page);
    await assertNotAuthenticated(page);
  });
});
