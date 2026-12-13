# FREEBUFF — Scheduler Final Readiness Report

**التاريخ:** 2026-11-28
**المصدران المدموجان:**
1. `backend/docs/FREEBUFF_SCHEDULER_CONTROLLED_ACTIVATION_REPORT.md` (2026-11-27)
2. `backend/docs/FREEBUFF_SCHEDULER_POSTGRES_CONCURRENCY_PROOF_REPORT.md` (2026-11-28)

**الغرض:** تقرير نهائي واحد يجمع الأدلة الهندسية والتشغيلية، ويفصل بينهما بوضوح،
ويعطي حكماً صريحاً على الجاهزية والتفعيل. لا يضيف هذا التقرير أي تفعيل أو اختبار
جديد؛ هو تجميع وتصنيف لما أُثبت فعلاً.

---

## 0. الحكم النهائي

| المحور | الحكم |
|---|---|
| **Engineering** | **PASS** — بدائيات PostgreSQL المختبرة (Advisory Lock، SKIP LOCKED) وسلوك Scheduler المختبر (Pause، CAS، Heartbeat، Fail-closed) لها دليل منفَّذ. **Worker concurrency عبر عمليات مستقلة = NOT PROVEN** (كل الاختبارات داخل عملية Python واحدة، §3.1). |
| **Operational Readiness** | **BLOCKED** — لا وجهة تنبيهات، لا اعتماد PayTabs، لا نشر/مراقبة، لا بيانات مراجعة تاريخية. |
| **Activation** | **NOT ACTIVATED** — `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` غير مضبوط في أي بيئة. |

**نطاق حكم Engineering:** الـ PASS يغطي **بدائيات PostgreSQL** (Advisory Lock،
SKIP LOCKED) و**سلوك Scheduler المختبر** (Pause، CAS، Heartbeat، Fail-closed).
**Worker concurrency عبر عمليات مستقلة = NOT PROVEN**: كل أدلة التزامن داخل
**عملية Python واحدة** بجلسات اتصال متعددة، لا عبر عمليتي نظام مستقلتين.
هذا حدّ في مستوى الإثبات، لا في الآلية (§3.1).

---

## 1. نطاق الدمج وحدوده

هذا التقرير **لا**:
- يعيد تشغيل Finance suite الكاملة (315 اختباراً) — تُذكر نتيجتها السابقة كدليل تاريخي فقط.
- يغيّر أي سياسة Scheduler أو آلية Global Pause.
- يفعّل Scheduler أو يرسل تنبيهات حقيقية أو ينفّذ Payment/Refund.
- يلمس `sofra_dev` أو أي قاعدة مشتركة أو إنتاجية.
- ينفّذ أي عملية Git.

الملفات التي أُضيفت عبر الأشواط الثلاثة (كلها غير متتبَّعة في Git):
| الملف | النوع |
|---|---|
| `backend/tests/finance/test_scheduler_postgres_concurrency.py` | اختبارات (9) |
| `backend/docs/FREEBUFF_SCHEDULER_CONTROLLED_ACTIVATION_REPORT.md` | تقرير |
| `backend/docs/FREEBUFF_SCHEDULER_POSTGRES_CONCURRENCY_PROOF_REPORT.md` | تقرير |
| `backend/docs/FREEBUFF_SCHEDULER_FINAL_READINESS_REPORT.md` | هذا التقرير |

لم يُعدَّل أي ملف إنتاجي (`app/` أو `migrations/`) في أي من هذه الأشواط.

---

## 2. الأدلة الهندسية

### 2.1 Migration وسلسلة Alembic — PASS

| البند | الدليل |
|---|---|
| رأس واحد بلا تفرّع | `alembic heads` → `o20261127loyaltyreviewreveal (head)` — أُعيد التحقق في هذا الشوط |
| سلسلة Scheduler | `l20261126financecustody → m20261126schedulercontrol → n20261127fundingreview → o20261127loyaltyreviewreveal` |
| upgrade ثم downgrade | `tests/finance/test_scheduler_migration.py` — **2 passed, 35.95s** |
| downgrade مرفوض مع Pause محفوظ | `_assert_downgrade_safe` يرفض الحذف عندما يوجد صف pause |
| الجدولان | `finance_scheduler_control` + `finance_scheduler_workers` |
| القاعدة | PostgreSQL مؤقت ومعزول فقط (`tests/ephemeral_postgres.py`) |

