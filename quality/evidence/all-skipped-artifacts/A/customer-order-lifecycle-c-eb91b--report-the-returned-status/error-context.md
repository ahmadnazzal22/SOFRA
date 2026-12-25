# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: customer-order-lifecycle.spec.ts >> customer order lifecycle UI >> pending orders cancel directly and report the returned status
- Location: tests\e2e\customer-order-lifecycle.spec.ts:157:3

# Error details

```
Test timeout of 60000ms exceeded.
```

```
Error: locator.click: Test timeout of 60000ms exceeded.
Call log:
  - waiting for getByRole('button', { name: 'إلغاء الطلب' })
    - locator resolved to <button type="button" class="ui-btn ui-btnGhost ui-btnSm">إلغاء الطلب</button>
  - attempting click action
    2 × waiting for element to be visible, enabled and stable
      - element is not stable
    - retrying click action
    - waiting 20ms
    2 × waiting for element to be visible, enabled and stable
      - element is not stable
    - retrying click action
      - waiting 100ms
    26 × waiting for element to be visible, enabled and stable
       - element is visible, enabled and stable
       - scrolling into view if needed
       - done scrolling
       - <div class="acct-readonly">…</div> from <div role="presentation" class="acct-backdrop">…</div> subtree intercepts pointer events
     - retrying click action
       - waiting 500ms
       - waiting for element to be visible, enabled and stable
       - element is visible, enabled and stable
       - scrolling into view if needed
       - done scrolling
       - <div role="dialog" tabindex="-1" aria-modal="true" class="acct-sheet" aria-labelledby="welcome-profile-title">…</div> from <div role="presentation" class="acct-backdrop">…</div> subtree intercepts pointer events
     - retrying click action
       - waiting 500ms
       - waiting for element to be visible, enabled and stable
       - element is visible, enabled and stable
       - scrolling into view if needed
       - done scrolling
       - <div class="acct-readonly">…</div> from <div role="presentation" class="acct-backdrop">…</div> subtree intercepts pointer events
     - retrying click action
       - waiting 500ms
       - waiting for element to be visible, enabled and stable
       - element is visible, enabled and stable
       - scrolling into view if needed
       - done scrolling
       - <div class="acct-readonly">…</div> from <div role="presentation" class="acct-backdrop">…</div> subtree intercepts pointer events
     - retrying click action
       - waiting 500ms
    - waiting for element to be visible, enabled and stable
    - element is visible, enabled and stable
    - scrolling into view if needed
    - done scrolling
    - <div class="acct-readonly">…</div> from <div role="presentation" class="acct-backdrop">…</div> subtree intercepts pointer events
  - retrying click action
    - waiting 500ms
    - waiting for element to be visible, enabled and stable
    - element is visible, enabled and stable
    - scrolling into view if needed
    - done scrolling
    - <div role="dialog" tabindex="-1" aria-modal="true" class="acct-sheet" aria-labelledby="welcome-profile-title">…</div> from <div role="presentation" class="acct-backdrop">…</div> subtree intercepts pointer events
  - retrying click action
    - waiting 500ms
    - waiting for element to be visible, enabled and stable
    - element is visible, enabled and stable
    - scrolling into view if needed
    - done scrolling
    - <div class="acct-readonly">…</div> from <div role="presentation" class="acct-backdrop">…</div> subtree intercepts pointer events
  - retrying click action
    - waiting 500ms
    - waiting for element to be visible, enabled and stable
    - element is visible, enabled and stable
    - scrolling into view if needed
    - done scrolling

```

# Page snapshot

