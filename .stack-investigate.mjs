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

// Deep investigation of the stacking context
const info = await page.evaluate(() => {
  const logoutBtn = document.querySelector('button.acct-logout');
  const heroCard = document.querySelector('.cnv-heroCard');
  const cnvBody = document.querySelector('.cnv-body');
  
  const getStyle = (el) => el ? window.getComputedStyle(el) : null;
  
  const logoutStyle = getStyle(logoutBtn);
  const heroCardStyle = getStyle(heroCard);
  const cnvBodyStyle = getStyle(cnvBody);
  
  // Get all positioned ancestors of logout button
  const logoutAncestors = [];
  let parent = logoutBtn?.parentElement;
  while (parent && parent.tagName !== 'HTML') {
    const s = window.getComputedStyle(parent);
    if (s.position !== 'static' || s.isolation === 'isolate' || s.transform !== 'none' || s.perspective !== 'none') {
      logoutAncestors.push({
        tag: parent.tagName,
        class: parent.className,
        position: s.position,
        isolation: s.isolation,
        zIndex: s.zIndex,
        transform: s.transform,
      });
    }
    parent = parent.parentElement;
  }
  
  // Get all positioned ancestors of hero card
  const heroAncestors = [];
  parent = heroCard?.parentElement;
  while (parent && parent.tagName !== 'HTML') {
    const s = window.getComputedStyle(parent);
    if (s.position !== 'static' || s.isolation === 'isolate' || s.transform !== 'none' || s.perspective !== 'none') {
      heroAncestors.push({
        tag: parent.tagName,
        class: parent.className,
        position: s.position,
        isolation: s.isolation,
        zIndex: s.zIndex,
        transform: s.transform,
      });
    }
    parent = parent.parentElement;
  }
  
  return {
    logout: {
      position: logoutStyle?.position,
      zIndex: logoutStyle?.zIndex,
      isolation: logoutStyle?.isolation,
      transform: logoutStyle?.transform,
    },
    heroCard: {
      position: heroCardStyle?.position,
      zIndex: heroCardStyle?.zIndex,
      isolation: heroCardStyle?.isolation,
      transform: heroCardStyle?.transform,
      overflow: heroCardStyle?.overflow,
    },
    cnvBody: {
      position: cnvBodyStyle?.position,
      zIndex: cnvBodyStyle?.zIndex,
      isolation: cnvBodyStyle?.isolation,
    },
    logoutAncestors,
    heroAncestors,
  };
});

console.log(JSON.stringify(info, null, 2));

await browser.close();
console.log("=== DONE ===");
