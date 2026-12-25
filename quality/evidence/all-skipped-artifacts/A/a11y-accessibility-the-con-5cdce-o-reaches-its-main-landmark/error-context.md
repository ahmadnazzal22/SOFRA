# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: a11y.spec.ts >> accessibility >> the conversation skip link also reaches its main landmark
- Location: tests\e2e\a11y.spec.ts:45:3

# Error details

```
Error: expect(locator).toBeFocused() failed

Locator:  locator('main#main')
Expected: focused
Received: inactive
Timeout:  10000ms

Call log:
  - Expect "toBeFocused" locator('main#main') with timeout 10000ms
  - waiting for locator('main#main')
    23 × locator resolved to <main id="main" tabindex="-1" class="app-main">…</main>
       - unexpected value "inactive"

```

```yaml
- main:
  - heading "سُفرة — محادثة الطلب" [level=1]
  - link "سُفرة SOFRA":
    - /url: /
  - button "حدّد موقعك"
  - button "السلة"
  - button "English — تغيير اللغة إلى الإنجليزية": English
  - text: "+9627930560305"
  - 'button "الحساب: +9627930560305"'
  - complementary "محادثة سُفرة"
  - log "محادثة سُفرة"
  - button "تشغيل الرد الصوتي التلقائي"
  - button "بدء الإدخال الصوتي"
  - text: اكتب طلبك
  - textbox "اكتب طلبك":
    - /placeholder: "مثال: بدي شي دافي لشخصين بأقل من 5"
  - button "إرسال" [disabled]
  - paragraph: سُفرة تبحث في قوائم الفروع المنشورة · الأسعار نهائية على الخادم وقت التأكيد
  - dialog "أهلاً بك في سُفرة"
```

# Test source

```ts
  1  | import { expect, test } from "@playwright/test";
  2  | import { expectNoAxeViolations, signIn } from "./helpers";
  3  | 
  4  | test.describe("accessibility", () => {
  5  |   test("sign-in has no axe-core violations in Arabic and English", async ({ page }) => {
  6  |     await page.goto("/signin");
  7  |     await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  8  |     await expectNoAxeViolations(page, "sign-in AR");
  9  | 
  10 |     await page.getByRole("button", { name: /English/ }).click();
  11 |     await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  12 |     await expectNoAxeViolations(page, "sign-in EN");
  13 |   });
  14 | 
  15 |   test("conversation has no axe-core violations in Arabic and English", async ({ page }) => {
  16 |     await signIn(page);
  17 |     await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  18 |     await expectNoAxeViolations(page, "conversation AR");
  19 | 
  20 |     await page.getByRole("button", { name: /English/ }).click();
  21 |     await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  22 |     await expectNoAxeViolations(page, "conversation EN");
  23 |   });
  24 | 
  25 |   test("skip link is the first tab stop and moves focus to main", async ({ page }) => {
  26 |     await page.goto("/signin");
  27 |     await page.keyboard.press("Tab");
  28 | 
  29 |     const skip = page.getByRole("link", { name: /تخطَّ إلى المحتوى/ });
  30 |     await expect(skip).toBeFocused();
  31 |     await expect(skip).toHaveAttribute("href", "#main");
  32 | 
  33 |     // Focusing it must pull it into the viewport (it sits off-screen otherwise).
  34 |     // The reveal is transitioned, so poll until the animated position settles.
  35 |     await expect
  36 |       .poll(async () => (await skip.boundingBox())?.y ?? -1)
  37 |       .toBeGreaterThanOrEqual(0);
  38 |     expect((await skip.boundingBox())?.y ?? 999).toBeLessThan(80);
  39 | 
  40 |     await page.keyboard.press("Enter");
  41 |     await expect(page).toHaveURL(/#main$/);
  42 |     await expect(page.locator("main#main")).toBeFocused();
  43 |   });
  44 | 
  45 |   test("the conversation skip link also reaches its main landmark", async ({ page }) => {
  46 |     await signIn(page);
  47 |     // A fresh document, as a keyboard user arriving at the conversation gets.
  48 |     await page.goto("/");
  49 |     await page.keyboard.press("Tab");
  50 |     const skip = page.getByRole("link", { name: /تخطَّ إلى المحتوى/ });
  51 |     await expect(skip).toBeFocused();
  52 |     await expect
  53 |       .poll(async () => (await skip.boundingBox())?.y ?? -1)
  54 |       .toBeGreaterThanOrEqual(0);
  55 |     expect((await skip.boundingBox())?.y ?? 999).toBeLessThan(80);
  56 | 
  57 |     await page.keyboard.press("Enter");
> 58 |     await expect(page.locator("main#main")).toBeFocused();
     |                                             ^ Error: expect(locator).toBeFocused() failed
  59 |   });
  60 | });
  61 | 
```