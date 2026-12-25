// Isolated CSP + interface verification for the SOFRA Next.js build.
// Runs against the production server started from this copy only.
// Every backend/BFF call is intercepted with synthetic mocks; no real auth,
// no real backend, no database.
import { chromium } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";

const BASE = process.env.VERIFY_BASE ?? "http://127.0.0.1:3199";
const OUT = path.resolve("artifacts");
const SHOTS = path.join(OUT, "screenshots");
fs.mkdirSync(SHOTS, { recursive: true });

const VIEWPORTS = [
  [390, 844],
  [768, 1024],
  [1440, 900],
];
const WIDE = [1440, 900];
const NARROW = [390, 844];

const results = [];
let browser;
let shotIndex = 0;

/* ------------------------------------------------------------------ mocks */

const USER = {
  customer: { id: "u-customer", phone_e164: "+962790000001", status: "active", phone_verified_at: null, global_role: "customer", full_name: "عميل تجريبي" },
  courier: { id: "u-courier", phone_e164: "+962790000002", status: "active", phone_verified_at: null, global_role: "courier" },
  restaurant: { id: "u-restaurant", phone_e164: "+962790000003", status: "active", phone_verified_at: null, global_role: "restaurant_owner" },
  admin: { id: "u-admin", phone_e164: "+962790000004", status: "active", phone_verified_at: null, global_role: "admin" },
};

const ALL_PERMS = ["orders.read", "orders.manage", "menu.read", "menu.manage", "store.profile.read", "store.profile.manage", "staff.read", "reports.read", "store.settings.manage", "memberships.manage"];

const BRANCH = {
  id: "b1", store_id: "s1", brand_id: "br1", name: "مطعم الزيتون", address: "شارع الملك حسين، الزرقاء",
  timezone_name: "Asia/Amman", latitude: 32.07, longitude: 36.08, review_status: "approved", is_active: true,
  city: "الزرقاء", district: "الوسط", contact_label: null, is_test_data: false, test_data_retired: false,
  data_verification_status: "verified", location_source: "manual", test_service_status: "open",
  delivery_radius_m: 5000, delivery_fee: "1.500", delivery_policy_source: "zone",
};

const MENU = [{
  id: "m1", name: "قائمة الغداء", categories: [{
    id: "cat1", name: "المشاوي", items: [
      { id: "i1", name: "شاورما دجاج", description: "شاورما طازجة", image_url: null, price: "3.500", currency: "JOD", is_available: true, is_test_data: false },
      { id: "i2", name: "كباب لحم", description: null, image_url: null, price: "5.000", currency: "JOD", is_available: false, is_test_data: false },
    ],
  }],
}];

const CUSTOMER_ORDER = {
  id: "ord-1234567890", status: "delivered", payment_status: "paid", currency: "JOD", subtotal: "10.000",
  delivery_fee: "1.500", total: "11.500", delivery_fee_source: "zone", is_test_order: false,
  cancel_request_status: null, created_at: "2026-12-20T10:00:00Z", items: [], events: [],
};

const LOYALTY = {
  customer_id: "u-customer", points_balance: 120, lifetime_points: 340, expiring_soon_points: 10,
  tier: { key: "gold", name: "ذهبي" }, next_tier: null, points_to_next_tier: null, min_redeem_points: 100,
  redemption_value_per_point: "0.010", points_expiry_days: 365,
};

const DELIVERY = {
  order_id: "ord-1001", order_status: "out_for_delivery", state: "assigned",
  courier: { id: "c1", phone_e164: "+962790000002" }, assigned_at: "2026-12-20T09:00:00Z",
  accepted_at: null, picked_up_at: null, delivered_at: null, latest_location: null,
  delivery_address: "شارع الأمير محمد، الزرقاء", delivery_latitude: null, delivery_longitude: null,
  branch_latitude: null, branch_longitude: null, branch_name: "فرع الزيتون", total: "11.500",
  currency: "JOD", item_count: 2, remaining_distance_m: 1200, estimated_minutes_remaining: 8, eta_basis: null,
};

const OFFER = {
  id: "offer-1", order_id: "ord-1002", order_status: "ready", status: "published", total: "8.000",
  currency: "JOD", item_count: 2, delivery_address: "الجبل الأبيض، الزرقاء", delivery_latitude: "32.08",
  delivery_longitude: "36.09", payment_method: "cash_on_delivery", created_at: "2026-12-20T09:10:00Z",
  expires_at: "2026-12-20T09:20:00Z",
};

const WALLET = {
  balance: "12.500", currency: "JOD", limit: "100.000", release_threshold: "20.000", blocked: false,
  wallet_blocked_at: null,
  transactions: [{ kind: "cod_collection", id: "tx1", order_id: "ord-1001", direction: "collected", amount: "11.500", currency: "JOD", status: "posted", occurred_at: "2026-12-20T10:00:00Z", reference: null }],
};

const STORE = { id: "s1", name: "مطعم الزيتون", is_active: true, role_key: "owner", role_name: "المالك", branch_count: 2, permissions: ALL_PERMS };

function makeOrder(id, status) {
  return {
    id, customer_id: "cust-1", branch_id: "b1", store_id: "s1", status: status, payment_status: "paid",
    payment_method: "cash_on_delivery", customer_phone_e164: "+962790000001", customer_note: null,
    currency: "JOD", subtotal: "10.000", delivery_fee: "1.500", delivery_fee_source: "zone",
    total: "11.500", delivery_address: "شارع الأمير محمد، الزرقاء", latitude: "32.07", longitude: "36.08",
    delivery_status: null, is_test_order: false, cancel_request_by: null, cancel_request_status: null,
    cancel_request_reason: null, created_at: "2026-12-20T09:00:00Z", updated_at: "2026-12-20T09:30:00Z",
    items: [{ id: "oi1", item_id: "i1", item_name: "شاورما دجاج", item_description: null, quantity: 2, unit_price: "3.500", currency: "JOD", line_total: "7.000" }],
    events: [{ id: "ev1", actor_user_id: null, actor_type: "customer", event_type: "created", previous_status: null, new_status: status, reason: null, event_metadata: null, created_at: "2026-12-20T09:00:00Z" }],
  };
}
const ORDER_PENDING = makeOrder("o1aaaaaaaa-1111-4111-8111-111111111111", "pending");
const ORDER_DONE = makeOrder("o2bbbbbbbb-2222-4222-8222-222222222222", "delivered");

