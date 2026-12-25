/**
 * SOFRA browser audit harness (dev-only, not imported by the app).
 *
 * Uses playwright-core against the locally installed Chrome, plus the axe-core
 * copy that already ships in node_modules. No new project dependency, no paid
 * service, no network beyond 127.0.0.1:3000.
 *
 * Usage:
 *   node docs/audit/browser-audit.mjs            # full sweep + screenshots
 *   node docs/audit/browser-audit.mjs --quick    # desktop ar/en only
 */
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

// playwright-core stays outside the project (temp dir) so the app's dependency
// tree and lockfile are untouched.
const requireTool = createRequire(
  process.env.SOFRA_TOOL_DIR ?? "C:/Users/ahmad/AppData/Local/Temp/sofra-audit/",
);
const { chromium } = requireTool("playwright-core");

const BASE = process.env.SOFRA_BASE ?? "http://127.0.0.1:3000";
const CHROME =
  process.env.SOFRA_CHROME ??
  "C:/Program Files/Google/Chrome/Application/chrome.exe";
const OUT = path.resolve("docs/audit");
const AXE = fs.readFileSync(
  path.resolve("node_modules/axe-core/axe.min.js"),
  "utf8",
);
const QUICK = process.argv.includes("--quick");

const VIEWPORTS = QUICK
  ? [{ name: "1280x800", width: 1280, height: 800, touch: false }]
  : [
      { name: "320x640", width: 320, height: 640, touch: true },
      { name: "390x844", width: 390, height: 844, touch: true },
      { name: "768x1024", width: 768, height: 1024, touch: true },
      { name: "1280x800", width: 1280, height: 800, touch: false },
      { name: "1920x1080", width: 1920, height: 1080, touch: false },
    ];
const LOCALES = ["ar", "en"];

fs.mkdirSync(OUT, { recursive: true });

const report = {
  startedAt: new Date().toISOString(),
  base: BASE,
  views: [],
  axe: [],
  console: [],
  network: [],
  journeys: {},
  metrics: {},
};

async function pageChecks(page) {
  return page.evaluate(() => {
    const vw = document.documentElement.clientWidth;
    const describe = (el) => {
      const id = el.id ? "#" + el.id : "";
      const cls =
        typeof el.className === "string" && el.className.trim()
          ? "." + el.className.trim().split(/\s+/).slice(0, 2).join(".")
          : "";
      return el.tagName.toLowerCase() + id + cls;
    };
    const visible = (el) => {
      const st = getComputedStyle(el);
      if (st.display === "none" || st.visibility === "hidden") return false;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    };

    const outside = [];
    for (const el of document.querySelectorAll("body *")) {
      if (!visible(el)) continue;
      const st = getComputedStyle(el);
      if (st.position === "fixed" || st.opacity === "0") continue;
      const r = el.getBoundingClientRect();
      if (r.right > vw + 1 || r.left < -1) {
        outside.push({
          el: describe(el),
          left: Math.round(r.left),
          right: Math.round(r.right),
          text: (el.textContent ?? "").trim().slice(0, 40),
        });
      }
    }

    const clipped = [];
    for (const el of document.querySelectorAll("body *")) {
      if (!visible(el) || el.children.length > 0) continue;
      if (!(el.textContent ?? "").trim()) continue;
      const st = getComputedStyle(el);
      const scrollable =
        st.overflowX === "auto" || st.overflowX === "scroll" || st.textOverflow === "ellipsis";
      if (scrollable) continue;
      if (el.scrollWidth > el.clientWidth + 2 && st.whiteSpace !== "nowrap") {
        clipped.push({
          el: describe(el),
          scrollWidth: el.scrollWidth,
          clientWidth: el.clientWidth,
          text: el.textContent.trim().slice(0, 40),
        });
      }
    }

    const small = [];
    for (const el of document.querySelectorAll(
      "button, a[href], input, textarea, select, [role=button], [role=menuitem]",
    )) {
      if (!visible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 24 || r.height < 24) {
        small.push({
          el: describe(el),
          w: Math.round(r.width),
          h: Math.round(r.height),
          label: (el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 30),
        });
      }
    }

    const rootStyle = getComputedStyle(document.documentElement);
    return {
      lang: document.documentElement.lang,
      dir: document.documentElement.dir,
      bodyDir: getComputedStyle(document.body).direction,
      fontFamily: rootStyle.fontFamily.slice(0, 60),
      docScrollWidth: document.documentElement.scrollWidth,
      viewportWidth: vw,
      horizontalOverflowPx: document.documentElement.scrollWidth - vw,
      outside: outside.slice(0, 20),
      clipped: clipped.slice(0, 10),
      smallTargets: small.slice(0, 15),
      h1: [...document.querySelectorAll("h1")].map((h) => h.textContent.trim().slice(0, 60)),
      imagesBroken: [...document.images]
        .filter((img) => !img.complete || img.naturalWidth === 0)
        .map((img) => img.currentSrc || img.src)
        .slice(0, 10),
    };
  });
}

