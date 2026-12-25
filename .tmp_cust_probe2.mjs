import { chromium } from 'playwright';
const browser = await chromium.launch();
const context = await browser.newContext();
const page = await context.newPage();

await page.goto('http://127.0.0.1:3102/signin', { waitUntil: 'networkidle' });
const login = await page.evaluate(async () => {
  const r = await fetch('/api/session/login', { method: 'POST', headers: { 'content-type': 'application/json' }, credentials: 'include', body: JSON.stringify({ phone: '+962790000100', password: 'TestCustomer123!' }) });
  return { status: r.status, body: await r.json() };
});
console.log('bff login:', login.status, login.body.authenticated);

await page.goto('http://127.0.0.1:3102/customer', { waitUntil: 'networkidle' });
await page.waitForTimeout(6000);
const text = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
console.log('url:', page.url());
console.log('customer login form (#customer-phone):', await page.locator('#customer-phone').count());
console.log('has "تسجيل الدخول":', text.includes('تسجيل الدخول'));
console.log('has "المطاعم المتاحة":', text.includes('المطاعم المتاحة'));
console.log('viewMenu buttons:', await page.locator('button:has-text("عرض القائمة")').count());
console.log('snippet:', text.slice(0, 300));
await browser.close();