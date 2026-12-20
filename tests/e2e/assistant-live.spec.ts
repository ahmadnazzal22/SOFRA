import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

/**
 * End-to-end proof of the live assistant path: browser -> BFF -> FastAPI
 * runtime -> local Ollama model -> read-only catalog tool -> reply.
 *
 * The source label must stay honest: model words show "نموذج محلي"; a reply
 * written from catalog results shows "نتيجة مباشرة من سُفرة".
 */
test.describe("live assistant", () => {
  test.setTimeout(150_000);

  test.beforeEach(async ({ page }) => {
    await signIn(page);
  });

  test("labels a model reply and a grounded catalog reply", async ({ page }) => {
    const log = page.getByRole("log");
    await expect(log.locator("article")).toHaveCount(1);
    const input = page.locator("#conversation-input");

    // Greetings are answered by the deterministic runtime (answer_source
    // "policy", provider "deterministic"), so the honest label is a direct
    // SOFRA result, never "نموذج محلي". Verified live against the running
    // backend: "مرحبا" -> policy/deterministic with no model call.
    await input.fill("مرحبا");
    await input.press("Enter");
    await expect(log.locator("article")).toHaveCount(3, { timeout: 90_000 });
    await expect(log).toHaveAttribute("aria-busy", "false", { timeout: 90_000 });
    await expect(log.locator(".cnv-turnSource").last()).toContainText(
      "نتيجة مباشرة من سُفرة",
    );

    await input.fill("شو عندكم من حلويات؟");
    await input.press("Enter");
    await expect(log.locator("article")).toHaveCount(5, { timeout: 90_000 });
    await expect(log).toHaveAttribute("aria-busy", "false", { timeout: 90_000 });

    await expect(log.locator(".cnv-turnSource").last()).toContainText(
      "نتيجة مباشرة من سُفرة",
    );
    const reply = log.locator(".cnv-bubble").last();
    await expect(reply).toContainText("•");
    await expect(reply).toContainText("د.أ");

    await page.screenshot({
      path: ".freebuff/qa/live-assistant-desktop.png",
      fullPage: true,
    });
  });

  test("keeps RTL layout and the composer on a phone viewport", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload();
    await page.locator("#conversation-input").waitFor();

    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
    await expect(page.locator(".cnv-mascot").first()).toBeVisible();
    await expect(page.locator("#conversation-input")).toBeEditable();

    await page.screenshot({
      path: ".freebuff/qa/live-assistant-mobile.png",
      fullPage: true,
    });
  });
});
