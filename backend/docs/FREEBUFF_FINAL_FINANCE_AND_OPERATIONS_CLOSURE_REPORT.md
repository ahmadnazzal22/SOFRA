# FREEBUFF — FINAL FINANCE & OPERATIONS CLOSURE REPORT

**التاريخ:** 2026-11-29
**النطاق:** PayTabs، دورة الدفع، Alerts/ntfy، Historical Audit، Scheduler، COD/Settlement، Loyalty/Refunds، التكامل، الأمان.
**المراجع:** `FREEBUFF_FINAL_OPERATIONAL_READINESS_REPORT.md` (2026-11-28)، `HISTORICAL_AUDIT_IMPORT_REPORT.md` (§9)، `ALERTS_NTFY_DESTINATION.md`.

**قاعدة الحكم:** لا PASS بلا أمر نُفِّذ ونتيجته مسجَّلة. كل بند لم يُنفَّذ فعلياً
مصنَّف **BLOCKED** أو **NOT ACTIVATED** أو **NOT PROVEN**. النجاح في Sandbox أو
في محاكاة محلية **ليس** موافقة إنتاجية.

**إقرار صريح:** لم يُنفَّذ دفع أو استرداد أو تسوية أو تنبيه حقيقي، ولم يُفعَّل
Scheduler، ولم يُستورد أي بيانات تاريخية، ولم يُلمس `sofra_dev` أو الإنتاج أو
قاعدة مشتركة، ولم تُنفَّذ أي عملية Git، ولم تُمَس ملفات Bot/OpenCode/Flutter/Admin.

---

## 0. الحكم المجمَّع

| # | البند | الحكم | الأساس المختصر |
|---|---|---|---|
| 1 | PayTabs — تحضير وإعداد | **PASS** (تحضير) / **BLOCKED_OWNER_INPUT** (تشغيل) | أداة وعقد وحرّاس مثبتة + **42 اختبار عقد ناجح اليوم**؛ الخمسة غائبة (`--check` = exit 2). التفصيل في `PAYTABS_SANDBOX_EXECUTION_REPORT.md` |
| 2 | دورة الدفع الكاملة | **PASS** (محلي/عقد) / **BLOCKED** (Sandbox حقيقي) | 49 اختباراً ناجحاً اليوم؛ لا اتصال بمزوّد |
| 3 | Alerts — ntfy | **PASS** (آلية + توافق ntfy) / **BLOCKED** (وجهة) | 14 اختباراً ناجحاً؛ لا URL/توكن |
| 4 | Historical Audit | **PASS** (أداة) / **BLOCKED** (بيانات) | 9 اختبارات + حرّاس؛ لا تصريح/نسخة |
| 5 | Scheduler & Global Pause | **PASS** (بوابات) / **NOT ACTIVATED** | 150 + 46 + 5×3 سابقاً؛ العلم مطفأ |
| 6 | COD / Settlement / Ledger | **PASS** (هندسي) / **NOT ACTIVATED** (تشغيلي) | 101 اختباراً ناجحاً اليوم |
| 7 | Loyalty & Refunds | **PASS** (Backend) / **BLOCKED** (استرداد حقيقي) | نفس الدفعة + قيود الصلاحيات |
| 8 | Cross-System | **PASS** (Backend-side) / **BLOCKED** (تنسيق OpenCode) | 15 اختبار تكامل؛ لا رحلة بين الأنظمة |
| 9 | الأمان والملكية | **PASS** | عزل العنقود، لا أسرار، لا Git |
| 10 | Production Ready | **لا** | البنود 1–3 و5–8 مفتوحة |

**اختبارات هذا الشوط:** 188 حالة (9 + 101 + 15 + 14 + 49)، كلها ناجحة، بلا فشل،
على عناقيد PostgreSQL مؤقتة (`sofra_test`) تُحذف بعد كل جلسة. وأُضيفت بوابة PayTabs
(Sale/IPN/Refund): **42 passed, 209.33s, exit 0** على العنقود نفسه.

---

## 1. PayTabs Practice / Sandbox

