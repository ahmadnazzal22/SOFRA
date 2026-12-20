# SOFRA — Refund Workstream — تقرير الإغلاق الذاتي النهائي

**التاريخ:** 2026-11-27
**النطاق:** النقاط الخمس المتبقية في منظومة Refund — PayTabs Sandbox، Historical Audit،
Alerts، Scheduler، Production Readiness — مع تنفيذ كل ما يمكن إنجازه داخل المستودع
وبيئة الاختبار المعزولة، وتحديد ما يحتاج قراراً أو خدمة خارجية.
**التقرير المرجعي:** `backend/docs/FREEBUFF_REFUND_FINAL_OPERATIONAL_READINESS_SUPPLEMENT.md`

## 0. خلاصة تنفيذية

| المحور | ما أُنجز في هذا الشوط | البوابة |
| --- | --- | --- |
| PayTabs Sandbox | Harness كامل + رفض صريح موثّق لغياب الاعتماد؛ لا يوجد أي `PAYTABS_*` في البيئة أو العملية | **NO** |
| Historical Audit | أداة تدقيق تعمل الآن على Snapshot عادي (SQLite/Postgres)، اختبارات CLI شاملة، ومسار Synthetic منفصل وواضح | **NO** (لا بيانات مصرّحاً بها) |
| Alerts | `WebhookAlertSink` + `CompositeAlertSink` مدفوعان بالبيئة، وإثبات تسليم حقيقي عبر HTTP على loopback (raised / 900s reminder / resolved) | **NO** (لا وجهة مشغّل مضبوطة) |
| Scheduler | حقن Session Factory، خيط حقيقي معزول، Heartbeat يحمل نتيجة آخر Sweep، وإثبات Pause/Resume/Restart/Single-flight | **NO** (غير مفعّل/منشور) |
| Production Readiness | فحص تشغيل جاهز للقراءة فقط (Provider/Alerts/Scheduler/Migrations/DB) + مراجعة 15 بنداً | **NO** |

**لم يُنفَّذ أي دفع أو Refund حقيقي، ولم تُستخدم `sofra_dev` أو أي قاعدة مشتركة أو إنتاجية،
ولم يُفعَّل Scheduler في أي بيئة، ولم تُرسل أي تنبيهات إلى أشخاص، ولم يُنفَّذ أي أمر
Git (add/commit/push/reset/clean/checkout/restore).**

---

## 1. النقاط الخمس وحالتها

### 1.1 PayTabs Sandbox — **NO**

- فُحصت `backend/.env` (8 مفاتيح: Auth + `DATABASE_URL` فقط) وبيئة العملية: **لا وجود
  لأي `PAYTABS_*`** ولا لأي متغير Alert/Webhook/Scheduler.
- `scripts/verify_paytabs_refund_sandbox.py --check` → **exit 2**، والحالة لكل متغير
  `missing` (الأسماء فقط، بلا قيم).
- التشغيل الكامل مع `--confirm-sandbox --sale-reference dummy` → **exit 2**:
  `Not configured. Missing variables: PAYTABS_ENABLED, PAYTABS_MODE, PAYTABS_PROFILE_ID, PAYTABS_REGION, PAYTABS_SERVER_KEY`.
  لم يُرسل أي طلب HTTP إلى PayTabs.
- لا يوجد بروفايل Practice ولا مرجع بيع Sandbox (`tran_ref`) في هذه البيئة، ولا يجوز
  إنشاؤهما باستخدام بيانات إنتاج؛ لذلك لا يمكن إثبات Full/Partial Refund ولا Webhook/
  Signature ولا ربط الاسترداد بالعملية الأصلية **بشكل حقيقي**.
- **المُجهَّز بدلاً من ذلك:** Harness جاهز (create + query + كل التحققات)، واختبارات
  Offline كاملة لعقد المزود، والمنطقة Fail-Closed، وتقريب المبلغ، وتوقيع الـ Webhook،
  وعدم تكرار الاسترداد (idempotency) على مستوى الخدمة والـ Ledger.

### 1.2 Historical Refund Audit — **NO**

- المصدر التاريخي الوحيد الموجود على هذا الجهاز هو
  `.worktrees/integration/backups/sofra_dev_pre_unified_20261116_084404.dump` — وهو
  Snapshot من `sofra_dev` (قاعدة مشتركة)، ولا توجد موافقة أو إجراء de-identification
  مصرّح به. لذلك **لم يُفتح ولم يُستخدم**.
