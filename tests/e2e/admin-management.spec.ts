import { expect, test, type BrowserContext, type Page } from "@playwright/test";

/**
 * Admin console contract coverage.
 *
 * These specs drive the real console with intercepted BFF responses: they prove
 * the UI renders backend data, sends the documented request shapes, and shows
 * backend denials verbatim (localized) without needing admin test credentials
 * or touching production data. The cookie only satisfies the shell gate; the
 * backend would still authorize every request.
 */

const BASE_URL = process.env.SOFRA_BASE_URL ?? "http://127.0.0.1:3000";
const BRAND = {
  id: "brand-1",
  name: "Test Brand",
  description: "",
  review_status: "approved",
  created_at: "2026-11-25T10:00:00Z",
};
const BRANCH = {
  id: "branch-1",
  store_id: "store-1",
  brand_id: BRAND.id,
  name: "Test Branch",
  address: "Amman",
  city: "Amman",
  review_status: "approved",
  test_service_status: "open",
  is_test_data: true,
};

async function mockShell(context: BrowserContext) {
  await context.addCookies([
    {
      name: "sofra_access",
      value: "proxy-session-token",
      url: BASE_URL,
    },
  ]);

  await context.route("**/api/console/auth/me", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "admin-1",
        phone_e164: "+962790000001",
        phone_verified_at: "2026-11-25T10:00:00Z",
        global_role: "admin",
      }),
    }),
  );
  await context.route("**/api/console/admin/brands", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([BRAND]),
    }),
  );
  await context.route(`**/api/console/admin/brands/${BRAND.id}/branches`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([BRANCH]),
    }),
  );
}

async function openConsole(page: Page) {
  await page.goto("/manage");
  await expect(page.getByRole("button", { name: /المستخدمون/ })).toBeVisible();
}

