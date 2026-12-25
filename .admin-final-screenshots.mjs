import { chromium } from "playwright";

const PHONE = "+962790000005";
const PASSWORD = "Qa9xK2mL8pR4vW7nJ1tY6uH3fG5dC9bA";
const TOTP_CODE = process.env.SOFRA_ADMIN_TOTP || "";

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  ignoreHTTPSErrors: true,
});

const page = await context.newPage();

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

// Take screenshots at all 4 sizes
const viewports = [
  { name: "320-mobile", width: 320, height: 568 },
  { name: "390-mobile", width: 390, height: 844 },
  { name: "768-tablet", width: 768, height: 1024 },
  { name: "1280-desktop", width: 1280, height: 800 },
];

for (const vp of viewports) {
  await page.setViewportSize({ width: vp.width, height: vp.height });
  await page.waitForTimeout(1000);
  await page.screenshot({
    path: `C:\\dev\\SOFRA\\screenshot-admin-final-${vp.name}.png`,
    fullPage: true,
  });
  console.log(`Screenshot saved: ${vp.name} (${vp.width}x${vp.height})`);
}

await browser.close();
console.log("=== ALL SCREENSHOTS SAVED ===");
