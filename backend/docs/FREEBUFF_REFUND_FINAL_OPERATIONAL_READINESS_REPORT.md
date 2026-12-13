# SOFRA — Refund Final Operational Readiness Report

التاريخ: 2026-11-26
المستودع: `C:\dev\SOFRA` (Backend فقط)
التقريران المرجعيان:

- `backend/docs/FREEBUFF_REFUND_FINAL_VERIFICATION_REPORT.md` (التحقق النهائي السابق)
- `backend/docs/FREEBUFF_REFUND_OPERATIONAL_CLOSURE_REPORT.md` (إغلاق البنود الثلاثة)

هذا التقرير يوثّق **ما أُنجز فعلياً في هذه الجولة**، ويفصل بوضوح بين الهندسة،
والاختبارات، والتحقق الخارجي، والتفعيل التشغيلي. لا يوجد في هذا التقرير أي ادعاء
لم يُثبت بأمر أو اختبار مذكور نصّه.

---

## 1. Executive Summary

أُغلقت في هذه الجولة أربع فجوات هندسية كانت مفتوحة في التقرير السابق:

1. **Global Pause مركزي**: كان الإيقاف علماً داخل عملية Python واحدة، فإيقاف عامل
   واحد لا يوقف البقية. صار القرار الآن في جدول قاعدة بيانات واحد
   (`finance_scheduler_control`) مع `state_version` تصاعدي وCompare-And-Set، وكل عامل
   يسجّل في heartbeat رقم النسخة التي رآها فعلاً (`finance_scheduler_workers`)، فيمكن
   للمسؤول رؤية من التزم بالإيقاف ومن لم يلتزم ومن توقّف قلبه.
2. **تنبيهات تشغيلية**: `reconciliation_alerts.py` يحوّل حالات الفشل والتأخر والتعليق
   إلى تنبيهات بمستويات ثابتة، مع منع التكرار، وإشعار استرداد (recovery)، وواجهة
   `AlertSink` قابلة للربط، وقياس Prometheus على `/metrics`، ونقطة `health` إدارية.
3. **تقوية أداة PayTabs Sandbox**: صار `PAYTABS_MODE=sandbox` تصريحاً مُتحقَّقاً، ويُرفض
   التشغيل في بيئة إنتاج، ويُحدَّد سقف مبلغ للاسترداد التجريبي، مع 21 اختباراً للأداة.
4. **تقوية مدقق Refund التاريخي**: نتيجة التدقيق صارت تحمل `complete` و`conclusive`،
   والـ CLI يخرج بـ `3` عند عدم فحص أي سجل (لأن الفراغ ليس نجاحاً) و`2` عند خطأ قاعدة
   أو مدخل غير صالح، بدون Traceback يكشف SQL.

**ما لم يُغلق، ولماذا:** التحقق الفعلي من PayTabs Sandbox يحتاج بروفايل Practice ومرجع
بيع تجريبي غير متوفرين في هذه البيئة، والتدقيق التاريخي يحتاج نسخة بيانات مصرّحاً بها.
لم يُخمَّن أي منهما، ولم يُرسل أي طلب إلى PayTabs، ولم يُلمس `sofra_dev` أو أي قاعدة
مشتركة.

**لم يُفعَّل Scheduler، ولم يُنفَّذ أي Refund حقيقي، ولم تُطبَّق أي Migration على قاعدة
مشتركة، ولم يُنشر شيء، ولم يُنفَّذ أي أمر Git.**

---

## 2. الملفات المضافة والمعدّلة

### مضافة

| الملف | الغرض |
| --- | --- |
| `backend/app/services/finance/scheduler_control.py` | حالة التحكم المركزية (pause/resume/CAS/heartbeat/compliance) |
| `backend/app/services/finance/reconciliation_alerts.py` | تقييم التنبيهات، منع التكرار، الاسترداد، Prometheus، Health |
| `backend/migrations/versions/m20261126_scheduler_control.py` | Migration إضافية: جدولا التحكم وheartbeat العمال |
| `backend/tests/finance/test_scheduler_control.py` | إيقاف عبر جلسات مستقلة، CAS، heartbeat، تعطل عامل، Postgres حقيقي، RBAC |
| `backend/tests/finance/test_reconciliation_alerts.py` | الحالات والمستويات ومنع التكرار والاسترداد وعدم تسريب النص |
| `backend/tests/finance/test_paytabs_sandbox_harness.py` | حواجز الأداة، عدم طباعة الأسرار، تحققات `_probe` |
| `backend/docs/FREEBUFF_REFUND_MISSING_PROVIDER_EVIDENCE_DECISION.md` | وثيقة القرار التجاري للحالات غير المثبتة |
| `backend/docs/FREEBUFF_REFUND_FINAL_OPERATIONAL_READINESS_REPORT.md` | هذا التقرير |

