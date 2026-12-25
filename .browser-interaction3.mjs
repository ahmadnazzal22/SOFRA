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

// Navigate to /chat
await page.goto("http://localhost:3102/chat", { waitUntil: "networkidle", timeout: 15000 });
console.log("2. On /chat:", page.url());

// Try logout via force click
const logoutBtn = page.locator('button.acct-logout');
console.log("3. Logout button visible:", await logoutBtn.isVisible());
console.log("4. Logout button enabled:", await logoutBtn.isEnabled());

// Force click
await logoutBtn.click({ force: true });
await page.waitForTimeout(2000);
console.log("5. After force click logout, URL:", page.url());

// Check if redirected to signin
if (page.url().includes("/signin")) {
  console.log("6. Logout successful - redirected to signin");
  
  const afterCookies = await context.cookies();
  const afterNames = afterCookies.map(c => c.name);
  console.log("7. Cookies after logout:", afterNames);
  console.log("8. sofra_access cleared:", !afterNames.includes("sofra_access"));
  
  // Try /chat without auth
  await page.goto("http://localhost:3102/chat", { waitUntil: "networkidle", timeout: 15000 });
  console.log("9. /chat after logout redirects to:", page.url());
} else {
  console.log("6. Logout may not have completed, still on:", page.url());
}

console.log("\nConsole errors:", consoleErrors.length);
consoleErrors.forEach((e, i) => console.log(`  ${i+1}. ${e.substring(0, 200)}`));
console.log("Page errors:", pageErrors.length);
pageErrors.forEach((e, i) => console.log(`  ${i+1}. ${e.substring(0, 200)}`));
console.log("Failed requests:", failedRequests.length);
failedRequests.forEach((r, i) => console.log(`  ${i+1}. ${r.status} ${r.url}`));

await browser.close();
console.log("\n=== DONE ===");