**لا seed لصف التحكّم:** غياب الصف = `running`. هذا يعني أن الترحيل وحده لا يوقف
أي شيء، ولذلك خطوة التفعيل الأولى يجب أن تكون تثبيت Pause صريحة قبل رفع العلم.

### 2.2 Global Pause و CAS و Heartbeat — PASS

| الآلية | الدليل |
|---|---|
| Global Pause مدعوم بقاعدة البيانات | `set_state` على `finance_scheduler_control`، مرئي عبر جلسات مستقلة |
| Pause يمنع بدء دفعات جديدة | `run_once(honor_pause=True)` يقرأ الحالة قبل كل Sweep |
| Pause لا يفسد المعاملة الجارية | `test_pause_arriving_mid_sweep` — الإيقاف على حدود الدفعة، لا داخل معاملة |
| CAS (منع الكتابة المفقودة) | `expected_version` + `_CAS_ATTEMPTS=4` + `ControlVersionConflict` |
| Heartbeat | `record_heartbeat` + `worker_report` بحالات `ok / not_converged / stale`، TTL 180s |
| Worker failure | `stop_worker()` + `finally` يحرّر القفل الاستشاري |
| Admin endpoints | `GET/POST /finance/provider/reconciliation/scheduler`، و`.../scheduler/pause`، و`.../scheduler/resume`، و`.../scheduler/health`، كلها `get_admin_user` |

**الأعداد الفعلية:** `test_scheduler_control.py` = 18 passed؛ `test_scheduler_isolated_worker.py` = 3 passed؛
`test_scheduler_migration.py` = 2 passed → **23 اختبار Scheduler** داخل الـ 315.

### 2.3 Advisory Lock — قياس فعلي (كان سابقاً «على مستوى العقد») — PASS

المفتاح: `ADVISORY_LOCK_KEY = 0x534F46525245434F` = **6003094147689694031** (64-bit).

| السيناريو | النتيجة الفعلية |
|---|---|
| جلسة A تأخذ القفل | `pg_try_advisory_lock` → `True` |
| جلسة B على backend مستقل تحاول | `False` — لم يُمنح |
| `pg_locks` مجمّعاً على المفتاح | صف واحد ممنوح فقط |
| بعد `pg_advisory_unlock` | العدّاد → 0، وB تأخذ القفل |
| `pg_terminate_backend` على المالك | القفل يتحرّر تلقائياً، وB تأخذ القفل |

**مستوى التشغيل:** كل الأطراف هنا **جلسات اتصال (sessions)** داخل عملية Python
واحدة؛ لم تُشغَّل worker processes مستقلة.

**ملاحظة الـ pool (سلوك حقيقي، ليس خللاً):** إغلاق اتصال يعيده إلى الـ pool
**لا** ينهي الـ backend، فالقفل يبقى ممنوحاً. ولهذا `run_once` يحرّر القفل صراحةً
في `finally` قبل إعادة الاتصال. أي مسار يتخطى هذا التحرير (استثناء قاتل أو إيقاف
عملية) يترك القفل حتى انتهاء الـ backend — وهو ما يغطيه `finally` + `stop_worker()`.
**لا تغيير مطلوب**؛ السلوك موثَّق ومقصود.

### 2.4 SKIP LOCKED — قياس فعلي (كان سابقاً «بالفحص») — PASS

| السيناريو | النتيجة الفعلية |
|---|---|
| جلستان تطلبان صفاً واحداً | A تحصل على `[1]`، B على `[2]` — تقاطع = ∅ |
| B تتجاوز صف A المقفول | تعيد صفاً آخر متاحاً في < 1s (لا تنتظر) |
| rollback بعد الإمساك | الصف يعود متاحاً، B تمسكه، عدد الصفوف ثابت = 3 |
| انقطاع الجلسة (`pg_terminate_backend`) | الصف يعود متاحاً، B تمسكه، لا صف مفقود |

