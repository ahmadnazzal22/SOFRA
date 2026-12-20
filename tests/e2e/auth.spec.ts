import { expect, test } from "@playwright/test";
import { signIn, testCredentials } from "./helpers";

test.describe("authentication UI", () => {
  test("signed-out root redirects to sign-in", async ({ page }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/signin$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("تسجيل الدخول");
  });

  test("invalid credentials stay on sign-in and are described by the fields", async ({ page }) => {
    const { phone: testPhone } = testCredentials();
    await page.goto("/signin");
    const phone = page.locator('input[autocomplete="tel"]');
    const password = page.locator('input[type="password"]');
    await phone.fill(testPhone);
    await password.fill("definitely-wrong-password");
    await page.locator('form button[type="submit"]').click();

    // Next renders its own route announcer with role="alert", so target the
    // form error by id.
    const alert = page.locator("#auth-error");
    await expect(alert).toBeVisible();
    await expect(alert).toHaveAttribute("role", "alert");
    await expect(phone).toHaveAttribute("aria-invalid", "true");
    await expect(phone).toHaveAttribute("aria-describedby", "auth-error");
    await expect(password).toHaveAttribute("aria-invalid", "true");
    await expect(password).toHaveAttribute("aria-describedby", "auth-error");
    await expect(page).toHaveURL(/\/signin/);
  });

  test("successful sign-in lands on the Arabic RTL conversation", async ({ page }) => {
    await signIn(page);
    await expect(page.locator("html")).toHaveAttribute("lang", "ar");
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("محادثة الطلب");
    await expect(page.getByRole("log")).toBeVisible();
  });

  // Regression guard for the LCP fix: the form must be in the server HTML, not
  // painted only after hydration (it used to ship an empty shell).
  test("the sign-in form is server-rendered without JavaScript", async ({ browser }) => {
    const context = await browser.newContext({ javaScriptEnabled: false });
    const page = await context.newPage();
    const baseURL = test.info().project.use.baseURL as string;
    await page.goto(`${baseURL}/signin`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator('input[autocomplete="tel"]')).toBeVisible();
    await expect(page.locator('input[type="password"]')).toBeVisible();
    await expect(page.locator('form button[type="submit"]')).toBeVisible();
    await context.close();
  });

  test("language switch renders English LTR and persists across reloads", async ({ page }) => {
    await page.goto("/signin");
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");

    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");

    await page.getByRole("button", { name: /العربية|English/ }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in");

    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in");
  });
});
