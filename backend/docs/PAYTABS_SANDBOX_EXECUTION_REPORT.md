# FREEBUFF — PayTabs Sandbox Execution Report

**التاريخ:** 2026-11-29
**النطاق:** جرد إعداد PayTabs، فحص البيئة، مراجعة تكامل Sale/IPN/Refund، وما يلزم لتنفيذ دورة Practice كاملة.
**الحالات المستخدمة:** `PASS` / `BLOCKED_OWNER_INPUT` / `BLOCKED_PROVIDER` / `NOT TESTED`.

**قاعدة الحكم:** لا يُصنَّف Sandbox `PASS` قبل تنفيذ Sale حقيقي ببطاقة اختبار على ملف
Practice، والتحقق من `tran_ref` عبر الاستعلام، واستقبال IPN موقَّع فعلياً، وترحيل
الدفتر مرة واحدة. كل ما دونه هنا إما عقد محلي مختبَر أو مراجعة كود.

**إقرار:** لم يُنفَّذ أي دفع أو استرداد، ولم يُرسَل أي طلب شبكي إلى PayTabs، ولم
تُستخدم مفاتيح Production، ولم تُطبع أي قيمة سرية، ولم تُنفَّذ أي عملية Git.

---

## 0. الحكم المجمَّع

| # | البند | الحكم | الأساس |
|---|---|---|---|
| 1 | جرد الكود والمتغيرات الخمسة | **PASS** | مراجعة `payments.py` / `webhooks.py` / `finance/service.py` / الأداة |
| 2 | فحص حضور الإعداد في البيئة | **PASS** (كفحص) | `--check` → `exit 2`، والخمسة `missing` |
| 3 | وجود حساب Practice قابل للاستخدام | **NOT TESTED** | لا وصول للوحة ولا مفاتيح؛ لا أثر لأي معاملة |
| 4 | توثيق القالب `.env.example` | **PASS** (أُصلح الآن) | كان يوثّق 4 ويغفل `PAYTABS_MODE` + شرط callback عام |
| 5 | إنشاء Sale واستقبال `tran_ref` | **PASS** (عقد + كود) | payload Sale + رفض غياب المرجع + ربطه بالـintent |
| 6 | توقيع Webhook والتحقق منه | **PASS** (عقد) | HMAC-SHA256 على الجسم الخام + منع replay/stale/tamper |
| 7 | Idempotency وتكرار Webhooks | **PASS** (عقد) | 42 اختباراً ناجحاً اليوم، منها التزامن والتكرار |
| 8 | success / failure / cancel / expiry | **PASS** (عقد) | حالات المزوّد تُترجم ولا تُدفع الطلب عند غير النجاح |
| 9 | Refund في Sandbox | **BLOCKED_OWNER_INPUT** | يحتاج Sale `tran_ref` + مفاتيح Practice |
| 10 | دورة Sandbox كاملة + IPN حقيقي + دفتر | **BLOCKED_OWNER_INPUT** | لا مزوّد حقيقي ولا نفق عام |
| 11 | جاهزية Production | **لا** | البنود 3 و9 و10 مفتوحة |

**اختبارات هذه البوابة:** `42 passed, 209.33s, exit 0` (تشغيل جديد اليوم على عنقود
PostgreSQL مؤقت، بلا شبكة ولا مزوّد حقيقي).

---

## 1. المرحلة 1 — جرد الحساب والبيئة

### 1.1 خريطة الكود

| المسار | الدور |
|---|---|
| `app/services/payments.py` — `_paytabs_configured()` | يقرأ `PAYTABS_ENABLED` + `PAYTABS_PROFILE_ID` + `PAYTABS_SERVER_KEY` |
| `app/services/payments.py` — `PAYTABS_REGION_HOSTS` / `_paytabs_host()` | خريطة مضيف صريحة لكل منطقة، بلا افتراضي؛ منطقة فارغة/مجهولة ترفض قبل أي اتصال |
| `app/services/payments.py` — `PayTabsPaymentProvider.create_intent()` | `POST /payment/request` بنوع `sale`، ويستخرج `tran_ref` |
| `app/services/payments.py` — `refund_intent()` / `get_refund()` | `tran_type=refund` مقابل `tran_ref` الأصلي، ثم استعلام الاسترداد بمرجعه الجديد |
| `app/services/finance/service.py` — `start_payment` | يحجز `provider_started` ثم ينادي المزوّد، ويخزّن `provider_reference` |
| `app/services/finance/webhooks.py` — `PayTabsWebhookAdapter` | تحقق HMAC على الجسم الخام، ثم تطبيع الحدث |
| `app/api/routes/finance.py` — `receive_paytabs_webhook` | مسار IPN: ترويسة `Signature` + `tran_ref` من الجسم الموقَّع |
| `app/core/security_settings.py` | عند `PAYTABS_ENABLED` صحيحاً، يطالب بـ`PROFILE_ID` و`SERVER_KEY` عند الإقلاع |
| `scripts/verify_paytabs_refund_sandbox.py` | أداة Sandbox الوحيدة التي تتحدث إلى المزوّد (استرداد + استعلام) |
| `scripts/refund_readiness_check.py` | فحص قراءة فقط: حضور المتغيرات، دعم المنطقة، وجهة التنبيه، Scheduler |

