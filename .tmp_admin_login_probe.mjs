import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ baseURL: 'http://127.0.0.1:3102', locale: 'ar-JO' });
const page = await context.newPage();
page.on('console', (m) => { if (m.type() === 'error') console.log('CONSOLE ERR:', m.text().slice(0, 300)); });
page.on('response', async (r) => {
  if (r.url().includes('/api/session/login')) {
    console.log('LOGIN RESP:', r.status(), await r.text());
  }
  if (r.url().includes('/api/session/mfa')) {
    console.log('MFA RESP:', r.status(), await r.text());
  }
});

await page.goto('/admin/manage', { waitUntil: 'networkidle' });
await page.waitForTimeout(5000);
console.log('url:', page.url());
console.log('title:', await page.title());
console.log('tel inputs:', await page.locator('input[inputmode="tel"]').count());
console.log('password inputs:', await page.locator('input[type="password"]').count());
console.log('body text:', (await page.locator('body').innerText()).slice(0, 500));

// Try to fill and submit
if ((await page.locator('input[inputmode="tel"]').count()) > 0) {
  await page.locator('input[inputmode="tel"]').fill('+962790000101');
  await page.locator('input[type="password"]').fill('TestAdminPass12345!');
  await page.locator('form button[type="submit"]').click();
  await page.waitForTimeout(5000);
  console.log('after submit url:', page.url());
  console.log('after submit body:', (await page.locator('body').innerText()).slice(0, 500));
}
await browser.close();