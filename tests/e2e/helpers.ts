import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

/**
 * Shared helpers for the frontend regression suite.
 *
 * Credentials come from the environment so tests never ship a default
 * password or silently target an assumed account.
 */
export const TEST_PHONE = process.env.SOFRA_TEST_PHONE!;
export const TEST_PASSWORD = process.env.SOFRA_TEST_PASSWORD!;

export function testCredentials(): { phone: string; password: string } {
  test.skip(
    !TEST_PHONE || !TEST_PASSWORD,
    "Set SOFRA_TEST_PHONE and SOFRA_TEST_PASSWORD for authenticated browser tests.",
  );
  return { phone: TEST_PHONE!, password: TEST_PASSWORD! };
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
  const languageButton = page.getByRole("button", { name: /English|العربية/ });
  await expect(languageButton).toBeVisible();

  // A seeded locale is applied on hydration: wait until the switch label and
  // <html lang> agree before clicking, otherwise the label can change between
  // reading it and performing the click.
  await expect
    .poll(async () => {
      const lang = (await page.locator("html").getAttribute("lang")) ?? "ar";
      const label = (await languageButton.textContent())?.trim();
      return label === (lang === "ar" ? "English" : "العربية");
    })
    .toBe(true);

  const initialLocale = (await page.locator("html").getAttribute("lang")) ?? "ar";
  const targetLocale = initialLocale === "ar" ? "en" : "ar";
  await languageButton.click();
  await expect(page.locator("html")).toHaveAttribute("lang", targetLocale);

  await languageButton.click();
  await expect(page.locator("html")).toHaveAttribute("lang", initialLocale);
}

export async function signIn(page: Page, options: { locale?: Locale } = {}) {
  const credentials = testCredentials();
  if (options.locale) await seedLocale(page, options.locale);
  await page.goto("/signin");
  await waitForHydration(page);
  await page.locator('input[autocomplete="tel"]').fill(credentials.phone);
  await page.locator('input[type="password"]').fill(credentials.password);
  await page.locator('form button[type="submit"]').click();
  await page.waitForURL((url) => url.pathname !== "/signin", { timeout: 25_000 });
  // The bot lives on /chat. The root page is the customer home page.
  if (!/\/chat\/?$/.test(new URL(page.url()).pathname)) {
    await page.goto("/chat");
  }
  await page.locator("#conversation-input").waitFor({ state: "visible" });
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
  expect(violations, `${label}: axe-core violations`).toEqual([]);
}