**مستوى التشغيل:** جلستان داخل عملية Python واحدة؛ لا worker processes مستقلة.
| استعلامات الإنتاج | 3 استعلامات ملتقطة تحمل `FOR UPDATE OF ... SKIP LOCKED` |

**نص SQL الفعلي الملتقط (من `FinanceService`):**
```text
-- reconcile_provider_pending_intents
... FROM finance_payment_intents WHERE ... LIMIT %(param_1)s::INTEGER
FOR UPDATE OF finance_payment_intents SKIP LOCKED

-- reconcile_provider_pending_refunds
... FROM finance_refunds JOIN finance_payment_intents ... LIMIT %(param_1)s::INTEGER
FOR UPDATE OF finance_refunds SKIP LOCKED

-- expire_stale_payment_intents
... FROM finance_payment_intents WHERE ... LIMIT %(param_1)s::INTEGER
FOR UPDATE OF finance_payment_intents SKIP LOCKED
```

الاستدعاءات نُفِّذت على جداول فارغة: **صفر اتصال بمزوّد، صفر تغيير في صف مالي.**

### 2.5 منع التكرار و Fail-closed — PASS

| البند | الدليل |
|---|---|
| منع التكرار | مفاتيح idempotency + آلة حالات الاسترداد ترفض إعادة الإرسال |
| Single-flight | `skipped_overlap` عند تداخل tick، دون Sweep ثانٍ |
| Fail-closed | `skipped_control_unavailable` عند تعذّر قراءة التحكّم |
| العلم المطفأ | `skipped_disabled` قبل فتح أي جلسة قاعدة بيانات |
| التنبيهات | 14 كوداً، `AlertDispatcher` (raised / reminder@900s / resolved) |

### 2.6 بوابات الهندسة

| البوابة | الحالة | الدليل |
|---|---|---|
| Migration Chain Integrity | **PASS** | رأس واحد + upgrade/downgrade على PG مؤقت |
| Global Pause | **PASS** | 18 اختبار تحكّم |
| CAS | **PASS** | `ControlVersionConflict` + 4 محاولات |
| Heartbeat | **PASS** | `ok / not_converged / stale`، TTL 180 |
| Advisory Lock | **PASS** | 4 اختبارات قياس على PG حقيقي |
| SKIP LOCKED | **PASS** | 5 اختبارات (4 سلوك + 1 يلتقط 3 استعلامات إنتاج) |
| منع التكرار | **PASS** | idempotency + آلة حالات |
| Worker failure / Restart | **PASS** | 3 اختبارات isolated worker |
| Fail-closed | **PASS** | `skipped_control_unavailable` |
| Pause mid-flight | **PASS** | الإيقاف على حدّ الدفعة |
| اختبارات آلية | **PASS** | 315 passed / 0 failed (574.80s) + 9 concurrency + Ruff نظيف |

---

## 3. حدود الأدلة — بدقة

### 3.1 الاختبارات داخل عملية Python واحدة

**كل** اختبارات التزامن (Advisory Lock و SKIP LOCKED) نُفِّذت داخل **عملية Python
واحدة**، باستخدام اتصالات وجلسات SQLAlchemy مستقلة (backends منفصلة على الخادم).
لم تُشغَّل عمليتان نظام مستقلتان (processes) تتنافسان على القفل أو على الصفوف.

**لماذا هذا مقبول كدليل هندسي:** القفل الاستشاري و`SKIP LOCKED` آليتان على مستوى
خادم PostgreSQL، لا على مستوى العملية. جلستان مستقلتان لهما نفس السلوك الذي
لعمليتين مستقلتين. **لكن** هذا يبقى حدّاً في الإثبات: لم يُقس أي تداخل بين عمليات
OS، ولا أي سلوك تحت جدولة نظام تشغيل حقيقية.

**ما يلزم لإغلاق هذا الحدّ:** اختبار `multiprocessing` أو عمليتا `python -c` منفصلتان
تتنافسان على نفس القاعدة المؤقتة، مع قياس زمن الانتظار والتقاطع. هذا لم يُنفَّذ.

### 3.2 ما لم يُقس أصلاً

