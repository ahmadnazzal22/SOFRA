import { expect, test } from "@playwright/test";

/**
 * Synthetic, isolated-environment verification of the populated finance
 * dashboard. Uses a throwaway admin account created through the real
 * registration-equivalent service path with real MFA. No production data,
 * no real credentials and no auth bypass are involved.
 *
 * Credentials and the one-time MFA code are injected per run by
 * quality/evidence/run_synthetic_finance_browser.py.
 */
const PHONE = process.env.SOFRA_TEST_PHONE!;
const PASSWORD = process.env.SOFRA_TEST_PASSWORD!;
const MFA_CODE = process.env.SOFRA_TEST_MFA_CODE!;

test.describe("synthetic populated finance dashboard", () => {
  test("real MFA login, populated API, search, sort, pagination and drill-down", async ({
    page,
  }) => {
    test.skip(
      !PHONE || !PASSWORD || !MFA_CODE,
      "Synthetic finance credentials/MFA code were not supplied for this run.",
    );

    const apiStatuses: Record<string, number> = {};
    page.on("response", (response) => {
      const url = response.url();
      if (url.includes("/api/console/finance/")) {
        apiStatuses[new URL(url).pathname] = response.status();
      }
    });

    // Real BFF login, including the administrative MFA challenge.
    await page.goto("/signin");
    await page.locator('input[autocomplete="tel"]').fill(PHONE);
    await page.locator('input[type="password"]').fill(PASSWORD);
    await page.locator('form button[type="submit"]').click();

    const codeInput = page.locator('input[autocomplete="one-time-code"]');
    await codeInput.waitFor({ state: "visible", timeout: 20_000 });
    await codeInput.fill(MFA_CODE);
    await page.locator('form button[type="submit"]').click();
    await page.waitForURL((url) => url.pathname === "/", { timeout: 30_000 });

    // Populated dashboard: all ten finance endpoints must answer 200.
    await page.goto("/manage/finance");
    await expect(page).toHaveURL(/\/manage\/finance$/);
    await page.waitForLoadState("networkidle");

    const expectedEndpoints = [
      "/api/console/finance/reports/overview",
      "/api/console/finance/reports/trial-balance",
      "/api/console/finance/reports/profit-loss",
      "/api/console/finance/reports/cash-flow",
      "/api/console/finance/reports/payables",
      "/api/console/finance/reports/receivables",
      "/api/console/finance/journal",
      "/api/console/finance/audit-log",
      "/api/console/finance/chart",
      "/api/console/finance/periods",
    ];
    for (const endpoint of expectedEndpoints) {
      expect(apiStatuses[endpoint], `${endpoint} HTTP status`).toBe(200);
    }

    // The overview tab only shows the abbreviated "آخر قيود اليومية" table.
    // Select the full journal tab before asserting on the 12-row table.
    await page
      .getByRole("navigation", { name: "أقسام المركز المالي" })
      .getByRole("button", { name: "دفتر اليومية" })
      .click();

    const journalTable = page.getByRole("table", { name: "قيود اليومية", exact: true });
    await journalTable.waitFor({ state: "visible" });
    // The toolbar and pagination live in the parent wrapper of the scroller.
    const journalRoot = journalTable.locator("xpath=../..");
    const rows = journalTable.locator("tbody tr");

    // At least 12 synthetic rows force a second page at the default size of 10.
    await expect(rows).toHaveCount(10);
    await expect(journalRoot.getByText(/صفحة 1 من 2/)).toBeVisible();

    // Search: the unique synthetic token filters to exactly one row.
    const search = journalRoot.getByRole("searchbox");
    await search.fill("SYNTH-ALPHA");
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText("SYNTH-ALPHA");

    await search.fill("");
    await expect(rows).toHaveCount(10);

    // Sort: the first sortable header exposes and updates aria-sort.
    const firstSort = journalTable.locator("thead th button").first();
    await firstSort.click();
    await expect(journalTable.locator("thead th[aria-sort]").first()).toHaveAttribute(
      "aria-sort",
      /ascending|descending/,
    );

    // Pagination: next/previous and a larger page size all work.
    await journalRoot.getByRole("button", { name: "التالي" }).click();
    await expect(journalRoot.getByText(/صفحة 2 من 2/)).toBeVisible();
    await journalRoot.getByRole("button", { name: "السابق" }).click();
    await expect(journalRoot.getByText(/صفحة 1 من 2/)).toBeVisible();
    await journalRoot.getByRole("combobox").selectOption("25");
    await expect(journalRoot.getByText(/صفحة 1 من 1/)).toBeVisible();

    // Drill-down: the row detail panel opens with the selected record.
    await journalTable.locator("tbody tr").first().getByRole("button", { name: "عرض" }).click();
    const detail = page.getByRole("region", { name: "تفاصيل السجل المحدد" });
    await expect(detail).toBeVisible();
    await expect(detail).toContainText("تفاصيل السجل");
  });
});
