import { expect, test, type Page } from "@playwright/test";
import {
  ADMIN_PASSWORD,
  ADMIN_PHONE,
  ADMIN_TOTP_SECRET,
  assertAuthenticated,
  assertNotAuthenticated,
  signOut,
  totpCode,
  waitForNextTotpWindow,
} from "./helpers";

/**
 * Sign in to the administrator console at /admin/manage.
 * The admin console uses its own login page (not /signin) and requires MFA.
 */
async function signInAsAdmin(page: Page) {
  test.skip(
    !ADMIN_PHONE || !ADMIN_PASSWORD || !ADMIN_TOTP_SECRET,
    "Set SOFRA_ADMIN_PHONE, SOFRA_ADMIN_PASSWORD, SOFRA_ADMIN_TOTP_SECRET for admin tests.",
  );

  await page.goto("/admin/manage");
  await page.locator('input[name="username"]').fill(ADMIN_PHONE.replace("+", ""));
  await page.locator('input[name="password"]').fill(ADMIN_PASSWORD);
  await page.locator('form button[type="submit"]').click();

  // Wait for the session login API response before checking for MFA challenge
  await page.waitForResponse((response) =>
    response.url().includes("/api/session/login"),
  );

  // MFA challenge should appear
  const codeInput = page.locator('input[inputmode="numeric"], input[pattern="[0-9]{6}"]');
  await expect(codeInput).toBeVisible({ timeout: 10_000 });

  // Wait for a fresh TOTP counter to avoid counter-reuse rejection
  await waitForNextTotpWindow();
  const code = totpCode(ADMIN_TOTP_SECRET);
  await codeInput.fill(code);
  await page.locator('form button[type="submit"]').click();

  // Wait for dashboard to load (sidebar navigation appears after successful MFA)
  await expect(page.locator('button:has-text("تسجيل الخروج")')).toBeVisible({ timeout: 25_000 });
  await assertAuthenticated(page);
}

test.describe("administrator console", () => {
  test("admin login with MFA creates session and loads dashboard", async ({ page }) => {
    await signInAsAdmin(page);

    // Dashboard should load with sidebar navigation
    await expect(page.locator('button:has-text("العلامات والفروع")')).toBeVisible();
    await expect(page.locator('button:has-text("القوائم والأصناف")')).toBeVisible();
    await expect(page.locator('button:has-text("المستخدمون")')).toBeVisible();
    await expect(page.locator('button:has-text("الطلبات")')).toBeVisible();
    await expect(page.locator('button:has-text("الصلاحيات")')).toBeVisible();

    // RTL layout
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");

    // Logout button visible
    await expect(page.locator('button:has-text("تسجيل الخروج")')).toBeVisible();
  });

  test("admin session persists across page reload", async ({ page }) => {
    await signInAsAdmin(page);

    await page.reload({ waitUntil: "networkidle" });
    await expect(page.locator('button:has-text("تسجيل الخروج")')).toBeVisible();
    await assertAuthenticated(page);
  });

  test("admin logout clears session and redirects to login", async ({ page }) => {
    await signInAsAdmin(page);

    // Sign out via the logout button in the UI
    const logoutBtn = page.locator('button:has-text("تسجيل الخروج")');
    await expect(logoutBtn).toBeVisible();
    await logoutBtn.click();

    // Wait for the login form to reappear (component re-renders in place,
    // URL may stay on /admin/manage).
    await expect(page.locator('input[name="username"]')).toBeVisible({ timeout: 15_000 });
    await assertNotAuthenticated(page);
  });

  test("admin navigation between sections works", async ({ page }) => {
    await signInAsAdmin(page);

    // Navigate to users section
    await page.locator('button:has-text("المستخدمون")').first().click();
    await page.waitForTimeout(2000);
    await expect(page.locator("body")).toContainText("المستخدمون");

    // Navigate to orders section
    await page.locator('button:has-text("الطلبات")').first().click();
    await page.waitForTimeout(2000);
    await expect(page.locator("body")).toContainText("الطلبات");

    // Navigate back to brands
    await page.locator('button:has-text("العلامات والفروع")').first().click();
    await page.waitForTimeout(2000);
    await expect(page.locator("body")).toContainText("العلامات والفروع");
  });

  test("unauthenticated access to admin console redirects to login", async ({ page }) => {
    await assertNotAuthenticated(page);
    await page.goto("/admin/manage", { waitUntil: "networkidle", timeout: 15_000 });

    // Should show login form, not dashboard
    await expect(page.locator('input[name="username"]')).toBeVisible();
    await expect(page.locator('input[name="password"]')).toBeVisible();
    await expect(page.locator('form button[type="submit"]')).toBeVisible();
  });

  test("invalid admin login shows localized error", async ({ page }) => {
    await page.goto("/admin/manage");
    await page.locator('input[name="username"]').fill("invalid.admin");
    await page.locator('input[name="password"]').fill("wrong-password");
    await page.locator('form button[type="submit"]').click();
    await page.waitForTimeout(2000);

    // Should still be on login page with error
    await expect(page.locator('input[name="username"]')).toBeVisible();
    const errorBanner = page.locator('[class*="errorBanner"], [role="alert"], [class*="error" i]');
    await expect(errorBanner.first()).toBeVisible();
  });

  test("admin dashboard renders without horizontal overflow at all viewport sizes", async ({ page }) => {
    await signInAsAdmin(page);

    const viewports = [
      { width: 320, height: 568 },
      { width: 390, height: 844 },
      { width: 768, height: 1024 },
      { width: 1280, height: 800 },
    ];

    for (const vp of viewports) {
      await page.setViewportSize(vp);
      await page.waitForTimeout(500);

      const overflow = await page.evaluate(() => {
        const body = document.body;
        return body.scrollWidth > body.clientWidth;
      });
      expect(overflow).toBe(false);

      await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    }
  });

  test("admin login page has no critical console errors", async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    await page.goto("/admin/manage", { waitUntil: "networkidle", timeout: 15_000 });

    // Filter out expected 401 errors from pre-auth session checks
    const criticalErrors = consoleErrors.filter(e => !e.includes("401") && !e.includes("favicon"));
    expect(criticalErrors).toEqual([]);
  });
});