async function runAxe(page, view, pageName) {
  await page.addScriptTag({ content: AXE });
  const result = await page.evaluate(async () => {
    const r = await axe.run(document, {
      runOnly: {
        type: "tag",
        values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"],
      },
      resultTypes: ["violations"],
    });
    return r.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      help: v.help,
      nodes: v.nodes.slice(0, 4).map((n) => ({
        target: n.target.join(" "),
        summary: (n.failureSummary ?? "").split("\n").slice(0, 3).join(" ").slice(0, 300),
        html: n.html.slice(0, 160),
      })),
      count: v.nodes.length,
    }));
  });
  report.axe.push({ view, page: pageName, violations: result });
  return result;
}

function watch(page, view, pageName) {
  page.on("console", (msg) => {
    if (msg.type() === "error" || msg.type() === "warning") {
      report.console.push({ view, page: pageName, type: msg.type(), text: msg.text().slice(0, 400) });
    }
  });
  page.on("pageerror", (err) => {
    report.console.push({ view, page: pageName, type: "pageerror", text: String(err).slice(0, 400) });
  });
  page.on("requestfailed", (req) => {
    report.network.push({
      view,
      page: pageName,
      url: req.url().replace(BASE, ""),
      error: req.failure()?.errorText ?? "",
    });
  });
  page.on("response", (res) => {
    if (res.status() >= 400 && !res.url().includes("/api/console/auth/me")) {
      report.network.push({ view, page: pageName, url: res.url().replace(BASE, ""), status: res.status() });
    }
  });
}

const PHONE_NUMBER = "+962790000004";
const PASSWORD = "Sofra-test-2026!";

/** Fresh UI sign-in per browser context: the backend rotates refresh tokens, so
 * a single captured storage state goes stale during a long sweep. */
async function freshStorage(browser, vp, locale) {
  const ctx = await makeContext(browser, vp, locale, undefined);
  await localeInit(ctx, locale);
  const page = await ctx.newPage();
  await page.goto(`${BASE}/signin`, { waitUntil: "domcontentloaded" });
  await page.fill('input[autocomplete="tel"]', PHONE_NUMBER);
  await page.fill('input[type="password"]', PASSWORD);
  await page.click('form button[type="submit"]');
  await page.waitForURL((url) => url.pathname === "/", { timeout: 20000 });
  const state = await ctx.storageState();
  await ctx.close();
  return state;
}

const makeContext = (browser, vp, locale, storageState) =>
  browser.newContext({
    viewport: { width: vp.width, height: vp.height },
    locale: locale === "ar" ? "ar-JO" : "en-US",
    hasTouch: vp.touch,
    isMobile: vp.touch,
    storageState,
    colorScheme: "light",
  });

const setLocaleScript = () => (l) => {
  try {
    localStorage.setItem("sofra.locale", l);
  } catch {}
};
const localeInit = (ctx, locale) => ctx.addInitScript(setLocaleScript(locale), locale);

const browser = await chromium.launch({
  executablePath: CHROME,
  headless: true,
  args: ["--disable-dev-shm-usage", "--font-render-hinting=none"],
});

// ---- one real sign-in, reused as storage state -------------------------------
const seed = await makeContext(browser, VIEWPORTS[VIEWPORTS.length - 1], "ar", undefined);
await localeInit(seed, "ar");
const seedPage = await seed.newPage();
watch(seedPage, "seed", "signin");
const t0 = Date.now();
await seedPage.goto(`${BASE}/signin`, { waitUntil: "networkidle" });
report.metrics.signinLoadMs = Date.now() - t0;
const tLogin = Date.now();
await seedPage.fill('input[autocomplete="tel"]', "+962790000004");
await seedPage.fill('input[type="password"]', "Sofra-test-2026!");
await seedPage.click('form button[type="submit"]');
await seedPage.waitForURL((url) => url.pathname === "/", { timeout: 20000 });
await seedPage.waitForSelector("#conversation-input", { timeout: 15000 });
report.metrics.signinToConversationMs = Date.now() - tLogin;
await seedPage.waitForTimeout(1200);
report.metrics.conversationNavigation = await seedPage.evaluate(() => {
  const e = performance.getEntriesByType("navigation")[0];
  const res = performance.getEntriesByType("resource");
  const js = res.filter((r) => r.name.endsWith(".js"));
  return {
    domContentLoadedMs: Math.round(e.domContentLoadedEventEnd),
    loadMs: Math.round(e.loadEventEnd),
    resources: res.length,
    transferKB: Math.round(res.reduce((a, r) => a + (r.transferSize || 0), 0) / 1024),
    jsFiles: js.length,
    jsTransferKB: Math.round(js.reduce((a, r) => a + (r.transferSize || 0), 0) / 1024),
  };
});
await seed.storageState();
await seed.close();

