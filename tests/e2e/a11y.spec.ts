import { expect, test } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./helpers";

test.describe("accessibility", () => {
  test("sign-in has no axe-core violations in Arabic and English", async ({ page }) => {
    await page.goto("/signin");
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expectNoAxeViolations(page, "sign-in AR");

    await page.getByRole("button", { name: /English/ }).click();
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await expectNoAxeViolations(page, "sign-in EN");
  });

  test("conversation has no axe-core violations in Arabic and English", async ({ page }) => {
    await signIn(page);
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expectNoAxeViolations(page, "conversation AR");

    await page.getByRole("button", { name: /English/ }).click();
    await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
    await expectNoAxeViolations(page, "conversation EN");
  });

  test("skip link is the first tab stop and moves focus to main", async ({ page }) => {
    await page.goto("/signin");
    await page.keyboard.press("Tab");

    const skip = page.getByRole("link", { name: /تخطَّ إلى المحتوى/ });
    await expect(skip).toBeFocused();
    await expect(skip).toHaveAttribute("href", "#main");

    // Focusing it must pull it into the viewport (it sits off-screen otherwise).
    // The reveal is transitioned, so poll until the animated position settles.
    await expect
      .poll(async () => (await skip.boundingBox())?.y ?? -1)
      .toBeGreaterThanOrEqual(0);
    expect((await skip.boundingBox())?.y ?? 999).toBeLessThan(80);

    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/#main$/);
    await expect(page.locator("main#main")).toBeFocused();
  });

  test("the conversation skip link also reaches its main landmark", async ({ page }) => {
    await signIn(page);
    // A fresh document, as a keyboard user arriving at the conversation gets.
    await page.goto("/");
    await page.keyboard.press("Tab");
    const skip = page.getByRole("link", { name: /تخطَّ إلى المحتوى/ });
    await expect(skip).toBeFocused();
    await expect
      .poll(async () => (await skip.boundingBox())?.y ?? -1)
      .toBeGreaterThanOrEqual(0);
    expect((await skip.boundingBox())?.y ?? 999).toBeLessThan(80);

    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/#main$/);
    await expect(page.locator("main#main")).toBeFocused();
  });
});