### 1.1 ما هو مثبت

| البند | الحالة | الدليل |
|---|---|---|
| تحقق الإعداد يفشل مغلقاً | PASS | `verify_paytabs_refund_sandbox.py --check` → **exit 2**، والخمسة `missing` (نُفِّذ الآن) |
| عقد الإنشاء/الاستعلام | PASS | `--self-test` → **exit 0**، `passed: true`، 10/10 (2026-11-28، والكود لم يتغيّر) |
| عقد الـ payload والعملة والمرجع | PASS | `test_paytabs_payload.py` ضمن دفعة 150 passed |
| المنطقة تفشل مغلقاً | PASS | `test_paytabs_region.py`: منطقة فارغة/غير مدعومة ترفض، ولا `default`، والمضيفون = `{jordan, ...}` المعلنة |
| توقيع Webhook والاستجابة | PASS | `test_paytabs_contract.py`: `test_webhook_signature_replay_and_missing_secret`، `test_paytabs_webhook_rejects_stale_future_and_tampered_events` |

### 1.2 المتغيرات الخمسة (أسماء ووظائف — بلا قيم)

| المتغير | الوظيفة | الحالة |
|---|---|---|
| `PAYTABS_ENABLED` | المفتاح المنطقي؛ بدونه `get_payment_provider()` يفشل مغلقاً وVisa → 503 | **missing** |
| `PAYTABS_PROFILE_ID` | معرّف ملف التاجر (Practice) | **missing** |
| `PAYTABS_SERVER_KEY` | مفتاح الخادم: مصادقة الطلبات + سرّ HMAC للـ IPN | **missing** |
| `PAYTABS_REGION` | اختيار المضيف (jordan)؛ قيمة غير معروفة = رفض | **missing** |
| `PAYTABS_MODE` | تصريح صريح `sandbox` تفرضه أداة التحقق | **missing** |

إضافيان للتشغيل: `PAYTABS_CALLBACK_URL` و`PAYTABS_RETURN_URL` (لها افتراضي
`http://localhost:3000/payment/return` للتطوير فقط).

### 1.3 التخزين الآمن

- `.env.example` يعرض الأسماء بقيم فارغة فقط؛ `.env` الحالي **لا يحتوي أياً منها**
  (فُحص بالاسم، لا بالقيمة).
- **أُصلحت فجوة القالب (2026-11-29):** أُضيف `PAYTABS_MODE=sandbox` بعد أن كان غائباً من
  `.env.example`، مع تعليقين: أن الوضع لا يقرأه التطبيق بل أداة التحقق فقط، وأن IPN
  Practice يحتاج callback عاماً بـHTTPS لا `localhost`.
- التخزين المعتمد: Secret store للبيئة المستهدفة، أو `.env` غير مُتعقَّب بصلاحية مالك.
- لا تُطبع القيم: `--check` يعرض `set`/`missing` فقط، و`refund_readiness_check.py`
  يعرض الحضور فقط.

### 1.4 ما لم يُثبت — BLOCKED

- دورة Sandbox حقيقية (إنشاء استرداد + استعلامه على Practice profile).
- توقيع IPN صادر فعلاً من PayTabs (المثبت: التحقق على أحداث مُوقَّعة محلياً).
- سلوك timeout/5xx الحقيقي من المزوّد (المثبت: مزوّد scripted).

**المطلوب من المالك:** الخمسة أعلاه + Sale `tran_ref` اختباري (يُمرَّر وقت التشغيل
فقط، لا يُخزَّن).

### 1.5 بوابة Sale / Webhook — تشغيل جديد (2026-11-29)

```bash
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_paytabs_payload.py tests/finance/test_paytabs_contract.py
# 42 passed, 209.33s, exit 0

./.venv/Scripts/python.exe scripts/verify_paytabs_refund_sandbox.py --self-test
# passed: true، 10/10، exit 0
```

