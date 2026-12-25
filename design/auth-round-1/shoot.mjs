import { chromium } from "playwright";
import { pathToFileURL } from "node:url";
import { mkdirSync } from "node:fs";

const dir = process.cwd();
const file = (name) => pathToFileURL(`${dir}/${name}`).href;
mkdirSync(`${dir}/shots`, { recursive: true });

const browser = await chromium.launch();

// Board overview at 1x (wide), then each phone at 2x for detail.
const overview = await browser.newContext({
  viewport: { width: 1440, height: 1200 },
  deviceScaleFactor: 1,
  locale: "ar-JO",
});
const board = await overview.newPage();
await board.goto(file("index.html"));
await board.evaluate(() => document.fonts.ready);
await board.waitForTimeout(500);
await board.screenshot({ path: `${dir}/shots/board-overview.png`, fullPage: true });

const phoneCtx = await browser.newContext({
  viewport: { width: 1440, height: 1200 },
  deviceScaleFactor: 2,
  locale: "ar-JO",
});
const phonePage = await phoneCtx.newPage();
await phonePage.goto(file("index.html"));
await phonePage.evaluate(() => document.fonts.ready);
await phonePage.waitForTimeout(400);
const phones = phonePage.locator(".phone");
for (let i = 0; i < 7; i += 1) {
  await phones.nth(i).screenshot({ path: `${dir}/shots/screen-0${i + 1}.png` });
}

// System sheet, one image per section at 1280.
const systemCtx = await browser.newContext({
  viewport: { width: 1280, height: 900 },
  deviceScaleFactor: 1,
  locale: "ar-JO",
});
const system = await systemCtx.newPage();
await system.goto(file("system.html"));
await system.evaluate(() => document.fonts.ready);
await system.waitForTimeout(400);
const sections = system.locator("section");
const count = await sections.count();
for (let i = 0; i < count; i += 1) {
  await sections.nth(i).screenshot({ path: `${dir}/shots/system-0${i + 1}.png` });
}

await browser.close();
console.log("captured", count, "system sections + 7 screens");
