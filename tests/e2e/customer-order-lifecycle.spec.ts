import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

/**
 * Customer order timeline and cancellation coverage.
 *
 * Sign-in uses SOFRA_TEST_PHONE / SOFRA_TEST_PASSWORD (skipped when absent),
 * but order reads and cancellation writes are intercepted: the suite verifies
 * the UI against backend-shaped responses without creating or cancelling real
 * orders.
 */

type TestOrder = {
  id: string;
  status: string;
  cancel_request_status: string | null;
  events: Array<Record<string, unknown>>;
};

function order(overrides: Partial<TestOrder> = {}): TestOrder {
  return {
    id: "order-1",
    status: "accepted",
    cancel_request_status: null,
    events: [
      {
        id: "event-1",
        actor_user_id: "customer-1",
        actor_type: "customer",
        event_type: "status_transition",
        previous_status: "pending",
        new_status: "accepted",
        reason: null,
        created_at: "2026-11-25T10:00:00Z",
      },
    ],
    ...overrides,
  };
}

function payloadObject(value: TestOrder) {
  return {
    ...value,
    payment_status: "unpaid",
    currency: "JOD",
    subtotal: "5.000",
    delivery_fee: "0.500",
    total: "5.500",
    delivery_fee_source: "zone",
    is_test_order: true,
    created_at: "2026-11-25T09:00:00Z",
    items: [
      {
        item_id: "item-1",
        item_name: "Test dish",
        quantity: 1,
        unit_price: "5.000",
        currency: "JOD",
        line_total: "5.000",
      },
    ],
  };
}

function payload(value: TestOrder) {
  return JSON.stringify(payloadObject(value));
}

type OrderRef = { order: TestOrder };

async function trackOrder(page: import("@playwright/test").Page, ref: OrderRef) {
  await page.route("**/api/console/orders**", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([payloadObject(ref.order)]),
      });
      return;
    }
    await route.continue();
  });
  await signIn(page);
  // First-entry gate: complete the welcome profile so it no longer blocks the UI.
  const welcomeSheet = page.locator(".acct-sheet");
  if (await welcomeSheet.isVisible()) {
    await page.locator("#welcome-profile-name").fill("مستخدم اختبار");
    await page.locator("form.acct-form button[type='submit']").click();
    // Wait for the sheet to close AND for the backdrop to be removed from the DOM,
    // so it cannot intercept later clicks.
    await expect(welcomeSheet).toBeHidden();
    await expect(page.locator(".acct-backdrop")).toHaveCount(0);
  }
  await page.locator("#conversation-input").fill("وين طلبي؟");
  await page.locator("#conversation-input").press("Enter");
  // The turn finishes only after the live assistant call settles, so allow the
  // same model budget as the rest of the suite instead of the default timeout.
  await expect(page.getByRole("log").locator("article")).toHaveCount(3, {
    timeout: 40_000,
  });
  await expect(page.getByText("سجل الطلب")).toBeVisible({ timeout: 40_000 });
}

test.describe("customer order lifecycle UI", () => {
  test("timeline shows the backend actor and accepted orders request cancellation", async ({
    page,
  }) => {
    const accepted = order();
    const ref: OrderRef = { order: accepted };
    await trackOrder(page, ref);

    await expect(page.getByText(/العميل · customer/)).toBeVisible();
    await expect(page.getByText(/بانتظار قبول المطعم → قبلها المطعم/)).toBeVisible();

    let sentReason = "";
    await page.route("**/api/console/orders/order-1/cancel", async (route) => {
      sentReason = JSON.parse(route.request().postData() ?? "{}").reason ?? "";
      const updated = order({
        status: "accepted",
        cancel_request_status: "pending",
        events: [
          ...accepted.events,
          {
            id: "event-2",
            actor_user_id: "customer-1",
            actor_type: "customer",
            event_type: "cancellation_requested",
            previous_status: "accepted",
            new_status: "accepted",
            reason: "تغيّرت خطتي",
            created_at: "2026-11-25T10:05:00Z",
          },
        ],
      });
      ref.order = updated;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: payload(updated),
      });
    });

    await page.getByRole("button", { name: "أطلب إلغاء" }).click();
    await page.locator("#reason-order-1").fill("تغيّرت خطتي");
    await page.getByRole("button", { name: "أرسل طلب الإلغاء" }).click();

    expect(sentReason).toBe("تغيّرت خطتي");
    await expect(
      page
        .getByRole("log")
        .getByText(/حالة طلب الإلغاء: pending، وحالة الطلب ما زالت مقبول/),
    ).toBeVisible();
    await expect(page.getByRole("log").getByText(/طلب إلغاء pending/)).toBeVisible();
    await expect(page.getByRole("button", { name: "أطلب إلغاء" })).toHaveCount(0);
  });

  test("pending orders cancel directly and report the returned status", async ({ page }) => {
    const pending = order({
      status: "pending",
      events: [
        {
          id: "event-1",
          actor_user_id: "customer-1",
          actor_type: "customer",
          event_type: "status_transition",
          previous_status: null,
          new_status: "pending",
          reason: null,
          created_at: "2026-11-25T09:00:00Z",
        },
      ],
    });
    const ref: OrderRef = { order: pending };
    await trackOrder(page, ref);

    let sentReason = "";
    await page.route("**/api/console/orders/order-1/cancel", async (route) => {
      sentReason = JSON.parse(route.request().postData() ?? "{}").reason ?? "";
      const updated = order({
        status: "cancelled",
        cancel_request_status: null,
        events: [
          ...pending.events,
          {
            id: "event-2",
            actor_user_id: "customer-1",
            actor_type: "customer",
            event_type: "status_transition",
            previous_status: "pending",
            new_status: "cancelled",
            reason: sentReason,
            created_at: "2026-11-25T09:05:00Z",
          },
        ],
      });
      ref.order = updated;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: payload(updated),
      });
    });

    await page.getByRole("button", { name: "إلغاء الطلب" }).click();

    expect(sentReason.length).toBeGreaterThan(0);
    await expect(
      page.getByRole("log").getByText("حالة الطلب الآن: ملغى."),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "إلغاء الطلب" })).toHaveCount(0);
  });
});
