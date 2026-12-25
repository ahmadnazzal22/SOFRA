import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ baseURL: 'http://127.0.0.1:3102', locale: 'ar-JO' });
const page = await context.newPage();
page.on('console', (m) => { if (m.type() === 'error') console.log('CONSOLE ERR:', m.text().slice(0, 300)); });

await page.goto('/admin/manage', { waitUntil: 'networkidle' });
await page.waitForTimeout(3000);
console.log('url:', page.url());
console.log('title:', await page.title());
console.log('username inputs:', await page.locator('input[name="username"]').count());
console.log('tel inputs:', await page.locator('input[inputmode="tel"]').count());
console.log('password inputs:', await page.locator('input[type="password"]').count());
console.log('body text:', (await page.locator('body').innerText()).slice(0, 500));
await browser.close();