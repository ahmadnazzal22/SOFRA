import { chromium } from "playwright";

const PHONE = "+962790000005";
const PASSWORD = "Qa9xK2mL8pR4vW7nJ1tY6uH3fG5dC9bA";
const TOTP_CODE = process.env.SOFRA_ADMIN_TOTP || "";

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
  screenshots: [],
};

function log(label, status, detail = "") {
  results.steps.push({ label, status, detail });
  console.log(`[${status}] ${label}${detail ? " — " + detail : ""}`);
}

const page = await context.newPage();

page.on("console", (msg) => {
  if (msg.type() === "error") results.consoleErrors.push(msg.text());
});
page.on("pageerror", (err) => {
  results.pageErrors.push(err.message);
});
page.on("response", (res) => {
  if (res.status() >= 400) {
    results.failedRequests.push({ url: res.url(), status: res.status() });
  }
});

// Step 1: Login with MFA
log("=== ADMIN LOGIN ===", "INFO");
await page.goto("http://localhost:3102/admin/manage", { waitUntil: "networkidle", timeout: 30000 });

await page.locator('input[name="phone"]').fill(PHONE);
await page.locator('input[name="password"]').fill(PASSWORD);
await page.locator('form button[type="submit"]').click();
await page.waitForTimeout(2000);

const mfaInput = page.locator('input[name="code"]');
if (await mfaInput.isVisible() && TOTP_CODE) {
  await mfaInput.fill(TOTP_CODE);
  await page.locator('form button[type="submit"]').click();
  await page.waitForTimeout(3000);
}

const cookies = await context.cookies();
const cookieNames = cookies.map(c => c.name);
log("Access token cookie after login", cookieNames.includes("sofra_access") ? "OK" : "FAIL");
log("Current URL", "INFO", page.url());

// Step 2: Brands section
log("=== BRANDS SECTION ===", "INFO");
const brandsBtn = page.locator('button:has-text("العلامات والفروع")');
if (await brandsBtn.count() > 0) {
  await brandsBtn.first().click();
  await page.waitForTimeout(2000);
  const brandsBody = await page.locator("body").innerText();
  log("Brands section body length", "INFO", brandsBody.length.toString());
  log("Brands section preview", "INFO", brandsBody.substring(0, 300));
}

// Check for brand cards/table
const brandCards = await page.locator('[class*="brand" i], [class*="card" i]').count();
log("Brand card elements found", "INFO", brandCards.toString());

// Step 3: Users section
log("=== USERS SECTION ===", "INFO");
const usersBtn = page.locator('button:has-text("المستخدمون")');
if (await usersBtn.count() > 0) {
  await usersBtn.first().click();
  await page.waitForTimeout(2000);
  const usersBody = await page.locator("body").innerText();
  log("Users section body length", "INFO", usersBody.length.toString());
  log("Users section preview", "INFO", usersBody.substring(0, 300));
}

// Step 4: Orders section
log("=== ORDERS SECTION ===", "INFO");
const ordersBtn = page.locator('button:has-text("الطلبات")');
if (await ordersBtn.count() > 0) {
  await ordersBtn.first().click();
  await page.waitForTimeout(2000);
  const ordersBody = await page.locator("body").innerText();
  log("Orders section body length", "INFO", ordersBody.length.toString());
  log("Orders section preview", "INFO", ordersBody.substring(0, 300));
}

// Step 5: Staff section
log("=== STAFF SECTION ===", "INFO");
const staffBtn = page.locator('button:has-text("الموظفون")');
if (await staffBtn.count() > 0) {
  await staffBtn.first().click();
  await page.waitForTimeout(2000);
  const staffBody = await page.locator("body").innerText();
  log("Staff section body length", "INFO", staffBody.length.toString());
  log("Staff section preview", "INFO", staffBody.substring(0, 200));
}

// Step 6: RBAC section
log("=== RBAC SECTION ===", "INFO");
const rbacBtn = page.locator('button:has-text("الصلاحيات")');
if (await rbacBtn.count() > 0) {
  await rbacBtn.first().click();
  await page.waitForTimeout(2000);
  const rbacBody = await page.locator("body").innerText();
  log("RBAC section body length", "INFO", rbacBody.length.toString());
  log("RBAC section preview", "INFO", rbacBody.substring(0, 300));
}

// Step 7: Test navigation back to brands
log("=== NAVIGATION ROUND TRIP ===", "INFO");
await brandsBtn.first().click();
await page.waitForTimeout(2000);
log("Back to brands section", "OK", page.url());

// Step 8: Check RTL on authenticated pages
const dir = await page.locator("html").getAttribute("dir");
log("HTML dir on dashboard", "INFO", dir || "unknown");

// Step 9: Console errors AFTER login (should be minimal)
console.log("\n=== POST-LOGIN ERRORS ===");
const postLoginConsoleErrors = results.consoleErrors.filter(e => !e.includes("401"));
console.log("Non-401 console errors:", postLoginConsoleErrors.length);
postLoginConsoleErrors.forEach((e, i) => console.log(`  ${i + 1}. ${e.substring(0, 200)}`));
console.log("401 console errors (pre-login only):", results.consoleErrors.length - postLoginConsoleErrors.length);

console.log("\n=== FAILED REQUESTS (post-login) ===");
const postLoginFailed = results.failedRequests.filter(r => r.status !== 401);
console.log("Non-401 failed requests:", postLoginFailed.length);
postLoginFailed.forEach((r, i) => console.log(`  ${i + 1}. ${r.status} ${r.url}`));

// Step 10: Screenshots
log("=== SCREENSHOTS ===", "INFO");
await page.setViewportSize({ width: 1280, height: 800 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-admin-dashboard-1280.png", fullPage: true });
log("Dashboard 1280 screenshot", "OK");

await page.setViewportSize({ width: 320, height: 568 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-admin-dashboard-320.png", fullPage: true });
log("Dashboard 320 screenshot", "OK");

// Summary
console.log("\n=== FINAL SUMMARY ===");
console.log("All steps:");
results.steps.forEach((s, i) => console.log(`  ${i + 1}. [${s.status}] ${s.label}`));

await browser.close();
console.log("\n=== DONE ===");
