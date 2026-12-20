# FREEBUFF — PostgreSQL Scheduler Concurrency Proof

**يتبع:** `backend/docs/FREEBUFF_SCHEDULER_CONTROLLED_ACTIVATION_REPORT.md` (§8.1 — الفجوتان المتبقيتان)
**التاريخ:** 2026-11-28
**النطاق:** إغلاق فجوتي الإثبات فقط — Advisory Lock و SKIP LOCKED — على PostgreSQL حقيقي ومعزول.

---

## 0. خلاصة تنفيذية

الفجوتان اللتان كانتا مُصنَّفتين سابقاً «مُثبتتان على مستوى العقد/الفحص لا القياس» أُغلقتا بقياس فعلي:

| البند | الحالة | الدليل |
|---|---|---|
| Advisory Lock — حصرية بين اتصالين مستقلين | **PASS** | `test_advisory_lock_is_exclusive_between_independent_connections` |
| Advisory Lock — يصبح متاحاً بعد التحرير | **PASS** | `test_advisory_lock_becomes_available_after_explicit_release` |
| Advisory Lock — سلوك انقطاع الاتصال | **PASS** | `test_advisory_lock_is_released_when_the_connection_is_dropped` |
| SKIP LOCKED — لا معالجة مزدوجة للصف نفسه | **PASS** | `test_two_workers_never_claim_the_same_row` |
| SKIP LOCKED — العامل الثاني يتجاوز المقفول | **PASS** | `test_second_worker_skips_the_locked_row_without_waiting` |
| SKIP LOCKED — لا فقدان عمل بعد rollback | **PASS** | `test_work_is_not_lost_after_a_worker_rollback` |
| SKIP LOCKED — لا فقدان عمل بعد انقطاع العامل | **PASS** | `test_work_is_not_lost_after_a_worker_connection_is_dropped` |
| استعلامات الإنتاج تحمل `FOR UPDATE ... SKIP LOCKED` | **PASS** | `test_production_sweeps_emit_skip_locked_on_postgresql` + SQL مقتبس §4.6 |

**النتيجة:** `9 passed, 0 failed` — تشغيلان متتاليان (19.10s و 19.04s)، `exit 0`، Ruff نظيف.
**لم يُفعَّل Scheduler.** لم يُرفع أي علم، ولم يُرسل تنبيه، ولم يُنفَّذ Refund/Payment، ولم تُنفَّذ أي عملية Git.

---

## 1. القيود الملتزَم بها

1. **قاعدة مؤقتة ومعزولة فقط** — عنقود PostgreSQL 18 يُنشأ في مجلد مؤقت في نظام التشغيل، على منفذ loopback عشوائي، باسم `sofra_test`، ويُحذف بالكامل في نهاية الجلسة. لم يُلمس `sofra_dev` ولا أي قاعدة مشتركة أو إنتاجية.
2. **لم تُشغَّل Finance suite الكاملة** — شُغّل الملف الجديد فقط (9 اختبارات).
3. **لم يُرفع `SOFRA_RECONCILIATION_SCHEDULER_ENABLED`** ولم يُستدعَ `start_worker()` ولا `run_once()`.
4. **لا تنبيهات فعلية** — لا `SOFRA_ALERT_WEBHOOK_URL`، ولا تسليم HTTP.
5. **لا Refund/Payment حقيقي** — الاستدعاءات الثلاثة في §4.6 نُفِّذت على جداول فارغة، فلم تُفتح أي جلسة مع مزوّد ولم يتغيّر أي صف مالي.
6. **لا Git operations** — الملفان الجديدان غير مُتتبَّعين (`??`).
7. **لا تغيير في سياسات Scheduler أو Global Pause** — لم يُعدَّل أي ملف إنتاجي. الاختبار كشف سلوكاً يستحق التوثيق (§3.3) لكنه ليس خللاً يستدعي تغيير سياسة.

---

## 2. البيئة والاتصالات

| العنصر | القيمة الفعلية |
|---|---|
| المصدر | `backend/tests/ephemeral_postgres.py` → `ephemeral_test_database()` |
| العنقود | PostgreSQL 18 في `%TEMP%\sofra-full-suite-pg-*` |
| المنفذ | loopback عشوائي (مثال من تشغيل البروب: `127.0.0.1:62188`) |
| القاعدة | `sofra_test` بدور `sofra` (NOSUPERUSER / NOCREATEDB / NOCREATEROLE) |
| السلسلة | `alembic upgrade head` → `o20261127loyaltyreviewreveal` |
| الحذف | `pg_ctl -m fast stop` + `shutil.rmtree` في `finally` |
| منفذ مشترك ممنوع | `55620` — مؤكَّد في `_free_port()` |

