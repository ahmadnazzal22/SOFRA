import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ baseURL: 'http://127.0.0.1:3102', locale: 'ar-JO' });
const page = await context.newPage();

await page.goto('/signin?next=/customer');
await page.evaluate(async () => {
  await fetch('/api/session/login', { method: 'POST', headers: { 'content-type': 'application/json' }, credentials: 'include', body: JSON.stringify({ phone: '+962790000100', password: 'TestCustomer123!' }) });
});
await page.goto('/customer');
await page.waitForTimeout(2500);

const buttons = page.locator('button:has-text("عرض القائمة")');
console.log('branch buttons:', await buttons.count());
await buttons.first().click();
await page.waitForTimeout(5000);
console.log('url:', page.url());
console.log('back button:', await page.locator('button:has-text("العودة")').count());
console.log('add buttons:', await page.locator('button:has-text("إضافة للسلة")').count());
console.log('body snippet:', (await page.locator('body').innerText()).slice(0, 800));
await browser.close();