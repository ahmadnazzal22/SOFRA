import { chromium } from "playwright";

const PHONE = "+962790000001";
const PASSWORD = "UgC4MndnL9LdGcJaBfbnwmxW";

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  ignoreHTTPSErrors: true,
});

const page = await context.newPage();

// Login
await page.goto("http://localhost:3102/signin", { waitUntil: "networkidle", timeout: 30000 });
await page.locator('input[autocomplete="tel"]').fill(PHONE);
await page.locator('input[type="password"]').fill(PASSWORD);
await page.locator('form button[type="submit"]').click();
await page.waitForURL((url) => !url.pathname.includes("/signin"), { timeout: 25000 });

await page.goto("http://localhost:3102/chat", { waitUntil: "networkidle", timeout: 15000 });

// Investigate the logout button overlay issue
const logoutBtn = page.locator('button.acct-logout');
const heroScene = page.locator('.cnv-heroScene');

console.log("=== LOGOUT BUTTON OVERLAY INVESTIGATION ===");
console.log("Logout button count:", await logoutBtn.count());
console.log("Hero scene count:", await heroScene.count());

if (await logoutBtn.count() > 0 && await heroScene.count() > 0) {
  const btnBox = await logoutBtn.first().boundingBox();
  const heroBox = await heroScene.first().boundingBox();
  console.log("Logout button bounding box:", JSON.stringify(btnBox));
  console.log("Hero scene bounding box:", JSON.stringify(heroBox));
  
  // Check z-index
  const btnZ = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    return el ? window.getComputedStyle(el).zIndex : null;
  }, 'button.acct-logout');
  const heroZ = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    return el ? window.getComputedStyle(el).zIndex : null;
  }, '.cnv-heroScene');
  console.log("Logout button z-index:", btnZ);
  console.log("Hero scene z-index:", heroZ);
  
  // Check pointer events on hero scene
  const heroPointer = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    return el ? window.getComputedStyle(el).pointerEvents : null;
  }, '.cnv-heroScene');
  console.log("Hero scene pointer-events:", heroPointer);
  
  // Check position
  const btnPos = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    return el ? window.getComputedStyle(el).position : null;
  }, 'button.acct-logout');
  const heroPos = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    return el ? window.getComputedStyle(el).position : null;
  }, '.cnv-heroScene');
  console.log("Logout button position:", btnPos);
  console.log("Hero scene position:", heroPos);
}

// Take screenshots at all 4 sizes while authenticated
console.log("\n=== TAKING SCREENSHOTS ===");

await page.setViewportSize({ width: 1280, height: 800 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-1280-desktop-chat.png", fullPage: true });
console.log("1280 desktop: saved");

await page.setViewportSize({ width: 768, height: 1024 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-768-tablet-chat.png", fullPage: true });
console.log("768 tablet: saved");

await page.setViewportSize({ width: 390, height: 844 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-390-mobile-chat.png", fullPage: true });
console.log("390 mobile: saved");

await page.setViewportSize({ width: 320, height: 568 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-320-mobile-chat.png", fullPage: true });
console.log("320 mobile: saved");

// Also take signin page screenshots at all sizes
await page.goto("http://localhost:3102/signin", { waitUntil: "networkidle", timeout: 30000 });

await page.setViewportSize({ width: 1280, height: 800 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-1280-desktop-signin.png", fullPage: true });
console.log("1280 desktop signin: saved");

await page.setViewportSize({ width: 320, height: 568 });
await page.waitForTimeout(1000);
await page.screenshot({ path: "C:\\dev\\SOFRA\\screenshot-320-mobile-signin.png", fullPage: true });
console.log("320 mobile signin: saved");

await browser.close();
console.log("\n=== DONE ===");
