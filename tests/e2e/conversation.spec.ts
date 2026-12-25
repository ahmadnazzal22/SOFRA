import { expect, test } from "@playwright/test";
import { signIn, waitForReply } from "./helpers";

test.describe("conversation", () => {
  test.beforeEach(async ({ page }) => {
    await signIn(page);
  });

  test("renders the greeting and answers a submitted message", async ({ page }) => {
    const log = page.getByRole("log");
    await expect(log).toHaveAttribute("aria-busy", "false");
    await expect(log.locator("article")).toHaveCount(1);
    await expect(log.locator("article p").first()).not.toBeEmpty();

    await page.locator("#conversation-input").fill("بدي برجر لشخصين");
    await page.locator("#conversation-input").press("Enter");

    await waitForReply(page, 3);
    const reply = log.locator("article p").last();
    await expect(reply).not.toHaveClass(/cnv-bubbleError/);
    await expect(reply).not.toBeEmpty();
    await expect(page.locator("#conversation-input")).toHaveValue("");
  });

  test("keeps the thread and the session across a reload", async ({ page }) => {
    await page.locator("#conversation-input").fill("سلتي");
    await page.locator("#conversation-input").press("Enter");
    await waitForReply(page, 3);

    await page.reload();
    await page.locator("#conversation-input").waitFor();
    await expect(page).toHaveURL(/\/chat\/?$/);
    await expect(page.getByRole("log").locator("article")).toHaveCount(3);
  });

  test("shows a recoverable error bubble when the API is unreachable", async ({ page }) => {
    await page.goto("/chat");
    await page.locator("#conversation-input").waitFor();
    await page.route("**/api/console/**", (route) => route.abort("failed"));

    await page.locator("#conversation-input").fill("بدي برجر لشخصين");
    await page.locator("#conversation-input").press("Enter");

    const failed = page.locator(".cnv-bubbleError");
    await expect(failed).toBeVisible({ timeout: 35_000 });
    await expect(failed).not.toBeEmpty();
    await expect(page).toHaveURL(/\/chat\/?$/);
    await expect(page.locator("#conversation-input")).toBeEditable();
  });

  test("location dialog traps focus, closes on Escape and restores it", async ({ page }) => {
    const chip = page.locator(".cnv-topChip").first();
    await chip.click();

    const dialog = page.getByRole("dialog", { name: "موقع التوصيل" });
    await expect(dialog).toBeVisible();
    expect(
      await page.evaluate(() => Boolean(document.activeElement?.closest('[role="dialog"]'))),
      "focus should move into the dialog",
    ).toBe(true);

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(chip).toBeFocused();
  });

  test("account menu supports keyboard navigation and returns focus", async ({ page }) => {
    // The account control opens a profile dialog (role=dialog), not a menu:
    // focus moves into the sheet, Escape closes it and returns focus.
    const trigger = page.getByRole("button", { name: /الحساب/ });
    await trigger.click();

    const dialog = page.getByRole("dialog", { name: "حسابي" });
    await expect(dialog).toBeVisible();
    expect(
      await page.evaluate(() => Boolean(document.activeElement?.closest('[role="dialog"]'))),
      "focus should move into the account dialog",
    ).toBe(true);
    await expect(trigger).toHaveAttribute("aria-expanded", "true");

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
    await expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  test("does not provoke the test-gated assistant tool 503", async ({ page }) => {
    const gated: string[] = [];
    page.on("response", (response) => {
      if (response.status() === 503) gated.push(new URL(response.url()).pathname);
    });

    await page.reload();
    await page.locator("#conversation-input").waitFor();
    await page.locator("#conversation-input").fill("بدي برجر لشخصين");
    await page.locator("#conversation-input").press("Enter");
    await waitForReply(page, 3);

    expect(gated.filter((path) => path.includes("/assistant/tools/execute"))).toEqual([]);
  });
});