| الحدّ | التفصيل |
|---|---|
| تزامن على صفوف مالية حقيقية | التزامن على جدول عمل معزول، والمسار المالي أُثبت بالاستعلام فقط |
| حمل عالٍ | جلستان فقط، لا مئات الصفوف ولا قياس زمن استجابة |
| تعدد العمليات | §3.1 |
| زمن الترحيل تحت حمل إنتاجي | Migration على قاعدة فارغة مؤقتة |
| سلوك PostgreSQL تحت انقطاع شبكة | استُخدم `pg_terminate_backend`، لا فصل شبكة فعلي |

### 3.3 الأدلة التاريخية المنقولة

نتيجة **315 passed / 0 failed / 574.80s** تعود إلى تشغيل سابق في 2026-11-27، ولم
تُعَد في هذا الشوط (بناءً على تعليمات عدم إعادة تشغيل Finance suite بلا سبب).
الاختبارات التسعة الجديدة شُغّلت مرتين متتاليتين: **9 passed** في 19.10s و19.04s،
`exit 0`، وRuff نظيف.

---

## 4. الأدلة التشغيلية وحالة البيئة

### 4.1 المتغيرات — مقيسة الآن (الأسماء فقط، بلا قيم)

| المتغير | الحالة في `backend/.env` | الحالة في بيئة العملية |
|---|---|---|
| `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` | غائب | غائب |
| `SOFRA_RECONCILIATION_INTERVAL_SECONDS` | غائب | غائب |
| `SOFRA_RECONCILIATION_BATCH_LIMIT` | غائب | غائب |
| `SOFRA_RECONCILIATION_MAX_ROWS_PER_RUN` | غائب | غائب |
| `SOFRA_RECONCILIATION_MAX_RUNTIME_SECONDS` | غائب | غائب |
| `SOFRA_RECONCILIATION_BACKOFF_BASE_SECONDS` | غائب | غائب |
| `SOFRA_RECONCILIATION_BACKOFF_CAP_SECONDS` | غائب | غائب |
| `SOFRA_RECONCILIATION_HEARTBEAT_TTL_SECONDS` | غائب | غائب |
| `SOFRA_ALERT_WEBHOOK_URL` | غائب | غائب |
| `SOFRA_ALERT_WEBHOOK_TOKEN` | غائب | غائب |
| `SOFRA_ALERT_WEBHOOK_TIMEOUT_SECONDS` | غائب | غائب |
| `PAYTABS_*` (5 متغيرات) | غائب | غائب |
| `SOFRA_ENVIRONMENT` | غائب | غائب |
| **إجمالي مفاتيح `.env`** | **8** (Auth + `DATABASE_URL`) | — |

**إثبات أن العلم المطفأ يمنع أي Sweep:** `run_once()` مع الإعدادات الحالية يعيد
`skipped_disabled` **قبل** فتح أي جلسة قاعدة بيانات. لا اتصال، لا استعلام، لا Sweep.

### 4.2 فجوة في `.env.example` (مقيسة)

`.env.example` يحتوي `PAYTABS_ENABLED / PROFILE_ID / SERVER_KEY / REGION /
CALLBACK_URL / RETURN_URL` — لكنه **لا يحتوي**:
- `PAYTABS_MODE` (متطلب فعلي في `scripts/refund_readiness_check.py`).
- أي متغير `SOFRA_RECONCILIATION_*`.
- أي متغير `SOFRA_ALERT_WEBHOOK_*`.

هذه فجوة توثيقية حقيقية: مشغّل جديد لن يجد في القالب ما يفعّله. لا تُغيّر أي سياسة،
لكن يجب إضافتها قبل أي تفعيل.

### 4.3 مخرجات فحص الجاهزية

`scripts/refund_readiness_check.py` → **exit 1**، مع حجب:

| الفحص | الحالة |
|---|---|
| `provider` | 5 متغيرات PayTabs مفقودة |
| `alerts` | `SOFRA_ALERT_WEBHOOK_URL` غير مضبوط، لا وجهة |
| `scheduler` | العلم مطفأ (متوقع قبل التفعيل) |
| `database` | لا `DATABASE_URL` للفحص |
| `ready_for_sandbox_rehearsal` | `false` |

