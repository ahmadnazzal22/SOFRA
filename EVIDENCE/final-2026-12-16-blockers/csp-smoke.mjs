import { chromium } from "playwright";

const base = process.argv[2] || "http://127.0.0.1:3107";
const paths = process.argv[3] ? process.argv[3].split(",") : ["/", "/courier/"];
const tag = process.argv[4] || "run";

const browser = await chromium.launch({ args: ["--no-sandbox"] });
for (const path of paths) {
  const page = await browser.newPage();
  const logs = [];
  page.on("console", (msg) => {
    const text = msg.text();
    if (msg.type() === "error" || text.includes("Content Security Policy")) {
      logs.push(`console.${msg.type()}: ${text.slice(0, 300)}`);
    }
  });
  page.on("pageerror", (err) => logs.push(`pageerror: ${String(err).slice(0, 300)}`));
  page.on("requestfailed", (req) =>
    logs.push(`reqfail: ${req.url().slice(0, 160)} :: ${(req.failure()?.errorText || "").slice(0, 120)}`),
  );
  page.on("response", (resp) => {
    if (resp.status() >= 400) logs.push(`http${resp.status()}: ${resp.url().slice(0, 160)}`);
  });
  const url = base + path;
  let status = "n/a";
  try {
    const resp = await page.goto(url, { waitUntil: "load", timeout: 45000 });
    status = resp ? String(resp.status()) : "n/a";
  } catch (e) {
    logs.push(`goto-error: ${String(e).slice(0, 200)}`);
  }
  await page.waitForTimeout(path.includes("courier") ? 20000 : 7000);
  const info = await page.evaluate(() => {
    const fv = document.querySelector("flutter-view");
    return {
      title: document.title,
      bodyTextLen: (document.body?.innerText || "").length,
      canvases: document.querySelectorAll("canvas").length,
      flutterView: fv ? 1 : 0,
      shadowCanvas: fv?.shadowRoot?.querySelector("canvas") ? 1 : 0,
      scripts: document.querySelectorAll("script").length,
    };
  }).catch((e) => ({ error: String(e).slice(0, 160) }));
  const shot = `C:/dev/SOFRA/EVIDENCE/final-2026-12-16-blockers/csp-${tag}-${path.replace(/[^a-z0-9]+/gi, "_")}.png`;
  await page.screenshot({ path: shot }).catch(() => {});
  console.log(`=== ${path} status=${status} info=${JSON.stringify(info)}`);
  for (const line of logs.slice(0, 14)) console.log("  " + line);
  if (logs.length === 0) console.log("  (no console errors)");
  await page.close();
}
await browser.close();
console.log("SMOKE DONE");