**ملاحظة معمارية مهمة:** `PAYTABS_MODE` **لا يقرأه التطبيق**؛ يقرأه فقط
`verify_paytabs_refund_sandbox.py` و`refund_readiness_check.py`. أي أن التطبيق نفسه
لا يمنع تشغيل مفتاح Live إذا كان `PAYTABS_REGION` صحيحاً — الحماية الحقيقية هي
`--confirm-sandbox` + سقف المبلغ + رفض بيئة الإنتاج في الأداة.

### 1.2 المتغيرات الخمسة — الدور والحالة

| المتغير | الدور | الحالة الفعلية | كيف يحصل عليه المالك |
|---|---|---|---|
| `PAYTABS_ENABLED` | مفتاح منطقي؛ بدونه Visa → 503 وفشل مغلق | **missing** | قرار تشغيلي: `true` لبيئة Practice فقط |
| `PAYTABS_PROFILE_ID` | معرّف ملف التاجر (Test profile) | **missing** | لوحة PayTabs → Developers → Key Management (بعد اختيار ملف Test) |
| `PAYTABS_SERVER_KEY` | مصادقة الطلبات + سرّ HMAC للـIPN | **missing** | نفس الشاشة؛ يُدخَل في `.env` المحلي فقط |
| `PAYTABS_REGION` | اختيار المضيف؛ قيمة غير مدعومة = رفض | **missing** | حسب بلد الحساب: `jordan`/`sa`/`uae`/`egypt`/`global` |
| `PAYTABS_MODE` | تصريح صريح تفرضه أداة التحقق | **missing** | قيمة حرفية `sandbox` في `.env` |

إضافيان مطلوبان لدورة IPN كاملة:

| المتغير | الدور | الحالة |
|---|---|---|
| `PAYTABS_CALLBACK_URL` | عنوان IPN الذي يستقبل نتيجة الدفع | **missing**؛ الافتراضي في الكود `http://localhost:8000/...` غير قابل للوصول من PayTabs |
| `PAYTABS_RETURN_URL` | عودة المتصفح بعد الدفع | **missing**؛ افتراضي تطويري `localhost:3000` |

### 1.3 الفحص المنفَّذ

```bash
cd backend
./.venv/Scripts/python.exe scripts/verify_paytabs_refund_sandbox.py --check
```

```json
{
  "variables": {
    "PAYTABS_ENABLED": "missing",
    "PAYTABS_PROFILE_ID": "missing",
    "PAYTABS_SERVER_KEY": "missing",
    "PAYTABS_REGION": "missing",
    "PAYTABS_MODE": "missing"
  }
}
```

`EXIT=2`. و`scripts/refund_readiness_check.py` (بلا قاعدة بيانات) أعاد
`provider.sandbox_credentials_present: false` و`blocking` بالخمسة، و`EXIT=1`.
لم تُطبع أي قيمة؛ الفحص يعتمد على الاسم فقط.

`.env` الحالي (510 بايت) **لا يحتوي أياً** من الخمسة ولا `PAYTABS_CALLBACK_URL`/
`PAYTABS_RETURN_URL` ولا `SOFRA_ENVIRONMENT` — فُحص بالاسم لا بالقيمة.

### 1.4 هل يوجد حساب Merchant Practice فعلي؟

- وثائق PayTabs: يُنشَأ **Test profile تلقائياً عند التسجيل** ويبقى نشطاً، والمضيف
  مشترك بين Test وLive، والتمييز يكون بلافتة الملف في اللوحة لا بالمضيف.
