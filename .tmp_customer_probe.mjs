import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const page = await browser.newPage();
const bad = [];
page.on('response', r => { if (r.status() === 401 || r.status() === 403) bad.push(`${r.status()} ${r.url()}`); });
page.on('pageerror', e => bad.push('[pageerror] ' + e.message.slice(0, 200)));

await page.goto('http://127.0.0.1:3102/signin', { waitUntil: 'networkidle' });
const login = await page.evaluate(async () => {
  const r = await fetch('/api/session/login', { method: 'POST', headers: { 'content-type': 'application/json' }, credentials: 'include', body: JSON.stringify({ phone: '+962790000100', password: 'TestCustomer123!' }) });
  return { status: r.status, body: await r.json() };
});
console.log('login:', login.status, login.body.authenticated);

for (const path of ['/customer', '/']) {
  await page.goto('http://127.0.0.1:3102' + path, { waitUntil: 'networkidle' });
  await page.waitForTimeout(4000);
  const text = (await page.locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 400);
  const hasSignin = (await page.locator('body').innerText()).includes('تسجيل الدخول');
  const hasComposer = await page.locator('textarea[id="conversation-input"]').count();
  console.log(`\n=== ${path} === url=${page.url()} signinText=${hasSignin} composer=${hasComposer}`);
  console.log('text:', text);
}
console.log('\n=== 401/403/pageerrors ===');
bad.forEach(b => console.log(b));
if (bad.length === 0) console.log('none');
await browser.close();