- لا توجد نسخة منزوعة الهوية (de-identified) ولا Dataset مصرّح به في `DATA/` أو
  `backend/data/` (المحتوى: `whatsapp_outbox.db` فقط).
- أُنجز بدلاً من ذلك: تدقيق **Synthetic** مُعلَّم بوضوح، وأداة تدقيق تعمل end-to-end
  على Snapshot عادي، مع بوابة رفض تمنع أي قاعدة مشتركة/إنتاجية.

### 1.3 Alerts Operational — **NO**

- واجهة `AlertSink` كانت موجودة، والافتراضي `LoggingAlertSink` (سجل + Prometheus) فقط.
- أُضيف توصيل حقيقي مدفوع بالبيئة: `WebhookAlertSink` (HTTP واحد محدود، بلا إعادة
  محاولة، بلا تخزين حمولات) + `CompositeAlertSink` (لا يُسكت فشل وجهة عن الأخرى)،
  ويُختار عبر `SOFRA_ALERT_WEBHOOK_URL`.
- أُثبت التسليم فعلياً على مستقبل HTTP محلي: `raised` ثم منع التكرار داخل نافذة
  التذكير ثم `reminder` بعد 900 ثانية ثم `resolved` — عبر Socket حقيقي لا Stub.
- **لكن** لا توجد وجهة مشغّل مضبوطة (`SOFRA_ALERT_WEBHOOK_URL` غير موجود)، ولا قاعدة
  تنبيه منشورة في نظام مراقبة. وصول التنبيهات الحرجة إلى شخص/نظام فعلي **غير مثبت**،
  لذا البوابة تبقى NO.

### 1.4 Scheduler — **NO**

- راجعنا: Global Pause عبر `finance_scheduler_control` + CAS على `state_version`،
  `pg_try_advisory_lock(0x534F46525245434F)` لمنع Sweep متزامن، Heartbeats لكل عامل،
  و`FOR UPDATE ... SKIP LOCKED` على صفوف الدفع/الاسترداد.
- أُضيف: `start_worker(session_factory=...)` و`_worker_loop(session_factory)` و
  `evaluate_alerts(session_factory)`, و`_heartbeat` يحمل الآن نتيجة آخر تشغيل مكتمل
  (`last_run_at` / `last_run_status` / المدة) بدل إسقاطها.
- نُفِّذ تشغيل حقيقي معزول (خيط الإنتاج نفسه على ملف SQLite مؤقت مع WAL): Sweeps،
  Pause يمنع الدفعات الجديدة، Pause يبقى بعد Restart، Resume، ومنع Tick متزامن.
- **لم يُفعَّل** في أي بيئة: `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` غير موجود، والخيط
  المنشور عبر lifespan لا ينفّذ أي Sweep بينما العلم مطفأ. لا نشر ولا مراقبة تشغيلية
  → البوابة NO.

### 1.5 Production Readiness — **NO**

راجعنا 15 بنداً (أمن/أسرار، إعداد المزود، Idempotency، دورة حياة الاسترداد، المصالحة،
Scheduler، Global Pause، التنبيهات، قابلية التدقيق، المراقبة، التعافي من الفشل،
الصلاحيات/RBAC، Runbooks، أمان الترحيل، النسخ الاحتياطي). التفصيل في القسم 5.

---

## 2. ما نُفِّذ فعلياً

### 2.1 PayTabs — إغلاق فجوات العقد والسلامة

| التغيير | الملف | الأثر |
| --- | --- | --- |
| رسالة 502 ثابتة بدل `str(exc)` | `app/api/routes/finance.py` | لا يعود نص المزود (URL/`profile_id`/Header) إلى العميل أبداً |
| `PAYTABS_REGION` إلزامي + خريطة مضيفين بلا افتراضي | `app/services/payments.py` | منطقة مجهولة/فارغة → `PaymentProviderNotConfigured` قبل أي اتصال شبكي |
| Harness Sandbox | `scripts/verify_paytabs_refund_sandbox.py` | create + query + تحقق من `cart_id` واختلاف `tran_ref` والحالة النهائية؛ يرفض الإنتاج والمبالغ الكبيرة وينشر الحضور فقط |