**الاتصالات المتزامنة داخل الاختبارات:**

| الاختبار | الاتصالات | العلاقة |
|---|---|---|
| `..._exclusive_between_independent_connections` | 2 جلسة SQLAlchemy على اتصالين من نفس الـ pool، مأخوذان معاً | backend مختلفان |
| `..._becomes_available_after_explicit_release` | 2 جلسة، تحرير صريح ثم إعادة محاولة | backend مختلفان |
| `..._pooled_connection_close_...` | 1 backend مُعاد إلى الـ pool + backend ثانٍ من pool منفصل | backend مختلفان (§3.3) |
| `..._connection_is_dropped` | 2 جلسة + اتصال إداري واحد لإنهاء backend | 3 backends |
| `..._two_workers_never_claim_the_same_row` | 2 جلسة على صفوف عمل معزولة | backend مختلفان |
| `..._skips_the_locked_row_without_waiting` | 2 جلسة + قياس زمن | backend مختلفان |
| `..._after_a_worker_rollback` | جلستان متتاليتان | backend مختلفان |
| `..._after_a_worker_connection_is_dropped` | 2 جلسة + اتصال إداري | 3 backends |
| `..._production_sweeps_emit_skip_locked` | جلسة واحدة + مستمع SQL | backend واحد |

مفتاح القفل: `ADVISORY_LOCK_KEY = 0x534F46525245434F` = **6003094147689694031** (64-bit).

---

## 3. Advisory Lock — النتائج الفعلية

### 3.1 الحصرية بين اتصالين مستقلين — PASS

عامل A يأخذ القفل عبر `pg_try_advisory_lock` بنفس الدالة الإنتاجية
(`reconciliation_scheduler._supports_advisory_lock` + `_acquire_advisory_lock`).
عامل B على backend مستقل يحاول المفتاح نفسه:

- `_supports_advisory_lock(B)` → `True` (dialect = PostgreSQL)
- `_acquire_advisory_lock(B)` → **`False`** (لم يمنح)
- `pg_locks` مجمّعاً على المفتاح: **1 صف ممنوح** فقط
- A يبقى مالكاً بعد محاولة B

**دلالة:** لا يمكن لعاملين أن يبدآ Sweep متزامنين؛ العامل الثاني يرى `skipped_overlap`
في المسار الإنتاجي بدل أن يقسم الدفعة.

### 3.2 القفل يصبح متاحاً بعد التحرير — PASS

بعد `pg_advisory_unlock(ADVISORY_LOCK_KEY)` على جلسة A:

- `pg_locks` على المفتاح → **0**
- `_acquire_advisory_lock(B)` → **`True`**
- ثم تحرير B → 0 مجدداً

### 3.3 سلوك إعادة الاستخدام من الـ pool — PASS (مع ملاحظة تشغيلية)

هذا الاختبار كشف سلوكاً حقيقياً يستحق التوثيق:

1. جلسة A تأخذ القفل ثم تُغلق. `connection.close()` **يعيد الاتصال إلى الـ pool**
   ولا يُنهي الـ backend.
2. القفل **يبقى ممنوحاً** — لأن `pg_advisory_lock` على مستوى الجلسة/الاتصال،
   والاتصال لم ينتهِ.
3. عامل B على backend مستقل لا يستطيع أخذ القفل → **`False`** ✅ (الحصرية سليمة).
4. عامل ثالث **يعيد استخدام نفس الـ backend** الذي كان يملك القفل → يستطيع أخذه
   (سلوك re-entrant للجلسة نفسها) — ولهذا الاختبار يستخدم pool منفصلاً لضمان
   backend مختلف فعلاً.

**الخلاصة التشغيلية:** `run_once` يحرّر القفل صراحةً في `finally` قبل إعادة الاتصال
إلى الـ pool، وهذا هو ما يمنع بقاء القفل. أي مسار يتخطى هذا التحرير (استثناء قاتل
أو إيقاف العملية) يترك القفل ممنوحاً حتى انتهاء الـ backend — وهو ما يغطيه
`finally` + `stop_worker()` في الإنتاج. **لا تغيير مطلوب**؛ السلوك موثَّق لا خلل.

### 3.4 انقطاع الاتصال — PASS

سيناريو الانقطاع الفعلي:

1. عامل A يأخذ القفل (backend معروف عبر `pg_backend_pid()`).
2. عامل B على backend مستقل يفشل في أخذه.
3. اتصال إداري ينفّذ `pg_terminate_backend(<pid of A>)` → `True`.
4. `pg_locks` على المفتاح → **0** (القفل تحرّر تلقائياً بانتهاء الجلسة).
5. `_acquire_advisory_lock(B)` → **`True`**.

