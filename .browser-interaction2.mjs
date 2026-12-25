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

// Open signin
await page.goto("http://localhost:3102/signin", { waitUntil: "networkidle", timeout: 30000 });
console.log("1. On signin:", page.url());

await page.locator('input[autocomplete="tel"]').fill(PHONE);
await page.locator('input[type="password"]').fill(PASSWORD);
await page.locator('form button[type="submit"]').click();

// Wait for navigation away from signin
await page.waitForURL((url) => !url.pathname.includes("/signin"), { timeout: 25000 });
console.log("2. After login, URL:", page.url());

// Check session cookies
const cookies = await context.cookies();
const cookieNames = cookies.map(c => c.name);
console.log("3. Cookies:", cookieNames);
console.log("   Has sofra_access:", cookieNames.includes("sofra_access"));
console.log("   Has sofra_refresh:", cookieNames.includes("sofra_refresh"));

// Navigate to /chat
await page.goto("http://localhost:3102/chat", { waitUntil: "networkidle", timeout: 15000 });
console.log("4. After /chat navigation:", page.url());
console.log("   Title:", await page.title());

// Check body content
const bodyText = await page.locator("body").innerText();
console.log("   Body text length:", bodyText.length);
console.log("   Body preview:", bodyText.substring(0, 300));

// Check for main content
const mainCount = await page.locator("main").count();
console.log("   Main elements:", mainCount);

// Check dir/lang
const dir = await page.locator("html").getAttribute("dir");
const lang = await page.locator("html").getAttribute("lang");
console.log("   HTML dir:", dir, "lang:", lang);

// Reload test
await page.reload({ waitUntil: "networkidle" });
console.log("5. After reload:", page.url());

// Logout
const logoutBtn = page.locator('button:has-text("تسجيل الخروج"), button:has-text("Logout"), [data-testid="logout"], a:has-text("تسجيل الخروج")');
const logoutCount = await logoutBtn.count();
console.log("6. Logout buttons found:", logoutCount);

if (logoutCount > 0) {
  await logoutBtn.first().click();
  await page.waitForURL((url) => url.pathname === "/signin", { timeout: 15000 });
  console.log("7. After logout:", page.url());
  
  const afterCookies = await context.cookies();
  const afterNames = afterCookies.map(c => c.name);
  console.log("8. Cookies after logout:", afterNames);
  console.log("   sofra_access cleared:", !afterNames.includes("sofra_access"));
  
  // Try /chat without auth
  await page.goto("http://localhost:3102/chat", { waitUntil: "networkidle", timeout: 15000 });
  console.log("9. /chat after logout redirects to:", page.url());
}

console.log("\nConsole errors:", consoleErrors.length);
consoleErrors.forEach((e, i) => console.log(`  ${i+1}. ${e.substring(0, 200)}`));
console.log("Page errors:", pageErrors.length);
pageErrors.forEach((e, i) => console.log(`  ${i+1}. ${e.substring(0, 200)}`));
console.log("Failed requests:", failedRequests.length);
failedRequests.forEach((r, i) => console.log(`  ${i+1}. ${r.status} ${r.url}`));

await browser.close();
console.log("\n=== DONE ===");
