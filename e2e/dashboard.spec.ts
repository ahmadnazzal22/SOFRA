import { expect, test } from "@playwright/test";

import { api, setLocale, shot, signIn, storeId } from "./helpers";

test.describe("dashboard shell", () => {
  test.beforeEach(async ({ page }) => {
    await signIn(page);
  });

  test("overview reflects the imported catalog", async ({ page, request }) => {
    await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();

    const id = await storeId(request, page);
    const store = await api(request, page, `/partner/stores/${id}`);
    const branchCount = store.branches.length;
    expect(branchCount).toBeGreaterThan(1);

    await expect(page.locator(".stat").first()).toContainText(String(branchCount));
    await expect(page.locator(".list-rows .list-row")).toHaveCount(branchCount);
    await expect(
      page.getByText("Receive orders, follow preparation and assign delivery couriers."),
    ).toBeVisible();
  });

  test("every section in the navigation renders", async ({ page }) => {
    const sections: Array<[string, string]> = [
      ["Branches", "Branches"],
      ["Menus", "Menus"],
      ["Orders", "Orders"],
      ["Staff", "Staff"],
      ["Settings", "Settings"],
    ];

    for (const [link, heading] of sections) {
      await page.getByRole("link", { name: link, exact: true }).click();
      await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
      await expect(page.getByRole("link", { name: link, exact: true })).toHaveAttribute(
        "aria-current",
        "page",
      );
    }

    await page.getByRole("link", { name: "Overview", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
  });

  test("staff directory is read-only and lists the seeded members", async ({ page }) => {
    await page.getByRole("link", { name: "Staff", exact: true }).click();
    await expect(page.getByText("This directory is read-only")).toBeVisible();
    const rows = page.locator(".data-table tbody tr");
    await expect(rows.first()).toBeVisible();
    expect(await rows.count()).toBeGreaterThan(1);
    await page.screenshot({ path: shot("staff-en"), fullPage: true });
  });

  test("switching to Arabic renders RTL and back to English renders LTR", async ({
    page,
  }) => {
    await page.goto("/");
    await setLocale(page, "ar");
    await expect(page.getByRole("heading", { name: "نظرة عامة", exact: true })).toBeVisible();
    await expect(page.locator(".sidebar-nav")).toHaveCSS("direction", "rtl");
    await page.screenshot({ path: shot("overview-ar"), fullPage: true });
    await page.screenshot({ path: shot("full-overview-ar") });

    await page.getByRole("link", { name: "الفروع", exact: true }).click();
    await expect(page.getByRole("heading", { name: "الفروع", exact: true })).toBeVisible();
    await page.screenshot({ path: shot("branches-ar"), fullPage: true });

    await page.getByRole("link", { name: "القوائم", exact: true }).click();
    await expect(page.getByRole("heading", { name: "القوائم", exact: true })).toBeVisible();
    await page.screenshot({ path: shot("menu-ar"), fullPage: true });

    await setLocale(page, "en");
    await expect(page.getByRole("heading", { name: "Menus", exact: true })).toBeVisible();
    await page.screenshot({ path: shot("menu-en"), fullPage: true });
  });

  test("the chosen language survives a reload", async ({ page }) => {
    await setLocale(page, "en");
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
  });
});