const COURIER_ROW = { id: "c1", store_id: "s1", user_id: "u-courier", display_name: "سائق تجريبي", phone_e164: "+962790000002", is_active: true, created_at: "2026-12-01T00:00:00Z" };

const TRACKING = { order_id: ORDER_PENDING.id, order_status: "pending", delivery_status: null, courier: null, location: null, location_is_stale: false, updated_at: "2026-12-20T09:30:00Z" };

const BRAND = { id: "b1", name: "مطعم الزيتون", description: "مطعم تجريبي", review_status: "approved", is_active: true };
const ADMIN_BRANCH = { id: "ab1", store_id: "s1", brand_id: "b1", name: "فرع الزرقاء", address: "شارع الملك حسين", timezone_name: "Asia/Amman", latitude: 32.07, longitude: 36.08, review_status: "approved", is_active: true };
const ADMIN_USER_PAGE = { items: [{ id: "u-admin", phone_e164: "+962790000004", status: "active", global_role: "admin", phone_verified_at: null, created_at: "2026-01-01T00:00:00Z", username: "sofra.admin", full_name: "مدير سفرة", email: "admin@example.test" }], total: 1, offset: 0, limit: 20 };
const ADMIN_ORDER_PAGE = { items: [{ id: ORDER_PENDING.id, store_id: "s1", branch_id: "b1", customer_id: "cust-1", status: "pending", total: "11.500", currency: "JOD", created_at: "2026-12-20T09:00:00Z", customer_phone: "+962790000001", branch_name: "فرع الزرقاء", store_name: "مطعم الزيتون" }], total: 1, offset: 0, limit: 20 };
const PERMISSION = { id: "p1", key: "orders.read", description: "قراءة الطلبات", is_active: true };
const RBAC_ROLE = { id: "r1", store_id: "s1", key: "owner", name: "المالك", is_active: true, permission_keys: ["orders.read"] };

function json(body, status = 200, extra = {}) {
  return { status, body: body === undefined ? "" : JSON.stringify(body), contentType: "application/json", ...extra };
}
function noContent(extra = {}) {
  return { status: 204, body: "", ...extra };
}

function responseFor(kind, url, method, overrides) {
  const p = url.pathname;
  for (const [key, value] of Object.entries(overrides)) {
    const [m, prefix] = key.split(" ");
    if (m === method && p.startsWith(prefix)) return typeof value === "function" ? value(url) : value;
  }
  if (p === "/api/console/auth/me") {
    if (kind === "anonymous") return json({ detail: "Authentication required." }, 401);
    return json(USER[kind] ?? USER.customer);
  }
  if (kind === "customer") {
    if (p === "/api/catalog/branches") return json([BRANCH]);
    if (p === `/api/catalog/branches/${BRANCH.id}/menu`) return json(MENU);
    if (p === "/api/console/orders") return json([CUSTOMER_ORDER]);
    if (p === "/api/console/loyalty/account") return json(LOYALTY);
  }
  if (kind === "courier") {
    if (p === "/api/console/courier/deliveries") return json([DELIVERY]);
    if (p === "/api/console/courier/offers") return json([OFFER]);
    if (p === "/api/console/courier/wallet") return json(WALLET);
    if (/^\/api\/console\/courier\/offers\/[^/]+\/(accept|reject)$/.test(p)) return noContent();
  }
  if (kind === "restaurant" || kind === "restaurantShell") {
    if (p === "/api/console/partner/stores") return json([STORE]);
    if (p === `/api/console/stores/${STORE.id}/orders`) return json([ORDER_PENDING, ORDER_DONE]);
    if (p === `/api/console/stores/${STORE.id}/couriers`) return json([COURIER_ROW]);
    if (/^\/api\/console\/orders\/[^/]+\/status$/.test(p)) return json(ORDER_PENDING);
    if (/^\/api\/console\/orders\/[^/]+\/delivery\/request$/.test(p)) return json({});
    if (/^\/api\/console\/orders\/[^/]+\/delivery\/assign$/.test(p)) return json({});
    if (/^\/api\/console\/orders\/[^/]+\/cancellation-decision$/.test(p)) return json(ORDER_PENDING);
    if (/^\/api\/console\/orders\/[^/]+\/tracking$/.test(p)) return json(TRACKING);
  }
  if (kind === "admin") {
    if (p === "/api/console/admin/brands") return json([BRAND]);
    if (p === `/api/console/admin/brands/${BRAND.id}/branches`) return json([ADMIN_BRANCH]);
    if (p === "/api/console/admin/users") return json(ADMIN_USER_PAGE);
    if (p === "/api/console/admin/orders") return json(ADMIN_ORDER_PAGE);
    if (p === "/api/console/admin/permissions") return json([PERMISSION]);
    if (p === `/api/console/admin/stores/${STORE.id}/roles`) return json([RBAC_ROLE]);
  }
  return json(null);
}

/* --------------------------------------------------------------- helpers */

function record(base) {
  const rec = {
    ...base,
    checks: [], csp: [], consoleCsp: [], consoleErrors: [], pageErrors: [],
    failedRequests: [], httpErrors: [], apiRequests: [], blockedExternal: [],
    screenshots: [], notes: [], cspHeader: null, documentStatus: null,
  };
  results.push(rec);
  return rec;
}

async function check(rec, name, fn) {
  try {
    const detail = await fn();
    rec.checks.push({ name, ok: true, detail: detail === undefined ? "" : String(detail) });
  } catch (error) {
    rec.checks.push({ name, ok: false, detail: String(error?.message ?? error).slice(0, 400) });
  }
}