| المتطلب | الحكم | الدليل |
|---|---|---|
| Sale يستخدم `intent_id` كـ`cart_id` ويحمل idempotency key | PASS | `test_provider_creation_uses_intent_id_as_cart_and_is_idempotent` |
| `tran_ref` مطلوب ويُربط بالـintent المخزَّن | PASS | `_paytabs_intent` يرفض الغياب؛ `test_webhook_with_provider_binding_mismatch_never_captures` |
| توقيع IPN على الجسم الخام | PASS | `test_paytabs_webhook_rejects_stale_future_and_tampered_events` |
| تكرار/replay/concurrency | PASS | `test_paytabs_replay_of_valid_webhook_has_no_second_side_effect`، `test_concurrent_duplicate_webhooks_apply_one_capture` |
| success/failure/cancel/expiry | PASS | `test_failed_cancelled_and_expired_payments_never_pay_the_order` |
| Refund يربط البيع ويرفض مرجعاً مساوياً أو غريباً | PASS | `test_paytabs_refund_request_binds_the_original_sale`، `test_paytabs_refund_query_maps_pending_and_rejects_a_foreign_transaction` |

**لم يُثبت:** أي طلب حقيقي إلى PayTabs؛ نوع الحساب (Test/Live) لا يمكن استنتاجه من
المضيف؛ و`PAYTABS_MODE` **تصريح** لا يقرأه التطبيق. لا يُعلن Sandbox ناجحاً قبل Sale
ببطاقة اختبار + IPN حقيقي + قيد دفتر واحد. القائمة الكاملة والخطوات في
`PAYTABS_SANDBOX_EXECUTION_REPORT.md`.

---

## 2. دورة الدفع الكاملة

نُفِّذت اليوم: `pytest tests/finance/test_paytabs_contract.py tests/finance/test_finance_api.py`
→ **49 passed, 263.64s, exit 0** (تشغيل أول انقطع بسقف الأداة عند 295s، فأُعيد
كاملاً في الخلفية إلى النهاية).

| المتطلب | الحالة | الدليل المباشر |
|---|---|---|
| إنشاء Payment Intent | PASS | `test_payment_intent_idempotency_and_scoped_denial`، `test_provider_creation_uses_intent_id_as_cart_and_is_idempotent` |
| منع الدفع المتكرر مع Pending | PASS | `test_new_checkout_is_blocked_while_provider_work_is_pending` |
| TTL المعتمد (15 دقيقة) | PASS | `PAYMENT_INTENT_TTL = timedelta(minutes=15)` + `test_local_expiry_then_late_verified_capture_posts_once` |
| نجاح/فشل/إلغاء/انتهاء | PASS | `test_failed_cancelled_and_expired_payments_never_pay_the_order`، `test_synchronous_provider_paid_is_settled_durably` |
| Webhooks + توقيع + منع إعادة المعالجة | PASS | `test_paytabs_replay_of_valid_webhook_has_no_second_side_effect`، `test_concurrent_duplicate_webhooks_apply_one_capture`، `test_webhook_with_provider_binding_mismatch_never_captures` |
| مطابقة حالة المزوّد مع SOFRA | PASS | `test_capture_requires_provider_verification_and_posts_exactly_once`، `test_ambiguous_refund_resolves_only_from_verified_provider_evidence` |
| Refund كامل وجزئي | PASS | `test_partial_and_full_refunds_preserve_accounting`، `test_refund_capacity_is_enforced_before_provider_submission` |
| فشل/تكرار/تزامن/إعادة محاولة | PASS | `test_concurrent_refund_requests_share_one_idempotent_row`، `test_concurrent_submissions_create_one_provider_refund`، `test_transient_failure_is_durable_and_retryable_by_owner`، `test_refund_maintenance_sweep_reconciles_and_isolates_failures` |
| سلامة Ledger بعد كل سيناريو | PASS | القيود تُرحَّل مرة واحدة في كل اختبار أعلاه + `test_ledger_immutability` و`test_finance_service_sql` (ضمن 101) |

**ما لم يُثبت:** كل ما سبق على مزوّد **حقيقي** — لا أموال، لا Sandbox. الأحداث
المُوقَّعة مُصنَّعة محلياً بالسرّ نفسه الذي يتحقق منه الكود.