### معدّلة

| الملف | التغيير |
| --- | --- |
| `backend/app/models/finance.py` | نموذجا `FinanceSchedulerControl` و`FinanceSchedulerWorker` (لا أعمدة مالية) |
| `backend/app/models/__init__.py` | تصدير النموذجين لـ Alembic |
| `backend/app/services/finance/reconciliation_scheduler.py` | قراءة التحكم من قاعدة البيانات قبل/بعد القفل وبين الدفعات، heartbeat، عدّادات تشخيص، تقييم التنبيهات بعد كل دورة، `SKIPPED_CONTROL_UNAVAILABLE` |
| `backend/app/api/routes/finance.py` | pause/resume صارا قاعدة بيانات + `expected_version` (409) + `GET .../health` + `GET .../scheduler` يعرض التحكم والتوافق |
| `backend/app/services/finance/refund_audit.py` | `complete` و`conclusive` في التقرير |
| `backend/scripts/audit_legacy_refunds.py` | تحقق `--limit` و`--created-before`، خطأ قاعدة نظيف، خروج `3` للفراغ |
| `backend/scripts/verify_paytabs_refund_sandbox.py` | `PAYTABS_MODE=sandbox` إلزامي، رفض بيئة الإنتاج، سقف مبلغ، تحقق العملة |
| `backend/tests/finance/conftest.py` | إضافة الجدولين إلى قاعدة الاختبار المعزولة |
| `backend/tests/test_phase1_integration.py` | تسجيل الـ Revision الجديدة في `APPROVED_EXTERNAL_REVISIONS` (آلية المراجعة المقصودة؛ لم تُمسَّ قائمة baseline) |
| `backend/tests/finance/test_reconciliation_scheduler.py` | تكييف الاختبارات مع حقن حالة التحكم |
| `backend/tests/finance/test_refund_audit.py` | 5 اختبارات جديدة للحدود والفراغ وأخطاء القاعدة |

**لم يُعدَّل**: منطق `submit_refund` / `reconcile_refund` / `resolve_ambiguous_refund` /
`reconcile_provider_pending_refunds`، ولا منطق الطلبات أو الخصومات أو الولاء أو المبلغ،
ولا Flutter أو Admin Dashboard، ولا أي ملف من البوت/المحادثات/النماذج/الأدوات.

### Migrations

Migration واحدة إضافية فقط: `m20261126schedulercontrol` (down_revision
`l20261126financecustody`). لا تغيير في أي جدول مالي. `alembic heads` يعرض رأساً واحداً:
`m20261126schedulercontrol`. **لم تُطبَّق على أي قاعدة مشتركة**؛ تُطبَّق تلقائياً فقط على
عنقود PostgreSQL العابر في الاختبارات.

---

## 3. ما تم إغلاقه فعلياً

| # | البند | الحالة | الدليل |
| --- | --- | --- | --- |
| 1 | Global Pause مركزي في قاعدة البيانات | **مُغلق هندسياً** | `scheduler_control.set_state` + `test_scheduler_control.py` (جلسات واتصالات مستقلة + PostgreSQL حقيقي) |
| 2 | معرفة التزام كل Worker بالإيقاف | **مُغلق هندسياً** | `worker_report()` + `test_worker_report_flags_a_worker_that_has_not_converged` |
| 3 | منع Sweep جديد بعد الإيقاف | **مُغلق** | فحص قبل القفل وبعده وبين الدفعات + اختبارات `test_paused_control_blocks_a_scheduled_sweep`, `test_pause_arriving_mid_sweep_stops_the_next_batch` |
| 4 | Sweep قيد التنفيذ أثناء الإيقاف | **مُغلق** | التوقف يحدث **بين** الدفعات: كل دفعة عملية مالية مكتملة ومُثبتة، ولا تُقطع المعاملة في منتصفها |
| 5 | استعادة الحالة بعد Restart | **مُغلق** | `test_restart_does_not_resume_a_paused_deployment` (مسح الحالة داخل العملية لا يغيّر الحقيقة في القاعدة) |
| 6 | تعارض Pause/Resume المتزامن | **مُغلق** | CAS على `state_version` + `expected_version` → 409 + `test_concurrent_resume_with_a_stale_version_is_refused` |
| 7 | تعطل Worker لا يترك حالة وهمية | **مُغلق** | heartbeat بـ TTL → `stale` و`all_compliant=false` + `test_stale_heartbeat_is_never_reported_compliant` |
| 8 | تنبيهات التشغيل ومنع الإغراق والاسترداد | **مُغلق هندسياً** | `test_dispatcher_raises_once_then_resolves_once`, `test_dispatcher_reminds_after_the_interval` |
| 9 | عدم تسريب أسرار/بيانات دفع في التنبيهات والسجلات | **مُغلق** | `test_alert_log_line_never_echoes_provider_text` + `test_failure_records_only_the_exception_class` + `test_status_exposes_no_rows_or_references` |
| 10 | تقوية حواجز أداة Sandbox | **مُغلق** | 21 اختباراً في `test_paytabs_sandbox_harness.py` |
| 11 | التدقيق لا يُظهر الفراغ كنجاح | **مُغلق** | `conclusive` + خروج `3` + `test_audit_cli_exits_three_when_nothing_was_examined` |
| 12 | وثيقة القرار التجاري | **مُغلقة (مقترح فني)** | `FREEBUFF_REFUND_MISSING_PROVIDER_EVIDENCE_DECISION.md` |