async function shot(page, rec, label) {
  shotIndex += 1;
  const file = path.join(SHOTS, `${String(shotIndex).padStart(3, "0")}-${rec.iface}-${rec.dir}-${rec.vp}-${label}.png`);
  await page.screenshot({ path: file });
  rec.screenshots.push(path.relative(path.resolve("."), file).replaceAll("\\", "/"));
}

function attach(page, rec) {
  page.setDefaultTimeout(10_000);
  page.on("console", (msg) => {
    const text = msg.text();
    if (msg.type() === "error" || msg.type() === "warning") {
      if (/Content Security Policy|Refused to|violates the following/i.test(text)) rec.consoleCsp.push(`[${msg.type()}] ${text}`);
      else if (msg.type() === "error") rec.consoleErrors.push(text);
    }
  });
  page.on("pageerror", (error) => rec.pageErrors.push(String(error)));
  page.on("requestfailed", (request) => {
    rec.failedRequests.push(`${request.method()} ${request.url()} :: ${request.failure()?.errorText}`);
  });
  page.on("response", (response) => {
    const url = new URL(response.url());
    if (url.origin !== BASE) return;
    if (response.request().resourceType() === "document") {
      rec.documentStatus = response.status();
      rec.cspHeader = response.headers()["content-security-policy"] ?? rec.cspHeader;
    }
    if (response.status() >= 400) rec.httpErrors.push(`${response.status()} ${url.pathname}`);
  });
}

async function run({ iface, dir, vp, state, urlPath, kind, overrides = {}, action }) {
  const context = await browser.newContext({
    viewport: { width: vp[0], height: vp[1] },
    locale: dir === "ar" ? "ar-JO" : "en-US",
    timezoneId: "Asia/Amman",
    colorScheme: "light",
  });
  const rec = record({ iface, dir, vp: vp.join("x"), state, urlPath });
  let page;
  try {
    await context.addCookies([
      { name: "sofra_access", value: "synthetic-cookie", url: BASE },
      { name: "sofra_refresh", value: "synthetic-cookie", url: BASE },
    ]);
    await context.addInitScript(() => {
      window.__cspViolations = [];
      document.addEventListener("securitypolicyviolation", (event) => {
        window.__cspViolations.push({
          directive: event.violatedDirective,
          effectiveDirective: event.effectiveDirective,
          blockedURI: event.blockedURI,
          sample: event.sample,
          sourceFile: event.sourceFile,
          line: event.lineNumber,
          disposition: event.disposition,
        });
      });
    });
    await context.addInitScript(({ dir }) => {
      try { window.localStorage.setItem("sofra.locale", dir === "ar" ? "ar" : "en"); } catch { /* ignore */ }
    }, { dir });
    await context.route("**/*", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const method = request.method();
      if (url.origin === BASE) {
        if (url.pathname.startsWith("/api/")) {
          rec.apiRequests.push(`${method} ${url.pathname}${url.search}`);
          const mocked = responseFor(kind, url, method, overrides);
          if (mocked.delay) await new Promise((resolve) => setTimeout(resolve, mocked.delay));
          await route.fulfill({ status: mocked.status, contentType: mocked.contentType, body: mocked.body });
          return;
        }
        await route.continue();
        return;
      }
      rec.blockedExternal.push(`${method} ${url.origin}${url.pathname}`);
      await route.abort("blockedbyclient");
    });
    page = await context.newPage();
    attach(page, rec);
    await page.goto(BASE + urlPath, { waitUntil: "domcontentloaded", timeout: 25_000 });
    await action(page, rec);
  } catch (error) {
    rec.notes.push(`FATAL: ${String(error?.stack ?? error).slice(0, 700)}`);
  } finally {
    try { rec.csp = await page.evaluate(() => (window.__cspViolations ?? []).slice()); } catch { /* page closed */ }
    await context.close();
  }
  const passed = rec.checks.filter((c) => c.ok).length;
  console.log(
    `[${iface}/${dir}/${rec.vp}/${state}] checks ${passed}/${rec.checks.length} csp=${rec.csp.length} consoleCsp=${rec.consoleCsp.length} consoleErr=${rec.consoleErrors.length} pageErr=${rec.pageErrors.length} failedReq=${rec.failedRequests.length}`,
  );
  return rec;
}

async function dirAndTabOrder(page, expectedDir) {
  const info = await page.evaluate(() => ({ dir: document.documentElement.dir, lang: document.documentElement.lang }));
  assert.equal(info.dir, expectedDir, `document dir ${info.dir} != ${expectedDir}`);
  const xs = await page.locator('[role="tab"]').evaluateAll((els) => els.map((el) => ({ x: el.getBoundingClientRect().x, y: Math.round(el.getBoundingClientRect().y) })));
  assert.ok(xs.length >= 2, "not enough tabs");
  const firstRowY = xs[0].y;
  const row = xs.filter((t) => t.y === firstRowY).map((t) => t.x);
  const ascending = row[0] < row[row.length - 1];
  assert.equal(ascending, expectedDir === "ltr", `tab visual order (${row.join(",")}) does not match ${expectedDir}`);
  return `dir=${info.dir} lang=${info.lang} firstRowX=${row.map((x) => Math.round(x)).join(",")}`;
}

/* ------------------------------------------------------------ customer */

