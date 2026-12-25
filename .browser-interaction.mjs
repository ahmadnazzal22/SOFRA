import { chromium } from "playwright";

const PHONE = "+962790000001";
const PASSWORD = "UgC4MndnL9LdGcJaBfbnwmxW";
const WRONG_PASSWORD = "wrong-password-12345";

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  ignoreHTTPSErrors: true,
});

const results = {
  steps: [],
  consoleErrors: [],
  pageErrors: [],
  failedRequests: [],
};

function log(label, status, detail = "") {
  results.steps.push({ label, status, detail });
  console.log(`[${status}] ${label}${detail ? " — " + detail : ""}`);
}

const page = await context.newPage();

page.on("console", (msg) => {
  if (msg.type() === "error") {
    results.consoleErrors.push(msg.text());
  }
});
page.on("pageerror", (err) => {
  results.pageErrors.push(err.message);
});
page.on("response", (res) => {
  if (res.status() >= 400) {
    results.failedRequests.push({ url: res.url(), status: res.status() });
  }
});

// Step 1: Open customer login page
log("Open customer login page", "INFO");
await page.goto("http://localhost:3102/signin", { waitUntil: "networkidle", timeout: 30000 });
log("Login page URL", "OK", page.url());
log("Login page title", "OK", await page.title());

// Check signin form elements
const phoneInput = page.locator('input[autocomplete="tel"]');
const passwordInput = page.locator('input[type="password"]');
const submitBtn = page.locator('form button[type="submit"]');
log("Phone input visible", await phoneInput.isVisible() ? "OK" : "FAIL");
log("Password input visible", await passwordInput.isVisible() ? "OK" : "FAIL");
log("Submit button visible", await submitBtn.isVisible() ? "OK" : "FAIL");

// Step 2: Invalid login test
log("=== INVALID LOGIN TEST ===", "INFO");
await phoneInput.fill(PHONE);
await passwordInput.fill(WRONG_PASSWORD);
await submitBtn.click();
await page.waitForTimeout(2000);

const currentUrl = page.url();
const stillOnSignin = currentUrl.includes("/signin");
log("Still on signin after invalid login", stillOnSignin ? "OK" : "FAIL", currentUrl);

// Check for error message
const errorAlert = page.locator('[role="alert"], .error, [class*="error" i], [data-testid*="error" i]');
const hasError = await errorAlert.count() > 0;
log("Error message displayed for invalid login", hasError ? "OK" : "FAIL", hasError ? await errorAlert.first().innerText() : "none");

// Clear and try valid login
log("=== VALID LOGIN TEST ===", "INFO");
await phoneInput.fill("");
await passwordInput.fill("");
await phoneInput.fill(PHONE);
await passwordInput.fill(PASSWORD);
await submitBtn.click();

// Wait for navigation to /chat
await page.waitForURL((url) => url.pathname === "/chat" || url.pathname.includes("/chat"), { timeout: 25000 });
log("Navigated to /chat after valid login", "OK", page.url());

// Verify session cookies
const cookies = await context.cookies();
const cookieNames = cookies.map(c => c.name);
const hasAccessToken = cookieNames.includes("sofra_access");
const hasRefreshToken = cookieNames.includes("sofra_refresh");
log("Access token cookie set", hasAccessToken ? "OK" : "FAIL");
log("Refresh token cookie set", hasRefreshToken ? "OK" : "FAIL");
log("Cookies are HttpOnly", cookies.filter(c => c.name === "sofra_access").every(c => c.httpOnly) ? "OK" : "FAIL");

// Step 3: Test back/refresh without losing session
log("=== SESSION PERSISTENCE TEST ===", "INFO");
await page.reload({ waitUntil: "networkidle" });
const afterReload = page.url();
log("After reload, still on /chat", afterReload.includes("/chat") ? "OK" : "FAIL", afterReload);

// Go back
await page.goBack({ waitUntil: "networkidle" });
const afterBack = page.url();
log("After back navigation", "INFO", afterBack);

// Step 4: Test logout
log("=== LOGOUT TEST ===", "INFO");
const logoutBtn = page.locator('button:has-text("تسجيل الخروج"), button:has-text("Logout"), [data-testid="logout"]');
const logoutVisible = await logoutBtn.count() > 0;
log("Logout button visible", logoutVisible ? "OK" : "FAIL");

if (logoutVisible) {
  await logoutBtn.first().click();
  await page.waitForURL((url) => url.pathname === "/signin", { timeout: 15000 });
  log("Redirected to /signin after logout", "OK", page.url());
  
  // Verify cookies cleared
  const afterCookies = await context.cookies();
  const afterNames = afterCookies.map(c => c.name);
  log("Access cookie cleared after logout", !afterNames.includes("sofra_access") ? "OK" : "FAIL");
  log("Refresh cookie cleared after logout", !afterNames.includes("sofra_refresh") ? "OK" : "FAIL");
  
  // Try accessing /chat without auth - should redirect
  await page.goto("http://localhost:3102/chat", { waitUntil: "networkidle", timeout: 15000 });
  const redirectedToSignin = page.url().includes("/signin");
  log("/chat redirects to /signin after logout", redirectedToSignin ? "OK" : "FAIL", page.url());
}

// Summary
console.log("\n=== FINAL SUMMARY ===");
console.log("Console errors:", results.consoleErrors.length);
results.consoleErrors.forEach((e, i) => console.log(`  ${i+1}. ${e.substring(0, 200)}`));
console.log("Page errors:", results.pageErrors.length);
results.pageErrors.forEach((e, i) => console.log(`  ${i+1}. ${e.substring(0, 200)}`));
console.log("Failed network requests:", results.failedRequests.length);
results.failedRequests.forEach((r, i) => console.log(`  ${i+1}. ${r.status} ${r.url}`));

console.log("\n=== ALL STEPS ===");
results.steps.forEach((s, i) => console.log(`  ${i+1}. [${s.status}] ${s.label}`));

await browser.close();
console.log("\n=== DONE ===");
