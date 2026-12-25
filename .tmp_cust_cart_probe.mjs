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

await page.locator('button:has-text("عرض القائمة")').first().click();
await page.waitForTimeout(3000);
const add = page.locator('button:has-text("إضافة إلى السلة")').first();
console.log('add count:', await add.count());
await add.click();
await page.waitForTimeout(2000);

const cartTab = page.locator('text=/السلة|سلة/');
console.log('cart tab count:', await cartTab.count());
if (await cartTab.count() > 0) {
  await cartTab.first().click();
  await page.waitForTimeout(2500);
}
const text = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
console.log('url:', page.url());
console.log('snippet:', text.slice(0, 1200));
console.log('has "إتمام الطلب":', text.includes('إتمام الطلب'));
console.log('has "طلباتك":', text.includes('طلباتك'));
console.log('has "طلباتي":', text.includes('طلباتي'));
await browser.close();