/**
 * Capture axe-core violations from the conversation page
 * Run with: node --input-type=module capture_violations.js
 */

import { chromium } from 'playwright';

(async () => {
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({
    viewport: { width: 1280, height: 800 },
    ignoreHTTPSErrors: true,
  });
  const page = await context.newPage();
  
  // Enable console logging
  const violations = [];
  
  page.on('console', msg => {
    if (msg.type() === 'error') {
      console.log(`Console [${msg.text()}]`);
    }
  });
  
  // Route axe-core to local path
  const axeSource = await page.evaluate(() => {
    // This won't work directly; we need to route
    return null;
  });
  
  // Navigate and sign in
  await page.goto('http://127.0.0.1:3101/signin');
  await page.locator('input[autocomplete="tel"]').fill('+962790000001');
  await page.locator('input[type="password"]').fill('UgC4MndnL9LdGcJaBfbnwmxW');
  await page.locator('form button[type="submit"]').click();
  await page.waitForURL(url => url.pathname !== '/signin', { timeout: 25000 });
  
  // Go to conversation
  await page.goto('http://127.0.0.1:3101/');
  await page.waitForLoadState('networkidle');
  
  // Route axe-core
  const axePath = require.resolve('axe-core/axe.min.js');
  const axeModule = await page.route(`/*`, route => route.continue());
  
  // Actually, let's use the helper from the test
  await page.addScriptTag({ path: require.resolve('axe-core/axe.min.js') });
  
  // Run axe
  const result = await page.evaluate(() => {
    const api = window.axe;
    if (!api) return { violations: [] };
    return api.run(document, {
      runOnly: {
        type: 'tag',
        values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'],
      },
      resultTypes: ['violations'],
    });
  });
  
  console.log(JSON.stringify(result, null, 2));
  
  await browser.close();
})();