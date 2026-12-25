import { chromium } from 'playwright';
const browser = await chromium.launch();
const context = await browser.newContext();
const page = await context.newPage();
page.on('console', (m) => { if (m.type() === 'error') console.log('CONSOLE ERR:', m.text().slice(0, 200)); });

await page.goto('http://127.0.0.1:3102/signin', { waitUntil: 'networkidle' });
const login = await page.evaluate(async () => {
  const r = await fetch('/api/session/login', { method: 'POST', headers: { 'content-type': 'application/json' }, credentials: 'include', body: JSON.stringify({ phone: '+962790000100', password: 'TestCustomer123!' }) });
  return { status: r.status, body: await r.json() };
});
console.log('bff login:', login.status, login.body.authenticated);

await page.goto('http://127.0.0.1:3102/customer', { waitUntil: 'networkidle' });
await page.waitForTimeout(3000);
let text = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
console.log('before reload has browse:', text.includes('المطاعم المتاحة'));
console.log('before reload login form:', await page.locator('#customer-phone').count());

await page.reload({ waitUntil: 'networkidle' });
await page.waitForTimeout(5000);
text = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
console.log('after reload url:', page.url());
console.log('after reload has browse:', text.includes('المطاعم المتاحة'));
console.log('after reload login form:', await page.locator('#customer-phone').count());
console.log('after reload snippet:', text.slice(0, 300));
await browser.close();