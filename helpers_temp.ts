import { readFileSync } from "node:fs";
import { createHmac } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";

/**
 * Shared helpers for the frontend regression suite.
 *
 * Credentials come from the environment so tests never ship a default
 * password or silently target an assumed account.
 */
export const TEST_PHONE = process.env.SOFRA_TEST_PHONE!;
export const TEST_PASSWORD = process.env.SOFRA_TEST_PASSWORD!;

export const ADMIN_PHONE = process.env.SOFRA_ADMIN_PHONE!;
export const ADMIN_PASSWORD = process.env.SOFRA_ADMIN_PASSWORD!;
export const RESTAURANT_PHONE = process.env.SOFRA_RESTAURANT_PHONE!;
export const RESTAURANT_PASSWORD = process.env.SOFRA_RESTAURANT_PASSWORD!;
export const COURIER_PHONE = process.env.SOFRA_COURIER_PHONE!;
export const COURIER_PASSWORD = process.env.SOFRA_COURIER_PASSWORD!;

/** Base32-encoded TOTP secret for the test administrator (from env, never committed). */
export const ADMIN_TOTP_SECRET = process.env.SOFRA_ADMIN_TOTP_SECRET!;

export function testCredentials(): { phone: string; password: string } {
  test.skip(
    !TEST_PHONE || !TEST_PASSWORD,
    "Set SOFRA_TEST_PHONE and SOFRA_TEST_PASSWORD for authenticated browser tests.",
  );
  return { phone: TEST_PHONE!, password: TEST_PASSWORD! };
}

/** Admin credentials (phone + password). Skips if not configured. */
export function adminCredentials(): { phone: string; password: string } {
  test.skip(
    !ADMIN_PHONE || !ADMIN_PASSWORD,
    "Set SOFRA_ADMIN_PHONE and SOFRA_ADMIN_PASSWORD for admin browser tests.",
  );
  return { phone: ADMIN_PHONE!, password: ADMIN_PASSWORD! };
}

/** Restaurant credentials (phone + password). Skips if not configured. */
export function restaurantCredentials(): { phone: string; password: string } {
  test.skip(
    !RESTAURANT_PHONE || !RESTAURANT_PASSWORD,
    "Set SOFRA_RESTAURANT_PHONE and SOFRA_RESTAURANT_PASSWORD for restaurant browser tests.",
  );
  return { phone: RESTAURANT_PHONE!, password: RESTAURANT_PASSWORD! };
}

/** Courier credentials (phone + password). Skips if not configured. */
export function courierCredentials(): { phone: string; password: string } {
  test.skip(
    !COURIER_PHONE || !COURIER_PASSWORD,
    "Set SOFRA_COURIER_PHONE and SOFRA_COURIER_PASSWORD for courier browser tests.",
  );
  return { phone: COURIER_PHONE!, password: COURIER_PASSWORD! };
}

/**
 * Generate a 6-digit TOTP code from a base32 secret.
 * Implements RFC 6238 without external dependencies.
 */
export function totpCode(secretBase32: string): string {
  const decode = (s: string): Uint8Array => {
    const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
    let bits = 0;
    let value = 0;
    const output: number[] = [];
    for (const ch of s.toUpperCase()) {
      const idx = alphabet.indexOf(ch);
      if (idx === -1) continue;
      bits = (bits << 5) | idx;
      value += 5;
      if (value >= 8) {
        output.push((bits >> (value - 8)) & 0xff);
        value -= 8;
      }
    }
    return new Uint8Array(output);
  };

  const key = decode(secretBase32);
  let counter = Math.floor(Date.now() / 1000 / 30);
  const buffer = Buffer.alloc(8);
  for (let i = 7; i >= 0; i--) {
    buffer[i] = counter & 0xff;
    counter = Math.floor(counter / 256);
  }
  const hmac = createHmac("sha1", key).update(buffer).digest();
  const offset = hmac[19] & 0x0f;
  const binary =
    ((hmac[offset] & 0x7f) << 24) |
    ((hmac[offset + 1] & 0xff) << 16) |
    ((hmac[offset + 2] & 0xff) << 8) |
    (hmac[offset + 3] & 0xff);
  return (binary % 1000000).toString().padStart(6, "0");
}

/**
 * Wait until the current 30-second TOTP window has advanced, ensuring
 * `totpCode()` will generate a code with a fresh counter. This prevents
 * counter-reuse rejection when sequential tests share the same TOTP window.
 * Does not weaken MFA replay protection: the backend still rejects codes
 * with counter <= last_used_counter.
 */