---

## 3. Alerts — وجهة ntfy

### 3.1 ما أُنجز في هذا الشوط

- **إضافة توافق ntfy** في `WebhookAlertSink`: ترويسات `X-Title` (≤200)،
  `X-Priority` (5/3/2 للحرج/التحذير/المعلومة)، `X-Tags`، و`X-Message` كسطر
  مقروء، مع بقاء الجسم JSON مرجعاً للآلات. لا متغيرات جديدة ولا Topic مفترض.

```bash
./.venv/Scripts/python.exe -m pytest tests/finance/test_alert_webhook_delivery.py
# 14 passed, 70.70s, exit 0
```

| المتطلب | الحالة | الدليل |
|---|---|---|
| raised → reminder@900s → resolved | PASS | اختبار HTTP حقيقي على 127.0.0.1 |
| التوكن في الترويسة فقط، وجسم بلا أسرار | PASS | تأكيد أن التوكن لا يظهر في أي ترويسة غير `Authorization` |
| ترويسات ntfy لكل شدّة | PASS (جديد) | `test_webhook_carries_ntfy_topic_headers`، `test_ntfy_headers_follow_severity` |
| Timeout بلا تعليق | PASS | مستقبل بطيء 2.0s مع مهلة 0.5s → العودة < 1.5s |
| إعادة محاولة عبر التذكير | PASS | 500 أولاً، ثم تسليم ناجح عند +61s فقط |
| فشل شبكة/وجهة ميتة | PASS | `test_unreachable_endpoint_never_breaks_health` |
| رفض وجهات غير آمنة | PASS | 5 حالات: فارغ، بلا scheme، ftp، http عام، credentials في URL |
| تنبيه توقف عامل Scheduler | PASS (آلية) | `scheduler_not_running`، `scheduler_worker_stale`، `scheduler_worker_not_converged` |
| **وجهة تشغيلية** | **BLOCKED** | `SOFRA_ALERT_WEBHOOK_URL` و`_TOKEN` غير مضبوطين |

**قرار تصميمي موثّق:** JSON إلى **root** الخاص بـ ntfy يحتاج حقل `topic`؛ لذلك
العقد المعتمد هو **عنوان الـ topic** + الترويسات. الـ root غير مدعوم ويُنبَّه عنه
في `ALERTS_NTFY_DESTINATION.md`.

---

## 4. Historical Audit

| البند | الحالة | الدليل |
|---|---|---|
| أداة التصدير/الاستيراد/التقرير | PASS | `audit_copy.py` + CLI؛ 9 اختبارات ناجحة (42.67s ثم 38.13s) |
| نموذج التصريح | PASS | `HISTORICAL_AUDIT_AUTHORIZATION_FORM.md` (9 أقسام + قائمتا تحقق) |
| خطوات Snapshot معزولة | PASS | `HISTORICAL_AUDIT_ENVIRONMENT_SETUP.md` (بلا اتصال بالإنتاج) |
| كل الطلبات `is_test_order=true` | PASS (أداة) | `verify_audit_source_orders.py`: رفض `sofra_dev` exit 2 **قبل** الاتصال؛ نجاح على مصدر اختباري |
| Alembic Head والمخطط | PASS | `verify_schema_parity` + `schema-check`: سطر head واحد، تطابق، جداول وأعمدة؛ يُفرض داخل `run` |
| مفتاح HMAC خارج المستودع | PASS (دليل) | `HISTORICAL_AUDIT_PSEUDONYM_KEY.md`؛ البصمة `key_id` فقط |
| سلامة الحزمة وعلاقاتها | PASS | 9 فحوص علاقات + 14 فحصاً، وفصل `introduced` عن `issues` |
| التدقيق على بيانات حقيقية | **BLOCKED** | لا تصريح مكتوب ولا نسخة |

**ملاحظة:** مخطط SOFRA يفرض `is_test_order` بقيد `CHECK`، فالبوابة دفاع إضافي
لنسخة من مخطط أقدم أو استعادة عطّلت triggers — وليست تكراراً للقيد.