---

## 5. متطلبات التشغيل المتبقية (قائمة محدَّثة)

### 5.1 PayTabs Sandbox — BLOCKED

| المتطلب | الحالة |
|---|---|
| `PAYTABS_ENABLED` | مفقود |
| `PAYTABS_PROFILE_ID` | مفقود |
| `PAYTABS_SERVER_KEY` | مفقود |
| `PAYTABS_REGION` | مفقود |
| `PAYTABS_MODE` | مفقود |
| ملف اعتماد Sandbox (Practice profile) | غير مُنشأ |
| `PAYTABS_MODE` في `.env.example` | **غائب** (§4.2) |

**الأثر:** أي مصالحة ستنتج `provider_not_configured` فقط. لا يمكن إثبات أي مسار
مالي حقيقي قبل توفير هذه الاعتمادات.

### 5.2 التنبيهات — BLOCKED

| المتطلب | الحالة |
|---|---|
| `SOFRA_ALERT_WEBHOOK_URL` | مفقود |
| `SOFRA_ALERT_WEBHOOK_TOKEN` | مفقود (اختياري لكن موصى به) |
| `SOFRA_ALERT_WEBHOOK_TIMEOUT_SECONDS` | مفقود (له افتراضي) |
| وجهة HTTPS فعلية | غير موجودة |
| مستقبل on-call | غير محدد |
| قواعد تنبيه منشورة في نظام مراقبة | غير موجودة |
| `webhook_destination_state()` | `configured: False` |

**ملاحظة:** تسليم الـ Webhook مُثبت على loopback فقط (10 اختبارات). لا تنبيه حقيقي
أُرسل إلى شخص.

### 5.3 المراجعة التاريخية — BLOCKED

| المتطلب | الحالة |
|---|---|
| مجموعة بيانات تدقيق تاريخية (de-identified) | **غير مصرّح بها** |
| `SOFRA_AUDIT_DATABASE_URL` | مفقود |
| إعادة تشغيل مصالحة على بيانات تاريخية | غير ممكنة |

**الأثر:** لا يمكن إثبات أن المصالحة تتعامل بشكل صحيح مع تراكم قديم من الصفوف
المعلّقة، ولا قياس معدل الأخطاء على بيانات واقعية.

### 5.4 المراقبة — BLOCKED

| المتطلب | الحالة |
|---|---|
| scrape على `/metrics` | غير مُهيّأ |
| لوحة `sofra_reconciliation_*` | غير منشورة |
| تنبيه على `scheduler_not_running` | غير موجود |
| تنبيه على `provider_not_configured` | غير موجود |
| تنبيه على `stuck_refunds` | غير موجود |
| تنبيه على `heartbeat stale` | غير موجود |

**ملاحظة:** المقاييس نفسها موجودة في الكود (gauges + عدّادات)، لكن لا نظام مراقبة
يزحفها. المراقبة «متاحة تقنياً، غير مُفعّلة تشغيلياً».

### 5.5 النشر — BLOCKED

| المتطلب | الحالة |
|---|---|
| تفويض نشر إنتاجي مستقل | غير موجود |
| بيئة staging/preview | غير مهيّأة |
| `alembic upgrade` على قاعدة الهدف | لم يُنفَّذ |
| إعادة تشغيل العملية بعد الترحيل | لم تُنفَّذ |
| قياس الدورة الأولى في بيئة منشورة | لم تُنفَّذ |

---

## 6. خطة التفعيل التدريجي (مُجمّعة، غير منفَّذة)

**لا تُنفَّذ أي خطوة قبل اجتياز كل متطلبات §5.**

