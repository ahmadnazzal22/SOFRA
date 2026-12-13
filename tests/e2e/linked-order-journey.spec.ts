import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";

/**
 * Real linked journey, not a mocked contract spec.
 *
 * The orchestrator starts a disposable backend and the Flutter phase creates a
 * live order. This spec signs the real admin session into the console, finds
 * that exact order through the real BFF, and performs the allowed transition.
 * No route is intercepted: the browser talks to Next, and Next talks to the
 * ephemeral FastAPI service.
 */

type Manifest = {
  order_id: string;
  quote_total: string;
  customer_phone: string;
};

function manifest(): Manifest & Record<string, unknown> {
  const path = process.env.SOFRA_LINKED_E2E_MANIFEST;
  if (!path) throw new Error("SOFRA_LINKED_E2E_MANIFEST is required.");
  return JSON.parse(readFileSync(path, "utf8")) as Manifest;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

test("linked admin transition is visible to the Flutter client", async ({
  page,
  context,
}) => {
  test.skip(
    !process.env.SOFRA_LINKED_E2E_MANIFEST,
    "Requires the orchestrated linked-order harness.",
  );
  const data = manifest();
  const access = process.env.SOFRA_LINKED_ACCESS_TOKEN;
  const refresh = process.env.SOFRA_LINKED_REFRESH_TOKEN;
  const baseURL =
    process.env.SOFRA_BASE_URL ??
    `http://127.0.0.1:${process.env.SOFRA_E2E_PORT ?? "3101"}`;
  expect(access, "Admin access token is required.").toBeTruthy();
  expect(refresh, "Admin refresh token is required.").toBeTruthy();

  await context.addCookies([
    { name: "sofra_access", value: access!, url: baseURL },
    { name: "sofra_refresh", value: refresh!, url: baseURL },
  ]);

  const statusPatches: string[] = [];
  page.on("request", (request) => {
    if (
      request.method() === "PATCH" &&
      request.url().includes(`/api/console/admin/orders/${data.order_id}/status`)
    ) {
      statusPatches.push(request.url());
    }
  });

  await page.goto("/manage");
  await expect(page.getByRole("button", { name: /المستخدمون/ })).toBeVisible();
  await page.getByRole("button", { name: /الطلبات/ }).first().click();
  await expect(page.getByText("إدارة الطلبات")).toBeVisible();

  await page.getByLabel("بحث في الطلبات").fill(data.order_id);
  await page.getByRole("button", { name: /تطبيق البحث/ }).click();

  const shortId = data.order_id.slice(0, 8);
  await expect(page.locator("button").filter({ hasText: shortId }).first()).toBeVisible();
  await page.locator("button").filter({ hasText: shortId }).first().click();

  await expect(page.getByText(/الحالة: بانتظار قبول المطعم/)).toBeVisible();
  const expectedTotal = Number(data.quote_total).toFixed(3);
  await expect(
    page.getByText(new RegExp(`الإجمالي: ${escapeRegExp(expectedTotal)} JOD`)),
  ).toBeVisible();

  await page.getByRole("button", { name: "مقبول", exact: true }).click();
  await expect(page.getByText(/الحالة: مقبول/)).toBeVisible();
  await expect(page.getByText(/status_transition/).first()).toBeVisible();
  expect(statusPatches).toHaveLength(1);

  console.log(`LINKED_ADMIN order=${data.order_id} status=accepted`);
});
