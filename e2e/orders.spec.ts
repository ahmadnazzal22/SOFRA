import { expect, test } from "@playwright/test";

import {
  COURIER,
  MENU_STAFF,
  placeOrder,
  releaseCourierDeliveries,
  shot,
  signIn,
  storeId,
} from "./helpers";

test.describe("orders dashboard", () => {
  test("moves a new order through acceptance, preparation, ready and courier assignment", async ({
    page,
    request,
  }) => {
    await signIn(page);
    await releaseCourierDeliveries(request);
    const order = await placeOrder(request, page);
    const reference = `#${order.id.slice(0, 8).toUpperCase()}`;

    await page.goto("/orders");
    await expect(
      page.getByRole("heading", { name: "Orders", exact: true }),
    ).toBeVisible();
    const card = page.locator(".card").filter({ hasText: reference });
    await expect(card).toBeVisible();
    await expect(card.getByText("Pending", { exact: true })).toBeVisible();
    await expect(card.getByText("اترك الطلب عند الباب")).toHaveCount(0);
    await page.screenshot({ path: shot("orders-pending-en"), fullPage: true });

    await card.getByRole("button", { name: "Accept", exact: true }).click();
    await expect(card.getByText("Accepted", { exact: true })).toBeVisible();

    await card.getByRole("button", { name: "Start preparing" }).click();
    await expect(card.getByText("Preparing", { exact: true })).toBeVisible();

    await card.getByRole("button", { name: "Mark ready" }).click();
    await expect(card.getByText("Ready", { exact: true })).toBeVisible();

    await card
      .getByRole("combobox", { name: "Select a courier" })
      .selectOption({ label: "مندوب الاختبار" });
    await card.getByRole("button", { name: "Assign", exact: true }).click();
    await expect(card.getByText("Courier assigned", { exact: true })).toBeVisible();

    await card.getByRole("button", { name: "Order details" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText("عمّان — شارع الاختبار 12")).toBeVisible();
    await expect(dialog.getByText("اترك الطلب عند الباب")).toBeVisible();
    await expect(dialog.getByText("مندوب الاختبار")).toHaveCount(0);
    await page.screenshot({ path: shot("orders-detail-en"), fullPage: true });
    await dialog.locator(".modal-foot").getByRole("button", { name: "Close" }).click();

    // The courier completes the delivery through their own API, which proves
    // the delivery record created by the dashboard is usable end-to-end and
    // releases the courier for the next run.
    const courierLogin = await request.post(
      `${process.env.E2E_API_URL ?? "http://127.0.0.1:8010"}/auth/login`,
      { data: COURIER },
    );
    expect(courierLogin.ok()).toBeTruthy();
    const courierToken = (await courierLogin.json()).access_token;
    const courierHeaders = { authorization: `Bearer ${courierToken}` };
    const activeResponse = await request.get(
      `${process.env.E2E_API_URL ?? "http://127.0.0.1:8010"}/courier/deliveries?active_only=true`,
      { headers: courierHeaders },
    );
    expect(activeResponse.ok()).toBeTruthy();
    const active = await activeResponse.json();
    const delivery = active.find((row: { order_id: string }) => row.order_id === order.id);
    expect(delivery).toBeTruthy();
    let version = delivery.version;
    for (const status of [
      "heading_to_restaurant",
      "picked_up",
      "heading_to_customer",
      "delivered",
    ]) {
      const update = await request.patch(
        `${process.env.E2E_API_URL ?? "http://127.0.0.1:8010"}/courier/deliveries/${delivery.id}/status`,
        { headers: courierHeaders, data: { status, version } },
      );
      expect(update.ok(), `${status} -> ${update.status()}`).toBeTruthy();
      version = (await update.json()).version;
    }

    await page.getByRole("tab", { name: "Completed" }).click();
    await expect(card.getByText("Delivered", { exact: true }).first()).toBeVisible();
  });

  test("rejects an order with a customer-facing reason", async ({
    page,
    request,
  }) => {
    await signIn(page);
    const order = await placeOrder(request, page);
    const reference = `#${order.id.slice(0, 8).toUpperCase()}`;
    await page.goto("/orders");

    const card = page.locator(".card").filter({ hasText: reference });
    await expect(card).toBeVisible();
    await card.getByRole("button", { name: "Reject", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog
      .locator("#reject-reason")
      .fill("المطعم مغلق مؤقتاً بسبب انقطاع الخدمة");
    await dialog.getByRole("button", { name: "Confirm rejection" }).click();

    await page.getByRole("tab", { name: "All orders" }).click();
    await expect(card.getByText("Rejected", { exact: true })).toBeVisible();

    const detail = await request.get(
      `${process.env.E2E_API_URL ?? "http://127.0.0.1:8010"}/orders/${order.id}`,
      {
        headers: {
          authorization: `Bearer ${await page.evaluate(() =>
            window.localStorage.getItem("sofra.partner.access"),
          )}`,
        },
      },
    );
    // The owner is not the ordering customer; store access resolves the order
    // through the store permission path.
    expect(detail.ok()).toBeTruthy();
    const body = await detail.json();
    expect(body.status).toBe("rejected");
    expect(body.events.at(-1).reason).toContain("انقطاع الخدمة");
  });

  test("read-only partner roles do not see the orders section", async ({ page }) => {
    await signIn(page, MENU_STAFF);
    await expect(
      page.getByRole("link", { name: "Orders", exact: true }),
    ).toHaveCount(0);
  });

  test("courier assignment is store-scoped and the courier list is real", async ({
    page,
    request,
  }) => {
    await signIn(page);
    const store = await storeId(request, page);
    const response = await request.get(
      `${process.env.E2E_API_URL ?? "http://127.0.0.1:8010"}/stores/${store}/couriers`,
      {
        headers: {
          authorization: `Bearer ${await page.evaluate(() =>
            window.localStorage.getItem("sofra.partner.access"),
          )}`,
        },
      },
    );
    expect(response.ok()).toBeTruthy();
    const couriers = await response.json();
    expect(couriers.map((row: { phone_e164: string }) => row.phone_e164)).toContain(
      COURIER.phone,
    );
  });
});
