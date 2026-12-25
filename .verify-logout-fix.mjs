import { chromium } from "playwright";

const PHONE = "+962790000001";
const PASSWORD = "UgC4MndnL9LdGcJaBfbnwmxW";

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  ignoreHTTPSErrors: true,
});

const page = await context.newPage();

const consoleErrors = [];
const pageErrors = [];
page.on("console", (msg) => {
  if (msg.type() === "error") consoleErrors.push(msg.text());
});
page.on("pageerror", (err) => {
  pageErrors.push(err.message);
});

const failedRequests = [];
page.on("response", (res) => {
  if (res.status() >= 400) failedRequests.push({ url: res.url(), status: res.status() });
});

// Login
await page.goto("http://localhost:3102/signin", { waitUntil: "networkidle", timeout: 30000 });
await page.locator('input[autocomplete="tel"]').fill(PHONE);
await page.locator('input[type="password"]').fill(PASSWORD);
await page.locator('form button[type="submit"]').click();
await page.waitForURL((url) => !url.pathname.includes("/signin"), { timeout: 25000 });
console.log("1. After login:", page.url());

// Go to /chat
await page.goto("http://localhost:3102/chat", { waitUntil: "networkidle", timeout: 15000 });
console.log("2. On /chat:", page.url());

// Click logout button (normal click, not force)
const logoutBtn = page.locator('button.acct-logout');
console.log("3. Logout button visible:", await logoutBtn.isVisible());
console.log("4. Logout button enabled:", await logoutBtn.isEnabled());

await logoutBtn.click();
await page.waitForTimeout(2000);
console.log("5. After click logout, URL:", page.url());

if (page.url().includes("/signin")) {
  console.log("6. Logout successful via UI click - redirected to signin");
  
  const afterCookies = await context.cookies();
  const afterNames = afterCookies.map(c => c.name);
  console.log("7. Cookies after logout:", afterNames);
  console.log("8. sofra_access cleared:", !afterNames.includes("sofra_access"));
} else {
  console.log("6. Logout did not complete via UI click, still on:", page.url());
}

console.log("\nConsole errors:", consoleErrors.length);
consoleErrors.forEach((e, i) => console.log(`  ${i+1}. ${e.substring(0, 200)}`));
console.log("Page errors:", pageErrors.length);
pageErrors.forEach((e, i) => console.log(`  ${i+1}. ${e.substring(0, 200)}`));
console.log("Failed requests:", failedRequests.length);
failedRequests.forEach((r, i) => console.log(`  ${i+1}. ${r.status} ${r.url}`));

await browser.close();
console.log("\n=== DONE ===");
