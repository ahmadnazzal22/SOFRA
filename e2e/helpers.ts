/* eslint-disable @typescript-eslint/no-explicit-any */
import { expect, type Page, type APIRequestContext } from "@playwright/test";

/** Credentials created by `backend/scripts/seed_e2e_environment.py`. */
export const OWNER = { phone: "+962790000001", password: "E2E-Passw0rd!2026" };
export const MENU_STAFF = { phone: "+962790000002", password: "E2E-Passw0rd!2026" };
export const API_URL =
  process.env.E2E_API_URL ??
  `http://127.0.0.1:${process.env.E2E_API_PORT ?? "8010"}`;

export const shot = (name: string) =>
  `e2e/artifacts/screenshots/${name.replace(/[^\w.-]+/g, "_")}.png`;

/** Switch the interface to a locale using the real control, not a cookie hack. */
export async function setLocale(page: Page, locale: "ar" | "en"): Promise<void> {
  // The language control is a two-button group; the first button is Arabic and
  // the second English in both languages, so index is the stable selector.
  const index = locale === "ar" ? 0 : 1;
  await page.locator('.tabs[role="group"] button').nth(index).click();
  await expect(page.locator("html")).toHaveAttribute("lang", locale);
  await expect(page.locator("html")).toHaveAttribute(
    "dir",
    locale === "ar" ? "rtl" : "ltr",
  );
}

/** Sign in through the real login form and wait for the dashboard shell. */
export async function signIn(
  page: Page,
  account: { phone: string; password: string } = OWNER,
): Promise<void> {
  await page.goto("/login");
  await setLocale(page, "en");
  await page.locator("#login-phone").fill(account.phone);
  await page.locator("#login-password").fill(account.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith("/login"));
  // The shell exists at every breakpoint; the sidebar itself is off-canvas on
  // narrow screens, so waiting for it would hang on mobile viewports.
  await expect(page.locator(".shell")).toBeAttached();
  await expect(page.locator("#main-content")).toBeVisible();
}

/** Access token from storage, for API-level assertions in a browser test. */
export async function accessToken(page: Page): Promise<string> {
  const token = await page.evaluate(() =>
    window.localStorage.getItem("sofra.partner.access"),
  );
  if (!token) throw new Error("No access token in storage; sign in first.");
  return token;
}

export async function api(
  request: APIRequestContext,
  page: Page,
  path: string,
): Promise<any> {
  const response = await request.get(`${API_URL}${path}`, {
    headers: { authorization: `Bearer ${await accessToken(page)}` },
  });
  expect(response.ok(), `${path} -> ${response.status()}`).toBeTruthy();
  return response.json();
}

/** The single seeded store, resolved through the API. */
export async function storeId(request: APIRequestContext, page: Page): Promise<string> {
  const stores = await api(request, page, "/partner/stores");
  expect(stores.length).toBeGreaterThan(0);
  return stores[0].id;
}

/**
 * A branch that came from the dataset (it has a `source_key`). Tests that check
 * imported data must target one of these: the suite also creates branches and
 * menus of its own, and those have no provenance.
 */
export async function importedBranch(
  request: APIRequestContext,
  page: Page,
): Promise<{ store: string; branch: string; name: string }> {
  const store = await storeId(request, page);
  const branches = await api(request, page, `/partner/stores/${store}/branches`);
  const branch = branches.find((candidate: any) => candidate.source_key);
  if (!branch) throw new Error("No imported branch found in the E2E database.");
  return { store, branch: branch.id, name: branch.name };
}

/** Wait for a visible toast and return its text. */
export async function toastText(page: Page): Promise<string> {
  const toast = page.locator('[data-testid="toast"], .toast').first();
  await expect(toast).toBeVisible();
  return (await toast.textContent()) ?? "";
}

export const CUSTOMER = { phone: "+962790000003", password: "E2E-Passw0rd!2026" };
export const COURIER = { phone: "+962790000004", password: "E2E-Passw0rd!2026" };
export const E2E_BRANCH_NAME = "فرع الاختبار الآلي";
export const E2E_MENU_NAME = "قائمة الاختبار الآلي";
export const E2E_ITEM_NAME = "طبق الاختبار";

/**
 * Complete deliveries a previous interrupted run left active so the seeded
 * courier is free. This only touches the isolated E2E database.
 */
export async function releaseCourierDeliveries(
  request: APIRequestContext,
): Promise<void> {
  const login = await request.post(`${API_URL}/auth/login`, { data: COURIER });
  expect(login.ok()).toBeTruthy();
  const token = (await login.json()).access_token;
  const headers = { authorization: `Bearer ${token}` };
  const activeResponse = await request.get(
    `${API_URL}/courier/deliveries?active_only=true`,
    { headers },
  );
  expect(activeResponse.ok()).toBeTruthy();
  const active: any[] = await activeResponse.json();
  const remaining: Record<string, string[]> = {
    assigned: ["heading_to_restaurant", "picked_up", "heading_to_customer", "delivered"],
    heading_to_restaurant: ["picked_up", "heading_to_customer", "delivered"],
    picked_up: ["heading_to_customer", "delivered"],
    heading_to_customer: ["delivered"],
  };
  for (const delivery of active) {
    let version = delivery.version;
    for (const status of remaining[delivery.status] ?? []) {
      const update = await request.patch(
        `${API_URL}/courier/deliveries/${delivery.id}/status`,
        { headers, data: { status, version } },
      );
      expect(update.ok(), `cleanup ${delivery.id} ${status} -> ${update.status()}`).toBeTruthy();
      version = (await update.json()).version;
    }
  }
}

/** Place a real cash-on-delivery order as the seeded customer. */
export async function placeOrder(
  request: APIRequestContext,
  page: Page,
): Promise<any> {
  const store = await storeId(request, page);
  const branches = await api(request, page, `/partner/stores/${store}/branches`);
  const branch = branches.find((row: any) => row.name === E2E_BRANCH_NAME);
  if (!branch) throw new Error("The seeded order branch was not found.");
  const menus = await api(
    request,
    page,
    `/partner/stores/${store}/branches/${branch.id}/menus`,
  );
  const menu = menus.find((row: any) => row.name === E2E_MENU_NAME);
  if (!menu) throw new Error("The seeded order menu was not found.");
  const catalog = await api(
    request,
    page,
    `/partner/stores/${store}/branches/${branch.id}/menus/${menu.id}/catalog`,
  );
  const item = catalog.categories
    .flatMap((category: any) => category.items)
    .find((row: any) => row.name === E2E_ITEM_NAME);
  if (!item?.branch_item?.is_available) {
    throw new Error("The seeded order item is missing or unavailable.");
  }

  const login = await request.post(`${API_URL}/auth/login`, {
    data: CUSTOMER,
  });
  expect(login.ok()).toBeTruthy();
  const { access_token } = await login.json();
  const order = await request.post(`${API_URL}/orders`, {
    headers: {
      authorization: `Bearer ${access_token}`,
      "Idempotency-Key": `e2e:${Date.now()}:${Math.random()}`,
    },
    data: {
      branch_id: branch.id,
      items: [{ item_id: item.id, quantity: 2 }],
      delivery_address: "عمّان — شارع الاختبار 12",
      latitude: 31.9541,
      longitude: 35.9109,
      payment_method: "cash_on_delivery",
      customer_note: "اترك الطلب عند الباب",
    },
  });
  const orderBody = await order.text();
  expect(order.status(), orderBody).toBe(201);
  return JSON.parse(orderBody);
}
