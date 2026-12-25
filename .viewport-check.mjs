import { chromium } from "playwright";

const PHONE = "+962790000001";
const PASSWORD = "UgC4MndnL9LdGcJaBfbnwmxW";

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

  const overflowIssues = [];
  page.on("response", (res) => {
    if (res.status() >= 400) {
      overflowIssues.push(`Failed request: ${res.status()} ${res.url()}`);
    }
  });

  // Login first
  await page.goto("http://localhost:3102/signin", { waitUntil: "networkidle", timeout: 30000 });
  await page.locator('input[autocomplete="tel"]').fill(PHONE);
  await page.locator('input[type="password"]').fill(PASSWORD);
  await page.locator('form button[type="submit"]').click();
  await page.waitForURL((url) => !url.pathname.includes("/signin"), { timeout: 25000 });

  // Go to /chat
  await page.goto("http://localhost:3102/chat", { waitUntil: "networkidle", timeout: 15000 });

  // Check overflow
  const overflow = await page.evaluate(() => {
    const body = document.body;
    const html = document.documentElement;
    return {
      bodyScroll: body.scrollWidth,
      bodyClient: body.clientWidth,
      htmlScroll: html.scrollWidth,
      htmlClient: html.clientWidth,
      bodyOverflows: body.scrollWidth > body.clientWidth,
      htmlOverflows: html.scrollWidth > html.clientWidth,
      vp: { width: window.innerWidth, height: window.innerHeight },
    };
  });

  console.log(`\n=== ${vp.name} (${vp.width}x${vp.height}) ===`);
  console.log("  Body overflow:", overflow.bodyOverflows ? "YES" : "no");
  console.log("  HTML overflow:", overflow.htmlOverflows ? "YES" : "no");
  console.log("  Body scroll/client:", overflow.bodyScroll, "/", overflow.bodyClient);
  console.log("  HTML scroll/client:", overflow.htmlScroll, "/", overflow.htmlClient);
  console.log("  Viewport:", overflow.vp.width, "x", overflow.vp.height);

  // Check RTL
  const dir = await page.locator("html").getAttribute("dir");
  console.log("  HTML dir:", dir);

  // Check main content
  const mainCount = await page.locator("main").count();
  console.log("  Main elements:", mainCount);

  // Check for clipped text - look for elements with text-overflow or hidden overflow
  const clipped = await page.evaluate(() => {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
    const clipped = [];
    let node;
    while ((node = walker.nextNode())) {
      const style = window.getComputedStyle(node);
      if (style.overflow === "hidden" || style.overflowX === "hidden") {
        const rect = node.getBoundingClientRect();
        if (rect.width > 0 && rect.height > 0) {
          clipped.push({ tag: node.tagName, class: node.className, width: rect.width, x: rect.x });
        }
      }
    }
    return clipped.slice(0, 5);
  });
  if (clipped.length > 0) {
    console.log("  Potentially clipped elements:", clipped.length);
    clipped.forEach(c => console.log(`    ${c.tag}.${c.class} w=${c.width} x=${c.x}`));
  } else {
    console.log("  No clipped elements found");
  }

  await context.close();
}

await browser.close();
console.log("\n=== ALL VIEWPORT CHECKS COMPLETE ===");