### تفاصيل Global Pause (التصميم النهائي)

```
كل عامل (process):
  tick()
    ├─ فحص ENV (master switch)            ← لا يُشتق من التحكم
    ├─ قراءة finance_scheduler_control على جلسة قصيرة مستقلة
    │     └─ فشل القراءة  → SKIPPED_CONTROL_UNAVAILABLE  (fail closed)
    ├─ paused؟            → heartbeat(paused, version) ثم SKIPPED_PAUSED
    ├─ pg_try_advisory_lock(key)
    ├─ إعادة قراءة التحكم (لسدّ نافذة بين الفحص والقفل)
    └─ لكل دفعة: إعادة قراءة التحكم → إن paused: توقف نظيف بعد الدفعة
```

- **التحكم لا يفعّل شيئاً**: `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` يبقى المفتاح
  الرئيسي؛ التحكم يقيّد فقط.
- **Fail closed**: تعذّر قراءة التحكم يمنع بدء المسح المجدول؛ لا يبدأ أي عمل مالي بلا
  تحكم مقروء.
- **التزامن**: `UPDATE ... WHERE state_version = <read>`؛ الفائز واحد، والخاسر يعيد
  المحاولة (بدون `expected_version`) أو يحصل على 409 (معه).
- **الاتساق**: قراءة التحكم وكتابة heartbeat تستخدمان جلسة قصيرة مستقلة، فلا تتلوّث
  لقطة معاملة المسح المالي، ولا يؤثر commit الـ heartbeat في معاملة الأموال.
- **الاحتفاظ**: `pg_try_advisory_lock` + `FOR UPDATE SKIP LOCKED` كما هي، بلا تغيير.

---

## 4. PayTabs Sandbox — ما نُفِّذ وما تعذّر

### حواجز الأداة (مُتحقَّق منها باختبارات)

1. `PAYTABS_ENABLED` + `PAYTABS_PROFILE_ID` + `PAYTABS_SERVER_KEY` + `PAYTABS_REGION`
   + **`PAYTABS_MODE=sandbox`** (قيمة حرفية) — وإلا رفض.
2. رفض فوري إذا كانت `SOFRA_ENVIRONMENT` هي `production`/`prod`.
3. `--confirm-sandbox` (أو `SOFRA_PAYTABS_SANDBOX_CONFIRMED=1`) إلزامي.
4. `--sale-reference` إلزامي.
5. سقف مبلغ `5.000` وأرضية `0.001` لكل استرداد تجريبي.
6. عملة بثلاثة أحرف فقط.
7. لا تُطبع قيمة المفتاح ولا Profile ID؛ `--check` يعرض `set`/`missing` فقط.
8. الأداة لا تفتح قاعدة بيانات ولا تنفّذ Capture (مُثبت باختبار يفحص المصدر).

### ما أُثبت محلياً

- منطق `_probe`: إنشاء Refund ثم استعلامه، والتحقق من: وجود مرجع استرداد، اختلافه عن
  مرجع البيع، صدى `cart_id`، تطابق المبلغ والعملة، وحالة نهائية (`succeeded`/`failed`).
- كشف الحالات السلبية: `cart_id` مختلف، مرجع مكرر للبيع، حالة `pending` = غير مُثبت.
- `--self-test` يمرّ 10/10 على Stub محلي (تنسيق الأداة فقط، لا يثبت المزود).

### ما لم يُنفَّذ ولماذا

لا يوجد أي متغير `PAYTABS_*` في `backend/.env` ولا في بيئة العملية؛ `--check` يعيد
`missing` للمتغيرات الخمسة ويخرج بـ `2`. لذلك:

- **لم يُرسل أي طلب إلى PayTabs** (لا إنشاء Refund، ولا استعلام).
- **PayTabs Sandbox Verified = NO**.
- لم يُبحث عن مفاتيح في أي مكان غير مصرّح به، ولم تُطبع أي قيمة.

### المطلوب من المالك (خطوات دقيقة)

1. إنشاء/توفير بروفايل **Practice** في PayTabs (Profile ID + Server Key) وتحديد المنطقة.
2. تصدير المتغيرات:
   `PAYTABS_ENABLED=true`, `PAYTABS_PROFILE_ID=…`, `PAYTABS_SERVER_KEY=…`,
   `PAYTABS_REGION=jordan`, **`PAYTABS_MODE=sandbox`**.
3. إنشاء عملية بيع تجريبية ببطاقة اختبار عبر صفحة الدفع، وتسجيل `tran_ref`.
4. Refund كامل:
   `python scripts/verify_paytabs_refund_sandbox.py --confirm-sandbox --sale-reference <tran_ref> --amount 1.000 --currency JOD`
5. Refund جزئي على نفس البيع: نفس الأمر بـ `--amount 0.500`.
6. إرفاق JSON النتيجتين (بدون مفاتيح) في هذا التقرير، ثم قلب البوابة إلى YES.

---

## 5. Legacy Refund Audit — ما نُفِّذ وما تعذّر

### خصائص المدقق (مُتحقَّق منها)

- **قراءة فقط**: لا `flush` ولا `commit` ولا تعديل. اختبار `test_audit_never_writes`
  يثبت أن `session.new` و`session.dirty` فارغان، وأن عدد قيود اليومية وسطورها وحالة
  الـ Refund لا تتغير.
- **التصنيفات الستة كلها** مُغطّاة باختبارات: `verified`, `missing_provider_evidence`,
  `reference_mismatch`, `amount_currency_mismatch`, `ledger_inconsistency`,
  `requires_manual_review`، بأولوية ثابتة لا تُخفي حالة أخطر.
- **`verified` ليست إثباتاً نهائياً**: كل نتيجة `verified` تحمل
  `provider_query_required = true` لأن الجدول لم يخزّن `cart_id` تاريخياً.
- **الحالات غير المؤكدة لا تُخفى**: `total` و`counts` و`issues` لكل سجل في JSON.
- **حماية CLI**: يرفض `sofra`, `sofra_dev`, `sofra_prod`, `production`, `prod`,
  `postgres`, `template0/1`، وأي اسم يحتوي `prod`؛ ويطلب `--confirm-database` مطابقاً.
- **جديد**: `--limit` يجب ≥ 1، `--created-before` يجب أن يكون ISO-8601، أخطاء القاعدة
  تُعرض كاسم صنف فقط وبخروج `2`، ونتيجة فارغة تُخرج `3` مع رسالة «غير حاسم».
- **جديد**: تقرير JSON يحمل `complete` (هل شمل التدقيق الجدول كاملاً) و`conclusive`.

### ما لم يُنفَّذ ولماذا

لا توجد نسخة بيانات تاريخية منزوعة الحساسية ومصرّح بها. لم تُستخدم `sofra_dev` بديلاً،
ولم تُنشأ نسخة من قاعدة مشتركة. لذلك:

- **Historical Audit Completed = NO / PENDING AUTHORIZED DATASET**.
- التصنيفات مُثبتة على Fixtures اصطناعية فقط (Refund حقيقي المسار عبر
  `ScriptedRefundProvider` داخل قاعدة SQLite معزولة).

### المطلوب من المالك

```
python scripts/audit_legacy_refunds.py \
  --database-url "postgresql+psycopg://<user>@<host>:5432/sofra_refund_audit" \
  --confirm-database sofra_refund_audit \
  --output refund-audit.json
```

ثم: لكل `verified` استعلام PayTabs واحد للقراءة فقط قبل الاعتماد عليه؛ ولكل
`missing_provider_evidence` قرار من وثيقة القرار (بند 6).

---

## 6. القرار التجاري بشأن الحالات غير المثبتة

الوثيقة الكاملة: `backend/docs/FREEBUFF_REFUND_MISSING_PROVIDER_EVIDENCE_DECISION.md`.

خلاصتها:

- `missing_provider_evidence` = الحالة `succeeded` في قاعدة البيانات بلا دليل مزود
  (`no_provider_reference` / `intent_missing_provider_reference` / `intent_not_paytabs`).
- يمكن إثباته محلياً: وجود القيد وتوازنه ومبلغه وعملته وعدم تكراره واتساق حالة
  الدفع/الطلب.