---

## 5. Scheduler & Global Pause

لم تُعَد الاختبارات (الكود غير متغيّر)؛ الأدلة من 2026-11-28:

| البند | الحالة | الدليل |
|---|---|---|
| Global Pause صريحة | PASS | جدول `finance_scheduler_control`، `state_version` تصاعدي، CAS، Fail-closed |
| لا تشغيل عند غياب العلم | PASS | `skipped_disabled` قبل فتح جلسة |
| لا تشغيل عند Pause | PASS | `skipped_paused` + 18 اختبار تحكّم |
| منع التشغيل المزدوج بين عمليات | PASS | 5 اختبارات عبر `subprocess`، 5/5 ثلاث مرات |
| استعادة بعد توقف Worker | PASS | `SIGKILL` يحرّر القفل، الصف يعود قابلاً للمطالبة |
| Heartbeat والمراقبة | PASS (آلية) | `ok/not_converged/stale`، TTL 180s؛ scrape إنتاجي **BLOCKED** |
| Migration + Rollback | PASS | رأس واحد + upgrade/downgrade؛ downgrade مرفوض مع Pause محفوظ |
| خطة التفعيل/الإيقاف/Rollback | PASS (موثّقة) | §9 من تقرير 2026-11-28 + §9 أدناه |
| **التفعيل** | **NOT ACTIVATED** | `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` غير مضبوط |
| انقطاع شبكة فعلي | **NOT PROVEN** | محاكاة موت عملية/backend فقط |

---

## 6. COD & Settlement & Finance Ledger

```bash
./.venv/Scripts/python.exe -m pytest tests/finance/test_cod_variance_policy.py \
  tests/test_courier_contracts.py tests/finance/test_finance_service_sql.py \
  tests/finance/test_ledger_immutability.py tests/test_loyalty_ledger.py \
  tests/test_permission_provisioning.py
# 101 passed, 79.91s, exit 0
```

| المتطلب | الحالة | الدليل |
|---|---|---|
| دورة COD من الطلب إلى التحصيل | PASS | `test_courier_contracts.py` (28 اختباراً): التحصيل بعد التسليم فقط، و`test_delivery_completion_is_not_collection` |
| تسجيل المستحق والمحصّل | PASS | محفظة مشتقة (تحصيلات − تسويات مؤكدة) + `GET /courier/cod/due` |
| العجز/الزيادة/التسوية | PASS | `test_cod_variance_policy.py`: سياسة تُختار عند الإنشاء وتُعاد التحقق عند الاعتماد؛ لا قيد خاطئ ولا ثانٍ |
| منع أعمال جديدة عند الحد | PASS | سقف `50.00 JOD` → `wallet_blocked` لاصق، والمهام الجارية لا تُلغى |
| إعادة التفعيل بعد تسوية مؤكدة | PASS | `test_pending_settlement_does_not_release_the_block`، `test_confirmed_settlement_below_one_releases_the_block` |
| سلامة القيود وتوازنها | PASS | `test_settlement_requires_approval_and_pays_once` (net_due دقيق) + قيود التحصيل |
| مطابقة Refund مع الطلب/الدفع/القيد | PASS | اختبارات الاسترداد (49) + `refund_audit` |
| التكرار والتزامن وفشل المعاملات | PASS | `ThreadPoolExecutor` في COD variance + idempotency في ledger |
| منع تعديل/حذف القيود التاريخية | PASS | `test_ledger_immutability.py` |

**NOT ACTIVATED تشغيلياً:** لا تحصيل نقدي حقيقي، ولا تسوية بنكية، والحساب المستفيد
وسياسة العجز لم يعتمدهما المالك بعد.

---

## 7. Loyalty & Refunds

