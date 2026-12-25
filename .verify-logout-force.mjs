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
console.log("1. After login:", page.url());

await page.goto("http://localhost:3102/chat", { waitUntil: "networkidle", timeout: 15000 });
console.log("2. On /chat:", page.url());

// Try force click
const logoutBtn = page.locator('button.acct-logout');
console.log("3. Button visible:", await logoutBtn.isVisible());
console.log("4. Button enabled:", await logoutBtn.isEnabled());

try {
  await logoutBtn.click({ force: true });
  await page.waitForTimeout(2000);
  console.log("5. After force click, URL:", page.url());
  if (page.url().includes("/signin")) {
    console.log("6. Logout SUCCESSFUL via force click");
  } else {
    console.log("6. Force click did not redirect to signin");
  }
} catch (e) {
  console.log("5. Force click failed:", e.message.substring(0, 200));
}

// Try direct JS click as fallback
const jsClickResult = await page.evaluate(() => {
  const btn = document.querySelector('button.acct-logout');
  if (btn) {
    btn.click();
    return { clicked: true };
  }
  return { clicked: false, reason: "not found" };
});
console.log("7. JS click result:", JSON.stringify(jsClickResult));
await page.waitForTimeout(2000);
console.log("8. After JS click, URL:", page.url());

const afterCookies = await context.cookies();
const afterNames = afterCookies.map(c => c.name);
console.log("9. Cookies:", afterNames);
console.log("10. sofra_access cleared:", !afterNames.includes("sofra_access"));

await browser.close();
console.log("\n=== DONE ===");
