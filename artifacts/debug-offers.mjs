import { chromium } from "@playwright/test";

const BASE = "http://127.0.0.1:3199";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addCookies([{ name: "sofra_access", value: "x", url: BASE }]);
await context.route("**/*", async (route) => {
  const url = new URL(route.request().url());
  if (url.origin !== BASE) return route.abort();
  if (url.pathname.startsWith("/api/")) {
    const body =
      url.pathname === "/api/console/auth/me"
        ? { id: "u", phone_e164: "+962790000002", status: "active", phone_verified_at: null, global_role: "courier" }
        : url.pathname === "/api/console/courier/offers"
          ? [{ id: "offer-1", order_id: "ord-1002", order_status: "ready", status: "published", total: "8.000", currency: "JOD", item_count: 2, delivery_address: "X", delivery_latitude: "1", delivery_longitude: "2", payment_method: "cash_on_delivery", created_at: "2026-12-20T09:10:00Z", expires_at: "2026-12-20T09:20:00Z" }]
          : url.pathname === "/api/console/courier/deliveries"
            ? []
            : url.pathname === "/api/console/courier/wallet"
              ? { balance: "1.000", currency: "JOD", limit: "10.000", release_threshold: "1", blocked: false, wallet_blocked_at: null, transactions: [] }
              : null;
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  }
  return route.continue();
});
const page = await context.newPage();
await page.goto(BASE + "/courier", { waitUntil: "domcontentloaded" });
await page.locator('[role="tab"]').first().waitFor();
await page.locator('[role="tab"]').nth(1).click();
await page.waitForTimeout(1200);
const panels = await page.locator("#courier-nav-offers-panel").evaluate((el) => ({
  html: el.innerHTML.slice(0, 2500),
  buttons: [...el.querySelectorAll("button")].map((b) => b.textContent.trim()),
  classes: [...el.querySelectorAll("div")].map((d) => d.className).filter(Boolean).slice(0, 20),
}));
console.log(JSON.stringify(panels, null, 2));
await browser.close();