| المتطلب | الحالة | الدليل |
|---|---|---|
| استحقاق النقاط بعد التسليم والدفع | PASS | `test_loyalty_ledger.py` (نفس دفعة 101) |
| الاحتفاظ بالنقاط عند الاسترداد | PASS | السياسة المعتمدة: لا سحب تلقائي عند استرداد لاحق؛ الاختبارات تثبت بقاء الرصيد |
| KEEP_POINTS / REVERSE_POINTS | PASS | حالات مراجعة معلَّقة + قرار صريح واحد غير قابل للتغيير + حدث `reverse_points` مرتبط |
| منع منح النقاط مرتين | PASS | اختبار تزامن بخيطين → قيد واحد ورصيد 200 مرة واحدة |
| استرداد كامل/جزئي/فشل | PASS | الدفعة 49 (`test_partial_and_full_refunds_preserve_accounting` …) |
| صلاحيات قرارات الولاء | PASS | `loyalty_review_decision_authorizations` + منع القرار بلا تفويض |
| كشف الهاتف | PASS (مقفل) | `test_phone_reveal_permission_is_seeded_but_granted_to_nobody` — الصلاحية موجودة وممنوحة لصفر مستخدمين |

**BLOCKED:** استرداد حقيقي على مزوّد (لا حساب ولا مبلغ)، وسياسة السحب عند حالات
لم يغطها النص المعتمد (تُصعَّد للمالك، لا تُفترض).

---

## 8. Cross-System Integration

```bash
./.venv/Scripts/python.exe -m pytest tests/test_order_integration_closure.py
# 15 passed, 72.54s, exit 0
```

| المتحقَّق داخل Backend | الحالة | الدليل |
|---|---|---|
| الطلب → الدفع → القيد بلا تكرار | PASS | idempotency + `capture … exactly once` |
| تطابق حالات الطلب والدفع | PASS | `orders.payment_status` يُحدَّث من التحصيل/الـ IPN الموثّق فقط |
| Webhook متأخر | PASS | `test_local_expiry_then_late_verified_capture_posts_once` |
| عدم ضياع العمل عند إعادة تشغيل العامل | PASS | اختبارات القفل والصفوف (سابقاً) |
| تناقضات Order/Payment/Ledger | PASS | تدقيق الاسترداد يصنّف `ledger_inconsistency` و`reference_mismatch` |
| ثبات السعر النهائي | PASS (حدّي) | Freebuff لا يعيد حساب `orders.total`؛ يقرأه ويطابقه فقط |

**BLOCKED:** الرحلة المشتركة الكاملة (تسجيل → مطعم → عرض → طلب → دفع/COD → تسليم
→ ولاء → استرداد) بين SOFRA وOpenCode/Flutter/Admin. لم تُنفَّذ في هذا الشوط، ولم
تُمَس أي ملفات مملوكة لـ OpenCode.

---

## 9. الأمان والملكية — الأدلة

| الضمانة | الدليل |
|---|---|
| لا إنتاج/`sofra_dev`/قاعدة مشتركة | كل جلسة تبني عنقوداً جديداً على منفذ loopback عشوائي (مثال 60119) وتُزيله؛ `create_test_database_engine` يرفض غير `sofra_test` |
| رفض `sofra_dev` قبل الاتصال | `verify_audit_source_orders.py` → exit 2؛ `historical_audit_copy.py` → exit 2 |
| لا أسرار في التقارير | فحص الوثائق: لا مفاتيح/توكنات/أرقام هواتف حقيقية؛ أسماء المتغيرات فقط |
| لا بيانات شخصية | تنبيهات بأكواد وأعداد؛ تقرير التدقيق تصنيفات؛ البوابة تعدّ فقط |
| لا مال يتحرك | مزوّد scripted، ومبالغ اختبارية، وSweeps على جداول فارغة |
| لا تفعيل | كل أعلام الميزات غائبة من `.env` (فُحص: 11 متغيراً = missing) |
| لا Git | لم يُنفَّذ أي أمر Git في هذا الشوط |
| لا إضعاف اختبارات | الاختبارات المضافة تُثبت سلوكاً جديداً؛ لم يُخفَّف تأكيد قائم (تصحيح تأكيد خاطئ كتبته أنا: التوكن يجب أن يكون في `Authorization` فقط) |
| سيادة النطاق | لم تُمَس ملفات Bot/Qoder ولا OpenCode/Flutter/Admin |

