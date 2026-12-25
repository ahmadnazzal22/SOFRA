import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const page = await browser.newPage();
const errs = [];
page.on('console', m => { if (m.type() === 'error') errs.push(m.text().slice(0, 160)); });
await page.goto('http://127.0.0.1:3102/customer', { waitUntil: 'networkidle' });
console.log('url', page.url());
console.log('customer phone input count:', await page.locator('#customer-phone').count());
if (await page.locator('#customer-phone').count()) {
  await page.fill('#customer-phone', '+962790000100');
  await page.fill('#customer-password', 'TestCustomer123!');
  await page.locator('form button[type="submit"]').first().click();
  await page.waitForTimeout(5000);
}
const text = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
console.log('after login hasSignin:', text.includes('تسجيل الدخول'));
console.log('viewMenu buttons:', await page.locator('button:has-text("عرض القائمة")').count());
console.log('text snippet:', text.slice(0, 300));
console.log('console errors:', errs.length, errs.slice(0, 3));
await browser.close();