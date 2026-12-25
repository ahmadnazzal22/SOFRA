import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ baseURL: 'http://127.0.0.1:3102', locale: 'ar-JO' });
const page = await context.newPage();
page.on('console', (m) => { if (m.type() === 'error') console.log('CONSOLE ERR:', m.text().slice(0, 300)); });

await page.addInitScript(() => {
  localStorage.setItem('sofra.delivery-location', JSON.stringify({ latitude: 32.06, longitude: 36.1, label: 'عمان' }));
});
await page.goto('/signin?next=/customer');
await page.evaluate(async () => {
  await fetch('/api/session/login', { method: 'POST', headers: { 'content-type': 'application/json' }, credentials: 'include', body: JSON.stringify({ phone: '+962790000100', password: 'TestCustomer123!' }) });
});
await page.goto('/customer');
await page.waitForTimeout(2500);

await page.locator('button:has-text("عرض القائمة")').first().click();
await page.waitForTimeout(3000);
await page.locator('button:has-text("إضافة إلى السلة")').first().click();
await page.waitForTimeout(2000);
console.log('on cart:', (await page.locator('body').innerText()).includes('المجموع الفرعي'));

await page.locator('input[id="customer-delivery-address"]').fill('عمان، الأردن');
console.log('checkout btn:', await page.locator('button:has-text("إتمام الطلب")').count());
await page.locator('button:has-text("إتمام الطلب")').click();
await page.waitForTimeout(6000);
const text = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
console.log('url:', page.url());
console.log('snippet:', text.slice(0, 1500));
console.log('has orders title طلباتك:', text.includes('طلباتك'));
console.log('has orders title طلباتي:', text.includes('طلباتي'));
console.log('has success تم:', text.includes('تم'));
await browser.close();