---

## 10. المصفوفة النهائية وما ينتظر المالك

| # | المتطلب | الحالة |
|---|---|---|
| 1 | PayTabs: تحضير وحرّاس | **PASS** |
| 2 | PayTabs: دورة Sandbox حقيقية | **BLOCKED** |
| 3 | دورة الدفع محلياً (كل الحالات) | **PASS** |
| 4 | Alerts: آلية + توافق ntfy | **PASS** |
| 5 | Alerts: وجهة تشغيلية | **BLOCKED** |
| 6 | Historical Audit: أداة + تصريح + head + مفتاح | **PASS** |
| 7 | Historical Audit: بيانات حقيقية | **BLOCKED** |
| 8 | Scheduler: بوابات + Pause + تزامن + Migration | **PASS** |
| 9 | Scheduler: تفعيل | **NOT ACTIVATED** |
| 10 | COD/Settlement/Ledger | **PASS** (هندسي) / **NOT ACTIVATED** |
| 11 | Loyalty/Refunds (Backend) | **PASS** |
| 12 | استرداد حقيقي | **BLOCKED** |
| 13 | Cross-System (Backend-side) | **PASS** |
| 14 | رحلة بين الأنظمة | **BLOCKED** |
| 15 | Production Ready | **لا** |

### 10.1 أوامر التشغيل الموحَّدة (الحالة الحالية)

```bash
cd backend
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_paytabs_contract.py tests/finance/test_finance_api.py          # 49 passed
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_alert_webhook_delivery.py                                     # 14 passed
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_cod_variance_policy.py tests/test_courier_contracts.py \
  tests/finance/test_finance_service_sql.py tests/finance/test_ledger_immutability.py \
  tests/test_loyalty_ledger.py tests/test_permission_provisioning.py               # 101 passed
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/test_order_integration_closure.py                                          # 15 passed
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_historical_audit_copy.py                                      # 9 passed
./.venv/Scripts/python.exe scripts/verify_paytabs_refund_sandbox.py --check        # exit 2
./.venv/Scripts/python.exe scripts/historical_audit_copy.py schema-check --help    # wiring only
```

### 10.2 رموز الخروج المعتمدة

| الأمر | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| `pytest` (الملفات أعلاه) | كل الاختبارات ناجحة | فشل | — | — |
| `verify_paytabs_refund_sandbox.py --check` | جاهز | — | إعداد ناقص/غير آمن | — |
| `--self-test` | 10/10 | فشل عقد | محجوب | — |
| `verify_audit_source_orders.py` | كلها اختبارية | يوجد غير اختباري | رفض/تعذّر | لا طلبات |
| `historical_audit_copy.py verify` | نظيفة | ملاحظات | خطأ/رفض | — |
| `… schema-check` | متطابق | غير متطابق | خطأ/رفض | — |
| `… run` | مكتمل | غير حاسم | خطأ/رفض | — |

### 10.3 ما ينتظر المالك (مرتب حسب الأثر)

| # | المطلوب | يفتح |
|---|---|---|
| 1 | `PAYTABS_ENABLED/PROFILE_ID/SERVER_KEY/REGION/MODE` + Sale `tran_ref` | البند 2 |
| 2 | `SOFRA_ALERT_WEBHOOK_URL` + `_TOKEN` + جهاز مشترك + موافقة تنبيه واحد | البند 5 |
| 3 | تصريح مكتوب + Snapshot معزولة + مفتاح HMAC + موافقة استيراد | البند 7 |
| 4 | موافقة تفعيل Scheduler + نافذة تغيير + on-call + Pause مثبتة | البند 9 |
| 5 | حساب PayTabs صالح للاسترداد + سياسة المبالغ | البند 12 |
| 6 | تنسيق OpenCode لرحلة مشتركة + بيانات اعتماد بيئة E2E | البند 14 |
| 7 | قرار الحساب المستفيد وسياسة العجز/الفروقات وحدود التسوية | تشغيل COD |
| 8 | قرار سياسة سحب النقاط في الحالات غير المنصوصة | حالات مراجعة الولاء |