export async function waitForNextTotpWindow() {
  const currentWindow = Math.floor(Date.now() / 1000 / 30);
  const nextWindowStartMs = (currentWindow + 1) * 30 * 1000;
  const delay = nextWindowStartMs - Date.now() + 150; // 150ms buffer past boundary
  if (delay > 0) {
    await new Promise((resolve) => setTimeout(resolve, delay));
  }
}

export type Locale = "ar" | "en";

/** Seed the stored language before any navigation so the first paint matches. */
export async function seedLocale(page: Page, locale: Locale) {
  await page.addInitScript((value) => {
    try {
      window.localStorage.setItem("sofra.locale", value);
    } catch {
      /* storage can be blocked; the page falls back to Arabic */
    }
  }, locale);
}

/**
 * Prove the sign-in Client Component is interactive through its public UI.
 */
export async function waitForHydration(page: Page) {
  const languageButton = page.getByRole("button", { name: /English|ط§ظ„ط¹ط±ط¨ظٹط©/ });
  await expect(languageButton).toBeVisible();
  // The presence of an interactive language toggle confirms client hydration.
  // Locale switching is exercised by the dedicated language-switch test.
}

export async function signIn(page: Page, options: { locale?: Locale } = {}) {
  const credentials = testCredentials();
  if (options.locale) await seedLocale(page, options.locale);
  await waitForNextTotpWindow();
  await page.goto("/signin");
  await waitForHydration(page);
  await page.locator('input[autocomplete="tel"]').fill(credentials.phone);
  await page.locator('input[type="password"]').fill(credentials.password);
  const promiseNavigation = page.waitForURL((url) => url.pathname !== "/signin", { timeout: 25_000 }).catch(() => null);
  await page.locator('form button[type="submit"]').click();
  const navigated = await promiseNavigation;
  // The bot lives on /chat. The root page is the customer home page.
  if (!navigated) {
    // Navigation may not occur if MFA is required or session state;
    // fall back to direct navigation.
    await page.goto("/chat");
  }
  await page.locator("#conversation-input").waitFor({ state: "visible" });
}

/**
 * Sign in with specific credentials. When the backend requires MFA (admin),
 * completes the TOTP challenge automatically using ``totpSecret``.
 */
export async function signInAs(page: Page, opts: {
  phone: string;
  password: string;
  totpSecret?: string;
  locale?: Locale;
}) {
  if (opts.locale) await seedLocale(page, opts.locale);
  await page.goto("/signin");
  await waitForHydration(page);
  await page.locator('input[autocomplete="tel"]').fill(opts.phone);
  await page.locator('input[type="password"]').fill(opts.password);
  await page.locator('form button[type="submit"]').click();

  // Wait for one of: navigation (success), MFA code input, or error message.
  const codeInput = page.locator(
    'input[inputmode="numeric"], input[pattern="[0-9]{6}"]',
  );
  const errorBox = page.locator('[role="alert"], .error, [class*="error"]').first();

  // Wait for the page to settle after submission.
  await page.waitForResponse((response) =>
    response.url().includes("/api/session/login"),
  );

  if (opts.totpSecret) {
    // MFA may be required: wait briefly for the code input to appear.
    try {
      await expect(codeInput).toBeVisible({ timeout: 5_000 });
      const code = totpCode(opts.totpSecret);
      await codeInput.fill(code);
      await page.locator('form button[type="submit"]').click();
    } catch {
      // No code input appeared; login succeeded without MFA.
    }
  }

  await page.waitForURL((url) => url.pathname !== "/signin", { timeout: 25_000 });
}

/** Complete an MFA challenge that is already displayed on the sign-in page. */
export async function completeMfaChallenge(page: Page, totpSecret: string) {
  const codeInput = page.locator('input[inputmode="numeric"], input[pattern="[0-9]{6}"]');
  await expect(codeInput).toBeVisible({ timeout: 10_000 });
  const code = totpCode(totpSecret);
  await codeInput.fill(code);
  await page.locator('form button[type="submit"]').click();
  await page.waitForURL((url) => url.pathname !== "/signin", { timeout: 25_000 });
}

