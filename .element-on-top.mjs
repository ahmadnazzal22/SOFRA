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

// Find what's on top of the logout button
const elementInfo = await page.evaluate(() => {
  const btn = document.querySelector('button.acct-logout');
  if (!btn) return { error: "button not found" };
  
  const rect = btn.getBoundingClientRect();
  const centerX = rect.left + rect.width / 2;
  const centerY = rect.top + rect.height / 2;
  
  const topElement = document.elementFromPoint(centerX, centerY);
  
  return {
    buttonRect: { x: rect.x, y: rect.y, w: rect.width, h: rect.height },
    clickPoint: { x: centerX, y: centerY },
    topElement: topElement ? {
      tag: topElement.tagName,
      class: topElement.className,
      id: topElement.id,
      zIndex: window.getComputedStyle(topElement).zIndex,
      position: window.getComputedStyle(topElement).position,
      pointerEvents: window.getComputedStyle(topElement).pointerEvents,
    } : null,
  };
});

console.log(JSON.stringify(elementInfo, null, 2));

await browser.close();
console.log("=== DONE ===");