- لا يمكن إثباته محلياً: أن PayTabs صرفت المال فعلاً، أو أن مرجع العملية يخص هذا السجل.
- الخيارات وأثرها على الدفتر وحالة الدفع/الطلب موثّقة في جدول مقارنة:

| الخيار | الدفتر | حالة Refund | حالة الدفع/الطلب | خطر دفع مزدوج |
| --- | --- | --- | --- | --- |
| A قبول الخسارة | لا يتغير | لا | لا | لا |
| B فتح حالة لدى PayTabs | لا (حتى النتيجة) | إعادة تصنيف توثيقية فقط | لا | لا |
| C إبقاء معلّق للمراجعة | لا | لا | لا | لا |
| D قيد تعويضي | نعم | يحتاج قراراً | يحتاج قراراً | نعم إن كان المال خرج |
| E Refund جديد | نعم | نعم | نعم | **نعم — مرفوض** |

**التوصية الفنية:** B ثم A/C حسب النتيجة لكل سجل معتبر؛ C للسجلات الصغيرة القديمة؛
لا D بدون دليل PayTabs؛ لا E إطلاقاً؛ ولا تغيير آلي لأي حالة تاريخية.

**القرار النهائي للمالك ولم يُتخذ نيابة عنه.** لم تُنشأ أي تسوية، ولا Refund، ولا قيد
تعويضي.

---

## 7. Global Pause — نتائج الاختبار

| الخاصية المطلوبة | الاختبار | النتيجة |
| --- | --- | --- |
| Worker A يوقف، Worker B يرى | `test_pause_in_one_session_is_visible_to_another` (جلستان/اتصالان مستقلان) | pass |
| لا Sweep بعد تأكيد الإيقاف | `test_paused_control_blocks_a_scheduled_sweep` | pass |
| Resume يعيد السماح | `test_resume_allows_the_next_scheduled_sweep` | pass |
| Restart لا يفعّل خلافاً للحالة المركزية | `test_restart_does_not_resume_a_paused_deployment` | pass |
| تعارض Pause/Resume لا يسبب تشغيلاً غير مقصود | `test_concurrent_resume_with_a_stale_version_is_refused` | pass |
| تسلسل مشغّلين بـ `expected_version` | `test_expected_version_serialises_two_operators` | pass |
| التزام العمال ظاهر | `test_worker_report_flags_a_worker_that_has_not_converged` | pass |
| تعطل عامل ≠ التزام | `test_stale_heartbeat_is_never_reported_compliant` | pass |
| تعذّر قراءة التحكم = fail closed | `test_unreadable_control_fails_closed` | pass |
| إيقاف أثناء Sweep | `test_pause_arriving_mid_sweep_stops_the_next_batch` | pass |
| إيقاف الدفعة في القاعدة لا في متغير | `test_control_state_is_not_shared_between_databases` | pass |
| عبر اتصالات PostgreSQL مستقلة | `test_postgres_pause_is_deployment_wide` | pass |
| الحالة بلا جلسة لا تُخمَّن | `test_status_without_a_session_does_not_guess_the_control_state` | pass |
| RBAC على مسارات التحكم | `test_reconciliation_control_endpoints_reject_anonymous_callers` | pass |

**Global Pause Verified = YES** (هندسياً، على قواعد اختبار معزولة + عنقود Postgres عابر).

قيود صريحة:
- التفعيل/الإيقاف لا يُعيد تشغيل العمال ولا يوقف Thread؛ هو يمنع **بدء** Sweep جديد.
- العامل الذي لا يستطيع الوصول إلى القاعدة أبداً لا يستطيع قراءة الإيقاف؛ لذلك لا يبدأ
  أي Sweep (fail closed) ويظهر كـ `stale` في التقرير.
- عدد العمال يُستنتج من heartbeat؛ عامل جديد لم يبدأ بعد ظهوره في القائمة.
- الصفوف القديمة (`stale`) لا تُحذف تلقائياً؛ تحتاج سياسة تنظيف تشغيلية.

---

## 8. التنبيهات — ما نُفِّذ وما يحتاج إعداداً خارجياً

### مُنفَّذ ومُختبَر

