import { chromium } from 'playwright';
const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ baseURL: 'http://127.0.0.1:3102', locale: 'ar-JO' });
const page = await context.newPage();

await page.goto('/admin/manage', { waitUntil: 'networkidle' });
await page.waitForTimeout(3000);

// List all input elements
const inputs = await page.locator('input').all();
console.log('Total inputs:', inputs.length);
for (const input of inputs) {
  const name = await input.getAttribute('name');
  const type = await input.getAttribute('type');
  const inputmode = await input.getAttribute('inputmode');
  const autocomplete = await input.getAttribute('autocomplete');
  const placeholder = await input.getAttribute('placeholder');
  console.log(`input: name=${name}, type=${type}, inputmode=${inputmode}, autocomplete=${autocomplete}, placeholder=${placeholder}`);
}

// List all buttons
const buttons = await page.locator('button').all();
console.log('\nTotal buttons:', buttons.length);
for (const button of buttons) {
  const text = await button.textContent();
  const type = await button.getAttribute('type');
  console.log(`button: text="${text}", type=${type}`);
}

console.log('\nBody text:', (await page.locator('body').innerText()).slice(0, 800));
await browser.close();