هذا يثبت أن القفل لا يبقى «عالقاً» بعد موت عامل، وهو شرط السلامة المطلوب
لإعادة التشغيل بعد فشل Worker.

---

## 4. SKIP LOCKED — النتائج الفعلية

### 4.1 صفوف العمل المعزولة

جدول مخصص `scheduler_concurrency_probe_work` داخل العنقود المؤقت فقط، يُنشأ
ويُحذف داخل الاختبار (`DROP TABLE IF EXISTS` قبل وبعد)، بثلاثة صفوف:

| id | الحالة |
|---|---|
| 1 | متاح |
| 2 | متاح |
| 3 | متاح |

الاستعلام المستخدم هو نفس نمط الإنتاج:
`SELECT ... WHERE ... ORDER BY ... LIMIT n FOR UPDATE OF <table> SKIP LOCKED`.

### 4.2 لا معالجة مزدوجة للصف نفسه — PASS

عاملان على backendين مستقلين، كلاهما يطلب صفاً واحداً:

- A يحصل على `[1]`
- B يحصل على `[2]`
- `set(A).isdisjoint(set(B))` → **`True`**
- لا صف حصل عليه العاملان معاً.

### 4.3 العامل الثاني يتجاوز المقفول بلا انتظار — PASS

A يمسك الصف 1 دون commit. B ينفّذ نفس الاستعلام:

- يحصل على `[2]` (وليس 1) في **زمن أقل من 1 ثانية** (القياس داخل الاختبار).
- لو كان `FOR UPDATE` بلا `SKIP LOCKED` لكان B انتظر حتى يُحرّر A الصف.

**دلالة:** العامل الثاني لا يتعطّل ولا يقسم الدفعة؛ يتقدّم إلى صف متاح آخر.

### 4.4 لا فقدان عمل بعد rollback — PASS

A يمسك الصف 1 ثم تُغلق جلسته (rollback):

- الصف 1 يعود متاحاً (لم يُحفظ أي تغيير).
- B يمسك الصف 1 بنجاح.
- عدد الصفوف يبقى 3، والحالة الأصلية محفوظة.

### 4.5 لا فقدان عمل بعد انقطاع العامل — PASS

A يمسك الصف 1 ثم `pg_terminate_backend` يُنهي جلسته:

- الصف 1 يعود متاحاً.
- B يمسك الصف 1 بنجاح.
- عدد الصفوف يبقى 3، ولا صف «مفقود» أو «معلّق للأبد».

### 4.6 استعلامات الإنتاج الفعلية — PASS

تشغيل `FinanceService` على العنقود المؤقت مع مستمع `before_cursor_execute`
التقط **3 استعلامات**، كلها تحمل نفس اللاحقة:

```text
statement 1  (reconcile_provider_pending_intents)
  ... FROM finance_payment_intents WHERE ... ORDER BY ... LIMIT %(param_1)s::INTEGER
  FOR UPDATE OF finance_payment_intents SKIP LOCKED

statement 2  (reconcile_provider_pending_refunds)
  ... FROM finance_refunds JOIN finance_payment_intents ON ... WHERE ...
  ORDER BY ... LIMIT %(param_1)s::INTEGER
  FOR UPDATE OF finance_refunds SKIP LOCKED

statement 3  (expire_stale_payment_intents)
  ... FROM finance_payment_intents WHERE ... ORDER BY ... LIMIT %(param_1)s::INTEGER
  FOR UPDATE OF finance_payment_intents SKIP LOCKED
```

هذا يربط الإثبات بالمسار الإنتاجي: نفس الدوال التي يستدعيها الـ Scheduler
(`reconcile_provider_pending_intents` و `reconcile_provider_pending_refunds`)
هي التي تحمل جملة القفل. الاستدعاءات نُفِّذت على جداول فارغة، فلم يتغيّر أي صف
ولم يُفتح أي اتصال بمزوّد.

---

## 5. تصنيف البوابات

| البوابة | التصنيف | الدليل |
|---|---|---|
| Advisory Lock: حصرية بين اتصالين | **PASS** | §3.1 |
| Advisory Lock: متاح بعد التحرير | **PASS** | §3.2 |
| Advisory Lock: انقطاع الاتصال | **PASS** | §3.4 |
| Advisory Lock: سلوك الـ pool | **PASS** (موثَّق) | §3.3 |
| SKIP LOCKED: لا معالجة مزدوجة | **PASS** | §4.2 |
| SKIP LOCKED: تجاوز الصف المقفول | **PASS** | §4.3 |
| SKIP LOCKED: rollback بلا فقدان | **PASS** | §4.4 |
| SKIP LOCKED: انقطاع العامل بلا فقدان | **PASS** | §4.5 |
| استعلامات الإنتاج تحمل جملة القفل | **PASS** | §4.6 |
| تشغيل متعدد العمليات (multi-process) | **BLOCKED** | §6.1 |
| تزامن على صفوف مالية حقيقية | **BLOCKED** | §6.2 |
| تفعيل Scheduler | **BLOCKED** (بقرار) | §7 |

