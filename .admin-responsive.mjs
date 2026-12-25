import { chromium } from "playwright";

const PHONE = "+962790000005";
const PASSWORD = "Qa9xK2mL8pR4vW7nJ1tY6uH3fG5dC9bA";
const TOTP_CODE = process.env.SOFRA_ADMIN_TOTP || "";

const browser = await chromium.launch({ headless: true });

const viewports = [
  { name: "320px mobile", width: 320, height: 568 },
  { name: "390px mobile", width: 390, height: 844 },
  { name: "768px tablet", width: 768, height: 1024 },
  { name: "1280px desktop", width: 1280, height: 800 },
];

for (const vp of viewports) {
  const context = await browser.newContext({
    viewport: { width: vp.width, height: vp.height },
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

  // Login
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

  // Check overflow
  const overflow = await page.evaluate(() => {
    const body = document.body;
    const html = document.documentElement;
    return {
      bodyOverflows: body.scrollWidth > body.clientWidth,
      htmlOverflows: html.scrollWidth > html.clientWidth,
      bodyScroll: body.scrollWidth,
      bodyClient: body.clientWidth,
    };
  });

  // Check RTL
  const dir = await page.locator("html").getAttribute("dir");

  // Check main elements exist
  const hasSidebar = await page.locator('aside, [class*="sidebar" i]').count() > 0;
  const hasLogout = await page.locator('button:has-text("تسجيل الخروج")').count() > 0;
  const hasNav = await page.locator('button:has-text("العلامات والفروع")').count() > 0;

  console.log(`\n=== ${vp.name} (${vp.width}x${vp.height}) ===`);
  console.log("  Body overflow:", overflow.bodyOverflows ? "YES (DEFECT)" : "no");
  console.log("  HTML overflow:", overflow.htmlOverflows ? "YES (DEFECT)" : "no");
  console.log("  Body scroll/client:", overflow.bodyScroll, "/", overflow.bodyClient);
  console.log("  HTML dir:", dir);
  console.log("  Has sidebar:", hasSidebar ? "OK" : "MISSING");
  console.log("  Has logout button:", hasLogout ? "OK" : "MISSING");
  console.log("  Has nav sections:", hasNav ? "OK" : "MISSING");

  // Non-401 errors after login
  const non401ConsoleErrors = consoleErrors.filter(e => !e.includes("401"));
  const non401Failed = failedRequests.filter(r => r.status !== 401);
  console.log("  Non-401 console errors:", non401ConsoleErrors.length);
  non401ConsoleErrors.forEach((e, i) => console.log(`    ${i + 1}. ${e.substring(0, 150)}`));
  console.log("  Non-401 failed requests:", non401Failed.length);
  non401Failed.forEach((r, i) => console.log(`    ${i + 1}. ${r.status} ${r.url}`));

  // Screenshot
  await page.waitForTimeout(1000);
  await page.screenshot({
    path: `C:\\dev\\SOFRA\\screenshot-admin-responsive-${vp.name.replace(/[^a-z0-9]/gi, "_")}.png`,
    fullPage: true,
  });
  console.log("  Screenshot saved");

  await context.close();
}

await browser.close();
console.log("\n=== ALL RESPONSIVE CHECKS COMPLETE ===");
