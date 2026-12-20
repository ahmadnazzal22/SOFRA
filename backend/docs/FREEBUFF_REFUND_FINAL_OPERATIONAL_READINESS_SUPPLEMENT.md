# SOFRA — Refund Operational Readiness — تقرير تكميلي

التاريخ: 2026-11-26
يكمل: `backend/docs/FREEBUFF_REFUND_FINAL_OPERATIONAL_READINESS_REPORT.md`
النطاق: خمس نقاط فقط (تسريب أخطاء المزود، Fail Closed للمنطقة، إثبات الـ Migration،
جاهزية التنبيهات، وإعادة تشغيل الاختبارات). لم يُعد تنفيذ أي عمل مكتمل، ولم يُمسّ أي
نطاق خارج هذه النقاط.

**لم يُفعَّل Scheduler، ولم يُنفَّذ Refund حقيقي، ولم تُطبَّق Migration على قاعدة
مشتركة أو إنتاجية، ولم يُلمس `sofra_dev` أو البوت أو Flutter أو Admin Dashboard، ولم
يُنفَّذ أي أمر Git.**

---

## 1. تسريب أخطاء PayTabs إلى العميل — مُصلَح ومُثبت

**الموضع:** `backend/app/api/routes/finance.py`، داخل `start_customer_payment()`
(مسار Visa). كان:

```python
except PaymentProviderError as exc:
    raise HTTPException(status_code=502, detail=str(exc)) from exc
```

`str(exc)` في هذا المشروع قد يحمل نص المزود: `PayTabs request failed: ...` مع URL
البوابة، وأحياناً `profile_id` أو قيمة Header مُرتدة من httpx. صار:

```python
except PaymentProviderError as exc:
    # Provider text can echo the request URL, a profile id or a header value.
    raise HTTPException(
        status_code=502,
        detail="The payment provider could not start this payment.",
    ) from exc
```

الاستجابة صارت رسالة ثابتة؛ والنص الأصلي يبقى في السلسلة (`from exc`) للسجلات فقط،
والمطالبة بالمصالحة تبقى قائمة عبر `metadata_json.provider_started` كما هي.

**الاختبار المثبت:**
`tests/finance/test_finance_api.py::test_customer_visa_provider_error_never_reaches_the_client`

- يستدعي `POST /finance/payment-intents/customer` (method=visa) مع
  `PaymentProviderError` يحتوي:
  `https://secure-jordan.paytabs.com`, `profile_id=998877`, `sk_live_ABC123`, `ACCT-42`.
- يؤكد: `502`، والـ body **يساوي** الرسالة الثابتة، ولا يحتوي أي من:
  `PayTabs`, `paytabs.com`, `secure-jordan`, `998877`, `sk_live`, `ACCT-42`,
  `Authorization`.
- النتيجة: **pass**.

---

## 2. `PAYTABS_REGION` — Fail Closed، بلا fallback إلى `jordan`

**الموضع:** `backend/app/services/payments.py`.

كان: `region = os.getenv("PAYTABS_REGION") or "jordan"` ثم `hosts.get(region, hosts["jordan"])`
— أي قيمة مجهولة أو غائبة تُوجَّه صامتة إلى بوابة الأردن. هذا يخالف سلامة الأموال: خطأ
إملائي في منطقة عميل خليجي كان يرسل الدفع/الاسترداد إلى مضيف مختلف.

صار:

- `PAYTABS_REGION_HOSTS` خريطة صريحة بلا أي مفتاح افتراضي.
- `PAYTABS_REGION` **إلزامي** ويجب أن يكون من القيم المدعومة
  (`jordan`, `sa`, `uae`, `egypt`, `global`)، مع تطبيع حالة الأحرف والمسافات.
- أي قيمة فارغة أو غير معروفة → `PaymentProviderNotConfigured` فوراً، والرسالة تسرد
  القيم المدعومة **دون** صدى القيمة المُدخلة.
- `PayTabsPaymentProvider()` لا يُبنى إطلاقاً بمنطقة غير صالحة، وبالتالي لا يمكن
  لـ `create_intent` / `refund_intent` / `get_refund` الوصول إلى الشبكة.

**الاختبارات المثبتة:** `tests/finance/test_paytabs_region.py` — 22 اختباراً:

| الاختبار | ما يثبته |
| --- | --- |
| `test_each_supported_region_has_its_own_host` (5 حالات) | كل منطقة → مضيفها الصحيح، لا تبادل |
| `test_region_is_normalised_for_case_and_whitespace` | `"  Jordan \n"` → مضيف الأردن |
| `test_unknown_or_unset_region_fails_closed` (8 حالات: `""`, `"   "`, `jo`, `amman`, `jordanx`, `jordan-sandbox`, `مصر`, `2026`) | رفض صريح، **لا** مضيف أردني، والرسالة تسرد المدعوم |
| `test_missing_region_is_rejected_not_defaulted` | الغياب يُرفض ولا يُستبدل بـ jordan |
| `test_provider_uses_the_configured_region` | `sa` → `https://secure.paytabs.sa` |
| `test_provider_construction_refuses_an_unusable_region` (3 حالات) | لا بناء للمزود |
| `test_get_payment_provider_refuses_an_unusable_region` (حالتان) | لا مزود لمسار الدفع |
| `test_region_map_has_no_implicit_default_entry` | لا مفتاح `default` ولا مسار افتراضي |