async function customerScenarios() {
  for (const dir of ["ar", "en"]) {
    for (const vp of VIEWPORTS) {
      await run({
        iface: "customer", dir, vp, state: "branches", urlPath: "/customer", kind: "customer",
        action: async (page, rec) => {
          await page.locator('[role="tab"]').first().waitFor();
          await check(rec, "direction + tab visual order", () => dirAndTabOrder(page, dir === "ar" ? "rtl" : "ltr"));
          await check(rec, "4 navigation tabs visible", async () => {
            const n = await page.locator('[role="tab"]:visible').count();
            assert.equal(n, 4); return n;
          });
          await check(rec, "branch card and view-menu button visible", async () => {
            const btn = page.locator("#customer-nav-branches-panel button").first();
            await btn.waitFor();
            const box = await btn.boundingBox();
            assert.ok(box && box.width > 40 && box.x >= 0 && box.x < (await page.evaluate(() => innerWidth)));
            return `button="${(await btn.innerText()).trim()}" box=${JSON.stringify(box)}`;
          });
          await check(rec, "page heading positioned inside viewport", async () => {
            const box = await page.locator("h1, h2").first().boundingBox();
            const w = await page.evaluate(() => innerWidth);
            assert.ok(box && box.x >= 0 && box.x + box.width <= w + 1, `heading box ${JSON.stringify(box)}`);
            return JSON.stringify(box);
          });
          await shot(page, rec, "branches");
        },
      });

      if (vp[0] === 768) continue;

      await run({
        iface: "customer", dir, vp, state: "menu", urlPath: "/customer", kind: "customer",
        action: async (page, rec) => {
          await page.locator("#customer-nav-branches-panel button").first().waitFor();
          await page.locator("#customer-nav-branches-panel button").first().click();
          await check(rec, "menu panel shows mocked items", async () => {
            await page.locator("#customer-nav-menu-panel").getByText("شاورما دجاج").waitFor();
            const n = await page.locator("#customer-nav-menu-panel").getByText("شاورما دجاج").count();
            return n;
          });
          await check(rec, "unavailable item has disabled add button", async () => {
            const disabled = await page.locator("#customer-nav-menu-panel button:disabled").count();
            assert.ok(disabled >= 1); return disabled;
          });
          await shot(page, rec, "menu");
        },
      });

      await run({
        iface: "customer", dir, vp, state: "orders", urlPath: "/customer", kind: "customer",
        action: async (page, rec) => {
          await page.locator('[role="tab"]').first().waitFor();
          await page.locator('[role="tab"]').nth(2).click();
          await check(rec, "orders table renders mocked order", async () => {
            const row = page.locator("#customer-nav-orders-panel table.data-table tbody tr").first();
            await row.waitFor();
            const text = await row.innerText();
            assert.match(text, /ORD-1234/);
            return text.replace(/\s+/g, " ").slice(0, 120);
          });
          await shot(page, rec, "orders");
        },
      });

      await run({
        iface: "customer", dir, vp, state: "cart-empty", urlPath: "/customer", kind: "customer",
        action: async (page, rec) => {
          await page.locator('[role="tab"]').first().waitFor();
          await page.locator('[role="tab"]').nth(1).click();
          await check(rec, "cart panel visible with empty state", async () => {
            const panel = page.locator("#customer-nav-cart-panel");
            await panel.waitFor();
            const text = (await panel.innerText()).trim();
            assert.ok(text.length > 0);
            return text.replace(/\s+/g, " ").slice(0, 120);
          });
          await shot(page, rec, "cart");
        },
      });

      await run({
        iface: "customer", dir, vp, state: "account", urlPath: "/customer", kind: "customer",
        action: async (page, rec) => {
          await page.locator('[role="tab"]').first().waitFor();
          await page.locator('[role="tab"]').nth(3).click();
          await check(rec, "account shows mocked phone and loyalty", async () => {
            const panel = page.locator("#customer-nav-account-panel");
            await panel.getByText("+962790000001").waitFor();
            const text = await panel.innerText();
            assert.match(text, /120/);
            return text.replace(/\s+/g, " ").slice(0, 140);
          });
          await shot(page, rec, "account");
        },
      });
    }

    for (const vp of [NARROW, WIDE]) {
      await run({
        iface: "customer", dir, vp, state: "loading", urlPath: "/customer", kind: "customer",
        overrides: { "GET /api/catalog/branches": json([BRANCH], 200, { delay: 1800 }) },
        action: async (page, rec) => {
          await page.locator('[role="tab"]').first().waitFor();
          await check(rec, "loading spinner visible while branches resolve", async () => {
            const spinner = page.locator("#customer-nav-branches-panel .spinner, #customer-nav-branches-panel [role=status]").first();
            await spinner.waitFor({ timeout: 1500 });
            return await spinner.getAttribute("class");
          });
          await shot(page, rec, "loading");
          await page.locator("#customer-nav-branches-panel button").first().waitFor({ timeout: 8000 });
        },
      });
    }
  }
}

/* -------------------------------------------------------------- courier */

