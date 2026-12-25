import { chromium } from "playwright";

const base = process.argv[2] || "http://127.0.0.1:3107";
const browser = await chromium.launch({ args: ["--no-sandbox"] });
const page = await browser.newPage({ viewport: { width: 420, height: 900 } });
const logs = [];
page.on("console", (m) => logs.push(`console.${m.type()}: ${m.text().slice(0, 220)}`));
page.on("pageerror", (e) => logs.push(`pageerror: ${String(e).slice(0, 220)}`));
page.on("response", (r) => {
  const u = r.url();
  if (u.includes("canvaskit") || u.includes("main.dart") || u.includes("flutter_bootstrap") || r.status() >= 400) {
    logs.push(`resp ${r.status()} ${u.slice(0, 150)}`);
  }
});
await page.goto(base + "/courier/", { waitUntil: "load", timeout: 45000 });
for (const wait of [10000, 20000, 30000]) {
  await page.waitForTimeout(wait);
  const info = await page.evaluate(() => {
    const fv = document.querySelector("flutter-view");
    const glass = document.querySelector("flutter-glasspane") || document.querySelector("[flt-glasspane]");
    const sr = fv?.shadowRoot;
    return {
      flutterView: fv ? 1 : 0,
      shadowChildren: sr ? sr.childElementCount : -1,
      shadowHTML: sr ? sr.innerHTML.slice(0, 220) : "",
      glasspane: glass ? 1 : 0,
      bodyChildren: document.body.childElementCount,
      semantics: document.querySelectorAll("[flt-semantics]").length,
    };
  }).catch((e) => ({ error: String(e).slice(0, 160) }));
  console.log(`after +${wait}ms: ${JSON.stringify(info)}`);
}
await page.screenshot({ path: "C:/dev/SOFRA/EVIDENCE/final-2026-12-16-blockers/csp-deep-courier.png" });
for (const l of logs.slice(0, 25)) console.log("  " + l);
await browser.close();
console.log("DEEP DONE");
