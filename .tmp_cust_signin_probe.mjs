import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ baseURL: 'http://127.0.0.1:3102', locale: 'ar-JO' });
const page = await context.newPage();

await page.goto('/customer');
await page.waitForTimeout(3000);
console.log('unauth /customer url:', page.url());

await page.goto('/signin?next=/customer');
await page.waitForTimeout(1500);
console.log('signin url:', page.url());
console.log('phone inputs:', await page.locator('input[inputmode="tel"]').count());
console.log('password inputs:', await page.locator('input[type="password"]').count());

await page.locator('input[inputmode="tel"]').fill('+962790000100');
await page.locator('input[type="password"]').fill('TestCustomer123!');
await page.click('button:has-text("دخول إلى سُفرة")');
await page.waitForTimeout(8000);
console.log('after login url:', page.url());
console.log('login form count:', await page.locator('#customer-phone').count());
console.log('body snippet:', (await page.locator('body').innerText()).slice(0, 300));
await browser.close();