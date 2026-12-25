# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: customer-order-lifecycle.spec.ts >> customer order lifecycle UI >> timeline shows the backend actor and accepted orders request cancellation
- Location: tests\e2e\customer-order-lifecycle.spec.ts:105:3

# Error details

```
Test timeout of 60000ms exceeded.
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
                - generic [ref=f1e48]: قبلها المطعم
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
            - paragraph [ref=f1e110]: "آخر طلب لك حالته: قبلها المطعم. التفاصيل تحت، وتقدر تطلب إلغاء إذا كانت حالة الطلب تسمح."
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
              - paragraph [ref=f1e136]: "آخر طلب لك حالته: قبلها المطعم. التفاصيل تحت، وتقدر تطلب إلغاء إذا كانت حالة الطلب تسمح."
              - paragraph [ref=f1e137]:
                - generic [aria-hidden] [ref=f1e138]: ●
                - text: نتيجة مباشرة من سُفرة
              - button "اسمع هذا الرد" [ref=f1e140] [cursor=pointer]
              - list [ref=f1e147]:
                - listitem [ref=f1e148]:
                  - generic [ref=f1e149]:
                    - generic [ref=f1e150]: قبلها المطعم
                    - generic [ref=f1e151]: 5.50 د.أ
                  - paragraph [ref=f1e152]: 1 · 25‏/11‏/2026
                  - list [ref=f1e153]:
                    - listitem [ref=f1e154]: 1× Test dish
                  - region "سجل الطلب" [ref=f1e155]:
                    - heading "سجل الطلب" [level=4] [ref=f1e156]
                    - list [ref=f1e157]:
                      - listitem [ref=f1e158]:
                        - generic [ref=f1e159]: تغيّر الحالة
                        - generic [ref=f1e160]: بانتظار قبول المطعم → قبلها المطعم
                        - generic [ref=f1e161]: العميل · customer · 25‏/11‏/2026
                  - button "أطلب إلغاء" [ref=f1e162] [cursor=pointer]
              - button "بدي آكل شي" [ref=f1e164] [cursor=pointer]
        - generic [ref=f1e165]:
          - generic [ref=f1e166]:
            - button "تشغيل الرد الصوتي التلقائي" [ref=f1e167] [cursor=pointer]
            - button "بدء الإدخال الصوتي" [ref=f1e174] [cursor=pointer]
          - generic [ref=f1e179]:
            - generic [ref=f1e180]: اكتب طلبك
            - textbox "اكتب طلبك" [active] [ref=f1e181]:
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
            - textbox "الاسم الكامل" [ref=f1e197]:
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