| المرحلة | الإجراء | معيار النجاح |
|---|---|---|
| 0 — تحضير | تثبيت `pause` صريحة عبر `POST .../scheduler/pause` قبل رفع العلم | صف تحكّم موجود بـ `state='paused'` |
| 1 — Sandbox | توفير `PAYTABS_*` + اعتماد Practice profile | `refund_readiness_check.py` → `ready_for_sandbox_rehearsal: true` |
| 2 — مراقبة | توفير وجهة تنبيهات + قواعد + scrape | تنبيه تجريبي يصل إلى وجهة loopback |
| 3 — ترحيل | `alembic upgrade head` على قاعدة staging | `alembic current` = الرأس |
| 4 — تفعيل مختبَر | رفع العلم في staging مع `INTERVAL=300`، `BATCH=20` | دورات متتالية، heartbeat `ok`، صفر `provider_not_configured` غير متوقع |
| 5 — مراجعة | مراجعة الأدلة التشغيلية من staging | موافقة صريحة على الإنتاج |
| 6 — إنتاج | تفويض نشر مستقل + رفع العلم | مراقبة 24 ساعة، صفر `stuck_processing` |

**المهام المفعّلة عند التفعيل:** `reconcile_provider_pending_intents` و
`reconcile_provider_pending_refunds` فقط. لا إرسال استرداد جديد، لا التقاط دفع،
لا مهام أخرى.

---

## 7. خطة الإيقاف والتراجع

**الإيقاف الفوري (ثوانٍ):**
1. `POST /finance/provider/reconciliation/scheduler/pause` مع `expected_version`
   → الحالة `paused` في القاعدة، كل العمال يتوقفون عند حدّ الدفعة التالية.
2. التحقق: `GET .../scheduler` → `state='paused'`، و`GET .../health` → لا Sweep جديد.
3. إن تعذّر الـ endpoint: `UPDATE finance_scheduler_control SET state='paused',
   state_version = state_version + 1, updated_at = now()
   WHERE key='reconciliation_scheduler'` في **جملة واحدة ذرّية**. لا تُصدر
   `UPDATE` يغيّر `state` دون زيادة `state_version` وتحديث `updated_at`، لأن ذلك
   يتجاوز CAS ويترك النسخة قديمة، فيرفض الـ API اللاحق أو يكتب فوقها.

**التراجع الكامل (دقائق):**
1. `pause` ثم انتظار انتهاء الدفعة الجارية (لا قطع داخل معاملة).
2. إزالة `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` وإعادة تشغيل العملية.
3. التحقق: `run_once` → `skipped_disabled`.
4. إبقاء الجدولين — لا حذف بيانات. `alembic downgrade` **مرفوض** مع Pause محفوظ
   (حماية مقصودة).
5. إبقاء التنبيهات فعّالة حتى بعد الإيقاف (لا تُطفئ الوجهة).

**تراجع التنبيهات:** إزالة `SOFRA_ALERT_WEBHOOK_URL` تُرجع `default_sink()` إلى
logging فقط في التقييم التالي، بلا إعادة تشغيل. عنوان غير صالح يُخفَّض إلى الـ
local sink بسطر خطأ واحد ولا يُسقط الطلب.

---

## 8. تصنيف البوابات النهائي

### 8.1 هندسية

| البوابة | الحالة | الدليل |
|---|---|---|
| Migration / Alembic | **PASS** | رأس واحد + upgrade/downgrade |
| Global Pause | **PASS** | 18 اختبار |
| CAS | **PASS** | تعارض الإصدار + 4 محاولات |
| Heartbeat | **PASS** | `ok/not_converged/stale` |
| Advisory Lock | **PASS** | 4 اختبارات على PG حقيقي |
| SKIP LOCKED | **PASS** | 5 اختبارات (4 سلوك + 1 يلتقط 3 استعلامات إنتاج) |
| منع التكرار | **PASS** | idempotency + آلة حالات |
| Worker failure / Restart | **PASS** | 3 اختبارات isolated |
| Fail-closed | **PASS** | `skipped_control_unavailable` |
| Pause mid-flight | **PASS** | الإيقاف على حدّ الدفعة |
| اختبارات آلية | **PASS** | 315 + 9، Ruff نظيف |
| **Worker concurrency عبر عمليات مستقلة** | **NOT PROVEN** | حدّ موثَّق (§3.1)؛ كل الاختبارات داخل عملية Python واحدة |

### 8.2 تشغيلية

