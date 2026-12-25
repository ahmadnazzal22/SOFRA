import { chromium } from "playwright";

const PHONE = process.env.SOFRA_ADMIN_PHONE || "NOT_SET";
const PASSWORD = process.env.SOFRA_ADMIN_PASSWORD || "NOT_SET";

console.log("PHONE env:", PHONE);
console.log("PASSWORD env set:", PASSWORD !== "NOT_SET");

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  ignoreHTTPSErrors: true,
});

const page = await context.newPage();

const responses = [];
page.on("response", (res) => {
  responses.push({ url: res.url(), status: res.status() });
  if (res.url().includes("/api/session/login")) {
    console.log("LOGIN RESPONSE:", res.status(), res.url());
  }
});

await page.goto("http://localhost:3102/admin/manage", { waitUntil: "networkidle", timeout: 30000 });
console.log("On admin page:", page.url());

await page.locator('input[name="phone"]').fill(PHONE);
await page.locator('input[name="password"]').fill(PASSWORD);
console.log("Filled phone:", await page.locator('input[name="phone"]').inputValue());
console.log("Filled password length:", (await page.locator('input[name="password"]').inputValue()).length);

await page.locator('form button[type="submit"]').click();
await page.waitForTimeout(3000);

console.log("URL after click:", page.url());
console.log("All responses:");
responses.forEach(r => console.log(`  ${r.status} ${r.url}`));

const mfaInput = page.locator('input[inputmode="numeric"], input[pattern="[0-9]{6}"]');
console.log("MFA input visible:", await mfaInput.isVisible());

const bodyText = await page.locator("body").innerText();
console.log("Body text:", bodyText.substring(0, 500));

await browser.close();
console.log("DONE");