**تغيير تشغيلي يجب أن يعرفه المالك:** أي بيئة لا تضبط `PAYTABS_REGION` صراحةً ستصبح
غير قادرة على بدء دفع/استرداد (503) بدل الانطلاق إلى الأردن. `.env.example` يحمل
`PAYTABS_REGION=jordan`، وأداة Sandbox تطلب المتغير أصلاً. هذا هو السلوك المقصود.

**أثر على اختبار قائم واحد:** `tests/finance/test_paytabs_payload.py`
(`test_paytabs_amount_is_jod_half_up_and_rejects_float_or_bool`) كان يبني المزود دون
ضبط المنطقة اعتماداً على الافتراضي الضمني. أُضيف سطر `PAYTABS_REGION=jordan` صريحاً
في إعداده — لم يُضعَّف أي تحقق ولم يُحذف أي اختبار.

---

## 3. إثبات Migration `m20261126schedulercontrol`

**الاختبار:** `tests/finance/test_scheduler_migration.py` — 2 اختبارات، تعمل على عنقود
PostgreSQL **مؤقت ومعزول** (OS temp dir، منفذ loopback عشوائي، قاعدة `sofra_test`،
يُحذف بالكامل بعد الوحدة) عبر `tests/ephemeral_postgres.py`. لا قاعدة مشتركة.

### ما أُثبت

1. **التطبيق الناجح:** `alembic_version = m20261126schedulercontrol` على قاعدة مبنية
   بسلسلة الترحيل الكاملة.
2. **الجداول والأعمدة:** `finance_scheduler_control` بـ
   (`key`, `state`, `state_version`, `reason`, `updated_by`, `updated_at`) و
   `finance_scheduler_workers` بـ 11 عموداً، مع nullability الصحيح
   (`state_version` NOT NULL، `last_run_at` NULL، `consecutive_failures` NOT NULL …).
3. **المفاتيح والقيود:** مفتاح أساسي على `key` و`worker_id`؛
   `ck_finance_scheduler_state`، `ck_finance_scheduler_version`،
   `ck_finance_scheduler_worker_state`.
4. **الفهرس:** `ix_finance_scheduler_worker_heartbeat` على `heartbeat_at`.
5. **القيود مُنفَّذة فعلاً:** إدخال `state='crashed'` يرفضه Postgres.
6. **Downgrade مدعوم ومحمي:** محاولة `downgrade` مع صف `state='paused'` تفشل بـ
   `RuntimeError` («Refusing to drop a persisted scheduler pause…»)، وتبقى الجداول
   والنسخة كما هي (Postgres DDL/DML متراجعة). بعد `resume` مقصود، ينجح الـ downgrade:
   يختفي الجدولان والفهرس وتعود النسخة إلى `l20261126financecustody`، ثم
   `upgrade head` يعيدهما بنجاح مع جدول تحكم فارغ.
7. **`alembic heads`** يبقى رأساً واحداً: `m20261126schedulercontrol`.

النتيجة: **2 passed**. لم تُطبَّق الـ Migration على أي قاعدة مشتركة أو إنتاجية.

---

## 4. التنبيهات — واجهة التسليم مُثبتة، والبوابة تبقى NO

**أُضيف:** `tests/finance/test_reconciliation_alerts.py::test_configured_sink_receives_raise_then_recovery`

- يربط `AlertSink` حقيقياً (سجل استقبال) بـ `AlertDispatcher` ثم يمرّ عبر
  `health()` — نفس المسار الذي يستخدمه `/finance/provider/reconciliation/health`.
- حالة `scheduler_not_running` (critical) → **حدث `raised` واحد**.
- بعد زوال السبب → **حدث `resolved` واحد**، والحالة تعود `ok`.
- لا تكرار، ولا نص حسّاس في الحمولة.
- `test_default_sink_is_local_only` يثبت أن الافتراضي `LoggingAlertSink` (سجل +
  Prometheus) — أي لا وجهة خارجية مركّبة.

**لماذا تبقى `Alerts Operational = NO`:** الواجهة والاختبارات نعم، لكن لا توجد في هذا
المشروع وجهة إشعار فعلية (Pager/Chat/Webhook) ولا قاعدة تنبيه منشورة في نظام مراقبة.
حتى تُركَّب وجهة وتُختبر باستلام فعلي، لا يجوز إعلانها تشغيلية.

---

## 5. الاختبارات المُعاد تشغيلها