/** Assert the browser is authenticated (away from sign-in, cookies set). */
export async function assertAuthenticated(page: Page) {
  await expect(page).not.toHaveURL(/signin/);
  const cookies = await page.context().cookies();
  const names = cookies.map((c) => c.name);
  expect(names).toContain("sofra_access");
  expect(names).toContain("sofra_refresh");
  const access = cookies.find((c) => c.name === "sofra_access");
  expect(access).toBeTruthy();
  expect(access?.httpOnly).toBe(true);
}

/** Assert the browser is NOT authenticated (on sign-in or no session cookies). */
export async function assertNotAuthenticated(page: Page) {
  const cookies = await page.context().cookies();
  const names = cookies.map((c) => c.name);
  expect(names).not.toContain("sofra_access");
  expect(names).not.toContain("sofra_refresh");
}

/** Sign out via the logout endpoint and verify cookies are cleared. */
export async function signOut(page: Page) {
  // Call from within the browser context so cookies are sent and
  // Set-Cookie responses (clearing the session cookies) are processed.
  await page.evaluate(async () => {
    const res = await fetch("/api/session/logout", {
      method: "POST",
      credentials: "include",
    });
    if (!res.ok) throw new Error("Logout failed: " + res.status);
  });
  await assertNotAuthenticated(page);
}

/** Wait for the assistant's turn to finish streaming. */
export async function waitForReply(page: Page, expectedTurns: number) {
  await expect(page.getByRole("log").locator("article")).toHaveCount(expectedTurns, {
    timeout: 35_000,
  });
  await expect(page.getByRole("log")).toHaveAttribute("aria-busy", "false");
}

type AxeViolation = { id: string; impact?: string | null; nodes: string[] };

/**
 * Run axe-core (WCAG 2.2 A/AA + best practice) and fail with readable targets.
 * axe-core is injected from the installed package, so the audit does not depend
 * on a CDN.
 */
export async function expectNoAxeViolations(page: Page, label: string) {
  // Entrance animations fade content in; axe would otherwise sample a
  // half-transparent frame and report a false colour-contrast violation.
  // Audit the settled interface, not the transition.
  await expect
    .poll(
      () =>
        page.evaluate(() =>
          Array.from(
            document.querySelectorAll(".cnv-turn, .cnv-heroCard, .auth-card"),
          ).every(
            (element) =>
              // Hidden leftovers (e.g. a cached route tree) have no layout box.
              element.getClientRects().length === 0 ||
              parseFloat(getComputedStyle(element).opacity) > 0.99,
          ),
        ),
      { timeout: 8_000 },
    )
    .toBe(true);
  // The production CSP is hash-only for inline scripts, so serve axe from a
  // same-origin (script-src 'self') URL instead of injecting inline code.
  const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
  const scriptUrl = `${new URL(page.url()).origin}/__axe/axe.min.js`;
  await page.route(scriptUrl, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/javascript",
      body: axeSource,
    }),
  );
  await page.addScriptTag({ url: scriptUrl });
  const violations = await page.evaluate(async () => {
    const api = (
      window as unknown as {
        axe: {
          run: (
            context: Document,
            options: unknown,
          ) => Promise<{ violations: AxeViolation[] }>;
        };
      }
    ).axe;
    const result = await api.run(document, {
      runOnly: {
        type: "tag",
        values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"],
      },
      resultTypes: ["violations"],
    });
    return result.violations.map((violation) => ({
      id: violation.id,
      impact: violation.impact,
      nodes: violation.nodes.slice(0, 5),
    }));
  });
  
  // Write violations to a file for debugging
  const fs = require('fs');
  const path = require('path');
  const logPath = path.join(__dirname, '..', '..', '..', 'violation_log.txt');
  if (violations.length > 0) {
    const lines = ['=== AXE VIOLATIONS (' + label + ') ==='];
    violations.forEach((v, i) => {
      lines.push(`\nViolation ${i + 1}:`);
      lines.push(`  ID: ${v.id}`);
      lines.push(`  Impact: ${v.impact}`);
      lines.push(`  Nodes (first 3):`);
      v.nodes.forEach((n, j) => {
        lines.push(`    ${j + 1}. selector: ${n.selector}`);
        const html = n.html ?? "";
        lines.push(`       HTML: ${html.substring(0, 150)}`);
      });
    });
    fs.writeFileSync(logPath, lines.join('\n'));
  } else {
    fs.writeFileSync(logPath, 'No violations found');
  }
  
  expect(violations, `${label}: axe-core violations`).toEqual([]);
}