// ---- viewport + locale sweep ------------------------------------------------
for (const vp of VIEWPORTS) {
  for (const locale of LOCALES) {
    const view = `${vp.name}-${locale}`;

    // Signed-out sign-in screen (the proxy bounces authenticated users away).
    const anon = await makeContext(browser, vp, locale, undefined);
    await localeInit(anon, locale);
    const anonPage = await anon.newPage();
    watch(anonPage, view, "signin");
    await anonPage.goto(`${BASE}/signin`, { waitUntil: "networkidle" });
    await anonPage.waitForTimeout(400);
    await anonPage.screenshot({ path: `${OUT}/signin-${locale}-${vp.name}.png` });
    report.views.push({ view, page: "signin", checks: await pageChecks(anonPage) });
    await runAxe(anonPage, view, "signin");
    await anon.close();

    // Authenticated conversation.
    const ctx = await makeContext(browser, vp, locale, await freshStorage(browser, vp, locale));
    await localeInit(ctx, locale);
    const page = await ctx.newPage();
    watch(page, view, "conversation");
    await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
    await page.waitForSelector("#conversation-input", { timeout: 15000 });
    await page.waitForTimeout(1100);
    await page.screenshot({ path: `${OUT}/conversation-${locale}-${vp.name}.png` });
    report.views.push({ view, page: "conversation", checks: await pageChecks(page) });
    await runAxe(page, view, "conversation");

    // Journey: send a message, receive the empty-result response.
    const message = locale === "ar" ? "بدي برجر لشخصين" : "a burger for two";
    await page.fill("#conversation-input", message);
    await page.keyboard.press("Enter");
    await page.waitForFunction(
      () => !document.querySelector('[aria-busy="true"]'),
      undefined,
      { timeout: 30000 },
    ).catch(() => {});
    await page.waitForTimeout(1200);
    await page.screenshot({ path: `${OUT}/reply-${locale}-${vp.name}.png` });
    const replyText = await page.evaluate(
      () => [...document.querySelectorAll("article p")].slice(-1)[0]?.textContent?.trim() ?? "",
    );
    const turns = await page.locator("article").count();
    report.views.push({ view, page: "reply", checks: await pageChecks(page), replyText, turns });
    await runAxe(page, view, "reply");

    // Journey: location dialog — Escape must close it.
    const locationButton = page.locator(".cnv-topChip").first();
    if (await locationButton.count()) {
      await locationButton.click();
      await page.waitForTimeout(350);
      await page.screenshot({ path: `${OUT}/dialog-${locale}-${vp.name}.png` });
      const focusedInDialog = await page.evaluate(
        () => !!document.activeElement?.closest('[role="dialog"]'),
      );
      await page.keyboard.press("Escape");
      await page.waitForTimeout(250);
      const dialogCount = await page.locator('[role="dialog"]').count();
      const focusRestored = await page.evaluate(
        () => document.activeElement?.classList.contains("cnv-topChip") ?? false,
      );
      report.views.push({
        view,
        page: "dialog",
        escapeCloses: dialogCount === 0,
        focusedInDialog,
        focusRestored,
      });
    }

    await ctx.close();
  }
}

// ---- scripted user journeys -------------------------------------------------
async function journey(name, vp, fn) {
  const ctx = await makeContext(browser, vp, "ar", await freshStorage(browser, vp, "ar"));
  await localeInit(ctx, "ar");
  const page = await ctx.newPage();
  watch(page, "journey", name);
  try {
    report.journeys[name] = await fn(page, ctx);
  } catch (error) {
    report.journeys[name] = { error: String(error).slice(0, 300) };
  } finally {
    await ctx.close();
  }
}

const DESKTOP = { name: "1280x800", width: 1280, height: 800, touch: false };
const PHONE = { name: "390x844", width: 390, height: 844, touch: true };

await journey("signed-out-deep-link", DESKTOP, async (page, ctx) => {
  await ctx.clearCookies();
  await page.goto(`${BASE}/orders`, { waitUntil: "networkidle" });
  return { url: page.url().replace(BASE, "") };
});

await journey("signed-out-root", DESKTOP, async (page, ctx) => {
  await ctx.clearCookies();
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  return { url: page.url().replace(BASE, "") };
});