### 2.2 Historical Audit — أداة تعمل على Snapshot حقيقي

- `app/services/finance/refund_audit.py`: قراءة `orders.payment_status` عبر تحديد العمود
  بدل تحميل كيان `Order` كاملاً — يزيل اعتماد تدقيق للقراءة فقط على دوال PostGIS
  (`AsEWKB`)، فيعمل التدقيق على Snapshot عادي (SQLite/Postgres) دون تعديل أي سجل.
- `scripts/audit_legacy_refunds.py`: تدقيق للقراءة فقط مع `rollback` دائماً، بوابة أسماء
  قواعد ممنوعة، `--confirm-database` إلزامي، ورمز خروج 3 عند عدم فحص أي صف
  (غير حاسم ≠ نجاح).
- تصنيفات صريحة: `verified`, `missing_provider_evidence`, `reference_mismatch`,
  `amount_currency_mismatch`, `ledger_inconsistency`, `requires_manual_review`،
  مع `provider_query_required` لكل صف `verified`، و`complete=false` لأي تشغيل مُقيَّد.

### 2.3 Alerts — تسليم حقيقي مدفوع بالبيئة

- `app/services/finance/reconciliation_alerts.py`:
  - `WebhookAlertSink`: POST واحد محدود المهلة، `Authorization: Bearer` اختياري،
    رفض `http` خارج loopback، رفض بيانات دخول مضمّنة في URL، ولا يُسجَّل URL ولا Token.
  - `CompositeAlertSink`: يوزّع على عدة وجهات، وفشل وجهة لا يُسكت الأخرى.
  - `default_sink()`: سجل + Prometheus دائماً، ويُضاف Webhook عند ضبط المتغير؛ إعداد
    غير صالح ينحدر إلى الوجهة المحلية بسطر خطأ واحد (المراقبة لا تُسقط الطلب).
  - `webhook_destination_state()`: يصف الحالة (configured/valid/scheme/loopback/
    token_configured) دون كشف القيمة.
- المتغيرات: `SOFRA_ALERT_WEBHOOK_URL`, `SOFRA_ALERT_WEBHOOK_TOKEN`,
  `SOFRA_ALERT_WEBHOOK_TIMEOUT_SECONDS` (افتراضي 5 ثوانٍ، بحد أقصى 30).

### 2.4 Scheduler — Seam حقيقي وتشغيل معزول

- `app/services/finance/reconciliation_scheduler.py`:
  - `start_worker(*, session_factory=None)` / `_worker_loop(session_factory)`: تسمح
    لبيئة معزولة (Rehearsal أو Harness) بقيادة **الخيط الحقيقي** على قاعدة مؤقتة،
    بينما الإنتاج يمرّر لا شيء فيستخدم مصنع جلسات العملية.
  - `evaluate_alerts(session_factory)`: تقييم التنبيهات بعد كل Tick دون Poller خارجي،
    وأي فشل يُسجَّل بالفئة فقط ولا يمسّ Sweep مالياً.
  - `_heartbeat(..., report=...)`: ينقل نتيجة آخر Sweep المكتمل إلى صف العامل.
- ربط التشغيل: `app/main.py` يستدعي `reconciliation_scheduler.start_worker()` في
  lifespan؛ الخيط يبقى خامداً (Poll فقط) بينما العلم مطفأ.

### 2.5 فحص جاهزية للقراءة فقط

`scripts/refund_readiness_check.py` — JSON واحد يجمع: Provider (حضور المتغيرات + دعم
المنطقة)، Alerts (هل توجد وجهة صالحة)، Scheduler (العلم + حالة التحكم + العمال)،
Migrations (رأس الكود مقابل `alembic_version`)، وDatabase (الجداول المتوقعة، الاستردادات
حسب الحالة، `processing` أكثر من 30 دقيقة، Payment Intents المعلّقة). يرفض أسماء القواعد
المشتركة/الإنتاجية، ولا يطبع أي سر، ولا يكتب في أي قاعدة.

---

## 3. نتائج الاختبارات وأوامرها