- في هذا المستودع/الجهاز: لا `Profile ID`، لا `Server Key`، ولا أي سجل معاملة أو
  نسخة إعداد سابقة. الأدلة الوحيدة هي وثائق المتطلبات، وليست دليل حساب.
- **الحكم: `NOT TESTED`** — لا يمكن إثبات وجود الحساب أو نوعه من هنا. يلزم أن يدخل
  المالك لوحة PayTabs ويتأكد أن الملف المختار موسوم **Test**، ثم يستخرج القيم.
  إن لم يكن هناك تسجيل أصلاً فالنتيجة `BLOCKED_OWNER_INPUT` حتى يتم التسجيل.

---

## 2. المرحلة 2 — مراجعة التكامل (عقد محلي)

### 2.1 إنشاء Sale واستقبال `tran_ref`

`create_intent` يرسل إلى `{host}/payment/request`:

- `tran_type=sale`, `tran_class=ecom`, `profile_id` (رقمي إن كان رقمياً).
- `cart_id` = **معرّف الـintent المخزَّن** (وليس معرّف الطلب) — هو مفتاح الربط الوحيد.
- `cart_amount` بثلاث خانات عشرية بعد `quantize_money`، و`cart_currency`.
- `user_defined.udf1` = idempotency key الخاصة بالمتصل، ويُرفض الرد إذا أعاد
  المزوّد مفتاحاً مختلفاً (`service.start_payment`).
- `callback` و`return` من البيئة عند وجودهما.

الاستجابة: يقبل `response_status` في `{"", "P", "A"}` فقط، وإلا يرفع
`PaymentProviderError`؛ ويستخرج `tran_ref` (أو `transaction_id`)، وغيابه خطأ صريح.
ثم يُخزَّن المرجع في `FinancePaymentIntent.provider_reference` بعد حجز durable
سابق للنداء (`provider_started`/`provider_inflight`) حتى لا يتكرر الشحن عند retry.

### 2.2 توقيع Webhook

- HMAC-SHA256 على **الجسم الخام** بمفتاح `PAYTABS_SERVER_KEY` (أو
  `FINANCE_WEBHOOK_SECRET_PAYTABS` كبديل)، بمقارنة `hmac.compare_digest`، في ترويسة
  `Signature` (hex). جسم فارغ أو ترويسة غائبة → 400؛ توقيع خاطئ → 403؛ سرّ غائب → 503.
- هوية الحدث = `tran_ref` من **الجسم الموقَّع**، لا من ترويسة ولا من التوقيع.
- `cart_id` يجب أن يكون UUID لـintent مخزَّن؛ وإلا 400.
- طزاجة الحدث من `tran_date`/`occurred_at` **الموقَّع**، مع رفض المستقبل والقديم.
- التكرار يُمنع بقيد فريد على هوية الحدث، والأحداث خارج الترتيب تُرفض قبل أي أثر
  محاسبي. ربط الـ`tran_ref` بالـintent يُتحقق منه؛ عدم التطابق لا يلتقط الدفع.

### 2.3 الحالات النهائية

| رمز PayTabs | الحالة في SOFRA | الأثر |
|---|---|---|
| `A` | `captured` | يلتقط فقط بعد تحقق الاستعلام ويُرحّل مرة واحدة |
| `P` | `pending` | لا دفع للطلب |
| `D` / `E` | `failed` | لا دفع |
| `V` | `cancelled` | لا دفع |
| `X` | `expired` | لا دفع؛ TTL المحلي 15 دقيقة |

### 2.4 Refund

`refund_intent` يرسل `tran_type=refund` مع `tran_ref` الأصلي، ويرفض:
مرجعاً غائباً، أو مرجعاً مساوياً لمرجع البيع، ويقبل `cart_id` للربط. `get_refund`
يستعلم بمرجع الاسترداد الجديد ويرفض معاملة مختلفة. `pending` لا يُعدّ نجاحاً في
الأداة (`DEFINITIVE_STATUSES = {succeeded, failed}`).

### 2.5 الاختبارات المنفَّذة اليوم

```bash
cd backend
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_paytabs_payload.py tests/finance/test_paytabs_contract.py
# 42 passed, 209.33s, exit 0

./.venv/Scripts/python.exe scripts/verify_paytabs_refund_sandbox.py --self-test
# passed: true, 10/10 checks, exit 0 (نُفِّذ الآن، بلا شبكة)
```

