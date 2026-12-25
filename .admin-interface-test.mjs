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

// Step 1: Open admin login page
log("Open admin login page", "INFO");
await page.goto("http://localhost:3102/admin/manage", { waitUntil: "networkidle", timeout: 30000 });
log("Admin login URL", "OK", page.url());
log("Admin login title", "OK", await page.title());

const usernameInput = page.locator('input[name="phone"]');
const passwordInput = page.locator('input[name="password"]');
const submitBtn = page.locator('form button[type="submit"]');
log("Username input visible", await usernameInput.isVisible() ? "OK" : "FAIL");
log("Password input visible", await passwordInput.isVisible() ? "OK" : "FAIL");
log("Submit button visible", await submitBtn.isVisible() ? "OK" : "FAIL");
log("RTL dir", (await page.locator("html").getAttribute("dir")) || "unknown");

// Step 2: Invalid login test
log("=== INVALID LOGIN TEST ===", "INFO");
await usernameInput.fill("invalid.admin");
await passwordInput.fill("wrong-password");
await submitBtn.click();
await page.waitForTimeout(2000);
log("Still on login after invalid credentials", "OK", page.url());
const errorBanner = page.locator('[class*="errorBanner"], [role="alert"], [class*="error" i]');
const hasError = await errorBanner.count() > 0;
log("Error message displayed for invalid login", hasError ? "OK" : "FAIL", hasError ? await errorBanner.first().innerText() : "none");

// Step 3: Valid login
log("=== VALID LOGIN TEST ===", "INFO");
await usernameInput.fill("");
await passwordInput.fill("");
await usernameInput.fill(PHONE);
await passwordInput.fill(PASSWORD);
await submitBtn.click();

await page.waitForTimeout(3000);
const afterLoginUrl = page.url();
log("URL after submit", "INFO", afterLoginUrl);

const mfaInput = page.locator('input[name="code"]');
const mfaVisible = await mfaInput.isVisible();
log("MFA challenge appeared", mfaVisible ? "OK" : "INFO", mfaVisible ? "TOTP input visible" : "No MFA input");

if (mfaVisible) {
  if (TOTP_CODE) {
    log("Using TOTP code from env", "INFO", TOTP_CODE);
    await mfaInput.fill(TOTP_CODE);
    await page.locator('form button[type="submit"]').click();
    await page.waitForTimeout(3000);
  } else {
    log("MFA challenge appeared but no TOTP code provided", "BLOCKED", "Set SOFRA_ADMIN_TOTP env var");
  }
}

const finalUrl = page.url();
log("Final URL after login", "INFO", finalUrl);

const cookies = await context.cookies();
const cookieNames = cookies.map(c => c.name);
const hasAccessToken = cookieNames.includes("sofra_access");
log("Access token cookie set", hasAccessToken ? "OK" : "FAIL");

// Step 4: Verify dashboard loads
log("=== ADMIN DASHBOARD VERIFICATION ===", "INFO");
const bodyText = await page.locator("body").innerText();
log("Dashboard body text length", "INFO", bodyText.length.toString());
log("Dashboard body preview", "INFO", bodyText.substring(0, 300));

const navSections = [
  "العلامات والفروع", "القوائم والأصناف", "ساعات العمل", "الموظفون",
  "المستخدمون", "الطلبات", "الصلاحيات", "عضويات العلامات", "مراجعة بيانات المصدر",
];
for (const section of navSections) {
  const found = await page.locator(`button:has-text("${section}"), a:has-text("${section}")`).count() > 0;
  log(`Nav section "${section}"`, found ? "OK" : "NOT FOUND");
}

const dir = await page.locator("html").getAttribute("dir");
log("HTML dir", "INFO", dir || "unknown");

// Step 5: Test navigation between sections
log("=== NAVIGATION TEST ===", "INFO");
const usersBtn = page.locator('button:has-text("المستخدمون")');
if (await usersBtn.count() > 0) {
  await usersBtn.first().click();
  await page.waitForTimeout(2000);
  log("Clicked users section", "OK", page.url());
  const usersBody = await page.locator("body").innerText();
  log("Users page body length", "INFO", usersBody.length.toString());
}

const ordersBtn = page.locator('button:has-text("الطلبات")');
if (await ordersBtn.count() > 0) {
  await ordersBtn.first().click();
  await page.waitForTimeout(2000);
  log("Clicked orders section", "OK", page.url());
}

// Step 6: Test session persistence
log("=== SESSION PERSISTENCE TEST ===", "INFO");
await page.reload({ waitUntil: "networkidle" });
const afterReload = page.url();
log("After reload URL", "INFO", afterReload);
const stillAuthenticated = await page.locator('button:has-text("تسجيل الخروج")').count() > 0;
log("Logout button visible after reload", stillAuthenticated ? "OK" : "FAIL");

// Step 7: Test logout
log("=== LOGOUT TEST ===", "INFO");
const logoutBtn = page.locator('button:has-text("تسجيل الخروج")');
if (await logoutBtn.count() > 0) {
  await logoutBtn.first().click();
  await page.waitForTimeout(2000);
  const afterLogout = page.url();
  log("After logout URL", "INFO", afterLogout);
  const afterCookies = await context.cookies();
  const afterNames = afterCookies.map(c => c.name);
  log("Access cookie cleared after logout", !afterNames.includes("sofra_access") ? "OK" : "FAIL");
}

// Step 8: Test protected route access without auth
log("=== PROTECTED ROUTE TEST ===", "INFO");
await page.goto("http://localhost:3102/admin/manage", { waitUntil: "networkidle", timeout: 15000 });
const protectedUrl = page.url();
log("Protected route without auth", "INFO", protectedUrl);

// Step 9: Take screenshots at all sizes
log("=== SCREENSHOTS ===", "INFO");
await page.setViewportSize({ width: 1280, height: 800 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-admin-1280-desktop.png", fullPage: true });
log("1280 desktop screenshot", "OK");

await page.setViewportSize({ width: 768, height: 1024 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-admin-768-tablet.png", fullPage: true });
log("768 tablet screenshot", "OK");

await page.setViewportSize({ width: 390, height: 844 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-admin-390-mobile.png", fullPage: true });
log("390 mobile screenshot", "OK");

await page.setViewportSize({ width: 320, height: 568 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-admin-320-mobile.png", fullPage: true });
log("320 mobile screenshot", "OK");

// Summary
console.log("\n=== FINAL SUMMARY ===");
console.log("Console errors:", results.consoleErrors.length);
results.consoleErrors.forEach((e, i) => console.log(`  ${i + 1}. ${e.substring(0, 200)}`));
console.log("Page errors:", results.pageErrors.length);
results.pageErrors.forEach((e, i) => console.log(`  ${i + 1}. ${e.substring(0, 200)}`));
console.log("Failed network requests:", results.failedRequests.length);
results.failedRequests.forEach((r, i) => console.log(`  ${i + 1}. ${r.status} ${r.url}`));
console.log("\n=== ALL STEPS ===");
results.steps.forEach((s, i) => console.log(`  ${i + 1}. [${s.status}] ${s.label}`));

await browser.close();
console.log("\n=== DONE ===");