```text
# 1) الملفان اللذان كانا فاشلين في الشوط السابق (أُعيدا منفردَين)
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_finance_api.py::test_webhook_signature_replay_and_missing_secret \
  tests/finance/test_scheduler_isolated_worker.py
→ 4 passed, 621 warnings in 42.39s

# 2) بعد توسيع مهلة انتظار صف الـ Heartbeat في اختبار الخيط المعزول
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_scheduler_isolated_worker.py
→ 3 passed, 621 warnings in 22.35s

# 3) Finance suite كاملة (المصدر النهائي للبوابة)
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --disable-warnings tests/finance
→ 315 passed, 0 failed, 621 warnings in 416.66s   (FINANCE_EXIT=0)
  السجل: backend/finance_suite_final.log

# 4) Ruff على كل الملفات الممسوسة في هذا الشوط
.\.venv\Scripts\python.exe -m ruff check \
  app/services/finance/reconciliation_alerts.py \
  app/services/finance/reconciliation_scheduler.py \
  app/services/finance/refund_audit.py app/api/routes/finance.py app/services/payments.py \
  app/services/loyalty/service.py scripts/refund_readiness_check.py \
  scripts/verify_paytabs_refund_sandbox.py scripts/audit_legacy_refunds.py \
  tests/finance/test_alert_webhook_delivery.py tests/finance/test_scheduler_isolated_worker.py \
  tests/finance/test_readiness_probe.py tests/finance/test_refund_audit.py \
  tests/finance/test_paytabs_region.py tests/finance/test_scheduler_migration.py
→ All checks passed!

# 5) رؤوس الترحيل
.\.venv\Scripts\python.exe -m alembic heads
→ n20261127fundingreview (head)          # رأس واحد فقط
```

### 3.1 الاختبارات المضافة/الموسّعة (عدد الحالات بالجمع)

| الملف | العدد | ما يثبته |
| --- | --- | --- |
| `tests/finance/test_alert_webhook_delivery.py` | 10 | تسليم HTTP حقيقي: 1 raise، لا تكرار داخل النافذة، 1 reminder بعد 900 ثانية، 1 resolved؛ التوكن Header لا حمولة؛ لا أسرار ولا URL في الجسم؛ رفض `http` خارج loopback وبيانات الدخول المضمّنة؛ إعداد غير صالح ينحدر للسجل؛ مستقبل ميت لا يُسقط `health()` |
| `tests/finance/test_scheduler_isolated_worker.py` | 3 | Sweeps حقيقية على ملف مؤقت (WAL)؛ Pause يوقف الدفعات الجديدة ويترك `last_run_at`/`COMPLETED` في الـ Heartbeat؛ Pause يبقى بعد Restart؛ Resume يعيد Sweeps؛ Tick متزامن → `skipped_overlap` بلا Sweep مزدوج |
| `tests/finance/test_readiness_probe.py` | 4 | رفض `sofra_dev`، إلزام `--confirm-database`، تقرير فجوات بلا أسرار، وفحص Migrations/الجداول على عنقود PostgreSQL المؤقت |
| `tests/finance/test_refund_audit.py` | 19 | كل تصنيفات التدقيق، «لا يكتب أبداً»، قراءة Snapshot SQLite من طرف إلى طرف، exit 3 عند snapshot فارغ، رفض القواعد المشتركة، تقرير خطأ مخطط بلا Traceback |
| `tests/finance/test_paytabs_region.py` | 22 | منطقة إلزامية Fail-Closed، مضيف لكل منطقة، لا افتراضي ضمني |
| `tests/finance/test_scheduler_migration.py` | 2 | Upgrade/Downgrade على PostgreSQL مؤقت `sofra_test` يُحذف بالكامل؛ Pause محفوظ يمنع الـ downgrade |
| `tests/finance/test_reconciliation_alerts.py` | 13 | raised + resolved عبر Dispatcher حقيقي؛ الافتراضي محلي بلا وجهة خارجية |

### 3.2 إصلاحان حقيقيان أُغلقا في هذا الشوط

1. **`test_webhook_signature_replay_and_missing_secret`** — كان يفشل بـ
   `no such table: loyalty_ledger_entries`. السبب: مُستمع `before_commit` عام في وحدة
   الولاء كان يقرأ جداول الولاء داخل Fixture المالية التي تُنشئ جداول finance فقط.
   أُضيف حارس توفر المخطط (`_loyalty_schema_is_available`) في
   `app/services/loyalty/service.py` يتحقق من الـ dialect ويعود فوراً حين لا تكون جداول
   الولاء موجودة. **سلوك PostgreSQL لم يتغيّر**: المنح بعد تأكيد الدفع يبقى كما هو، ولا
   تتغيّر أي قاعدة نقاط أو استرداد.