async function courierScenarios() {
  for (const dir of ["ar", "en"]) {
    for (const vp of VIEWPORTS) {
      await run({
        iface: "courier", dir, vp, state: "deliveries", urlPath: "/courier", kind: "courier",
        action: async (page, rec) => {
          await page.locator('[role="tab"]').first().waitFor();
          await check(rec, "direction + tab visual order", () => dirAndTabOrder(page, dir === "ar" ? "rtl" : "ltr"));
          await check(rec, "deliveries table renders mocked delivery", async () => {
            const row = page.locator("#courier-nav-deliveries-panel table.data-table tbody tr").first();
            await row.waitFor();
            return (await row.innerText()).replace(/\s+/g, " ").slice(0, 120);
          });
          await shot(page, rec, "deliveries");
        },
      });
    }

    for (const vp of [NARROW, WIDE]) {
      await run({
        iface: "courier", dir, vp, state: "login-anonymous", urlPath: "/courier", kind: "anonymous",
        action: async (page, rec) => {
          await check(rec, "courier login form visible", async () => {
            await page.locator("#courier-username").waitFor();
            await page.locator("#courier-password").waitFor();
            const box = await page.locator("#courier-username").boundingBox();
            assert.ok(box && box.width > 100);
            return JSON.stringify(box);
          });
          await check(rec, "submit disabled before credentials", async () => {
            const button = page.locator("form button").first();
            await button.waitFor();
            const disabled = await button.isDisabled();
            assert.ok(disabled); return disabled;
          });
          await check(rec, "login button is a real submit control", async () => {
            const type = await page.locator("form button").first().getAttribute("type");
            assert.equal(type, "submit", `button type=${type} (default Button type is "button")`);
            return type;
          });
          await shot(page, rec, "login");
        },
      });

      await run({
        iface: "courier", dir, vp, state: "offers-toast", urlPath: "/courier", kind: "courier",
        action: async (page, rec) => {
          await page.locator('[role="tab"]').first().waitFor();
          await page.locator('[role="tab"]').nth(1).click();
          await check(rec, "offers grid visible", async () => {
            const n = await page.locator("#courier-nav-offers-panel [class*=offersGrid] > *").count();
            assert.ok(n >= 1, `offer cards=${n}`);
            return n;
          });
          const reject = page.locator("#courier-nav-offers-panel button").nth(1);
          await reject.waitFor();
          await reject.click();
          await page.waitForTimeout(400);
          await check(rec, "toast is rendered after reject action", async () => {
            // One shared ToastProvider owns the only region; it lives at the
            // courier page root rather than inside a single panel.
            assert.equal(await page.locator(".toast-region").count(), 1, "expected exactly one toast region");
            const toast = page.locator(".toast-region .toast").first();
            await toast.waitFor({ timeout: 2500 });
            const box = await toast.boundingBox();
            assert.ok(box, "toast has no box");
            return JSON.stringify(box);
          });
          await shot(page, rec, "offers");
        },
      });

      await run({
        iface: "courier", dir, vp, state: "wallet", urlPath: "/courier", kind: "courier",
        action: async (page, rec) => {
          await page.locator('[role="tab"]').first().waitFor();
          await page.locator('[role="tab"]').nth(3).click();
          await check(rec, "wallet table renders mocked transaction", async () => {
            const row = page.locator("#courier-nav-wallet-panel table.data-table tbody tr").first();
            await row.waitFor();
            return (await row.innerText()).replace(/\s+/g, " ").slice(0, 120);
          });
          await shot(page, rec, "wallet");
        },
      });

      await run({
        iface: "courier", dir, vp, state: "loading", urlPath: "/courier", kind: "courier",
        overrides: { "GET /api/console/auth/me": json(USER.courier, 200, { delay: 1500 }) },
        action: async (page, rec) => {
          await page.waitForTimeout(250);
          await check(rec, "session-check text visible while loading", async () => {
            const text = await page.locator("body").innerText();
            assert.ok(text.trim().length > 0);
            return text.replace(/\s+/g, " ").slice(0, 80);
          });
          await shot(page, rec, "loading");
        },
      });
    }
  }
}

/* ----------------------------------------------------------- restaurant */