| الحالة | الكود | الشدّة |
| --- | --- | --- |
| تعذّر قراءة حالة التحكم | `scheduler_control_unavailable` | critical |
| Scheduler مفعّل والـ Thread غير حي | `scheduler_not_running` | critical |
| آخر دورة فشلت | `scheduler_run_failed` | critical |
| `PaymentProviderNotConfigured` | `provider_not_configured` | critical |
| تكرار أخطاء المزود (≥ 3 متتالية) | `provider_errors_repeated` | critical |
| Backoff نشط (> 0 فشل) | `provider_backoff_active` | warning |
| Refunds عالقة في `processing` | `refunds_stuck_processing` | warning (critical عند ≥ 5) |
| فشل تحرير Advisory Lock | `advisory_lock_release_failed` | warning |
| فشل تسجيل heartbeat | `scheduler_heartbeat_failed` | warning |
| فشل قراءة التحكم أثناء دورة | `scheduler_control_read_failed` | critical |
| عامل توقف قلبه | `scheduler_worker_stale` | warning |
| عامل لم يلتزم بالحالة | `scheduler_worker_not_converged` | critical |
| إيقاف مقصود من مشغّل | `scheduler_paused` | info |

- **منع الإغراق**: التنبيه يُطلق عند بدء الحالة فقط، ويُذكَّر بعد `900s` كحد أدنى،
  ويُغلق برسالة استرداد واحدة.
- **لا أسرار ولا بيانات دفع**: التفاصيل أعداد وأصناف استثناءات فقط؛ النص الحر يُستبدل
  بـ `set` إلا أسماء أصناف مطابقة لنمط آمن.
- **الأسطح**: سطر سجل منظّم `reconciliation.alert ...`، و`/metrics` (Prometheus):
  `sofra_reconciliation_alerts_active`, `sofra_reconciliation_alerts_total`,
  `sofra_reconciliation_scheduler_last_run_success`,
  `sofra_reconciliation_scheduler_consecutive_failures`,
  `sofra_reconciliation_refunds_stuck_processing`.
- **Health إداري**: `GET /finance/provider/reconciliation/health` (admin) يعيد
  `ok|degraded|critical` + قائمة التنبيهات + الأحداث.

### يحتاج إعداداً خارجياً (لم يُنفَّذ)

- **قاعدة تنبيه في نظام المراقبة**: لا يوجد في المشروع مزوّد تنبيهات مدفوع، ولم يُضف.
  الربط المقترح: قاعدة على `sofra_reconciliation_alerts_active{severity="critical"} == 1`
  و`sofra_reconciliation_scheduler_last_run_success == 0`، مع `absent()`/staleness على
  `sofra_reconciliation_scheduler_consecutive_failures` لاكتشاف توقف الـ Scheduler نفسه
  (لأن عملية ميتة لا تُصدر تنبيهاً).
- **وجهة إشعار (Pager/Chat)**: تُضاف بتنفيذ `AlertSink` جديد وتسجيله؛ الواجهة موجودة
  ومُختبرة، ولم يُرسل أي إرسال حقيقي في الاختبارات.

**Alerts Operational = NO** (الكود والاختبارات نعم؛ لا قاعدة منشورة ولا وجهة إرسال).

---

## 9. أوامر الاختبار ونتائجها

كل الأوامر من `backend/` بمفسّر `.venv`. قواعد البيانات: SQLite معزولة أو عنقود
PostgreSQL عابر (`[ephemeral-pg] ... no shared database contacted`).

```text
# الملفات الجديدة/المعدّلة الخمسة (Scheduler + Control + Alerts + Harness + Audit)
python -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_reconciliation_scheduler.py \
  tests/finance/test_scheduler_control.py \
  tests/finance/test_reconciliation_alerts.py \
  tests/finance/test_paytabs_sandbox_harness.py \
  tests/finance/test_refund_audit.py
→ 80 اختباراً مُجمَّعاً (13 + 18 + 11 + 21 + 17)، وكلها تمرّ
  (آخر تشغيل جزئي: 79 passed قبل إضافة اختبار RBAC، ثم 18 passed في ملف التحكم وحده)

# Finance suite كاملة
python -m pytest -q -p no:cacheprovider --disable-warnings tests/finance
→ 269 passed, 0 failed   (FINANCE_EXIT=0)   [333.25s]

# Backend suite كاملة
python -m pytest -q -p no:cacheprovider --disable-warnings
→ 1248 passed, 4 skipped, 0 failed   (FULL_EXIT=0)   [618.62s]

# الحارس الذي يرفض أي Migration غير مُسجَّلة في قائمة المراجعة
python -m pytest -q ... tests/test_phase1_integration.py -k alembic_head
→ 1 passed
```

ملاحظة: العدد ارتفع من 214 إلى 269 في Finance suite، ومن 1193 إلى 1248 في المجموع
الكلي؛ لم يُحذف ولم يُعلَّق ولم يُضعَّف أي اختبار قائم.

