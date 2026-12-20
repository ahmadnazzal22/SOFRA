import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

/**
 * End-to-end proof of the restaurant-first ordering flow.
 *
 * The contract under test (see backend/app/services/restaurant_first_flow.py):
 * - a generic food request lists restaurant names only (no items, no prices);
 * - a specific item request lists only restaurants that really offer it;
 * - naming a restaurant shows that restaurant's complete menu;
 * - an unknown restaurant is reported truthfully.
 *
 * These tests need the Next server plus the backend running (the default
 * Playwright webServer starts the Next production build).
 */
test.describe("restaurant-first ordering flow", () => {
  test.beforeEach(async ({ page }) => {
    await signIn(page);
  });

  test("generic food request lists restaurants only", async ({ page }) => {
    const log = page.getByRole("log");
    const input = page.locator("#conversation-input");

    await input.fill("شو بدي آكل؟");
    await input.press("Enter");

    // The last assistant turn is the branch list.
    const reply = log.locator(".cnv-bubble").last();
    // Published branches are listed with a count.
    await expect(reply).toContainText("منشور", { timeout: 30000 });
    // No individual menu item prices or availability markers.
    await expect(reply).not.toContainText("د.أ");
    await expect(reply).not.toContainText("(متاح)");
    await expect(reply).not.toContainText("(غير متاح)");
  });

  test("greeting is not treated as a food request", async ({ page }) => {
    const log = page.getByRole("log");
    const input = page.locator("#conversation-input");

    await input.fill("مرحبا");
    await input.press("Enter");

    // A greeting is answered by the deterministic policy path; it must not
    // produce a restaurant list. It should welcome and ask what to eat.
    await expect
      .poll(
        async () => {
          const reply = log.locator(".cnv-bubble").last();
          return reply.textContent() ?? "";
        },
        { timeout: 15_000 },
      )
      .toContain("هلا والله");
    // No individual restaurant names should appear in a greeting response.
    const greeting = log.locator(".cnv-bubble").last();
    await expect(greeting).not.toContainText("مطاعم نبع النور");
    await expect(greeting).not.toContainText("مشهور");
  });

  test("shawarma request lists only restaurants that offer shawarma", async ({ page }) => {
    const log = page.getByRole("log");
    const input = page.locator("#conversation-input");

    await input.fill("بدي شاورما");
    await input.press("Enter");

    // The item request lists branches that offer shawarma.
    const reply = log.locator(".cnv-bubble").last();
    await expect(reply).toContainText("فرع", { timeout: 30000 });
    // Availability markers are not shown in the summary.
    await expect(reply).not.toContainText("(متاح)");
    await expect(reply).not.toContainText("(غير متاح)");
    // A restaurant that does not offer shawarma must not be listed.
    await expect(reply).not.toContainText("مشهور");
  });

  test("naming a restaurant shows that restaurant's menu", async ({ page }) => {
    const log = page.getByRole("log");
    const input = page.locator("#conversation-input");

    await input.fill("شو بدي آكل؟");
    await input.press("Enter");
    const listReply = log.locator(".cnv-bubble").last();
    await expect(listReply).toContainText("منشور", { timeout: 30000 });

    // Pick a restaurant by name from the list.
    await input.fill("مطاعم مشهور");
    await input.press("Enter");

    // The next turn shows items for that restaurant: item names from the
    // named restaurant's menu are listed with prices.
    const menuReply = log.locator(".cnv-bubble").last();
    await expect(menuReply).toContainText("مطاعم مشهور", { timeout: 30000 });
    await expect(menuReply).toContainText("صنف");
    await expect(menuReply).toContainText("د.أ");
  });

  test("unknown restaurant is reported truthfully", async ({ page }) => {
    const log = page.getByRole("log");
    const input = page.locator("#conversation-input");

    await input.fill("مطاعم غير موجود");
    await input.press("Enter");

    const reply = log.locator(".cnv-bubble").last();
    await expect(reply).toContainText(/غير موجود/, { timeout: 30000 });
  });
});