async function restaurantScenarios() {
  for (const dir of ["ar", "en"]) {
    for (const vp of VIEWPORTS) {
      await run({
        iface: "restaurant", dir, vp, state: "dashboard", urlPath: "/restaurant", kind: "restaurant",
        action: async (page, rec) => {
          await page.locator("aside[class*=sidebar]").waitFor();
          await check(rec, "direction", async () => {
            const d = await page.evaluate(() => document.documentElement.dir);
            assert.equal(d, dir === "ar" ? "rtl" : "ltr");
            return d;
          });
          await check(rec, "sidebar on the correct side", async () => {
            const sidebar = page.locator("aside[class*=sidebar]");
            if (vp[0] >= 900) {
              const box = await sidebar.boundingBox();
              const w = await page.evaluate(() => innerWidth);
              assert.ok(box);
              if (dir === "ar") assert.ok(box.x + box.width > w - 2, `rtl sidebar x=${box.x} w=${box.width}`);
              else assert.ok(box.x < 2, `ltr sidebar x=${box.x}`);
              return `desktop ${JSON.stringify(box)}`;
            }
            const info = await sidebar.evaluate((el) => ({ mobile: el.getAttribute("data-mobile"), start: el.getAttribute("data-start"), open: el.getAttribute("data-open") }));
            assert.equal(info.mobile, "true");
            assert.equal(info.start, dir === "ar" ? "right" : "left");
            return `mobile ${JSON.stringify(info)}`;
          });
          await check(rec, "topbar is sticky at top", async () => {
            const header = page.locator("header[class*=topbar]");
            const info = await header.evaluate((el) => ({ pos: getComputedStyle(el).position, top: el.getBoundingClientRect().top }));
            assert.equal(info.pos, "sticky");
            assert.ok(Math.abs(info.top) < 2, `topbar top=${info.top}`);
            return JSON.stringify(info);
          });
          await check(rec, "6 sidebar nav buttons", async () => {
            const n = await page.locator("aside[class*=sidebar] nav button").count();
            assert.equal(n, 6); return n;
          });
          await check(rec, "4 dashboard stat cards", async () => {
            const n = await page.locator("[class*=statGrid] > *").count();
            assert.equal(n, 4); return n;
          });
          await shot(page, rec, "dashboard");
        },
      });
      if (vp[0] === 768) continue;

      await run({
        iface: "restaurant", dir, vp, state: "orders+toast", urlPath: "/restaurant", kind: "restaurant",
        action: async (page, rec) => {
          await page.locator("aside[class*=sidebar]").waitFor();
          if (vp[0] < 900) {
            await page.locator("[class*=navToggle]").click();
            await page.waitForFunction(() => document.querySelector("aside[class*=sidebar]")?.getAttribute("data-open") === "true");
            await page.waitForTimeout(400);
            await check(rec, "sidebar nav is reachable above the scrim", async () => {
              const hit = await page.evaluate(() => {
                const button = document.querySelector("aside[class*=sidebar] nav button:nth-child(4)");
                const rect = button.getBoundingClientRect();
                const top = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
                return { target: `${top?.tagName}.${String(top?.className)}` };
              });
              assert.ok(!/scrim/.test(hit.target), `nav button hit-test lands on ${hit.target}`);
              return hit.target;
            });
            await page.locator("aside[class*=sidebar] nav button").nth(3).click();
          } else {
            await page.locator("aside[class*=sidebar] nav button").nth(3).click();
          }
          await check(rec, "order filters switch to pending", async () => {
            const chips = page.locator("[class*=filterChip]");
            await chips.first().waitFor();
            const n = await chips.count();
            assert.equal(n, 4);
            await chips.nth(1).click();
            await page.locator("table.data-table tbody tr").first().waitFor();
            return await chips.nth(1).getAttribute("data-active");
          });
          await check(rec, "accept action shows toast", async () => {
            const accept = page.locator("[class*=actionsRow] button").first();
            await accept.click();
            const toast = page.locator("[class*=toastRegion] > *").first();
            await toast.waitFor({ timeout: 4000 });
            const box = await toast.boundingBox();
            assert.ok(box);
            return JSON.stringify(box);
          });
          await shot(page, rec, "orders-toast");
        },
      });
    }

    for (const vp of [NARROW, WIDE]) {
      await run({
        iface: "restaurant", dir, vp, state: "loading", urlPath: "/restaurant", kind: "restaurant",
        overrides: { "GET /api/console/auth/me": json(USER.restaurant, 200, { delay: 1500 }) },
        action: async (page, rec) => {
          await page.waitForTimeout(250);
          await check(rec, "loading spinner visible", async () => {
            const spinner = page.locator(".spinner").first();
            await spinner.waitFor({ timeout: 1500 });
            return await spinner.getAttribute("class");
          });
          await shot(page, rec, "loading");
        },
      });
    }

    await run({
      iface: "restaurant", dir, vp: NARROW, state: "sidebar-scrim", urlPath: "/restaurant", kind: "restaurant",
      action: async (page, rec) => {
        const toggle = page.locator("[class*=navToggle]");
        await toggle.waitFor();
        await toggle.click();
        await check(rec, "sidebar opens and scrim covers viewport", async () => {
          const open = await page.locator("aside[class*=sidebar]").getAttribute("data-open");
          assert.equal(open, "true");
          const scrim = page.locator("[class*=scrim]");
          await scrim.waitFor();
          const box = await scrim.boundingBox();
          const vpBox = await page.evaluate(() => ({ w: innerWidth, h: innerHeight }));
          assert.ok(box && box.width >= vpBox.w - 1 && box.height >= vpBox.h - 1, JSON.stringify({ box, vpBox }));
          return JSON.stringify(box);
        });
        await check(rec, "sidebar transform transition present", async () => {
          const transition = await page.locator("aside[class*=sidebar]").evaluate((el) => getComputedStyle(el).transition);
          assert.match(transition, /transform/); return transition;
        });
        await check(rec, "background scroll is locked while nav open", async () => {
          const locked = await page.evaluate(() => document.body.classList.contains("sofra-scroll-locked-fixed"));
          assert.equal(locked, true, "body is missing the fixed scroll-lock class");
          await page.evaluate(() => window.scrollTo(0, 600));
          await page.waitForTimeout(150);
          const y = await page.evaluate(() => window.scrollY);
          const overflow = await page.evaluate(() => ({ body: getComputedStyle(document.body).overflow, html: getComputedStyle(document.documentElement).overflow }));
          assert.equal(y, 0, `page scrolled to ${y} behind scrim; overflow=${JSON.stringify(overflow)}`);
          return `scrollY=${y} overflow=${JSON.stringify(overflow)}`;
        });
        await shot(page, rec, "sidebar-open");
        const scrimBox = await page.locator("[class*=scrim]").boundingBox();
        await page.locator("[class*=scrim]").click({ position: { x: dir === "ar" ? 5 : scrimBox.width - 5, y: 5 } });
        await check(rec, "scrim closes sidebar", async () => {
          await page.waitForFunction(() => document.querySelector("aside[class*=sidebar]")?.getAttribute("data-open") === "false");
          return "closed";
        });
        await shot(page, rec, "sidebar-closed");
        await check(rec, "scroll lock is restored after close", async () => {
          const locked = await page.evaluate(() => document.body.classList.contains("sofra-scroll-locked-fixed"));
          assert.equal(locked, false, "body still carries the scroll-lock class");
          await page.evaluate(() => window.scrollTo(0, 600));
          await page.waitForTimeout(150);
          const y = await page.evaluate(() => window.scrollY);
          assert.ok(y > 0, `page did not scroll after unlock (y=${y})`);
          await page.evaluate(() => window.scrollTo(0, 0));
          return `scrollY=${y}`;
        });
        await page.locator("[class*=navToggle]").click();
        await page.waitForFunction(() => document.querySelector("aside[class*=sidebar]")?.getAttribute("data-open") === "true");
        await page.keyboard.press("Escape");
        await check(rec, "Escape closes sidebar and restores scroll", async () => {
          await page.waitForFunction(() => document.querySelector("aside[class*=sidebar]")?.getAttribute("data-open") === "false");
          const locked = await page.evaluate(() => document.body.classList.contains("sofra-scroll-locked-fixed"));
          assert.equal(locked, false, "body still carries the scroll-lock class after Escape");
          const inlineStyle = await page.evaluate(() => document.body.getAttribute("style"));
          assert.equal(inlineStyle, null, `body has an inline style: ${inlineStyle}`);
          return "closed";
        });
      },
    });
  }

  // Partner shell (/restaurant/manage/orders): sidebar, sticky topbar, modals.
  for (const vp of [NARROW, WIDE]) {
    await run({
      iface: "restaurant-management", dir: "ar", vp, state: "orders+modal", urlPath: "/restaurant/manage/orders", kind: "restaurantShell",
      action: async (page, rec) => {
        await page.locator("aside.sidebar").waitFor();
        await check(rec, "topbar sticky", async () => {
          const info = await page.locator("header.topbar").evaluate((el) => ({ pos: getComputedStyle(el).position, top: el.getBoundingClientRect().top }));
          assert.equal(info.pos, "sticky"); return JSON.stringify(info);
        });
        await check(rec, "filter tabs render", async () => {
          const n = await page.locator('[role="tab"]').count();
          assert.equal(n, 3); return n;
        });
        await check(rec, "order cards render from mocks", async () => {
          await page.locator(".card").first().waitFor();
          const n = await page.locator(".card").count();
          assert.ok(n >= 1); return n;
        });
        await check(rec, "details modal opens with overlay", async () => {
          const buttons = page.locator(".card").first().locator("button");
          await buttons.last().click();
          const dialog = page.locator('[role="dialog"]');
          await dialog.waitFor();
          const box = await dialog.boundingBox();
          assert.ok(box && box.width > 100);
          return JSON.stringify(box);
        });
        await check(rec, "background scroll locked while modal open", async () => {
          await page.evaluate(() => window.scrollTo(0, 600));
          await page.waitForTimeout(150);
          const y = await page.evaluate(() => window.scrollY);
          const overflow = await page.evaluate(() => getComputedStyle(document.body).overflow);
          assert.equal(y, 0, `page scrolled to ${y} with modal open; body overflow=${overflow}`);
          return `scrollY=${y} bodyOverflow=${overflow}`;
        });
        await shot(page, rec, "details-modal");
        await page.keyboard.press("Escape");
        await check(rec, "Escape closes modal", async () => {
          await page.locator('[role="dialog"]').waitFor({ state: "hidden" });
          return "closed";
        });
        await check(rec, "reject modal shows textarea", async () => {
          await page.locator("button.btn-danger").first().click();
          await page.locator('[role="dialog"] textarea#reject-reason').waitFor();
          return "textarea visible";
        });
        await shot(page, rec, "reject-modal");
        await page.locator('[role="dialog"] button').filter({ hasText: /إلغاء|Cancel/ }).first().click();
        if (vp[0] === 390) {
          await check(rec, "mobile sidebar toggle + scrim", async () => {
            const toggle = page.locator("button.sidebar-toggle");
            await toggle.click();
            await page.waitForFunction(() => document.querySelector(".shell")?.getAttribute("data-nav-open") === "true");
            const scrim = await page.locator(".sidebar-scrim").evaluate((el) => ({ display: getComputedStyle(el).display, position: getComputedStyle(el).position }));
            assert.equal(scrim.display, "block");
            return JSON.stringify(scrim);
          });
          await shot(page, rec, "sidebar-open");
          await page.locator(".sidebar-scrim").click({ position: { x: 5, y: 5 } });
        }
      },
    });
  }
}

