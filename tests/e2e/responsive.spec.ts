import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

const VIEWPORTS = [
  { name: "320x640 (small phone)", width: 320, height: 640 },
  { name: "390x844 (phone)", width: 390, height: 844 },
  { name: "768x1024 (tablet)", width: 768, height: 1024 },
  { name: "1280x800 (desktop)", width: 1280, height: 800 },
];

test.describe("responsive layout", () => {
  test("the conversation stays inside every viewport without horizontal overflow", async ({
    page,
  }) => {
    await signIn(page);

    for (const viewport of VIEWPORTS) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      await page.waitForTimeout(150);

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow, `${viewport.name}: horizontal overflow`).toBeLessThanOrEqual(1);
      await expect(page.getByRole("heading", { level: 1 })).toBeAttached();
      await expect(page.locator("#conversation-input")).toBeVisible();
      await expect(page.getByRole("button", { name: /إرسال/ })).toBeVisible();
    }
  });

  test("the sign-in card fits a 320px phone", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto("/signin");

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
    await expect(page.locator('form button[type="submit"]')).toBeVisible();
  });
});
