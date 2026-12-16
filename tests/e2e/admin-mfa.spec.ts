import { createHmac } from "node:crypto";
import { expect, test } from "@playwright/test";

/**
 * Administrative MFA through the real browser flow: /manage sign-in ->
 * challenge screen -> TOTP code -> console. It runs only when the dedicated
 * test admin's credentials and TOTP seed are supplied, so the default suite is
 * unaffected and no secret is stored in the repository.
 *
 * /manage sign-in is username-based; the username input keeps the legacy
 * `name="phone"` attribute. Supply it via SOFRA_ADMIN_USERNAME
 * (SOFRA_ADMIN_PHONE is accepted as a legacy fallback).
 */
const USERNAME = process.env.SOFRA_ADMIN_USERNAME ?? process.env.SOFRA_ADMIN_PHONE;
const PASSWORD = process.env.SOFRA_ADMIN_PASSWORD;
const SECRET = process.env.SOFRA_MFA_SECRET;

function totp(secret: string): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const clean = secret.replace(/=+$/, "").toUpperCase();
  let bits = "";
  for (const char of clean) {
    const index = alphabet.indexOf(char);
    if (index < 0) throw new Error("invalid TOTP secret");
    bits += index.toString(2).padStart(5, "0");
  }
  const bytes = Buffer.alloc(Math.floor(bits.length / 8));
  for (let i = 0; i < bytes.length; i += 1) {
    bytes[i] = parseInt(bits.slice(i * 8, i * 8 + 8), 2);
  }
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 1000 / 30)));
  const digest = createHmac("sha1", bytes).update(counter).digest();
  const offset = digest[digest.length - 1] & 0x0f;
  const value =
    ((digest[offset] & 0x7f) << 24) |
    (digest[offset + 1] << 16) |
    (digest[offset + 2] << 8) |
    digest[offset + 3];
  return String(value % 1_000_000).padStart(6, "0");
}

test.describe("admin mfa", () => {
  test.skip(!USERNAME || !PASSWORD || !SECRET, "admin MFA credentials not provided");

  test("sign-in requires TOTP and reaches the console", async ({ page }) => {
    test.setTimeout(90_000);
    await page.goto("/manage");
    await page.locator('input[name="phone"]').fill(USERNAME!);
    await page.locator('input[name="password"]').fill(PASSWORD!);
    await page.locator('form button[type="submit"]').click();

    const code = page.locator('input[name="code"]');
    await expect(code).toBeVisible({ timeout: 20_000 });
    // TOTP codes are single-use per 30 s step. Wait for a fresh step so the
    // code this test generates was not already consumed by another client.
    const stepMs = 30_000;
    const wait = stepMs - (Date.now() % stepMs) + 500;
    await page.waitForTimeout(wait);
    await code.fill(totp(SECRET!));
    await code.press("Enter");

    // The console shell replaces the sign-in card after a valid session.
    await expect(page.locator('input[name="phone"]')).toHaveCount(0, { timeout: 30_000 });
    // The console only renders its real admin data after the MFA session is
    // accepted, so this proves the session reached the protected console.
    await expect(page.getByRole("heading", { name: "علاماتك التجارية" })).toBeVisible({
      timeout: 30_000,
    });
    await expect(page.getByText(/علامة/).first()).toBeVisible();
  });
});