/* ---------------------------------------------------------------- admin */

async function adminScenarios() {
  for (const vp of VIEWPORTS) {
    await run({
      iface: "admin", dir: "rtl", vp, state: "console", urlPath: "/admin/manage", kind: "admin",
      action: async (page, rec) => {
        await page.locator("aside[class*=sidebar]").waitFor();
        await check(rec, "console is RTL (hard-coded)", async () => {
          const d = await page.locator("main").first().getAttribute("dir");
          assert.equal(d, "rtl"); return d;
        });
        await check(rec, "sidebar nav items visible", async () => {
          const n = await page.locator("aside[class*=sidebar] button[class*=navItem]").count();
          assert.ok(n >= 9); return n;
        });
        await check(rec, "topbar position", async () => {
          const info = await page.locator("header[class*=topbar]").evaluate((el) => ({ pos: getComputedStyle(el).position, top: el.getBoundingClientRect().top }));
          return JSON.stringify(info);
        });
        await check(rec, "brands bootstrap loaded through BFF", async () => {
          await page.getByText("مطعم الزيتون").first().waitFor();
          assert.ok(rec.apiRequests.some((r) => r.includes("/admin/brands")));
          return rec.apiRequests.filter((r) => r.includes("/admin/brands")).join(" | ");
        });
        await shot(page, rec, "console");
        if (vp[0] === 390) {
          const info = await page.locator("aside[class*=sidebar]").evaluate((el) => {
            const s = getComputedStyle(el);
            return { position: s.position, display: s.display, width: s.width, height: s.height, overflowX: s.overflowX };
          });
          rec.notes.push(`390 sidebar computed: ${JSON.stringify(info)}`);
        }
      },
    });
  }

  for (const vp of [NARROW, WIDE]) {
    await run({
      iface: "admin", dir: "rtl", vp, state: "users-filter", urlPath: "/admin/manage", kind: "admin",
      action: async (page, rec) => {
        await page.locator("aside[class*=sidebar]").waitFor();
        await page.locator("aside[class*=sidebar] button[class*=navItem]").nth(4).click();
        await check(rec, "users section search submits a filtered request", async () => {
          const input = page.locator("input[name=search]").first();
          await input.waitFor();
          await input.fill("ali");
          await input.press("Enter");
          await page.waitForFunction(() => true);
          for (let i = 0; i < 40; i++) {
            if (rec.apiRequests.some((r) => r.includes("/admin/users?") && r.includes("search=ali"))) break;
            await page.waitForTimeout(100);
          }
          const hit = rec.apiRequests.filter((r) => r.includes("/admin/users?"));
          assert.ok(hit.some((r) => r.includes("search=ali")), hit.join(" | "));
          return hit.join(" | ");
        });
        await check(rec, "users list renders mocked user", async () => {
          await page.getByText("sofra.admin").first().waitFor();
          return "sofra.admin visible";
        });
        await shot(page, rec, "users");
        await page.locator("aside[class*=sidebar] button[class*=navItem]").nth(5).click();
        await check(rec, "orders section renders filters", async () => {
          await page.locator("input[name=search]").first().waitFor();
          const selects = await page.locator("select").count();
          assert.ok(selects >= 2); return selects;
        });
        await shot(page, rec, "orders");
      },
    });

    await run({
      iface: "admin", dir: "rtl", vp, state: "error-banner", urlPath: "/admin/manage", kind: "admin",
      overrides: { "GET /api/console/admin/users": json({ detail: "Simulated failure." }, 500) },
      action: async (page, rec) => {
        await page.locator("aside[class*=sidebar]").waitFor();
        await page.locator("aside[class*=sidebar] button[class*=navItem]").nth(4).click();
        await check(rec, "error banner shown when BFF fails", async () => {
          const banner = page.locator("[class*=errorBanner]").first();
          await banner.waitFor();
          const box = await banner.boundingBox();
          assert.ok(box && box.width > 100);
          return (await banner.innerText()).replace(/\s+/g, " ").slice(0, 120);
        });
        await shot(page, rec, "error-banner");
      },
    });

    await run({
      iface: "admin", dir: "rtl", vp, state: "loading", urlPath: "/admin/manage", kind: "admin",
      overrides: { "GET /api/console/auth/me": (url) => json(USER.admin, 200, { delay: 1500 }) },
      action: async (page, rec) => {
        await page.waitForTimeout(250);
        await check(rec, "loading screen visible", async () => {
          const el = page.locator("[class*=loadingScreen]");
          await el.waitFor({ timeout: 1500 });
          return await el.innerText();
        });
        await shot(page, rec, "loading");
      },
    });
  }
}