```yaml
- generic [ref=f1e1]:
  - link "تخطَّ إلى المحتوى" [ref=f1e2] [cursor=pointer]:
    - /url: "#main"
  - main [ref=f1e3]:
    - generic [ref=f1e4]:
      - heading "سُفرة — محادثة الطلب" [level=1] [ref=f1e5]
      - generic [ref=f1e6]:
        - link "سُفرة SOFRA" [ref=f1e7] [cursor=pointer]:
          - /url: /
          - generic [ref=f1e8]: سُفرة
          - generic [ref=f1e10]: SOFRA
        - generic [ref=f1e11]:
          - button "حدّد موقعك" [ref=f1e12] [cursor=pointer]
          - button "السلة" [ref=f1e17] [cursor=pointer]
          - button "English — تغيير اللغة إلى الإنجليزية" [ref=f1e22] [cursor=pointer]:
            - generic [ref=f1e27]: English
          - generic [ref=f1e29]:
            - generic "+9627930560305" [ref=f1e30]
            - 'button "الحساب: +9627930560305" [ref=f1e31] [cursor=pointer]'
      - generic [ref=f1e36]:
        - complementary "محادثة سُفرة" [ref=f1e37]:
          - region "تتبّع الطلب" [ref=f1e38]:
            - generic [ref=f1e39]:
              - generic [ref=f1e40]:
                - paragraph [ref=f1e41]: تتبّع مباشر
                - heading "طلبك وصل المطعم" [level=2] [ref=f1e46]
              - generic [ref=f1e47]:
                - generic [ref=f1e48]: بانتظار قبول المطعم
                - button "إخفاء التتبّع" [ref=f1e49] [cursor=pointer]
            - generic [ref=f1e53]:
              - paragraph [ref=f1e54]: 5.50 د.أ
              - paragraph [ref=f1e55]: "#order-1"
            - list [ref=f1e56]:
              - listitem [ref=f1e57]:
                - generic [ref=f1e59]: تم التأكيد
              - listitem [ref=f1e60]:
                - generic [ref=f1e62]: التحضير
              - listitem [ref=f1e63]:
                - generic [ref=f1e65]: جاهز
              - listitem [ref=f1e66]:
                - generic [ref=f1e68]: في الطريق
              - listitem [ref=f1e69]:
                - generic [ref=f1e71]: تم التسليم
            - paragraph [ref=f1e72]: "الحالة الحقيقية لطلبك #order-1 من النظام — لا نعرض اكتمالاً أو توصيلاً قبل أن يؤكّده المطعم."
          - region "مساعد سُفرة" [ref=f1e73]:
            - paragraph [ref=f1e74]: مساعد سُفرة
            - paragraph [ref=f1e108]: جاهز أسمعك
            - paragraph [ref=f1e110]: "آخر طلب لك حالته: بانتظار قبول المطعم. التفاصيل تحت، وتقدر تطلب إلغاء إذا كانت حالة الطلب تسمح."
            - button "السلة فاضية" [ref=f1e112] [cursor=pointer]
        - log "محادثة سُفرة" [ref=f1e116]:
          - article [ref=f1e117]:
            - generic [ref=f1e122]:
              - generic:
                - paragraph: SOFRA · مساعد الطلب
                - heading "ماذا تشتهي؟" [level=2]
                - paragraph: "أهلاً بك في سُفرة. أنا الواجهة اللي بينك وبين قوائم الفروع المنشورة: قل لي وش تشتهي، ميزانيتك، أو وين طلبك — وأنا أبحث فعلياً وأعرض النتائج هنا."
                - generic [aria-hidden]: ✳ ✳
              - generic [ref=f1e123]:
                - button "بدي برجر لشخصين" [ref=f1e124] [cursor=pointer]
                - button "اقترح مطعماً قريباً" [ref=f1e125] [cursor=pointer]
                - button "وين طلبي؟" [ref=f1e126] [cursor=pointer]
          - article [ref=f1e127]:
            - paragraph [ref=f1e129]: وين طلبي؟
          - article [ref=f1e130]:
            - generic [ref=f1e135]:
              - paragraph [ref=f1e136]: "آخر طلب لك حالته: بانتظار قبول المطعم. التفاصيل تحت، وتقدر تطلب إلغاء إذا كانت حالة الطلب تسمح."
              - paragraph [ref=f1e137]:
                - generic [aria-hidden] [ref=f1e138]: ●
                - text: نتيجة مباشرة من سُفرة
              - button "اسمع هذا الرد" [ref=f1e140] [cursor=pointer]
              - list [ref=f1e147]:
                - listitem [ref=f1e148]:
                  - generic [ref=f1e149]:
                    - generic [ref=f1e150]: بانتظار قبول المطعم
                    - generic [ref=f1e151]: 5.50 د.أ
                  - paragraph [ref=f1e152]: 1 · 25‏/11‏/2026
                  - list [ref=f1e153]:
                    - listitem [ref=f1e154]: 1× Test dish
                  - region "سجل الطلب" [ref=f1e155]:
                    - heading "سجل الطلب" [level=4] [ref=f1e156]
                    - list [ref=f1e157]:
                      - listitem [ref=f1e158]:
                        - generic [ref=f1e159]: تغيّر الحالة
                        - generic [ref=f1e160]: بانتظار قبول المطعم
                        - generic [ref=f1e161]: العميل · customer · 25‏/11‏/2026
                  - button "إلغاء الطلب" [ref=f1e162] [cursor=pointer]
              - button "بدي آكل شي" [ref=f1e164] [cursor=pointer]
        - generic [ref=f1e165]:
          - generic [ref=f1e166]:
            - button "تشغيل الرد الصوتي التلقائي" [ref=f1e167] [cursor=pointer]
            - button "بدء الإدخال الصوتي" [ref=f1e174] [cursor=pointer]
          - generic [ref=f1e179]:
            - generic [ref=f1e180]: اكتب طلبك
            - textbox "اكتب طلبك" [ref=f1e181]:
              - /placeholder: "مثال: بدي شي دافي لشخصين بأقل من 5"
            - button "إرسال" [disabled] [ref=f1e182]
          - paragraph [ref=f1e185]: سُفرة تبحث في قوائم الفروع المنشورة · الأسعار نهائية على الخادم وقت التأكيد
      - dialog "أهلاً بك في سُفرة" [ref=f1e186]:
        - generic [ref=f1e188]:
          - paragraph [ref=f1e189]: خطوة واحدة قبل ما نبدأ
          - heading "أهلاً بك في سُفرة" [level=2] [ref=f1e193]
        - paragraph [ref=f1e194]: كيف تحب نناديك؟ اسمك هو اللي يظهر في حسابك، وبيه يرحّب فيك المساعد.
        - generic [ref=f1e195]:
          - generic [ref=f1e196]:
            - text: الاسم الكامل
            - textbox "الاسم الكامل" [active] [ref=f1e197]:
              - /placeholder: "مثال: أحمد العلي"
          - generic [ref=f1e198]:
            - button "حفظ ومتابعة" [ref=f1e199] [cursor=pointer]
            - button "تسجيل الخروج" [ref=f1e200] [cursor=pointer]
        - generic "رقم الهاتف" [ref=f1e204]:
          - generic [ref=f1e205]:
            - generic [ref=f1e206]: رقم الهاتف
            - generic [ref=f1e207]: "+9627930560305"
          - generic [ref=f1e208]:
            - generic [ref=f1e209]: البريد الإلكتروني
            - generic [ref=f1e210]: غير مسجّل
        - paragraph [ref=f1e211]: الاسم يُحفظ في حسابك فقط، وما يظهر لأي مطعم.
  - alert [ref=f1e212]
```

