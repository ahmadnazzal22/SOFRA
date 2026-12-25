import { chromium } from "@playwright/test";

const BASE = "http://127.0.0.1:3199";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addCookies([{ name: "sofra_access", value: "x", url: BASE }]);
const page = await context.newPage();
await page.goto(BASE + "/_global-error", { waitUntil: "domcontentloaded" });
await page.locator("h1").first().waitFor();
await page.waitForTimeout(800);
const styles = await page.evaluate(() =>
  [...document.querySelectorAll("style")].map((el) => ({ len: el.textContent.length, head: el.textContent.slice(0, 180), parent: el.parentElement?.tagName, id: el.id })),
);
console.log(JSON.stringify(styles, null, 2));
const html = await (await fetch(BASE + "/_global-error", { headers: { cookie: "sofra_access=x" } })).text();
console.log("html style count", (html.match(/<style/g) || []).length);
await browser.close();