/* -------------------------------------------------------- error documents */

async function errorScenarios() {
  for (const vp of [NARROW, WIDE]) {
    for (const [state, urlPath] of [["not-found", "/this-route-does-not-exist"], ["global-error", "/_global-error"]]) {
      await run({
        iface: "error-page", dir: "rtl", vp, state, urlPath, kind: "error",
        action: async (page, rec) => {
          await page.locator("h1").first().waitFor();
          const dom = await page.evaluate(() => {
            const styled = document.querySelector("[style]");
            const h1 = document.querySelector("h1");
            const style = document.querySelector("style");
            return {
              bodyMargin: getComputedStyle(document.body).margin,
              h1BorderRight: h1 ? getComputedStyle(h1).borderRightWidth : null,
              h1BorderLeft: h1 ? getComputedStyle(h1).borderLeftWidth : null,
              firstStyledDisplay: styled ? getComputedStyle(styled).display : null,
              firstStyledHeight: styled ? getComputedStyle(styled).height : null,
              innerHeight: window.innerHeight,
              errorVar: getComputedStyle(document.documentElement).getPropertyValue("--next-error-bg").trim(),
              styleElements: document.querySelectorAll("style").length,
              styleAttributes: document.querySelectorAll("[style]").length,
            };
          });
          rec.dom = dom;
          await check(rec, "inline <style> of the error document is applied", async () => {
            if (state === "not-found") {
              assert.equal(dom.h1BorderRight, "1px", `h1 border-right=${dom.h1BorderRight} (0px means the <style> was blocked)`);
              return `h1BorderRight=${dom.h1BorderRight}`;
            }
            assert.ok(dom.errorVar.length > 0, `--next-error-bg is unset (${dom.errorVar})`);
            return `errorVar=${dom.errorVar}`;
          });
          await check(rec, "inline style attributes of the error document are applied", async () => {
            assert.equal(dom.firstStyledDisplay, "flex", `display=${dom.firstStyledDisplay} (block means style attribute blocked)`);
            return `display=${dom.firstStyledDisplay} height=${dom.firstStyledHeight}`;
          });
          await check(rec, "no CSP violations on this document", async () => {
            assert.equal(rec.csp.length, 0, JSON.stringify(rec.csp.map((v) => v.effectiveDirective ?? v.directive)));
            return "0";
          });
          await shot(page, rec, state);
        },
      });
    }
  }
}

/* ------------------------------------------------------------------ main */

browser = await chromium.launch({ headless: true });
try {
  await customerScenarios();
  await courierScenarios();
  await restaurantScenarios();
  await adminScenarios();
  await errorScenarios();
} finally {
  await browser.close();
}

fs.writeFileSync(path.join(OUT, "report.json"), JSON.stringify({ base: BASE, generatedAt: new Date().toISOString(), results }, null, 2));

const byIface = {};
for (const rec of results) {
  const s = (byIface[rec.iface] ??= { states: 0, checks: 0, passed: 0, csp: 0, consoleCsp: 0, consoleErrors: 0, failedRequests: 0, screenshots: 0 });
  s.states += 1;
  s.checks += rec.checks.length;
  s.passed += rec.checks.filter((c) => c.ok).length;
  s.csp += rec.csp.length;
  s.consoleCsp += rec.consoleCsp.length;
  s.consoleErrors += rec.consoleErrors.length;
  s.failedRequests += rec.failedRequests.length;
  s.screenshots += rec.screenshots.length;
}
const lines = [
  "# Isolated CSP verification report",
  ``,
  `Base: ${BASE}`,
  `Generated: ${new Date().toISOString()}`,
  ``,
  "## Summary by interface",
  ``,
  "| interface | states | checks passed | CSP violations | console CSP | console errors | failed requests | screenshots |",
  "| --- | --- | --- | --- | --- | --- | --- | --- |",
  ...Object.entries(byIface).map(([k, s]) => `| ${k} | ${s.states} | ${s.passed}/${s.checks} | ${s.csp} | ${s.consoleCsp} | ${s.consoleErrors} | ${s.failedRequests} | ${s.screenshots} |`),
  ``,
  "## Failing checks",
  ``,
];
const failures = results.flatMap((r) => r.checks.filter((c) => !c.ok).map((c) => ({ r, c })));
if (failures.length === 0) lines.push("None.");
for (const { r, c } of failures) lines.push(`- **${r.iface}/${r.dir}/${r.vp}/${r.state}** :: ${c.name} :: ${c.detail}`);
lines.push(``, "## CSP violations", ``);
const violations = results.flatMap((r) => [...r.csp.map((v) => ({ r, v, src: "event" })), ...r.consoleCsp.map((text) => ({ r, v: { text }, src: "console" }))]);
if (violations.length === 0) lines.push("None.");
for (const { r, v, src } of violations) {
  lines.push(`- ${r.iface}/${r.dir}/${r.vp}/${r.state} [${src}] ${v.effectiveDirective ?? v.directive ?? ""} blocked=${v.blockedURI ?? ""} sample=${(v.sample ?? v.text ?? "").toString().replace(/\s+/g, " ").slice(0, 220)}`);
}
lines.push(``, "## Notes", ``);
for (const r of results) for (const n of r.notes) lines.push(`- ${r.iface}/${r.dir}/${r.vp}/${r.state}: ${n}`);
lines.push(``, "## Screenshot index", ``);
for (const r of results) for (const s of r.screenshots) lines.push(`- ${r.iface}/${r.dir}/${r.vp}/${r.state}: \`${s}\``);
fs.writeFileSync(path.join(OUT, "report.md"), lines.join("\n") + "\n", "utf8");
console.log(`\nSaved ${results.length} state records. See artifacts/report.md and artifacts/report.json`);
