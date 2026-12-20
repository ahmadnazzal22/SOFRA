import { expect, test } from "@playwright/test";

/**
 * Regression guard for the reported "hydration mismatch" on /signin.
 *
 * The warning that prompted the report came from a browser translation
 * extension (`translate-tooltip-mtz` injected into `<html>`), not from React:
 * the attribute does not exist in the server HTML. A clean browser context has
 * no extensions, so it must hydrate without any React/hydration error.
 */
test.describe("sign-in hydration", () => {
  test("hydrates without console or hydration errors", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (message) => {
      if (message.type() === "error") consoleErrors.push(message.text());
    });
    page.on("pageerror", (error) => pageErrors.push(error.message));

    await page.goto("/signin");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "تسجيل الدخول",
    );
    await page.waitForLoadState("networkidle");
    // Give React a beat to hydrate and report any mismatch.
    await page.waitForTimeout(750);

    expect(pageErrors).toEqual([]);
    const hydrationIssues = consoleErrors.filter((text) =>
      /hydrat|did not match|server rendered|server-rendered/i.test(text),
    );
    expect(hydrationIssues).toEqual([]);
  });

  test("no translation-extension artifacts are present", async ({ page }) => {
    await page.goto("/signin");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    const artifacts = await page.evaluate(() => ({
      tooltipAttribute: document.documentElement.hasAttribute(
        "translate-tooltip-mtz",
      ),
      injectedElement: document.querySelector("#gtx-trans") !== null,
    }));

    expect(artifacts).toEqual({
      tooltipAttribute: false,
      injectedElement: false,
    });
  });
});