2. **سباق Heartbeat في `test_worker_thread_sweeps_pauses_and_resumes`** — التقرير
   يُنشر قبل كتابة صف الـ Heartbeat، فكان انتظار 3 ثوانٍ ينتهي تحت الحمل. رُفع الانتظار
   إلى 10 ثوانٍ (نفس التحقق تماماً، بلا إضعاف أي تأكيد).

---

## 4. أدلة Sandbox الفعلية

**لا توجد أدلة Sandbox، لأن البيئة غير مهيأة أصلاً — والدليل هو الرفض نفسه:**

```text
$ python scripts/verify_paytabs_refund_sandbox.py --check
{
  "variables": {
    "PAYTABS_ENABLED": "missing",
    "PAYTABS_PROFILE_ID": "missing",
    "PAYTABS_SERVER_KEY": "missing",
    "PAYTABS_REGION": "missing",
    "PAYTABS_MODE": "missing"
  }
}
EXIT=2

$ python scripts/verify_paytabs_refund_sandbox.py --confirm-sandbox --sale-reference dummy
Not configured. Missing variables: PAYTABS_ENABLED, PAYTABS_MODE, PAYTABS_PROFILE_ID,
PAYTABS_REGION, PAYTABS_SERVER_KEY
EXIT=2
```

- لم يُرسل أي طلب إلى `secure*.paytabs.com`؛ الحارس يفشل قبل بناء المزود.
- **Full Refund / Partial Refund / Webhook / Signature / الربط بالعملية الأصلية /
  Idempotency الحقيقي:** كلها مثبتة **محلياً** بعقد وتوقيع واختبارات، و**غير مثبتة**
  خارجياً. لا يجوز تحويل أي منها إلى YES بلا اتصال فعلي موثّق.
- ملاحظة تشغيلية: `PAYTABS_MODE` مطلوب لأن PayTabs يخدم Practice وLive من نفس المضيف،
  فالمضيف وحده لا يثبت نوع البروفايل.

---

## 5. نتيجة Historical Audit — والتمييز الصريح

| البند | الحالة |
| --- | --- |
| Dataset تاريخي مصرّح به | **غير موجود** |
| نسخة de-identified | **غير موجودة** |
| Snapshot `sofra_dev` في `.worktrees/integration/backups/` | **موجود لكنه ممنوع** (قاعدة مشتركة، بلا تفويض إزالة هوية) |
| تدقيق تاريخي حقيقي (Real) | **لم يُنفَّذ** |
| تدقيق Synthetic | **نُفِّذ ومُعلَّم بوضوح** |

**ما يثبته الـ Synthetic:** أن الأداة تصنّف فعلياً حالات غير محسومة، وعمليات مكررة
(نفس `provider_reference`)، واختلاف العملة، وتجاوز المبلغ المدفوع، وسجلات يومية ناقصة/
مكررة/غير متوازنة، ونقص الموافقة — على بيانات مُصنَّعة داخل الاختبار.

**ما لا يثبته:** أي شيء عن استردادات SOFRA التاريخية الحقيقية. لهذا:
`Historical Audit Completed = NO`.

**ما يلزم لقلبها إلى YES:** نسخة مالية منزوعة الهوية (أو إذن صريح بالقراءة على نسخة
منفصلة)، ثم:

```text
python scripts/audit_legacy_refunds.py \
  --database-url "postgresql+psycopg://user@127.0.0.1:5432/sofra_refund_audit" \
  --confirm-database sofra_refund_audit --output refund-audit.json
```

مع تفسير: 0 = كل الصفوف المفحوصة سليمة محلياً، 1 = ملاحظات أو تشغيل مُقيَّد، 3 = لا صفوف
(غير حاسم).

---

## 6. دليل وصول التنبيهات

**مسار مُثبت:** `health()` → `AlertDispatcher` → `WebhookAlertSink` → HTTP فعلي.