أول تشغيل كامل بعد إضافة الـ Migration فشل في اختبار واحد فقط:
`test_alembic_head_unchanged_and_no_integration_revision` (حارس مشروع يرفض أي Revision
غير مدرجة في `APPROVED_EXTERNAL_REVISIONS`). أُدرجت الـ Revision في القائمة المعتمدة
بـ `down_revision` واسم الملف والغرض، ثم أُعيد تشغيل الحارس (pass) ثم أُعيدت السويت
كاملة: **1248 passed / 0 failed**.

### تغطية المتطلبات السلوكية

| المتطلب | الاختبار |
| --- | --- |
| Idempotency | `test_scheduled_sweep_settles_a_pending_refund_exactly_once` (تشغيلان، قيد واحد) |
| Partial + Full Refund | `test_partial_and_full_refunds_preserve_accounting` (Finance suite) |
| Ambiguous Timeout | `test_ambiguous_submission_stays_processing_and_never_resubmits` |
| عدم تكرار Journal | `test_scheduled_sweep_settles_a_pending_refund_exactly_once` + مدقق القيود المكررة |
| عدم تسوية Refund دون Provider Evidence | `test_legacy_process_refund_cannot_bypass_provider_verification` (Finance suite) + `_verify_provider_refund` |
| لا Refund مكرر بعد Timeout | `test_ambiguous_submission_stays_processing_and_never_resubmits` |
| صلاحيات مسارات Reconciliation | `test_reconciliation_control_endpoints_reject_anonymous_callers` + `get_admin_user` على المسارات الأربعة |
| عدم تسريب الأسرار | `test_alert_log_line_never_echoes_provider_text`, `test_status_exposes_no_rows_or_references`, `test_check_never_prints_a_secret_or_profile_value` |

---

## 10. Ruff وcompileall وAlembic

```text
python -m ruff check <كل ملف ممسوس>
→ All checks passed!

python -m compileall -q <كل ملف ممسوس>
→ exit 0

python -m alembic heads
→ m20261126schedulercontrol (head)      # رأس واحد فقط
```

- لا اعتماديات جديدة: لم يُضف أي package؛ التنبيهات تستخدم `prometheus_client` الموجود
  مسبقاً، والتحكم يستخدم SQLAlchemy القائم.
- لا Migration غير مقصودة: Migration واحدة مضافة ومقصودة، ولم تُطبَّق على قاعدة مشتركة.
- فحص Ruff على الشجرة كاملة يحتوي أخطاء **سابقة** فقط في `scripts/backup_*.py`,
  `scripts/restore_database.py`, `scripts/simulate_customers.py` (لم تُمَس في هذه الجولة).

---

## 11. القيود والمخاطر المتبقية

1. **PayTabs semantics غير مؤكدة من المزود**: كل ما هو مُثبت هو العقد المحلي
   (Request shape، ربط `cart_id`, خريطة الحالات، المبلغ/العملة). صدى `cart_id` من
   PayTabs نفسه على عملية Refund لم يُثبت بعد.
2. **التدقيق التاريخي غير منفّذ**: التصنيفات مُثبتة على Fixtures فقط.
3. **إيقاف Scheduler**: يمنع البدء فقط. لا يوقف Thread ولا يلغي دفعة بدأت للتو (وهذا
   مقصود: إلغاء معاملة مالية مكتملة غير آمن). زمن الاستجابة الأقصى = مدة دفعة واحدة،
   محدودة بـ `max_runtime_seconds` (60s افتراضاً) لكل Sweep.
4. **heartbeat**: يعتمد على الساعة المحلية لكل عامل؛ فارق ساعة كبير قد يظهر عاملاً
   `stale` خطأً. القيمة الافتراضية 180s قابلة للضبط بـ
   `SOFRA_RECONCILIATION_HEARTBEAT_TTL_SECONDS`.
5. **لوحة التحكم**: لا تعرض التوافق لكل عامل بعد؛ هذا عمل OpenCode (انظر بند 12).
6. **التنبيهات**: بلا قاعدة مراقبة منشورة، لن يُنبَّه أحد. الكود موجود والقياس موجود.
7. **Cadence**: `300s` توصية بداية؛ يجب مطابقتها مع حدود PayTabs للبروفايل الحقيقي.
8. **تنظيف heartbeats القديمة**: لا سياسة تلقائية؛ أثرها صفوف قليلة يكبر ببطء.

---

## 12. التنسيق مع OpenCode

لم يُعدَّل أي ملف من نطاق OpenCode. تغييرات عقد API (كلها إضافية وتوافقية):