**لا بوابة PASS بلا دليل منفَّذ في هذا الشوط.**

---

## 6. حدود لم تُثبت (بصراحة)

### 6.1 لم يُختبر عبر عمليات نظام منفصلة
كل «العاملين» هنا جلسات/اتصالات داخل عملية Python واحدة. القفل الاستشاري
و`SKIP LOCKED` يعملان على مستوى PostgreSQL، فلا فرق سلوكياً متوقعاً، لكن **لم
يُقس** عبر عمليتين OS مستقلتين. يبقى هذا حدّاً على مستوى الإثبات لا على مستوى
الآلية.

### 6.2 لم يُختبر تزامن على صفوف مالية حقيقية
التزامن تم على جدول عمل معزول بنفس جملة القفل، والمسار المالي تم إثباته بجملة
الاستعلام فقط (§4.6). لم يُشغَّل عاملان على `finance_payment_intents` المليئة
بصفوف حقيقية لأن ذلك يستدعي بيانات مزوّد وليس جزءاً من هذه الفجوة.

### 6.3 لم يُختبر سلوك PostgreSQL تحت ضغط عالٍ
لا حمل متزامن بأكثر من عاملين، ولا قياس زمن استجابة تحت مئات الصفوف.

---

## 7. قرار التفعيل

**Scheduler يبقى متوقفاً.** هذا الشوط أغلق فجوتي الهندسة فقط، ولم يغيّر أي
بوابة تشغيلية:

- `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` غير مضبوط.
- `SOFRA_ALERT_WEBHOOK_URL` غير مضبوط → لا وجهة تنبيهات.
- `PAYTABS_*` غير مضبوطة → المصالحة ستنتج `provider_not_configured` فقط.
- لا نشر إنتاجي ولا scrape على `/metrics`.

قرار التفعيل يأتي بعد مراجعة الأدلة التشغيلية، لا بعد هذا التقرير.

---

## 8. تغييرات هذا الشوط

| الملف | النوع |
|---|---|
| `backend/tests/finance/test_scheduler_postgres_concurrency.py` | **جديد** (9 اختبارات) |
| `backend/docs/FREEBUFF_SCHEDULER_POSTGRES_CONCURRENCY_PROOF_REPORT.md` | **جديد** (هذا التقرير) |

لم يُعدَّل أي ملف إنتاجي، ولم يُضعَّف أي اختبار قائم، ولم يُحذف أي اختبار.

---

## 9. أوامر الأدلة

المجلد: `backend/` — كل رقم أعلاه من تشغيل فعلي.

```text
# 1) الوحدة الجديدة (تشغيلان متتاليان، كلاهما exit 0)
$ ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
    tests/finance/test_scheduler_postgres_concurrency.py
9 passed, 621 warnings in 19.10s
9 passed, 621 warnings in 19.04s

# 2) Ruff
$ ./.venv/Scripts/python.exe -m ruff check \
    tests/finance/test_scheduler_postgres_concurrency.py
All checks passed!

# 3) بروب SQL (مرة واحدة، ثم حُذف)
$ ./.venv/Scripts/python.exe concurrency_sql_probe.py
--- statement 1 --- ... FOR UPDATE OF finance_payment_intents SKIP LOCKED
--- statement 2 --- ... FOR UPDATE OF finance_refunds SKIP LOCKED
--- statement 3 --- ... FOR UPDATE OF finance_payment_intents SKIP LOCKED
[ephemeral-pg] disposable cluster on port 62188 removed
```

**تحذير:** تشغيل هذه الوحدة يستدعي `ephemeral_test_database()` (fixture تلقائي)
فينشئ عنقوداً كاملاً ويطبق سلسلة Alembic. لا تستخدم `TEST_DATABASE_URL` مشتركاً.

---

## 10. إقرارات السلامة

- لم يُفعَّل Scheduler ولم يُرفع أي علم.
- لم يُرسل أي تنبيه ولم يُنفَّذ أي Refund أو Payment.
- لم تُلمس `sofra_dev` ولا أي قاعدة مشتركة أو إنتاجية.
- لم تُنفَّذ أي عملية Git.
- لم يُخفَّ أي إخفاق: التشغيلان انتهيا بـ `0 failed`، والاختبارات التسعة كلها ناجحة.
- الملفان الجديدان غير مُتتبَّعين في Git (`??`) ولم يُضافا إلى أي commit.