```text
tests/finance/test_alert_webhook_delivery.py  (10 passed داخل السويت)
  test_webhook_receives_raise_reminder_and_recovery_over_http
    receiver.states() == ["raised"]                       # عند ظهور scheduler_not_running
    +60s  → ["raised"]                                    # لا تكرار
    +901s → ["raised", "reminder"]                        # تذكير واحد بعد 900 ثانية
    +1000s (زوال السبب) → ["raised", "reminder", "resolved"]
  test_webhook_delivery_carries_the_token_as_a_header_and_no_secrets
    Authorization == "Bearer <token>"; لا sk_live / لا SERVER_KEY / لا التوكن في الجسم
  test_webhook_url_validation_rejects_unsafe_targets (5 حالات)
  test_default_sink_uses_the_configured_webhook
  test_invalid_webhook_configuration_degrades_to_the_local_sink
  test_unreachable_endpoint_never_breaks_health
```

**حدود الدليل (وهي سبب بقاء البوابة NO):** المستقبل كان خادماً محلياً على `127.0.0.1`
أنشأه الاختبار. لا وجهة مشغّل حقيقية (Slack/Telegram/PagerDuty/Webhook منشور) في
المشروع أو البيئة، ولم يُرسل أي تنبيه إلى شخص. وصول التنبيهات الحرجة إلى نظام تشغيل
فعلي **غير مثبت**.

**التشغيل الحقيقي يتطلب سطراً واحداً:** `SOFRA_ALERT_WEBHOOK_URL=https://...`
(+ `SOFRA_ALERT_WEBHOOK_TOKEN` إن لزم)، ثم `python scripts/refund_readiness_check.py`
يجب أن يُظهر `alerts.destination.valid = true`. لا تُدخل التوكن في Git.

---

## 7. دليل Scheduler في البيئة المعزولة

**البيئة:** ملف SQLite مؤقت داخل `tmp_path` لكل اختبار، `PRAGMA journal_mode=WAL`،
`timeout=15`، وجلسات على مصنع `sessionmaker` نفسه. **لا قاعدة مشتركة ولا شبكة.**

**ما يعمل فعلياً:** خيط الإنتاج `start_worker` نفسه (اسمه `reconciliation-scheduler`)،
مع استبدال Sweep المواجه للمزود بعدّاد فقط — كل منطق التحكم والـ Heartbeat وSingle-flight
هو الكود الحقيقي.

| السيناريو | النتيجة المثبتة |
| --- | --- |
| Sweeps دورية | 4+ استدعاءات sweep خلال ثوانٍ عند `interval=0.1s` |
| Pause | لا Sweeps جديدة بعد Commit للـ Pause؛ تقرير `skipped_paused`؛ `state=paused` في الـ Heartbeat |
| حفظ التاريخ | `last_run_at` و`last_run_status=completed` يبقيان بعد الـ Pause (لم يُمسحا) |
| Resume | استئناف Sweeps وتقرير `completed` وحالة العامل `running` |
| Restart | Pause محفوظ قبل `stop_worker` يمنع أي Sweep بعد إعادة التشغيل حتى Resume |
| Tick متزامن | الثاني يعيد `skipped_overlap`، والسجل يبقى `["payments"]` مرة واحدة فقط |
| التنبيهات بعد كل Tick | `evaluate_alerts` يُستدعى فعلياً |

**التوازي بين عمليات النشر:** `pg_try_advisory_lock` (مُغطى في اختبارات الوحدة/العقد)
و`SKIP LOCKED` على الصفوف؛ الـ Pause يُقرأ على جلسة قصيرة مستقلة كي يراه العامل التالي.
**Pause لا يقطع دفعة قيد التنفيذ:** التحقق يتم بين الدفعات، وكل دفعة وحدة عمل مُثبَّتة.

**Migration:** `tests/finance/test_scheduler_migration.py` (2 passed) على عنقود PostgreSQL
مؤقت `sofra_test` يُحذف بالكامل بعد الوحدة: التطبيق، الأعمدة والقيود والفهرس، رفض
`state='crashed'`، ورفض الـ downgrade ما دام هناك Pause محفوظ، ثم النجاح بعد Resume.
سلسلة الترحيل الحالية برأس واحد `n20261127fundingreview` (من شوط آخر) و
`m20261126schedulercontrol` تحته مباشرة.

