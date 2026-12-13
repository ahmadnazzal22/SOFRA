// Deterministic HTML -> PDF bridge used only by the Arabic finance renderer.
// Reads one JSON document from stdin and writes PDF bytes to stdout.
const { chromium } = require('playwright');

let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (chunk) => {
  input += chunk;
});
process.stdin.on('end', async () => {
  let browser;
  try {
    const payload = JSON.parse(input);
    if (!payload.html) {
      throw new Error('Missing HTML payload.');
    }
    browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] });
    const page = await browser.newPage();
    await page.emulateMedia({ media: 'print' });
    await page.setContent(payload.html, { waitUntil: 'load', timeout: 60000 });
    await page.evaluate(() => document.fonts.ready);
    const pdf = await page.pdf({
      format: 'A4',
      printBackground: true,
      preferCSSPageSize: true,
      margin: { top: '0', right: '0', bottom: '0', left: '0' },
    });
    process.stdout.write(pdf);
  } catch (error) {
    process.stderr.write(String((error && error.stack) || error));
    process.exitCode = 1;
  } finally {
    if (browser) {
      await browser.close();
    }
  }
});
