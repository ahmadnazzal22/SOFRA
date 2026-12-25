import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ locale: 'ar-JO', baseURL: 'http://127.0.0.1:3102' });
const page = await context.newPage();
page.on('console', (m) => { if (m.type() === 'error') console.log('CONSOLE ERR:', m.text().slice(0, 300)); });

await page.goto('/signin?next=/customer');
const loginResult = await page.evaluate(async () => {
  const resp = await fetch('/api/session/login', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ phone: '+962790000100', password: 'TestCustomer123!' }), credentials: 'include' });
  const body = await resp.json();
  return { status: resp.status, body };
});
console.log('login:', loginResult.status, loginResult.body.authenticated);

const authCheck = await page.evaluate(async () => { const r = await fetch('/api/console/auth/me', { credentials: 'include' }); return r.status; });
console.log('me:', authCheck);

await page.goto('/customer');
await page.waitForTimeout(3000);
console.log('url:', page.url());
console.log('has browse:', (await page.locator('body').innerText()).includes('المطاعم المتاحة'));

await page.reload();
await page.waitForTimeout(10000);
console.log('after reload url:', page.url());
console.log('has browse after 10s:', (await page.locator('body').innerText()).includes('المطاعم المتاحة'));
console.log('login form count:', await page.locator('#customer-phone').count());
console.log('snippet:', (await page.locator('body').innerText()).slice(0, 200));
await browser.close();