test.describe("admin management contract", () => {
  test("users list renders backend data and detail loads from the backend", async ({
    page,
    context,
  }) => {
    await mockShell(context);
    await context.route("**/api/console/admin/users**", async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith("/admin/users/user-1")) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            id: "user-1",
            phone_e164: "+962790000009",
            status: "active",
            global_role: "customer",
            phone_verified_at: "2026-11-20T10:00:00Z",
            created_at: "2026-11-19T10:00:00Z",
            memberships: [],
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              id: "user-1",
              phone_e164: "+962790000009",
              status: "active",
              global_role: "customer",
              phone_verified_at: "2026-11-20T10:00:00Z",
              created_at: "2026-11-19T10:00:00Z",
            },
          ],
          total: 1,
          offset: 0,
          limit: 20,
        }),
      });
    });

    await openConsole(page);
    await page.getByRole("button", { name: /المستخدمون/ }).click();
    await expect(page.getByRole("button", { name: /\+962790000009/ })).toBeVisible();
    await page.getByRole("button", { name: /\+962790000009/ }).click();
    await expect(page.getByText("تفاصيل الحساب")).toBeVisible();
    await expect(page.getByText(/الدور العام: customer/)).toBeVisible();
  });

  test("order status action sends the allowed transition and shows the returned state", async ({
    page,
    context,
  }) => {
    await mockShell(context);
    await context.route("**/api/console/admin/orders**", async (route) => {
      const url = new URL(route.request().url());
      if (route.request().method() === "PATCH") {
        expect(JSON.parse(route.request().postData() ?? "{}")).toMatchObject({
          status: "accepted",
        });
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            id: "order-1",
            store_id: BRANCH.store_id,
            branch_id: BRANCH.id,
            customer_id: "user-1",
            status: "accepted",
            total: "5.500",
            currency: "JOD",
            created_at: "2026-11-25T10:00:00Z",
            customer_phone: "+962790000009",
            branch_name: BRANCH.name,
            store_name: BRAND.name,
            items: [],
            events: [
              {
                id: "event-1",
                actor_user_id: "admin-1",
                actor_type: "admin",
                event_type: "status_transition",
                previous_status: "pending",
                new_status: "accepted",
                reason: null,
                created_at: "2026-11-25T10:01:00Z",
              },
            ],
          }),
        });
        return;
      }
      if (url.pathname.endsWith("/admin/orders/order-1")) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            id: "order-1",
            store_id: BRANCH.store_id,
            branch_id: BRANCH.id,
            customer_id: "user-1",
            status: "pending",
            total: "5.500",
            currency: "JOD",
            created_at: "2026-11-25T10:00:00Z",
            customer_phone: "+962790000009",
            branch_name: BRANCH.name,
            store_name: BRAND.name,
            items: [],
            events: [],
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              id: "order-1",
              store_id: BRANCH.store_id,
              branch_id: BRANCH.id,
              customer_id: "user-1",
              status: "pending",
              total: "5.500",
              currency: "JOD",
              created_at: "2026-11-25T10:00:00Z",
              customer_phone: "+962790000009",
              branch_name: BRANCH.name,
              store_name: BRAND.name,
            },
          ],
          total: 1,
          offset: 0,
          limit: 20,
        }),
      });
    });

    await openConsole(page);
    await page.getByRole("button", { name: /الطلبات/ }).first().click();
    await page.getByRole("button", { name: /order-1|5\.500/ }).first().click();
    await expect(page.getByText("الانتقالات المسموحة")).toBeVisible();
    await page.getByRole("button", { name: "مقبول", exact: true }).click();
    await expect(page.getByText(/الحالة: مقبول/)).toBeVisible();
  });

  test("RBAC save maps permission keys to ids and surfaces a backend 403", async ({
    page,
    context,
  }) => {
    await mockShell(context);
    await context.route("**/api/console/admin/permissions", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            id: "permission-1",
            key: "orders.read",
            description: "View orders",
            is_active: true,
          },
        ]),
      }),
    );
    await context.route("**/api/console/admin/stores/store-1/roles", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            id: "role-1",
            store_id: BRANCH.store_id,
            key: "manager",
            name: "Manager",
            is_active: true,
            permission_keys: [],
          },
        ]),
      }),
    );
    await context.route("**/api/console/admin/store-roles/role-1/permissions", async (route) => {
      expect(JSON.parse(route.request().postData() ?? "{}")).toEqual({
        permission_ids: ["permission-1"],
      });
      await route.fulfill({
        status: 403,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Insufficient permissions." }),
      });
    });

    await openConsole(page);
    await page.getByRole("button", { name: /الصلاحيات/ }).click();
    await page.getByLabel("المتجر").selectOption("store-1");
    await page.getByLabel("الدور").selectOption("role-1");
    await page.getByRole("checkbox", { name: /orders.read/ }).check();
    await page.getByRole("button", { name: /حفظ صلاحيات الدور/ }).click();
    await expect(page.getByText(/حسابك لا يملك الصلاحية/)).toBeVisible();
  });

  test("users, orders and RBAC denials are shown as real backend statuses", async ({
    page,
    context,
  }) => {
    await mockShell(context);
    await context.route("**/api/console/admin/users**", (route) =>
      route.fulfill({
        status: 403,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Insufficient permissions." }),
      }),
    );
    await context.route("**/api/console/admin/orders**", (route) =>
      route.fulfill({
        status: 403,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Insufficient permissions." }),
      }),
    );
    await context.route("**/api/console/admin/permissions", (route) =>
      route.fulfill({
        status: 403,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Insufficient permissions." }),
      }),
    );

    await openConsole(page);
    await page.getByRole("button", { name: /المستخدمون/ }).click();
    await expect(page.getByText(/حسابك لا يملك الصلاحية/)).toBeVisible();

    await page.getByRole("button", { name: /الطلبات/ }).first().click();
    await expect(page.getByText(/حسابك لا يملك الصلاحية/)).toBeVisible();

    await page.getByRole("button", { name: /الصلاحيات/ }).click();
    await expect(page.getByText(/حسابك لا يملك الصلاحية/)).toBeVisible();
  });
});
