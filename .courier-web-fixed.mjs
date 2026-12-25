import { chromium } from "playwright";

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  ignoreHTTPSErrors: true,
});

const page = await context.newPage();

const consoleErrors = [];
const failedRequests = [];
page.on("console", (msg) => {
  if (msg.type() === "error") consoleErrors.push(msg.text());
});
page.on("response", (res) => {
  if (res.status() >= 400) failedRequests.push({ url: res.url(), status: res.status() });
});

// Open courier web page - should redirect to signin now
const response = await page.goto("http://localhost:3102/courier/", { waitUntil: "networkidle", timeout: 30000 });
console.log("Courier web page status:", response?.status());
console.log("Courier web page URL:", page.url());
console.log("Courier web page title:", await page.title());

const bodyText = await page.locator("body").innerText();
console.log("Body text length:", bodyText.length);
console.log("Body text:", bodyText.substring(0, 500));

console.log("\nConsole errors:", consoleErrors.length);
consoleErrors.forEach((e, i) => console.log(`  ${i+1}. ${e.substring(0, 200)}`));
console.log("Failed requests:", failedRequests.length);
failedRequests.forEach((r, i) => console.log(`  ${i+1}. ${r.status} ${r.url}`));

await browser.close();
console.log("\n=== DONE ===");