```text
# النقاط المتأثرة مباشرة (منطقة PayTabs + التنبيهات + تسريب المزود)
python -m pytest -q ... tests/finance/test_paytabs_region.py \
  tests/finance/test_reconciliation_alerts.py tests/finance/test_finance_api.py \
  -k "region or alerts or leak or sink or provider_error or customer_visa"
→ 36 passed, 10 deselected

# إثبات الـ Migration على عنقود PostgreSQL مؤقت
python -m pytest -q ... tests/finance/test_scheduler_migration.py
→ 2 passed

# Finance suite كاملة
python -m pytest -q -p no:cacheprovider --disable-warnings tests/finance
→ 296 passed, 0 failed   (FINANCE_EXIT=0)   [381.62s]

# ملاحظة على التسلسل: التشغيل الأول للسويت بعد تغيير المنطقة أعطى
# 295 passed / 1 failed في test_paytabs_payload (كان يعتمد الافتراضي الضمني)،
# فأُضيف سطر المنطقة الصريح ثم أُعيدت السويت كاملة: 296 passed.

# Lint
python -m ruff check app/services/payments.py app/api/routes/finance.py \
  tests/finance/test_paytabs_region.py tests/finance/test_scheduler_migration.py \
  tests/finance/test_reconciliation_alerts.py tests/finance/test_finance_api.py
→ All checks passed!
```

لم يُعَد تشغيل Full Backend suite: التعديلات محصورة في مسار PayTabs للدفع/الاسترداد،
ورسالة خطأ واحدة في مسار العميل، واختبارات. لا تغيير في نماذج قاعدة البيانات أو
المخطط (لم تُضف Migration جديدة)، ولا اعتماديات. الحارس الوحيد خارج `tests/finance`
الذي يقرأ `PAYTABS_ENABLED` هو `tests/test_phase4_startup_security.py` وهو لا يمسّ
تحليل المنطقة (يحذف المتغير لاختبار إعدادات الأمان).

---

## 6. الملفات المضافة والمعدّلة في هذا التكميل

| الملف | التغيير |
| --- | --- |
| `backend/app/api/routes/finance.py` | رسالة 502 ثابتة بدل `str(exc)` لخطأ المزود في مسار Visa |
| `backend/app/services/payments.py` | `PAYTABS_REGION_HOSTS` + `_paytabs_host()` fail closed + توثيق الإلزام |
| `backend/tests/finance/test_paytabs_region.py` | **جديد** — 22 اختباراً للمنطقة |
| `backend/tests/finance/test_scheduler_migration.py` | **جديد** — إثبات upgrade/downgrade على PostgreSQL مؤقت |
| `backend/tests/finance/test_finance_api.py` | اختبار عدم تسريب نص المزود في مسار العميل |
| `backend/tests/finance/test_paytabs_payload.py` | سطر `PAYTABS_REGION=jordan` صريح في إعداد اختبار تقريب المبلغ (كان يعتمد الافتراضي الضمني) |
| `backend/tests/finance/test_reconciliation_alerts.py` | اختبار الوجهة (raised + resolved) والافتراضي المحلي |
| `backend/docs/FREEBUFF_REFUND_FINAL_OPERATIONAL_READINESS_SUPPLEMENT.md` | هذا التقرير |

لم يُعدَّل منطق Refund، ولا التحكم المركزي، ولا AlertSink نفسه، ولا أي Migration.

---

## 7. البوابات بعد هذا التكميل

| البوابة | الحالة | الأساس |
| --- | --- | --- |
| Engineering Complete | **YES** | النقاط الخمس مغلقة؛ لا تغيير في المعمارية |
| Automated Tests Passed | **YES** | Finance suite 296 passed / 0 failed (exit 0)؛ 27 اختباراً جديداً؛ Ruff نظيف على الملفات الممسوسة |
| PayTabs Sandbox Verified | **NO** | لا بروفايل Practice ولا مرجع بيع Sandbox في هذه البيئة؛ لم يُرسل أي طلب |
| Historical Audit Completed | **NO** | لا نسخة بيانات مصرّحاً بها |
| Global Pause Verified | **YES** | كما في التقرير الأصلي (18 اختباراً، منها PostgreSQL حقيقي) — لم يتغير |
| Alerts Operational | **NO** | واجهة التسليم مُثبتة، لكن لا وجهة إشعار ولا قاعدة مراقبة منشورة |
| Operationally Activated | **NO** | Scheduler مطفأ افتراضياً |
| Production Ready | **NO** | يلزم: Sandbox Verified + تدقيق تاريخي + قرار تجاري + تنبيهات موصولة + قرار تفعيل |

لم تُقلب أي بوابة إلى YES بلا دليل اختبار مباشر مذكور أعلاه.

---

## 8. إقرارات

- لم يُرسل أي طلب إلى PayTabs، ولم يُنفَّذ Refund أو Capture حقيقي.
- لم تُستخدم أي قاعدة بيانات مشتركة أو إنتاجية؛ الاختبارات على SQLite معزولة أو عنقود
  PostgreSQL مؤقت يُحذف بعد التشغيل.
- لا أسرار جديدة ولا بيانات عملاء في الاختبارات أو السجلات أو هذا التقرير.
- لم يُنفَّذ أي أمر Git.
