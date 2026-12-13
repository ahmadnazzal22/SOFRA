import { expect, test } from "@playwright/test";

/**
 * Regression coverage for the 18 ZAP passive header alerts.
 *
 * Uses the APIRequestContext (no browser, no credentials, no backend): the five
 * routes are readable unauthenticated and the admin pages are static shells
 * until hydration. Run against any Next server via SOFRA_BASE_URL.
 */
const PROTECTED_PATHS = [
  "/",
  "/signin",
  "/manage",
  "/manage/finance",
  "/manage/pricing",
];

for (const path of PROTECTED_PATHS) {
  test(`security headers are present on ${path}`, async ({ request }) => {
    // Keep the unauthenticated '/': it is a 307, which ZAP flagged as missing
    // Content-Type (plugin 10019). Other paths have no redirect in this context.
    const response = await request.get(path, { maxRedirects: 0 });
    const headers = response.headers();

    expect(headers["content-type"]).toBeTruthy();
    expect(headers["content-security-policy"]).toContain("default-src 'self'");
    expect(headers["content-security-policy"]).toContain(
      "frame-ancestors 'none'",
    );
    // Hash-based CSP (experimental SRI): no inline escape hatch in production.
    expect(headers["content-security-policy"]).not.toContain("'unsafe-inline'");
    expect(headers["x-frame-options"]).toBe("DENY");
    expect(headers["x-content-type-options"]).toBe("nosniff");
    expect(headers["referrer-policy"]).toBe("strict-origin-when-cross-origin");
    // The documented policy allows the customer journey's own origin to use the
    // microphone (voice dictation) and geolocation (delivery location); only
    // the camera stays disabled everywhere (next.config.ts).
    expect(headers["permissions-policy"]).toContain("camera=()");
    expect(headers["permissions-policy"]).toContain("microphone=(self)");
    expect(headers["permissions-policy"]).toContain("geolocation=(self)");
    expect(headers["x-powered-by"]).toBeUndefined();
  });
}

test("unauthenticated '/' redirect carries an explicit plain-text Content-Type", async ({
  request,
}) => {
  const response = await request.get("/", { maxRedirects: 0 });
  expect(response.status()).toBe(307);
  expect(response.headers()["content-type"]).toMatch(/^text\/plain/);
});

test("browser navigation keeps strict CSP headers without violations", async ({
  page,
}) => {
  const cspViolations: string[] = [];
  page.on("console", (message) => {
    const text = message.text();
    if (
      message.type() === "error" &&
      /(?:Content Security Policy|Refused to (?:load|execute|apply))/i.test(text)
    ) {
      cspViolations.push(text);
    }
  });

  for (const path of ["/signin", "/manage", "/manage/finance", "/manage/pricing"]) {
    const response = await page.goto(path);
    expect(response, `missing browser response for ${path}`).not.toBeNull();
    const headers = response!.headers();
    expect(headers["content-security-policy"]).not.toContain("'unsafe-inline'");
    expect(headers["x-frame-options"]).toBe("DENY");
    expect(headers["x-content-type-options"]).toBe("nosniff");
  }

  expect(cspViolations).toEqual([]);
});
