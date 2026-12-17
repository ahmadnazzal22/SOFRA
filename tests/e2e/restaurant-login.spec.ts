import { expect, test } from "@playwright/test";
import {
  assertAuthenticated,
  assertNotAuthenticated,
  restaurantCredentials,
  signInAs,
  signOut,
} from "./helpers";

/**
 * Restaurant login and role restriction browser tests.
 *
 * Flow: sign in with restaurant phone/password → authenticated session →
 * access restaurant dashboard → role isolation (cannot access admin pages) → log out.
 */
test.describe("restaurant login and role restrictions", () => {
  test("restaurant login creates authenticated session", async ({ page }) => {
    const creds = restaurantCredentials();
    test.skip(!creds.phone || !creds.password, "Set restaurant credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);
  });

  test("restaurant can access restaurant dashboard", async ({ page }) => {
    const creds = restaurantCredentials();
    test.skip(!creds.phone || !creds.password, "Set restaurant credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);

    await page.goto("/restaurant");
    await expect(page.locator("h1")).toBeVisible({ timeout: 10_000 });

    await signOut(page);
  });

  test("restaurant cannot access admin console (role isolation)", async ({ page }) => {
    const creds = restaurantCredentials();
    test.skip(!creds.phone || !creds.password, "Set restaurant credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);

    await page.goto("/admin");
    // Role isolation: admin content must not be accessible to restaurant users.
    // The page either redirects or shows an access-denied/login state.
    await expect(page.locator("h1")).not.toHaveText(/إدارة|لوحة الإدارة/);

    await signOut(page);
  });

  test("restaurant session is cleared on logout", async ({ page }) => {
    const creds = restaurantCredentials();
    test.skip(!creds.phone || !creds.password, "Set restaurant credentials for browser tests.");

    await signInAs(page, { phone: creds.phone, password: creds.password });
    await assertAuthenticated(page);

    await signOut(page);
    await assertNotAuthenticated(page);
  });
});