### 10.4 مخاطر وقيود متبقية

1. **كل سلوك المزوّد محاكى**؛ لا اتصال شبكي بـ PayTabs في أي اختبار.
2. **ntfy:** التوافق مثبت محلياً فقط؛ عنوان root غير مدعوم بالعقد (يحتاج `topic`).
3. **Scheduler:** لا scrape إنتاجي ولا تنبيه خارجي؛ انقطاع الشبكة الحقيقي غير مثبت.
4. **Historical Audit:** لا بيانات؛ أي «تدقيق» على بيانات حقيقية غير مصرَّح به.
5. **التكامل:** الرحلة بين الأنظمة لم تُنفَّذ؛ ملكية السعر النهائي والنقاط لدى OpenCode.
6. **COD:** الحساب المستفيد وسياسة العجز غير معتمدين؛ لا تحصيل حقيقي.
7. **`PAYTABS_MODE` تصريح لا حارس:** التطبيق لا يقرأه؛ مفتاح Live مع منطقة صحيحة
   سيعمل. الحماية التشغيلية في أداة Sandbox فقط (`--confirm-sandbox` وسقف المبلغ
   ورفض بيئة الإنتاج)، و`PAYTABS_CALLBACK_URL` الافتراضي `localhost` لا يصله IPN.
8. **تنظيف العنقود على Windows:** أُصلح (`_remove_workdir`: ثلاث محاولات + تحذير
   صريح). ملاحظتان مقاسه‌تان: (أ) التشغيل الأول المقطوع بمهلة الأداة (295s)
   تَرَك عنقوداً يتيماً لأن teardown لم يُنفَّذ — أُزيل يدوياً وتحقق العدد؛
   (ب) 28 مجلداً قديماً (24–28 نوفمبر) باقٍ في `%TEMP%` خارج المستودع، يُزال عند الرغبة:
   `Remove-Item -Recurse -Force "$env:TEMP\sofra-full-suite-pg-*"`.

---

## ملحق — الملفات المتغيرة في هذا الشوط

| الملف | التغيير |
|---|---|
| `app/services/finance/reconciliation_alerts.py` | **+** توافق ntfy (`ntfy_headers`: X-Title/Priority/Tags/Message) |
| `tests/finance/test_alert_webhook_delivery.py` | **+2** اختبار (ترويسات ntfy لكل شدّة، ولا تسريب للتوكن) |
| `docs/ALERTS_NTFY_DESTINATION.md` | **جديد** — عقد الوجهة والتفعيل والتحقق |
| `docs/FREEBUFF_FINAL_FINANCE_AND_OPERATIONS_CLOSURE_REPORT.md` | **جديد** — هذا التقرير |
| `docs/PAYTABS_SANDBOX_EXECUTION_REPORT.md` | **جديد** — بوابة PayTabs Sandbox: جرد، مراجعة، 42 اختباراً، قائمة المالك |
| `.env.example` | **+** `PAYTABS_MODE=sandbox` + تعليقا callback العام ونطاق الوضع |
| `app/services/finance/audit_copy.py` | (سابق هذا اليوم) تطابق head + منع head متعدد |
| `scripts/historical_audit_copy.py` | (سابق) أمر `schema-check` |
| `scripts/verify_audit_source_orders.py` | (سابق) بوابة `is_test_order` |
| `tests/finance/test_historical_audit_copy.py` | (سابق) +3 اختبارات وتأكيد parity |
| `tests/ephemeral_postgres.py` | (سابق) حذف موثوق للعنقود مع تحذير صريح |
| `docs/HISTORICAL_AUDIT_*` | (سابق) التصريح/البيئة/المفتاح + §9 في تقرير الاستيراد |

لم تُمَس: `app/api`، `migrations/`، `app/models/`، أي ملف Flutter/Admin/Bot/OpenCode.