| المتطلب | الاختبار |
|---|---|
| Sale payload + udf1 + مبلغ JOD | `test_paytabs_payload_carries_caller_idempotency_key`، `test_paytabs_amount_is_jod_half_up_and_rejects_float_or_bool` |
| Sale يستخدم intent كـcart | `test_provider_creation_uses_intent_id_as_cart_and_is_idempotent` |
| تزامن البدء بمفتاح واحد | `test_concurrent_starts_with_same_key_call_provider_once` |
| timeout لا يضاعف النداء | `test_provider_timeout_keeps_durable_claim_and_never_calls_provider_twice` |
| التقاط موثَّق مرة واحدة | `test_capture_requires_provider_verification_and_posts_exactly_once` |
| IPN صالح/مكرر/متأخر | `test_paytabs_webhook_valid_replay_duplicate_and_late_failure` |
| success/failure/cancel/expiry | `test_failed_cancelled_and_expired_payments_never_pay_the_order` |
| ربط مرجع مخالف | `test_webhook_with_provider_binding_mismatch_never_captures` |
| stale/future/tampered | `test_paytabs_webhook_rejects_stale_future_and_tampered_events` |
| replay بلا أثر ثانٍ | `test_paytabs_replay_of_valid_webhook_has_no_second_side_effect` |
| تكرار متزامن | `test_concurrent_duplicate_webhooks_apply_one_capture` |
| استرداد يربط البيع | `test_paytabs_refund_request_binds_the_original_sale` |
| استعلام استرداد/معاملة غريبة | `test_paytabs_refund_query_maps_pending_and_rejects_a_foreign_transaction` |

التشغيل استخدم عنقود PostgreSQL مؤقتاً يُحذف بعد الجلسة؛ عدد العناقيد القديمة في
`%TEMP%` بقي **28** (لا عنقود جديد متروك). لا اتصال بـPayTabs ولا قاعدة مشتركة.

### 2.6 ما لا يُثبته هذا

- أن الرد الحقيقي من PayTabs يطابق العقد (أسماء الحقول، رمز الحالة، صدى `cart_id`).
- أن IPN الحقيقي يصل ويُوقَّع بالمفتاح نفسه، وأن `tran_date` يطابق توقيت الخادم.
- سلوك 5xx/timeout الحقيقي، وسلوك الاسترداد على ملف Practice (هل الصلاحية مفعّلة؟).
- أي أثر محاسبي على معاملة حقيقية.

---

## 3. المرحلة 3 — ما يجب أن يقدمه مالك SOFRA

### 3.1 خطوات الاستخراج من لوحة PayTabs

1. الدخول إلى لوحة PayTabs والتأكد أن الحساب مسجَّل. Test profile يُنشَأ تلقائياً
   عند التسجيل ويبقى نشطاً.
2. تبديل الملف إلى **Test**: من أيقونة الفرع/معرّف الملف أعلى الصفحة، واختيار
   الملف الموسوم Test (اللافتة تحدد النوع؛ المضيف لا يحدده).
3. **Developers → Key Management**: نسخ **Profile ID** و**Server Key** الخاصين
   بملف Test. (Developers متاح لدور Developer أو Owner.)
4. **Developers → Testing → Test Cards**: بطاقات الاختبار (تعمل على ملفات Test فقط)،
   و**Developers → Testing** لرؤية سجل المعاملات و`tran_ref`.
5. التأكد من **Region** الصحيح للحساب، ثم إدخال القيم مباشرة في `backend/.env`
   المحلي (غير المتعقَّب)، لا في المحادثة ولا في التقرير ولا في commit.

### 3.2 قائمة التحقق قبل التشغيل

| # | المطلوب | ملاحظة |
|---|---|---|
| 1 | `PAYTABS_ENABLED=true` | لبيئة Practice فقط |
| 2 | `PAYTABS_PROFILE_ID` | ملف Test |
| 3 | `PAYTABS_SERVER_KEY` | يُدخَل محلياً؛ لا يُرسَل في نص |
| 4 | `PAYTABS_REGION` | قيمة مدعومة واحدة |
| 5 | `PAYTABS_MODE=sandbox` | حرفياً |
| 6 | `PAYTABS_CALLBACK_URL` | **HTTPS عام** (نفق) — ليس localhost |
| 7 | `PAYTABS_RETURN_URL` | صفحة عودة متاحة |
| 8 | Sale اختباري + `tran_ref` | ببطاقة اختبار عبر صفحة الدفع |
| 9 | صلاحية Refund على الملف | إن كانت معطّلة → `BLOCKED_PROVIDER` |
| 10 | موافقة صريحة على تنفيذ المعاملات | مطلوبة قبل أي طلب |