| المسار | التغيير | ملاحظة للواجهة |
| --- | --- | --- |
| `GET /finance/provider/reconciliation/scheduler` | نفس المسار؛ الحمولة أضيف لها `control`, `workers`, `compliance`, `diagnostics`, `paused`, `control_available`, `worker_id` | إضافي؛ لا حقل محذوف |
| `POST .../scheduler/pause` | صار يقرأ `?reason=` و`?expected_version=` ويكتب في القاعدة | `409` عند تعارض النسخة، `503` عند تعذر التحكم |
| `POST .../scheduler/resume` | نفس الشيء | نفس الرموز |
| `GET .../health` | **مسار جديد** | إداري فقط |

لم تظهر أي مشكلة في عقد API أو الصلاحيات تخص الواجهات. لو أرادت لوحة التحكم عرض
`compliance` لكل عامل، فالبيانات متاحة في حمولة `GET .../scheduler` بدون تغيير Backend.

---

## 13. إجراءات المالك المطلوبة

| # | الإجراء | يفتح أي بوابة |
| --- | --- | --- |
| 1 | توفير بروفايل PayTabs Practice (Profile ID + Server Key + Region) + `PAYTABS_MODE=sandbox` | Sandbox Verified |
| 2 | إنشاء عملية بيع تجريبية وتسجيل `tran_ref` ثم تشغيل الأداة (كامل + جزئي) | Sandbox Verified |
| 3 | توفير نسخة بيانات تاريخية منزوعة الحساسية ومصرّح بها | Historical Audit |
| 4 | تشغيل `audit_legacy_refunds.py` وإرفاق JSON | Historical Audit |
| 5 | بتّ وثيقة `missing_provider_evidence` (A/B/C/D) كتابةً | إغلاق الحالات غير المثبتة |
| 6 | نشر قاعدة تنبيه + وجهة إشعار على `/metrics` | Alerts Operational |
| 7 | قرار تفعيل: `SOFRA_RECONCILIATION_SCHEDULER_ENABLED=true` + cadence | Operationally Activated |
| 8 | تطبيق Migration `m20261126schedulercontrol` على قاعدة الاختبار ثم الإنتاج بموافقة | Production Ready |
| 9 | تحديث لوحة التحكم لعرض `compliance` (OpenCode) | رؤية تشغيلية كاملة |

---

## 14. فصل البوابات (Gates)

| البوابة | الحالة | الأساس |
| --- | --- | --- |
| **Engineering Complete** | **YES** | التحكم المركزي + التنبيهات + تقوية الأداتين + Migration، كلها مكتوبة وموصولة ومُختبرة |
| **Automated Tests Passed** | **YES** | Finance 269 passed (exit 0)؛ Full suite 1248 passed / 4 skipped (exit 0)؛ Ruff وcompileall نظيفان |
| **PayTabs Sandbox Verified** | **NO** | لا يوجد بروفايل/مرجع Sandbox في هذه البيئة؛ لم يُرسل أي طلب |
| **Historical Audit Completed** | **NO** | لا نسخة بيانات مصرّحاً بها؛ التصنيفات مُثبتة على Fixtures فقط |
| **Global Pause Verified** | **YES** | 14 خاصية في جدول البند 7، ضمن 18 اختباراً في `test_scheduler_control.py`، على جلسات واتصالات مستقلة + عنقود PostgreSQL عابر |
| **Alerts Operational** | **NO** | الكود والاختبارات نعم؛ لا قاعدة مراقبة منشورة ولا وجهة إرسال |
| **Operationally Activated** | **NO** | Scheduler مطفأ افتراضياً ولم يُفعَّل في أي بيئة |
| **Production Ready** | **NO** | يتطلب: Sandbox Verified + تدقيق تاريخي + قرار تجاري + Migration مطبقة + تنبيهات موصولة + قرار تفعيل |

---

## 15. إقرارات صريحة (Non-claims)

- لم يُنفَّذ أي طلب إلى PayTabs من أي نوع.
- لم يُنفَّذ Refund حقيقي، ولا Capture، ولا حركة أموال.
- لم يُقرأ أو يُعدّل أي Refund تاريخي حقيقي؛ لا نسخة بيانات كانت متاحة.
- لم يُفعَّل Scheduler في أي بيئة؛ `start_worker()` يُستدعى من lifespan لكنه لا ينفّذ
  أي Sweep بينما `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` غير مفعّل.
- لم تُطبَّق أي Migration على `sofra_dev` أو أي قاعدة مشتركة أو إنتاجية.
- لم يُلمس Docker ولا Volumes ولا الخدمات المشتركة.
- لم يُضف أي مزوّد إشعارات خارجي أو خدمة مدفوعة.
- لم يُنفَّذ أي أمر Git.
