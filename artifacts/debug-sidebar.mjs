import { chromium } from "@playwright/test";

const BASE = "http://127.0.0.1:3199";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
await context.addCookies([{ name: "sofra_access", value: "x", url: BASE }]);
await context.addInitScript(() => { try { localStorage.setItem("sofra.locale", "ar"); } catch {} });
await context.route("**/*", async (route) => {
  const url = new URL(route.request().url());
  if (url.origin !== BASE) return route.abort();
  if (url.pathname.startsWith("/api/")) {
    const p = url.pathname;
    const body =
      p === "/api/console/auth/me" ? { id: "u", phone_e164: "+962790000003", status: "active", phone_verified_at: null, global_role: "restaurant_owner" }
      : p === "/api/console/partner/stores" ? [{ id: "s1", name: "مطعم", is_active: true, role_key: "owner", role_name: "x", branch_count: 2, permissions: ["orders.read", "orders.manage"] }]
      : p === "/api/console/stores/s1/orders" ? []
      : null;
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  }
  return route.continue();
});
const page = await context.newPage();
await page.goto(BASE + "/restaurant", { waitUntil: "domcontentloaded" });
await page.locator("aside[class*=sidebar]").waitFor();
await page.locator("[class*=navToggle]").click();
for (let i = 0; i < 8; i++) {
  const info = await page.locator("aside[class*=sidebar]").evaluate((el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return { x: r.x, y: r.y, w: r.width, h: r.height, transform: s.transform, transition: s.transition, open: el.getAttribute("data-open") };
  });
  console.log(i, JSON.stringify(info));
  await page.waitForTimeout(250);
}
const hit = await page.evaluate(() => {
  const btn = document.querySelector("aside[class*=sidebar] nav button:nth-child(4)");
  const r = btn.getBoundingClientRect();
  const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
  return { btn: { x: r.x, y: r.y, w: r.width, h: r.height }, top: top?.className, topTag: top?.tagName };
});
console.log("hit", JSON.stringify(hit));
await browser.close();
