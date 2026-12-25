import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });

async function attempt(name, setup) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await setup(page, context);
  await page.goto('http://127.0.0.1:3102/customer', { waitUntil: 'networkidle' });
  await page.waitForTimeout(4000);
  const text = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
  const viewMenu = await page.locator('button:has-text("عرض القائمة")').count();
  const signinForm = await page.locator('#customer-phone').count();
  console.log(`\n=== ${name} ===`);
  console.log('url:', page.url());
  console.log('viewMenu buttons:', viewMenu, '| customer login form (#customer-phone):', signinForm);
  console.log('snippet:', text.slice(0, 180));
  await context.close();
}

// A: localStorage only via 8002 /auth/login
await attempt('localStorage-only (8002 login)', async (page, context) => {
  const r = await context.request.post('http://127.0.0.1:8002/auth/login', {
    data: { phone: '+962790000100', password: 'TestCustomer123!' },
  });
  const t = await r.json();
  await page.goto('http://127.0.0.1:3102/signin');
  await page.evaluate((t) => {
    localStorage.setItem('sofra.partner.access', t.access_token);
    localStorage.setItem('sofra.partner.refresh', t.refresh_token);
    localStorage.setItem('sofra.partner.session', t.session_id);
  }, t);
});

// C: BFF cookie + localStorage
await attempt('cookie+localStorage', async (page, context) => {
  const lr = await context.request.post('http://127.0.0.1:3102/api/session/login', {
    data: { phone: '+962790000100', password: 'TestCustomer123!' },
  });
  console.log('bff login ok:', lr.ok());
  const r = await context.request.post('http://127.0.0.1:8002/auth/login', {
    data: { phone: '+962790000100', password: 'TestCustomer123!' },
  });
  const t = await r.json();
  await page.goto('http://127.0.0.1:3102/signin');
  await page.evaluate((t) => {
    localStorage.setItem('sofra.partner.access', t.access_token);
    localStorage.setItem('sofra.partner.refresh', t.refresh_token);
    localStorage.setItem('sofra.partner.session', t.session_id);
  }, t);
});

await browser.close();