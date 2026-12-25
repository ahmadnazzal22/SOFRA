import { expect, test, type Page } from "@playwright/test";

/**
 * Browser-level component tests for the courier and restaurant consoles.
 *
 * Every backend/BFF call is intercepted with synthetic mocks, so the tests run
 * against a production build without a database, real credentials or a backend:
 *
 *   SOFRA_BASE_URL=http://127.0.0.1:3101 npx playwright test tests/e2e/courier-restaurant-ui.spec.ts
 */

type Mock = { status: number; contentType?: string; body: string };

const json = (body: unknown, status = 200): Mock => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});
const noContent = (): Mock => ({ status: 204, body: "" });

const COURIER_USER = {
  id: "u-courier",
  phone_e164: "+962790000002",
  status: "active",
  phone_verified_at: null,
  global_role: "courier",
};

const RESTAURANT_USER = {
  id: "u-restaurant",
  phone_e164: "+962790000003",
  status: "active",
  phone_verified_at: null,
  global_role: "restaurant_owner",
};

const PERMS = [
  "orders.read",
  "orders.manage",
  "menu.read",
  "menu.manage",
  "store.profile.read",
  "store.profile.manage",
  "staff.read",
  "reports.read",
  "store.settings.manage",
  "memberships.manage",
];

const STORE = {
  id: "s1",
  name: "مطعم الزيتون",
  is_active: true,
  role_key: "owner",
  role_name: "المالك",
  branch_count: 2,
  permissions: PERMS,
};

const OFFER = {
  id: "offer-1",
  order_id: "ord-1002",
  order_status: "ready",
  status: "published",
  total: "8.000",
  currency: "JOD",
  item_count: 2,
  delivery_address: "الجبل الأبيض، الزرقاء",
  delivery_latitude: "32.08",
  delivery_longitude: "36.09",
  payment_method: "cash_on_delivery",
  created_at: "2026-12-20T09:10:00Z",
  expires_at: "2026-12-20T09:20:00Z",
};

const ORDER = {
  id: "o1aaaaaaaa-1111-4111-8111-111111111111",
  customer_id: "cust-1",
  branch_id: "b1",
  store_id: "s1",
  status: "pending",
  payment_status: "paid",
  payment_method: "cash_on_delivery",
  customer_phone_e164: "+962790000001",
  customer_note: null,
  currency: "JOD",
  subtotal: "10.000",
  delivery_fee: "1.500",
  delivery_fee_source: "zone",
  total: "11.500",
  delivery_address: "شارع الأمير محمد، الزرقاء",
  latitude: "32.07",
  longitude: "36.08",
  delivery_status: null,
  is_test_order: false,
  cancel_request_by: null,
  cancel_request_status: null,
  cancel_request_reason: null,
  created_at: "2026-12-20T09:00:00Z",
  updated_at: "2026-12-20T09:30:00Z",
  items: [],
  events: [],
};

async function mockApi(
  page: Page,
  respond: (path: string, method: string) => Mock | null,
) {
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const mocked = respond(path, request.method());
    await route.fulfill(mocked ?? json(null));
  });
}

test.describe("courier console", () => {
  test("login button submits the form and is disabled while busy", async ({ page }) => {
    const loginCalls: string[] = [];
    await mockApi(page, (path, method) => {
      if (path === "/api/console/auth/me") return json({ detail: "Authentication required." }, 401);
      if (path === "/api/courier/login" && method === "POST") {
        loginCalls.push(path);
        return noContent();
      }
      return json(null);
    });

    await page.goto("/courier");
    await expect(page.locator("#courier-username")).toBeVisible();

    const submit = page.locator("form button").first();
    await expect(submit).toHaveAttribute("type", "submit");
    await expect(submit).toBeDisabled();

    await page.locator("#courier-username").fill("+962790000002");
    await page.locator("#courier-password").fill("synthetic-password");
    await expect(submit).toBeEnabled();

    await submit.click();
    await expect(page.locator('[role="tab"]').first()).toBeVisible();
    expect(loginCalls).toEqual(["/api/courier/login"]);
  });

  test("one shared toast region shows notifications from a panel", async ({ page }) => {
    await mockApi(page, (path, method) => {
      if (path === "/api/console/auth/me") return json(COURIER_USER);
      if (path === "/api/console/courier/deliveries") return json([]);
      if (path === "/api/console/courier/offers") return json([OFFER]);
      if (path === "/api/console/courier/wallet") return json({ balance: "0", currency: "JOD", limit: "0", blocked: false, transactions: [] });
      if (/^\/api\/console\/courier\/offers\/[^/]+\/reject$/.test(path) && method === "POST") {
        return noContent();
      }
      return json(null);
    });

    await page.goto("/courier");
    await page.locator('[role="tab"]').nth(1).click();
    const panel = page.locator("#courier-nav-offers-panel");
    await expect(panel.getByText(OFFER.delivery_address)).toBeVisible();

    // Exactly one provider owns the toast region (no duplicate providers).
    await expect(page.locator(".toast-region")).toHaveCount(1);

    await panel.locator("button").nth(1).click();
    const toast = page.locator(".toast-region .toast").first();
    await expect(toast).toBeVisible();
    await expect(toast).toContainText("رفض");
  });
});

test.describe("restaurant console overlay", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("sidebar stays above the scrim, locks scroll, closes on Escape and scrim", async ({ page }) => {
    await mockApi(page, (path) => {
      if (path === "/api/console/auth/me") return json(RESTAURANT_USER);
      if (path === "/api/console/partner/stores") return json([STORE]);
      if (path === `/api/console/stores/${STORE.id}/orders`) return json([ORDER]);
      if (path === `/api/console/stores/${STORE.id}/couriers`) return json([]);
      return json(null);
    });

    await page.goto("/restaurant");
    const sidebar = page.locator("aside[class*=sidebar]");
    await expect(sidebar).toBeVisible();
    await expect(sidebar).toHaveAttribute("data-open", "false");

    await page.locator("button[class*=navToggle]").click();
    await expect(sidebar).toHaveAttribute("data-open", "true");

    // The open drawer must be the hit target, not the scrim on top of it.
    const hit = await page.evaluate(() => {
      const button = document.querySelector("aside[class*=sidebar] nav button");
      if (!button) return "missing";
      const rect = button.getBoundingClientRect();
      const top = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
      return `${top?.tagName}.${String(top?.className)}`;
    });
    expect(hit).not.toMatch(/scrim/);

    // CSP-safe scroll lock: a class, never an inline style.
    const bodyStyle = await page.evaluate(() => document.body.getAttribute("style"));
    expect(bodyStyle).toBeNull();
    await expect(page.locator("body")).toHaveClass(/sofra-scroll-locked/);
    await page.evaluate(() => window.scrollTo(0, 600));
    await page.waitForTimeout(100);
    expect(await page.evaluate(() => window.scrollY)).toBe(0);

    // Escape closes and restores scrolling.
    await page.keyboard.press("Escape");
    await expect(sidebar).toHaveAttribute("data-open", "false");
    await expect(page.locator("body")).not.toHaveClass(/sofra-scroll-locked/);
    await page.evaluate(() => window.scrollTo(0, 600));
    await page.waitForTimeout(100);
    expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
    await page.evaluate(() => window.scrollTo(0, 0));

    // Scrim click remains a close path.
    await page.locator("button[class*=navToggle]").click();
    await expect(sidebar).toHaveAttribute("data-open", "true");
    await page.locator("[class*=scrim]").click({ position: { x: 5, y: 5 } });
    await expect(sidebar).toHaveAttribute("data-open", "false");
  });
});
