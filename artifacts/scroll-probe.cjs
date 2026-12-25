const { chromium } = require("@playwright/test");
(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await page.setContent("<div style='height:3000px'>tall</div>");
  const cases = {
    none: "",
    bodyHidden: "body{overflow:hidden}",
    htmlHidden: "html{overflow:hidden}",
    bothHidden: "html,body{overflow:hidden}",
    bodyFixed: "body{position:fixed;inset:0;overflow:hidden}",
    htmlHeightHidden: "html{height:100%;overflow:hidden}body{height:100%;overflow:hidden}",
  };
  for (const [name, css] of Object.entries(cases)) {
    await page.setContent("<style>" + css + "</style><div style='height:3000px'>tall</div>");
    const result = await page.evaluate(() => { window.scrollTo(0, 600); return { y: window.scrollY, se: document.scrollingElement?.tagName }; });
    console.log(name, JSON.stringify(result));
  }
  // wheel attempt with body hidden
  await page.setContent("<style>body{overflow:hidden}</style><div style='height:3000px'>tall</div>");
  await page.mouse.move(100, 400);
  await page.mouse.wheel(0, 600);
  await page.waitForTimeout(200);
  console.log("wheel-bodyHidden", await page.evaluate(() => window.scrollY));
  await browser.close();
})();
