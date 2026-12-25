import { randomBytes } from "node:crypto";
import { delimiter, join } from "node:path";

import { defineConfig, devices } from "@playwright/test";

/**
 * Browser end-to-end configuration.
 *
 * Everything is pointed at a disposable environment: the API reads the
 * `sofra_e2e` database (seeded by `backend/scripts/seed_e2e_environment.py`)
 * and the dashboard is served on its own port, so no test can reach
 * `sofra_dev` or a developer's running stack.
 *
 * Start the suite with `npm run test:e2e`; Playwright starts both servers
 * itself unless they are already running.
 */

const API_URL = process.env.E2E_API_URL ?? "http://127.0.0.1:8010";
const APP_URL = process.env.E2E_APP_URL ?? "http://localhost:3100";

// Defaults are repo-local so the suite works on any checkout; both can be
// overridden for a machine that keeps its virtualenv elsewhere.
const BACKEND_DIR = process.env.E2E_BACKEND_DIR ?? join(process.cwd(), "backend");
const PYTHON =
  process.env.E2E_PYTHON ??
  join(
    BACKEND_DIR,
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
  );

/**
 * Ephemeral signing secrets for the disposable E2E API. They are generated per
 * run and never written anywhere: production secrets are supplied by the
 * deployment environment, and no test may reuse one.
 */
const E2E_SECRETS = {
  AUTH_JWT_SIGNING_SECRET:
    process.env.E2E_JWT_SECRET ?? randomBytes(32).toString("hex"),
  AUTH_OTP_HMAC_SECRET: process.env.E2E_OTP_SECRET ?? randomBytes(32).toString("hex"),
  // Required by AuthSettings; the API answers 503 without it, which used to be
  // masked by a machine-specific backend checkout that predated this setting.
  AUTH_MFA_ENCRYPTION_KEY:
    process.env.E2E_MFA_KEY ?? randomBytes(32).toString("base64url"),
};

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./e2e/artifacts/results",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [
    ["list"],
    ["html", { outputFolder: "e2e/artifacts/report", open: "never" }],
    ["json", { outputFile: "e2e/artifacts/results.json" }],
  ],
  use: {
    baseURL: APP_URL,
    viewport: { width: 1440, height: 900 },
    locale: "ar-JO",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium-desktop",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 900 },
      },
    },
  ],
  webServer: [
    {
      command: `"${PYTHON}" -m uvicorn app.main:app --host 127.0.0.1 --port 8010`,
      cwd: BACKEND_DIR,
      url: `${API_URL}/health`,
      reuseExistingServer: true,
      timeout: 180_000,
      env: {
        // `psycopg` is the driver backend/uv.lock installs; pg8000 is not a
        // dependency, so a plain checkout can start this server.
        DATABASE_URL:
          process.env.E2E_DATABASE_URL ??
          "postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_e2e",
        CORS_ALLOWED_ORIGINS: `${APP_URL},http://127.0.0.1:3100`,
        ...E2E_SECRETS,
        PYTHONPATH: [BACKEND_DIR, join(BACKEND_DIR, ".testdeps")].join(
          delimiter,
        ),
        PYTHONIOENCODING: "utf-8",
      },
    },
    {
      command: "npx next dev -p 3100",
      url: APP_URL,
      reuseExistingServer: true,
      timeout: 300_000,
      env: { NEXT_PUBLIC_SOFRA_API_URL: API_URL },
    },
  ],
});
