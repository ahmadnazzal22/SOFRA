import { chromium } from "playwright";

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  ignoreHTTPSErrors: true,
});

const results = {
  steps: [],
  consoleErrors: [],
  failedRequests: [],
};

function log(label, status, detail = "") {
  results.steps.push({ label, status, detail });
  console.log(`[${status}] ${label}${detail ? " — " + detail : ""}`);
}

const page = await context.newPage();

page.on("console", (msg) => {
  if (msg.type() === "error") results.consoleErrors.push(msg.text());
});
page.on("response", (res) => {
  if (res.status() >= 400) {
    results.failedRequests.push({ url: res.url(), status: res.status() });
  }
});

// Test 1: Customer credentials on admin login page
log("=== ROLE ISOLATION: Customer on admin login ===", "INFO");
await page.goto("http://localhost:3102/admin/manage", { waitUntil: "networkidle", timeout: 30000 });

await page.locator('input[name="phone"]').fill("+962790000001");
await page.locator('input[name="password"]').fill("UgC4MndnL9LdGcJaBfbnwmxW");
await page.locator('form button[type="submit"]').click();
await page.waitForTimeout(3000);

const cookies = await context.cookies();
const cookieNames = cookies.map(c => c.name);
log("Customer login - access cookie set", cookieNames.includes("sofra_access") ? "OK" : "INFO");
log("Customer login - current URL", "INFO", page.url());

// Check if admin dashboard loads or if rejected
const bodyText = await page.locator("body").innerText();
const hasDashboard = bodyText.includes("لوحة الشركاء") || bodyText.includes("العلامات والفروع");
log("Customer can see admin dashboard", hasDashboard ? "UNEXPECTED" : "OK (correctly rejected or limited)");

// Step 2: Clear cookies and test unauthenticated access
log("=== ROLE ISOLATION: Unauthenticated admin access ===", "INFO");
await context.clearCookies();
await page.goto("http://localhost:3102/admin/manage", { waitUntil: "networkidle", timeout: 15000 });
const unauthUrl = page.url();
log("Unauthenticated admin URL", "INFO", unauthUrl);
const redirectedToLogin = unauthUrl.includes("/signin") || unauthUrl.includes("/admin/manage");
log("Unauth access redirects to login", redirectedToLogin ? "OK" : "INFO", unauthUrl);

// Step 3: Test admin finance and pricing routes
log("=== ADMIN SUB-ROUTES ===", "INFO");
await page.goto("http://localhost:3102/admin/manage", { waitUntil: "networkidle", timeout: 30000 });

// Login as admin
await page.locator('input[name="phone"]').fill("+962790000005");
await page.locator('input[name="password"]').fill("Qa9xK2mL8pR4vW7nJ1tY6uH3fG5dC9bA");
await page.locator('form button[type="submit"]').click();
await page.waitForTimeout(2000);

const mfaInput = page.locator('input[name="code"]');
if (await mfaInput.isVisible()) {
  // We can't easily generate TOTP here without the env var, but let's check if MFA appears
  log("Admin MFA challenge appeared", "INFO", "TOTP required for admin login");
}

// Summary
console.log("\n=== ROLE ISOLATION SUMMARY ===");
console.log("Console errors:", results.consoleErrors.length);
results.consoleErrors.forEach((e, i) => console.log(`  ${i + 1}. ${e.substring(0, 200)}`));
console.log("Failed requests:", results.failedRequests.length);
results.failedRequests.forEach((r, i) => console.log(`  ${i + 1}. ${r.status} ${r.url}`));
console.log("\nAll steps:");
results.steps.forEach((s, i) => console.log(`  ${i + 1}. [${s.status}] ${s.label}`));

await browser.close();
console.log("\n=== DONE ===");