**لماذا البوابة NO:** لم يُنشر العامل، ولا مراقبة، ولا تفعيل. العلم
`SOFRA_RECONCILIATION_SCHEDULER_ENABLED` غير مضبوط، فالخيط المنشور لا ينفّذ شيئاً.

---

## 8. المتطلبات الخارجية التي تعذّر تجاوزها

| المتطلب | لماذا لا يمكن إنجازه من هنا | ما جُهِّز مقابله |
| --- | --- | --- |
| بروفايل PayTabs Practice + `PAYTABS_SERVER_KEY` | سر خارجي؛ لا يجوز استخدام بيانات إنتاج أو إنشاء حساب | Harness كامل + فحص حضور + رفض صريح |
| مرجع بيع Sandbox (`tran_ref`) | يحتاج بطاقة اختبار عبر صفحة الدفع المستضافة (متصفح) | `--sale-reference` جاهز + Self-test للـ Orchestration |
| Snapshot تاريخي منزوع الهوية | لا يوجد تفويض ولا أداة إزالة هوية معتمدة؛ `sofra_dev` ممنوع | أداة تدقيق + تدقيق Synthetic معلَّم |
| وجهة تنبيهات مشغّلة | لا خدمة مراسلة مربوطة بالمشروع ولا إذن بإرسال لشخص | Webhook Sink + إثبات HTTP على loopback + فحص جاهزية |
| نشر/تفعيل Scheduler ومراقبته | قرار مالك + بيئة نشر؛ ممنوع التفعيل على مشترك/إنتاج | Seam + تشغيل معزول + Runbook إعداد |

---

## 9. قرارات لا يمكن اتخاذها دون المالك

1. **تفعيل Scheduler:** `SOFRA_RECONCILIATION_SCHEDULER_ENABLED=true` + الـ cadence
   (`SOFRA_RECONCILIATION_INTERVAL_SECONDS`) + من يراقب الـ Heartbeats.
2. **وجهة التنبيهات:** أي قناة، ومن يستقبل، وما مستوى الإزعاج المقبول ليلاً.
3. **بيانات التدقيق التاريخي:** هل يُصرَّح بنسخة منزوعة الهوية، ومن ينفّذ الإزالة.
4. **إعادة تشغيل الاستردادات القديمة:** كل صف `verified` يحتاج تأكيداً من PayTabs
   (`GET` فقط) قبل اعتباره مسوّى — قرار تشغيلي/تجاري.
5. **السماح بـ Refund تلقائي أم يدوي:** الحد الأقصى للمبلغ، ومن يعتمد.
6. **Partial Refund على مستوى البنود:** هل مطلوب سياسة توزيع (Delivery/Fees) أم المبلغ
   الكلي فقط.
7. **موعد النشر:** وبوابة "Production Ready" لا تُقلب قبل البنود الأربعة أعلاه.

---

## 10. جدول البوابات النهائي

| البوابة | الحالة | الدليل / السبب |
| --- | --- | --- |
| Engineering Complete | **YES** | النقاط الخمس مُغلقة هندسياً: Webhook Sink، Seam للـ Scheduler، Heartbeat يحمل النتيجة، أداة تدقيق محمولة، فحص جاهزية، حارس مخطط الولاء، Harness Sandbox |
| Automated Tests Passed | **YES** | `tests/finance` → **315 passed / 0 failed**، exit 0، 416.66s؛ Ruff نظيف على 15 ملفاً؛ إعادة تشغيل مستهدفة 4 passed ثم 3 passed |
| PayTabs Sandbox Verified | **NO** | لا `PAYTABS_*` في البيئة/العملية؛ `--check` و`--confirm-sandbox` يخرجان بـ 2 قبل أي طلب؛ لا بروفايل Practice ولا `tran_ref` |
| Historical Audit Completed | **NO** | لا Dataset مصرّحاً به ولا نسخة منزوعة الهوية؛ الـ Synthetic لا يُعدّ تاريخياً |
| Alerts Operational | **NO** | لا وجهة مشغّل مضبوطة؛ التسليم مثبت فقط إلى مستقبل loopback أنشأه الاختبار |
| Scheduler Operational | **NO** | تشغيل معزول مثبت، لكن غير منشور/مفعّل/مراقب |
| Operationally Activated | **NO** | لا تفعيل في أي بيئة؛ العلم مطفأ ولا نشر |
| Production Ready | **NO** | يعتمد على الأربعة أعلاه + قرارات المالك (القسم 9) |