| البوابة | الحالة | السبب |
|---|---|---|
| PayTabs Sandbox | **BLOCKED** | 5 متغيرات + اعتماد مفقود |
| التنبيهات | **BLOCKED** | لا وجهة، لا مستقبل on-call |
| المراجعة التاريخية | **BLOCKED** | لا بيانات مصرّح بها |
| المراقبة | **BLOCKED** | لا scrape ولا قواعد |
| النشر | **BLOCKED** | لا تفويض ولا بيئة |
| تفعيل Scheduler | **NOT ACTIVATED** | العلم مطفأ، لا Sweep |

---

## 9. الحكم النهائي

```
Engineering:            PASS  (PostgreSQL primitives + Scheduler behaviour)
  └─ Worker concurrency across independent processes: NOT PROVEN  (حدّ موثَّق، لا فشل)
Operational Readiness:  BLOCKED
Activation:             NOT ACTIVATED
```

**التبرير:** بدائيات PostgreSQL (Advisory Lock، SKIP LOCKED) وسلوك Scheduler
المختبر مُنفَّذة ومُختبرة بأدلة قابلة لإعادة التشغيل، بما فيها الفجوتان اللتان
كانتا «على مستوى العقد/الفحص» وأصبحتا قياساً فعلياً. ما لم يُثبت هو تشغيل
العمال عبر عمليات نظام مستقلة. لكن الجاهزية
التشغيلية تعتمد على خمسة مدخلات خارجية غائبة تماماً: اعتماد PayTabs، وجهة تنبيهات،
بيانات مراجعة تاريخية، مراقبة منشورة، وتفويض نشر. لا يمكن لأي قدر من الاختبار
المحلي أن يغلق هذه الفجوات، ولذلك يبقى Scheduler متوقفاً.

**ما يلزم لقلب الحكم التشغيلي إلى PASS:** توفير الخمسة أعلاه، ثم اجتياز المراحل
1–5 من §6 في بيئة staging مع مراقبة فعلية.

---

## 10. إقرارات السلامة

- لم يُفعَّل Scheduler في أي بيئة؛ `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` غير مضبوط.
- لم يُرسل أي تنبيه حقيقي؛ تسليم الـ Webhook مُختبر على loopback فقط.
- لم يُنفَّذ أي Payment أو Refund؛ صفر اتصال بمزوّد.
- لم تُلمس `sofra_dev` ولا أي قاعدة مشتركة أو إنتاجية.
- لم تُنفَّذ أي عملية Git (add/commit/push/reset/checkout/restore).
- لم يُخفَّ أي إخفاق: 315 + 9 اختبارات ناجحة، والبوابات المحجوبة مذكورة صراحة.
- لم تُعدَّل سياسات Scheduler أو Global Pause.
- لم يُعَد تشغيل Finance suite الكاملة في هذا الشوط.

---

## 11. أوامر الأدلة

المجلد: `backend/`

```text
# 1) رأس الترحيل
$ ./.venv/Scripts/python.exe -m alembic heads
o20261127loyaltyreviewreveal (head)

# 2) اختبارات Scheduler (23 حالة)
$ ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
    tests/finance/test_scheduler_migration.py \
    tests/finance/test_scheduler_control.py \
    tests/finance/test_scheduler_isolated_worker.py
23 passed

# 3) اختبارات التزامن على PostgreSQL حقيقي (9 حالات)
$ ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
    tests/finance/test_scheduler_postgres_concurrency.py
9 passed, 621 warnings in 19.10s   (إعادة: 19.04s)

# 4) Ruff
$ ./.venv/Scripts/python.exe -m ruff check \
    app/services/finance/reconciliation_scheduler.py \
    app/services/finance/scheduler_control.py \
    app/services/finance/reconciliation_alerts.py \
    app/api/routes/finance.py \
    tests/finance/test_scheduler_postgres_concurrency.py
All checks passed!

# 5) فحص الجاهزية (exit 1 متوقع قبل توفير المتطلبات)
$ ./.venv/Scripts/python.exe scripts/refund_readiness_check.py
```

**تحذير:** تشغيل اختبارات التزامن ينشئ عنقود PostgreSQL مؤقتاً ويطبّق سلسلة Alembic
كاملاً. لا تضبط `TEST_DATABASE_URL` إلى قاعدة مشتركة.
