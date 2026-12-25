import { chromium } from "@playwright/test";

const BASE = "http://127.0.0.1:3199";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addCookies([{ name: "sofra_access", value: "x", url: BASE }]);
await context.addInitScript(() => {
  window.__v = [];
  document.addEventListener("securitypolicyviolation", (e) => window.__v.push({ d: e.effectiveDirective, u: e.blockedURI }));
});
for (const p of ["/this-route-does-not-exist", "/_global-error"]) {
  const page = await context.newPage();
  await page.goto(BASE + p, { waitUntil: "domcontentloaded" });
  await page.locator("h1").first().waitFor();
  const info = await page.evaluate(() =>
    [...document.querySelectorAll("[style]")].map((el) => {
      const s = getComputedStyle(el);
      return { tag: el.tagName, attr: el.getAttribute("style").slice(0, 70), display: s.display, height: s.height };
    }),
  );
  console.log("==", p, JSON.stringify(await page.evaluate(() => window.__v)));
  for (const i of info) console.log(JSON.stringify(i));
  await page.close();
}
await browser.close();
