import { chromium } from 'playwright';
import crypto from 'crypto';

const totpSecret = 'BR7I765YJEKOWI3THSXRLJIOLTF6VMDZ';

// Generate TOTP code in Node
const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
let bits = 0, value = 0, output = [];
for (const ch of totpSecret.toUpperCase()) {
  const idx = alphabet.indexOf(ch);
  if (idx === -1) continue;
  bits = (bits << 5) | idx;
  value += 5;
  if (value >= 8) {
    output.push((bits >> (value - 8)) & 0xff);
    value -= 8;
  }
}
const key = Buffer.from(output);
let counter = Math.floor(Date.now() / 1000 / 30);
const buffer = Buffer.alloc(8);
for (let i = 7; i >= 0; i--) {
  buffer[i] = counter & 0xff;
  counter = Math.floor(counter / 256);
}
const hmac = crypto.createHmac('sha1', key).update(buffer).digest();
const offset = hmac[19] & 0x0f;
const binary = ((hmac[offset] & 0x7f) << 24) |
  ((hmac[offset + 1] & 0xff) << 16) |
  ((hmac[offset + 2] & 0xff) << 8) |
  (hmac[offset + 3] & 0xff);
const totpCode = (binary % 1000000).toString().padStart(6, '0');
console.log('Generated TOTP:', totpCode);

const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ baseURL: 'http://127.0.0.1:3102', locale: 'ar-JO' });
const page = await context.newPage();
page.on('response', async (r) => {
  if (r.url().includes('/api/session/login')) {
    console.log('LOGIN RESP:', r.status(), await r.text());
  }
  if (r.url().includes('/api/session/mfa')) {
    console.log('MFA RESP:', r.status(), await r.text());
  }
});

await page.goto('/admin/manage', { waitUntil: 'networkidle' });
await page.waitForTimeout(2000);

await page.locator('input[name="username"]').fill('962790000101');
await page.locator('input[name="password"]').fill('TestAdminPass12345!');
await page.locator('form button[type="submit"]').click();
await page.waitForResponse((r) => r.url().includes('/api/session/login'));
await page.waitForTimeout(2000);

const mfaInput = page.locator('input[inputmode="numeric"], input[pattern="[0-9]{6}"]');
console.log('MFA input count:', await mfaInput.count());

if ((await mfaInput.count()) > 0) {
  await mfaInput.fill(totpCode);
  await page.locator('form button[type="submit"]').click();
  await page.waitForTimeout(5000);
  console.log('url after MFA:', page.url());
  console.log('logout button count:', await page.locator('button:has-text("تسجيل الخروج")').count());
  console.log('body text:', (await page.locator('body').innerText()).slice(0, 500));
}
await browser.close();