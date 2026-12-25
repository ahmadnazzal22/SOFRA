import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ baseURL: 'http://127.0.0.1:3102', locale: 'ar-JO' });
const page = await context.newPage();
page.on('response', async (r) => {
  if (r.url().includes('/api/session/login')) {
    console.log('LOGIN RESP:', r.status(), r.url());
    try { console.log('LOGIN BODY:', await r.text()); } catch {}
  }
  if (r.url().includes('/admin/login')) {
    console.log('ADMIN LOGIN RESP:', r.status(), r.url());
    try { console.log('ADMIN LOGIN BODY:', await r.text()); } catch {}
  }
});

await page.goto('/admin/manage', { waitUntil: 'networkidle' });
await page.waitForTimeout(3000);

// Fill and submit
const usernameInput = page.locator('input[name="username"]');
const passwordInput = page.locator('input[name="password"]');
console.log('username input count:', await usernameInput.count());
console.log('password input count:', await passwordInput.count());

if ((await usernameInput.count()) > 0) {
  await usernameInput.fill('962790000101');
  await passwordInput.fill('TestAdminPass12345!');
  await page.locator('form button[type="submit"]').click();
  await page.waitForTimeout(5000);
  console.log('url after submit:', page.url());
  console.log('body after submit:', (await page.locator('body').innerText()).slice(0, 500));
  
  // Check for MFA challenge
  const mfaInput = page.locator('input[inputmode="numeric"], input[pattern="[0-9]{6}"]');
  console.log('MFA input count after submit:', await mfaInput.count());
}
await browser.close();