await journey("invalid-login", DESKTOP, async (page, ctx) => {
  await ctx.clearCookies();
  await page.goto(`${BASE}/signin`, { waitUntil: "networkidle" });
  await page.fill('input[autocomplete="tel"]', "+962790000004");
  await page.fill('input[type="password"]', "definitely-wrong-password");
  await page.click('form button[type="submit"]');
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/journey-invalid-login.png` });
  return {
    url: page.url().replace(BASE, ""),
    alert: (await page.locator('[role="alert"]').first().textContent().catch(() => ""))?.trim(),
    stillOnSignin: page.url().includes("/signin"),
  };
});

await journey("language-toggle-and-persist", DESKTOP, async (page, ctx) => {
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.waitForSelector("#conversation-input");
  const before = await page.evaluate(() => document.documentElement.dir);
  const langChip = page.locator(".cnv-topChip").nth(2);
  await langChip.click();
  await page.waitForTimeout(500);
  const after = await page.evaluate(() => ({
    dir: document.documentElement.dir,
    lang: document.documentElement.lang,
    placeholder: document.querySelector("#conversation-input")?.getAttribute("placeholder"),
    stored: localStorage.getItem("sofra.locale"),
  }));
  await page.screenshot({ path: `${OUT}/journey-language-en.png` });

  // The locale init script forces Arabic on every navigation, so persistence is
  // checked in a fresh context seeded with the saved state instead of a reload.
  const state = await ctx.storageState();
  const ctx2 = await makeContext(browser, DESKTOP, "en", state);
  const page2 = await ctx2.newPage();
  await page2.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page2.waitForSelector("#conversation-input");
  const afterReload = await page2.evaluate(() => ({
    dir: document.documentElement.dir,
    lang: document.documentElement.lang,
  }));
  await ctx2.close();
  return { before, after, afterReload };
});

await journey("session-refresh", DESKTOP, async (page) => {
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.waitForSelector("#conversation-input");
  await page.fill("#conversation-input", "سلتي");
  await page.keyboard.press("Enter");
  await page.waitForTimeout(2500);
  const turnsBefore = await page.locator("article").count();
  await page.reload({ waitUntil: "networkidle" });
  await page.waitForSelector("#conversation-input");
  await page.waitForTimeout(600);
  const turnsAfter = await page.locator("article").count();
  return { turnsBefore, turnsAfter, sessionStillValid: !page.url().includes("/signin") };
});

await journey("backend-failure", DESKTOP, async (page, ctx) => {
  await ctx.route("**/api/console/**", (route) => route.abort("failed"));
  await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("#conversation-input", { timeout: 15000 });
  await page.fill("#conversation-input", "بدي برجر لشخصين");
  await page.keyboard.press("Enter");
  await page.waitForTimeout(2500);
  await page.screenshot({ path: `${OUT}/journey-backend-failure.png` });
  const text = await page.evaluate(
    () => [...document.querySelectorAll("article p")].slice(-1)[0]?.textContent?.trim() ?? "",
  );
  const errored = await page.locator("article p").last().evaluate((el) => el.className).catch(() => "");
  return { lastTurn: text, class: errored, url: page.url().replace(BASE, "") };
});

await journey("logout", DESKTOP, async (page) => {
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.waitForSelector("#conversation-input");
  await page.locator(".cnv-accountButton").click();
  await page.keyboard.press("Escape");
  const closedByEscape = (await page.locator('[role="menu"]').count()) === 0;
  await page.locator(".cnv-accountButton").click();
  await page.locator('[role="menuitem"]').click();
  await page.waitForURL((url) => url.pathname === "/signin", { timeout: 15000 });
  return { closedByEscape, url: page.url().replace(BASE, "") };
});

await journey("mobile-keyboard", PHONE, async (page) => {
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.waitForSelector("#conversation-input");
  await page.focus("#conversation-input");
  const focusRing = await page.evaluate(() => {
    const form = document.querySelector("#conversation-input")?.closest("form");
    if (!form) return null;
    const st = getComputedStyle(form);
    return { boxShadow: st.boxShadow.slice(0, 80), outline: st.outlineStyle };
  });
  await page.keyboard.type("مرحبا");
  await page.keyboard.press("Tab");
  const tabTarget = await page.evaluate(() => document.activeElement?.className ?? "");
  await page.screenshot({ path: `${OUT}/journey-mobile-focus.png` });
  return { focusRing, tabTarget };
});

await browser.close();
report.finishedAt = new Date().toISOString();
fs.writeFileSync(`${OUT}/report.json`, JSON.stringify(report, null, 2));

console.log(
  JSON.stringify(
    {
      views: report.views.length,
      axePages: report.axe.length,
      axeByView: report.axe
        .filter((a) => a.violations.length)
        .map((a) => ({ view: a.view, page: a.page, ids: [...new Set(a.violations.map((v) => `${v.id}:${v.impact}x${v.count}`))] })),
      consoleErrors: report.console.filter((c) => c.type !== "warning").length,
      failedRequests: report.network.length,
      journeys: report.journeys,
      metrics: report.metrics,
    },
    null,
    2,
  ),
);
