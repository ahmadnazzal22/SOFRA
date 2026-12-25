import { chromium } from "playwright";

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  ignoreHTTPSErrors: true,
});
const page = await context.newPage();

const consoleErrors = [];
const pageErrors = [];
page.on("console", (msg) => {
  if (msg.type() === "error") {
    consoleErrors.push({ text: msg.text(), location: msg.location() });
  }
});
page.on("pageerror", (err) => {
  pageErrors.push(err.message);
});

const failedRequests = [];
page.on("response", (res) => {
  if (res.status() >= 400) {
    failedRequests.push({ url: res.url(), status: res.status() });
  }
});

const response = await page.goto("http://localhost:3102/chat", {
  waitUntil: "networkidle",
  timeout: 30000,
});

console.log("=== PAGE LOAD ===");
console.log("URL:", page.url());
console.log("Status:", response ? response.status() : "unknown");
console.log("Title:", await page.title());

const bodyText = await page.locator("body").innerText();
console.log("Body text length:", bodyText.length);
console.log("Body text preview:", bodyText.substring(0, 200));

const hydrationErr = await page.locator("[data-hydration-error], .hydration-error").count();
console.log("Hydration errors found:", hydrationErr);

const mainCount = await page.locator("main").count();
console.log("Main elements count:", mainCount);

const dir = await page.locator("html").getAttribute("dir");
const lang = await page.locator("html").getAttribute("lang");
console.log("HTML dir:", dir);
console.log("HTML lang:", lang);

const bodyWidth = await page.evaluate(() => {
  return {
    scrollWidth: document.body.scrollWidth,
    clientWidth: document.body.clientWidth,
    overflow: document.body.scrollWidth > document.body.clientWidth,
  };
});
console.log("Body overflow check:", bodyWidth);

const logoCount = await page.locator("[aria-label*='logo' i], .logo, [class*='logo' i]").count();
const buttonCount = await page.locator("button").count();
const navCount = await page.locator("nav").count();
console.log("Logo elements:", logoCount);
console.log("Button elements:", buttonCount);
console.log("Nav elements:", navCount);

console.log("=== CONSOLE ERRORS ===");
console.log("Count:", consoleErrors.length);
consoleErrors.forEach((e, i) => console.log(`  ${i + 1}.`, e.text.substring(0, 200)));

console.log("=== PAGE ERRORS ===");
console.log("Count:", pageErrors.length);
pageErrors.forEach((e, i) => console.log(`  ${i + 1}.`, e.substring(0, 200)));

console.log("=== FAILED NETWORK REQUESTS ===");
console.log("Count:", failedRequests.length);
failedRequests.forEach((r, i) => console.log(`  ${i + 1}. ${r.status} ${r.url}`));

await page.setViewportSize({ width: 1280, height: 800 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-1280-desktop.png", fullPage: true });

await page.setViewportSize({ width: 768, height: 1024 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-768-tablet.png", fullPage: true });

await page.setViewportSize({ width: 390, height: 844 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-390-mobile.png", fullPage: true });

await page.setViewportSize({ width: 320, height: 568 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-320-mobile.png", fullPage: true });

console.log("=== SCREENSHOTS TAKEN ===");
console.log("All 4 viewport screenshots saved.");

await browser.close();
console.log("=== DONE ===");
