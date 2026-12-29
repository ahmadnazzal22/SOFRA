import { defineConfig } from "@playwright/test";

/**
 * SOFRA frontend regression suite.
 *
 * Runs against a real Next server (production build by default) using the
 * locally installed Chrome, so no browser download is needed. The suite is
 * deliberately read-only: it signs in, searches the published catalog and
 * exercises UI behaviour, but never confirms or cancels an order.
 *
 *   npm run test:e2e
 *   SOFRA_E2E_PORT=3101 npm run test:e2e
 *   SOFRA_BASE_URL=http://127.0.0.1:3000 npm run test:e2e
 *
 * By default Playwright starts its own production server on a dedicated port so
 * a stale process on 3000 can never masquerade as the build under test. Set
 * SOFRA_BASE_URL only when intentionally targeting an already-running server.
 */
const port = Number(process.env.SOFRA_E2E_PORT ?? 3101);
const baseURL = process.env.SOFRA_BASE_URL ?? `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  // The sign-in flow rotates refresh tokens, so specs run one at a time and
  // each test signs in with its own context.
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL,
    channel: "chromium",
    colorScheme: "light",
    locale: "ar-JO",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: process.env.SOFRA_BASE_URL
    ? undefined
    : {
        command: `npm run start -- --port ${port}`,
        url: baseURL,
        reuseExistingServer: false,
        timeout: 120_000,
      },
});
