import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

const QUERIES = ["ما عندك حلويات؟", "شو عندك مشروبات؟", "تتبيلة دقة 50 جم", "الكوكيز أكثر من 5"];

test.describe("ui probe", () => {
  test.beforeEach(async ({ page }) => {
    await signIn(page);
  });

  test("backend direct answers", async ({ page }) => {
    for (const q of QUERIES) {
      const input = page.locator("#conversation-input");
      await input.fill(q);
      await input.press("Enter");
      await page.waitForTimeout(5000);
      const answer = await page.evaluate(async (msg) => {
        const res = await fetch("/api/console/assistant/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: msg, history: [] }),
        });
        const data = await res.json();
        return JSON.stringify(data);
      }, q);
      console.log("PROBE_BACKEND_" + q.replace(/[^a-zA-Z0-9]/g, "_") + "=" + answer);
    }
  });
});