# Test source

```ts
  104 | test.describe("customer order lifecycle UI", () => {
  105 |   test("timeline shows the backend actor and accepted orders request cancellation", async ({
  106 |     page,
  107 |   }) => {
  108 |     const accepted = order();
  109 |     const ref: OrderRef = { order: accepted };
  110 |     await trackOrder(page, ref);
  111 | 
  112 |     await expect(page.getByText(/العميل · customer/)).toBeVisible();
  113 |     await expect(page.getByText(/بانتظار قبول المطعم → قبلها المطعم/)).toBeVisible();
  114 | 
  115 |     let sentReason = "";
  116 |     await page.route("**/api/console/orders/order-1/cancel", async (route) => {
  117 |       sentReason = JSON.parse(route.request().postData() ?? "{}").reason ?? "";
  118 |       const updated = order({
  119 |         status: "accepted",
  120 |         cancel_request_status: "pending",
  121 |         events: [
  122 |           ...accepted.events,
  123 |           {
  124 |             id: "event-2",
  125 |             actor_user_id: "customer-1",
  126 |             actor_type: "customer",
  127 |             event_type: "cancellation_requested",
  128 |             previous_status: "accepted",
  129 |             new_status: "accepted",
  130 |             reason: "تغيّرت خطتي",
  131 |             created_at: "2026-11-25T10:05:00Z",
  132 |           },
  133 |         ],
  134 |       });
  135 |       ref.order = updated;
  136 |       await route.fulfill({
  137 |         status: 200,
  138 |         contentType: "application/json",
  139 |         body: payload(updated),
  140 |       });
  141 |     });
  142 | 
  143 |     await page.getByRole("button", { name: "أطلب إلغاء" }).click();
  144 |     await page.locator("#reason-order-1").fill("تغيّرت خطتي");
  145 |     await page.getByRole("button", { name: "أرسل طلب الإلغاء" }).click();
  146 | 
  147 |     expect(sentReason).toBe("تغيّرت خطتي");
  148 |     await expect(
  149 |       page
  150 |         .getByRole("log")
  151 |         .getByText(/حالة طلب الإلغاء: pending، وحالة الطلب ما زالت مقبول/),
  152 |     ).toBeVisible();
  153 |     await expect(page.getByRole("log").getByText(/طلب إلغاء pending/)).toBeVisible();
  154 |     await expect(page.getByRole("button", { name: "أطلب إلغاء" })).toHaveCount(0);
  155 |   });
  156 | 
  157 |   test("pending orders cancel directly and report the returned status", async ({ page }) => {
  158 |     const pending = order({
  159 |       status: "pending",
  160 |       events: [
  161 |         {
  162 |           id: "event-1",
  163 |           actor_user_id: "customer-1",
  164 |           actor_type: "customer",
  165 |           event_type: "status_transition",
  166 |           previous_status: null,
  167 |           new_status: "pending",
  168 |           reason: null,
  169 |           created_at: "2026-11-25T09:00:00Z",
  170 |         },
  171 |       ],
  172 |     });
  173 |     const ref: OrderRef = { order: pending };
  174 |     await trackOrder(page, ref);
  175 | 
  176 |     let sentReason = "";
  177 |     await page.route("**/api/console/orders/order-1/cancel", async (route) => {
  178 |       sentReason = JSON.parse(route.request().postData() ?? "{}").reason ?? "";
  179 |       const updated = order({
  180 |         status: "cancelled",
  181 |         cancel_request_status: null,
  182 |         events: [
  183 |           ...pending.events,
  184 |           {
  185 |             id: "event-2",
  186 |             actor_user_id: "customer-1",
  187 |             actor_type: "customer",
  188 |             event_type: "status_transition",
  189 |             previous_status: "pending",
  190 |             new_status: "cancelled",
  191 |             reason: sentReason,
  192 |             created_at: "2026-11-25T09:05:00Z",
  193 |           },
  194 |         ],
  195 |       });
  196 |       ref.order = updated;
  197 |       await route.fulfill({
  198 |         status: 200,
  199 |         contentType: "application/json",
  200 |         body: payload(updated),
  201 |       });
  202 |     });
  203 | 
> 204 |     await page.getByRole("button", { name: "إلغاء الطلب" }).click();
      |                                                             ^ Error: locator.click: Test timeout of 60000ms exceeded.
  205 | 
  206 |     expect(sentReason.length).toBeGreaterThan(0);
  207 |     await expect(
  208 |       page.getByRole("log").getByText("حالة الطلب الآن: ملغى."),
  209 |     ).toBeVisible();
  210 |     await expect(page.getByRole("button", { name: "إلغاء الطلب" })).toHaveCount(0);
  211 |   });
  212 | });
  213 | 
```