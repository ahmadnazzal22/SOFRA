import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext();
const page = await context.newPage();

// BFF cookie via browser fetch (context.request to /api/session/login returns non-ok)
await page.goto('http://127.0.0.1:3102/signin', { waitUntil: 'networkidle' });
const login = await page.evaluate(async () => {
  const r = await fetch('/api/session/login', { method: 'POST', headers: { 'content-type': 'application/json' }, credentials: 'include', body: JSON.stringify({ phone: '+962790000100', password: 'TestCustomer123!' }) });
  return { status: r.status, body: await r.json() };
});
console.log('bff login:', login.status, login.body.authenticated);

// localStorage tokens for the customer page's AuthProvider (partner backend)
const tr = await context.request.post('http://127.0.0.1:8002/auth/login', {
  data: { phone: '+962790000100', password: 'TestCustomer123!' },
});
const t = await tr.json();
console.log('8002 login ok:', tr.ok());
await page.goto('http://127.0.0.1:3102/signin');
await page.evaluate((t) => {
  localStorage.setItem('sofra.partner.access', t.access_token);
  localStorage.setItem('sofra.partner.refresh', t.refresh_token);
  localStorage.setItem('sofra.partner.session', t.session_id);
}, t);

await page.goto('http://127.0.0.1:3102/customer', { waitUntil: 'networkidle' });
await page.waitForTimeout(5000);
const text = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
console.log('url:', page.url());
console.log('viewMenu buttons:', await page.locator('button:has-text("عرض القائمة")').count());
console.log('customer login form (#customer-phone):', await page.locator('#customer-phone').count());
console.log('has "تسجيل الدخول":', text.includes('تسجيل الدخول'));
console.log('snippet:', text.slice(0, 250));
await browser.close();