**لا بوابة YES هنا بلا دليل قابل للتحقق مذكور أعلاه.**

---

## 11. الملفات (هذا الشوط وما قبله مباشرة)

| الملف | التغيير |
| --- | --- |
| `app/services/finance/reconciliation_alerts.py` | `WebhookAlertSink`، `CompositeAlertSink`، `default_sink()` مدفوع بالبيئة، `webhook_destination_state()` |
| `app/services/finance/reconciliation_scheduler.py` | حقن `session_factory`، `_worker_loop(session_factory)`، `evaluate_alerts(session_factory)`، Heartbeat يحمل التقرير المكتمل |
| `app/services/finance/refund_audit.py` | قراءة `orders.payment_status` بعمود واحد (يعمل على Snapshot بلا PostGIS) |
| `app/services/loyalty/service.py` | حارس توفر جداول الولاء قبل المستمع العام (SQLite في الاختبارات فقط) |
| `app/api/routes/finance.py` | رسالة 502 ثابتة لا تعيد نص المزود |
| `app/services/payments.py` | `PAYTABS_REGION` إلزامي + خريطة مضيفين بلا افتراضي |
| `scripts/refund_readiness_check.py` | **جديد** — فحص جاهزية JSON للقراءة فقط مع بوابات رفض |
| `scripts/verify_paytabs_refund_sandbox.py` | Harness Sandbox (create + query، رفض الإنتاج/المبالغ الكبيرة، بلا أسرار) |
| `scripts/audit_legacy_refunds.py` | تدقيق للقراءة فقط + رمز خروج 3 للحالة غير الحاسمة |
| `tests/finance/test_alert_webhook_delivery.py` | **جديد** — 10 حالات تسليم HTTP حقيقي |
| `tests/finance/test_scheduler_isolated_worker.py` | **جديد** — 3 حالات خيط حقيقي معزول |
| `tests/finance/test_readiness_probe.py` | **جديد** — 4 حالات بوابات وPostgres |
| `tests/finance/test_refund_audit.py` | موسّع — 19 حالة شاملة القراءة من Snapshot |
| `tests/finance/test_paytabs_region.py` | 22 حالة للمنطقة Fail-Closed |
| `tests/finance/test_scheduler_migration.py` | إثبات Upgrade/Downgrade على PostgreSQL مؤقت |
| `tests/finance/test_reconciliation_alerts.py` | raised + resolved + الافتراضي المحلي |
| `tests/finance/test_finance_api.py` | عدم تسريب نص المزود + عدم تسريب رسالة الـ Webhook |
| `backend/docs/FREEBUFF_REFUND_AUTONOMOUS_FINAL_CLOSURE_REPORT.md` | هذا التقرير |

لم يُلمس: البوت، Flutter، Admin Dashboard، Docker volumes، `sofra_dev`، أي قاعدة مشتركة
أو إنتاجية، أي Migration قائمة، أو منطق Order/Discount/Loyalty/Pricing.

---

## 12. إقرارات السلامة

- لم يُرسل أي طلب إلى PayTabs، ولم يُنفَّذ Capture أو Refund حقيقي، ولم تُستخدم بيانات
  إنتاج.
- لم تُفتح `sofra_dev` ولا النسخة الاحتياطية المشتركة، ولم تُطبَّق Migration على أي قاعدة
  مشتركة؛ اختبارات الترحيل على عنقود PostgreSQL مؤقت يُحذف بالكامل.
- لم يُفعَّل Scheduler في أي بيئة؛ التشغيل الوحيد كان خيطاً داخل اختبار على ملف مؤقت.
- لم تُرسل أي رسالة أو تنبيه إلى شخص؛ التسليم الوحيد كان إلى مستقبل HTTP محلي.
- لا أسرار جديدة ولا قيم اعتماد في الاختبارات أو السجلات أو هذا التقرير؛ ولا يُطبع أي
  متغير إلا باسمه وحالته (set/missing).
- لم يُنفَّذ أي أمر Git (add/commit/push/reset/clean/checkout/restore).
- الاختبارات لم تُضعَّف: التعديل الوحيد على اختبار قائم هو توسيع مهلة انتظار صف
  Heartbeat من 3 إلى 10 ثوانٍ مع نفس التأكيدات.