### 3.3 ما لا يجوز إرساله

`PAYTABS_SERVER_KEY` لا يُرسَل في المحادثة ولا يُلصق في تقرير ولا يُسجَّل في أي
ملف متعقَّب. الأداة لا تطبعه، و`--check` يعرض `set`/`missing` فقط.

---

## 4. الفجوات والقيود

1. **`PAYTABS_MODE` تصريح لا حارس:** التطبيق لا يقرأه؛ مفتاح Live مع منطقة صحيحة
   سيعمل. الحماية التشغيلية الوحيدة هي `--confirm-sandbox` + سقف `5.000` + رفض
   `SOFRA_ENVIRONMENT=production`.
2. **مضيف مشترك:** `secure-jordan.paytabs.com` يخدم Test وLive، فلا يمكن استنتاج
   نوع الملف من العنوان.
3. **callback افتراضي غير قابل للوصول:** `localhost:8000` لن يصله IPN؛ يلزم نفق HTTPS
   عام قبل أي دورة Sandbox كاملة.
4. **لا تحقق شبكي:** كل ما أُثبت اليوم هو أن الكود يتصرف كما هو مكتوب، لا أن المزوّد
   يوافقه.
5. **صلاحية الاسترداد غير معروفة:** لا تُفترض؛ تُختبر على الملف.

---

## 5. أوامر التشغيل بعد وصول البيانات

```bash
cd backend
# 1) الحضور والأسماء فقط
./.venv/Scripts/python.exe scripts/verify_paytabs_refund_sandbox.py --check   # المتوقع 0
./.venv/Scripts/python.exe scripts/refund_readiness_check.py                  # provider غير محجوب

# 2) بعد إنشاء Sale اختباري ببطاقة اختبار وجلب tran_ref
./.venv/Scripts/python.exe scripts/verify_paytabs_refund_sandbox.py \
  --confirm-sandbox --sale-reference <sandbox sale tran_ref> \
  --amount 1.000 --currency JOD
```

**معايير القبول:** `--check` = 0؛ الأمر الثاني = 0 مع نجاح الشيكات العشرة،
`query_status` نهائي (`succeeded`/`failed`)، صدى `cart_id`، مرجع الاسترداد مختلف عن
البيع؛ ثم استعلام `GET`/`payment/query` لكل صف `verified`؛ ثم IPN حقيقي بتوقيع
صالح يسجّل حدثاً واحداً ويرحّل قيداً واحداً متوازناً. أي فشل = `NOT TESTED` لا `PASS`.

**ترتيب التنفيذ المقترح:** Sale وحده أولاً (نجاح + IPN) → Sale فاشل/ملغى → Sale
منتهٍ (انتظار TTL) → استرداد جزئي → استرداد كامل → تكرار IPN.

---

## 6. الخلاصة

- **المثبت اليوم:** العقد المحلي لإنشاء Sale واستقبال `tran_ref`، توقيع IPN ومنع
  التكرار والتلاعب، الحالات النهائية، وربط الاسترداد — عبر 42 اختباراً ناجحاً.
- **غير المثبت:** أي تواصل حقيقي مع PayTabs، أو وجود حساب Practice قابل للاستخدام.
- **الحكم:** `PASS` هندسي، `BLOCKED_OWNER_INPUT` تشغيلي. لا يُعلن Sandbox ناجحاً قبل
  دورة كاملة ببطاقة اختبار + IPN حقيقي + قيد دفتر واحد.

---

## 7. الملفات المتغيرة في هذه البوابة

| الملف | التغيير |
|---|---|
| `docs/PAYTABS_SANDBOX_EXECUTION_REPORT.md` | **جديد** — هذا التقرير |
| `.env.example` | **+** `PAYTABS_MODE=sandbox` وتعليقا callback العام ونطاق قراءة الوضع |
| `docs/FREEBUFF_FINAL_FINANCE_AND_OPERATIONS_CLOSURE_REPORT.md` | تحديث البند 1 والملحق وإحالة إلى هذا التقرير |

لم تُمَس: `app/services/payments.py`، `app/services/finance/*`، `app/api/*`،
`migrations/`، أو أي ملف Flutter/Admin/Bot/OpenCode. لا عملية Git.
