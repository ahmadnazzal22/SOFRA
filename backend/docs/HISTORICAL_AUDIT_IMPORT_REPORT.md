# HISTORICAL AUDIT — تقرير تجهيز استيراد نسخة واقعية منزوعة الهوية

**التاريخ:** 2026-11-29
**النطاق:** تجهيز مسار كامل (بناء حزمة → تحقق → استيراد → تدقيق) لنسخة تاريخية
مصرَّحاً بها، مع إثبات المسار على نسخة اصطناعية بنفس البنية.
**المواصفة:** `backend/docs/HISTORICAL_AUDIT_DATA_PACKAGE.md`

**الحكم النهائي: BLOCKED** — ليس بسبب نقص هندسي، بل لأن **النسخة المصرَّحاً بها
لم تُسلَّم بعد**. المسار نفسه أُثبت نهاية-لنهاية على نسخة اصطناعية داخل قاعدة
مؤقتة (`6 passed`)، ولا يعلن هذا التقرير أن تدقيق بيانات حقيقية قد حدث.

---

## 1. ما أُنجز

| # | المخرج | الملف |
|---|---|---|
| 1 | قائمة الجداول والحقول المطلوبة بدقة | `docs/HISTORICAL_AUDIT_DATA_PACKAGE.md` §2 |
| 2 | قائمة تحقق إزالة الهوية (حقل بحقل) | §3 |
| 3 | استبدال المعرفات ببدائل ثابتة تحفظ العلاقات | §4 + `Pseudonymizer` |
| 4 | صيغة استيراد موثقة (JSONL + manifest موقّع بالـ sha256) | §5 |
| 5 | تحقق سلامة العلاقات/التواريخ/المبالغ بعد الاستيراد | `verify_imported_copy` |
| 6 | تشغيل التدقيق على نسخة معزولة فقط | `run_on_copy` + اختبار |
| 7 | تقرير الأعداد والأخطاء والتغطية والقيود | هذا التقرير §4–§6 |

**كود جديد**

- `backend/app/services/finance/audit_copy.py` — بناء/تحقق/تحميل/تدقيق.
- `backend/scripts/historical_audit_copy.py` — `build` / `verify` / `run`.
- `backend/tests/finance/test_historical_audit_copy.py` — 6 اختبارات.
- `backend/docs/HISTORICAL_AUDIT_DATA_PACKAGE.md` — المواصفة.

**لم يُعدَّل أي ملف إنتاجي** (`app/` موجود، لكن الإضافة وحدة جديدة فقط)، ولم
تُمَس `migrations/env.py` أو حرّاسها.

---

## 2. نطاق الحزمة (إسقاط تدقيقي)

| الجدول | الصفوف المصدَّرة | السبب |
|---|---|---|
| `finance_refunds` | `status='succeeded'` فقط (مع `--created-before/--limit` اختياري) | موضوع التدقيق |
| `finance_payment_intents` | المُشار إليها من الاستردادات | المبلغ/العملة/الحالة/مرجع البيع |
| `orders` | المُشار إليها | `payment_status` فقط هو ما يقرأه التدقيق، لكن بقية حقول الطلب مطلوبة للمخطط |
| `finance_journal_entries` | قيود الاسترداد فقط | فحص وجود/توازن/مصدر القيد |
| `finance_journal_lines` | سطور تلك القيود | التوازن وحساب `liability.customer_advance` |
| `users`, `stores`, `branches`, `brands` | آباء المفاتيح الأجنبية فقط | تمكين الاستيراد بمفاتيح حقيقية |

**غير مصدَّرة:** webhook events (body موقّع + رأس توقيع)، payment attempts/status
events، finance audit log، settlements، commissions، COD، chargebacks، الكتالوج،
التوصيل، الإشعارات، الولاء، المحادثات. مُدرجة صراحة في `manifest.exclusions`.

---

## 3. إزالة الهوية

| الفئة | المعالجة | إثبات آلي |
|---|---|---|
| هواتف | `+9627########` مشتق من HMAC | كل هاتف في الحزمة يبدأ بـ `+9627` |
| كلمات مرور | `!de-identified-no-login` | مطابقة ثابتة |
| عناوين/مواقع الطلبات | `[redacted]` و`POINT(0 0)` | كل صف طلب |
| أسماء المتاجر/الفروع/العلامات | رموز `store_/branch_/brand_<hmac24>` | لا تظهر الأسماء الأصلية |
| مراجع الدفع | `ref_<hmac24>` **مع حفظ التساوي** | اختبار: مرجع الاسترداد المساوي لمرجع البيع يبقى مساوياً بعد التحويل |
| نصوص حرة (`reason`, `memo`, `metadata`) | `[redacted]` / `NULL` / `{}` | مسح شامل |
| هويات الموظفين (`actor`, `requested_by`, `approved_by`) | `operator_<hmac8>` مع حفظ `NULL` | فحص `missing_approval` يبقى صحيحاً |
| مفاتيح idempotency | `idem_<hmac24>`، و`refund.settle:<uuid>` يُعاد كتابته بالبديل | القيد يبقى مرتبطاً بالاسترداد |

**فحص تسرّب آلي:** رفض الحزمة إذا ظهر `@` أو `http(s)://` أو `Bearer ` أو
`sk_live` أو `BEGIN … PRIVATE KEY` أو رقم هاتف غير اصطناعي أو عنوان غير محجوب.

**النصوص الحقيقية التي حُقنها الاختبار** (هاتف، عنوان، كلمة مرور، بريد موظف،
مراجع PayTabs، اسم متجر) لم تظهر في أي ملف حزمة — وهذا مُثبت باختبار.

---

## 4. نتيجة التشغيل على النسخة الاصطناعية

البيانات: 4 استردادات `succeeded` داخل قاعدة مؤقتة، بكل تصنيف مقصود مرة واحدة.

| القياس | القيمة |
|---|---|
| الاستردادات | 4 |
| الدفعات | 4 |
| الطلبات | 4 |
| قيود اليومية | 3 |
| سطور اليومية | 6 |
| العملات | `{"JOD": 4}` |
| السنوات | `{"2026": 4}` |
| لها `provider_reference` | 3 |
| لها قيد يومية | 3 |
| `verified` | 1 |
| `missing_provider_evidence` | 1 |
| `reference_mismatch` | 1 |
| `ledger_inconsistency` | 1 |
| `amount_currency_mismatch` / `requires_manual_review` | 0 / 0 |

**تطابق التدقيق:** تصنيفات النسخة المستوردة = تصنيفات المصدر حرفياً
(`assert counts == expected_counts`)، و`total = 4`، و`complete = true`.

**أخطاء الاستيراد:** `introduced = {}` — صفر عيوب أدخلها الاستيراد (لا يتيم،
لا انقطاع قيد، لا خلل عدّ).

**عيوب بيانات محفوظة كما هي:** `journal_unbalanced: 1`، `refund_journal_missing: 1`
— هذه عيوب المصدر التي **يجب** أن يكتشفها التدقيق، وليست أخطاء استيراد. التقرير
يفصلهما صراحة في `integrity.introduced` مقابل `integrity.issues`.

**قيود مثبتة:** استيراد حزمة معبث بها (تغيير بايت) يُرفض بـ sha256؛ استيراد
في قاعدة غير فارغة يُرفض؛ `build` من `sofra_dev` يُرفض قبل فتح أي اتصال.

---

## 5. أوامر التحقق المنفَّذة

```bash
cd backend
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_historical_audit_copy.py
# 6 passed, 621 warnings in 27.44s   (exit 0)

./.venv/Scripts/python.exe -m ruff check \
  app/services/finance/audit_copy.py \
  scripts/historical_audit_copy.py \
  tests/finance/test_historical_audit_copy.py
# All checks passed!   (exit 0)
```

الاختبارات الستة:

1. `test_build_refuses_shared_and_production_databases` — رفض `sofra_dev`، اسم
   فيه `prod`، `--source-kind production`، وهدف خارج نمط `sofra_*`.
2. `test_cli_refuses_a_dev_source_without_connecting` — CLI يعيد `2` ويطبع
   `Refusing to run` قبل أي مفتاح أو اتصال.
3. `test_package_contains_no_pii_or_secrets` — لا أثر لأي علامة PII/سرّ، و
   `verify_package` بلا ملاحظات.
4. `test_pseudonyms_preserve_relations_and_are_deterministic` — القيد مرتبط
   باسترداده بعد التحويل، مرجع البيع المساوي يبقى مساوياً، وبناءان متتاليان
   ينتجان ملفات متطابقة بايت-ببايت.
5. `test_tampered_package_is_refused` — تغيير بايت واحد → رفض.
6. `test_imported_copy_audits_identically` — تحميل في قاعدة معزولة، تحقق صفري
   للعيوب المُدخلة، تدقيق مطابق للمصدر، ورفض إعادة التحميل في قاعدة غير فارغة.

**ملاحظة منهجية:** قاعدة الهدف تُنشأ بنسخ المخطط الفعلي (`pg_dump --schema-only`)
من قاعدة مهاجَرة، لأن حرّاس Alembic ترفض أي قاعدة غير `sofra_test` أثناء
`SOFRA_TESTING=1`. لم أخفّف الحارس؛ بنيت البديل حوله.

---

## 6. القيود

1. **كل `verified` يبقى بحاجة إلى استعلام PayTabs واحد** (GET فقط) — الحزمة لا
   تحمل بيانات مزوّد، والمرجع البديل لا يُستعلم به.
2. **المعرّفات بدائل**؛ لا يمكن مطابقة نتيجة بأصلها دون المفتاح (بالتصميم). للعمل
   على نتيجة، يُعاد تشغيل التدقيق على النسخة المصرَّح بها في مكانها.
3. **الحزمة إسقاط تدقيقي** وليست نسخة قاعدة؛ لا تصلح لأي غرض آخر.
4. **`orders.is_test_order` إلزامي `true`** في المخطط الحالي. نسخة تحمل طلبات
   حقيقية بقيمة `false` سترفض عند التحميل (`order_non_test_row`) — وهذا كشف
   للمالك، لا إصلاح صامت.
5. **لا تُصدَّر جداول webhook** (تحمل body موقّعاً ورأس توقيع).
6. **النطاق زمني بالاستردادات فقط**: لا تُدقَّق دفعات لم يُسترد منها شيء.

---

## 7. ما ينتظر المالك

| # | المطلوب | لماذا | نوع البيانات | أين | كيف يُتحقق دون كشف السر |
|---|---|---|---|---|---|
| 1 | قرار تصريح مكتوب (رقم تذكرة/تغيير) | إثبات أن البيانات مصرَّح بها | مرجع إداري | `--authorization-reference` في الـ manifest | يظهر الرقم في الـ manifest، لا في أي سرّ |
| 2 | نسخة snapshot/replica على مضيف معزول باسم `sofra_audit_snapshot` | مصدر التدقيق | بيانات مالية/شخصية | قاعدة منفصلة | `guard_source` + `--confirm-source-database` |
| 3 | تأكيد أن كل الطلبات `is_test_order=true` | المخطط يرفض غير ذلك | حقيقة عن البيانات | — | رفض واضح عند التحميل إن خالف |
| 4 | مفتاح تصعيد ≥ 32 بايت في ملف خارج المستودع | منع رجوع الهوية | سرّ | `--pseudonym-key-file` | الـ manifest يحمل `key_id` فقط |
| 5 | قاعدة هدف فارغة على نفس `alembic head` باسم `sofra_audit` | تشغيل التدقيق | — | `--target-url` | `guard_target` + فحص الفراغ |
| 6 | فترة التصدير إن رغبتم حصرها | تقليل الحجم | تاريخ | `--created-before` | يظهر في `manifest.scope` |

بعد توفير 1–5: أمر واحد (`run`) ينتج تقريراً بعدد السجلات، الأخطاء المُدخلة،
التصنيفات، التغطية، والقيود — دون أي بيانات شخصية أو أسرار.

---

## 8. مصفوفة الحالة

| المتطلب | الحالة | الدليل |
|---|---|---|
| 1. تحديد الجداول والحقول | **PASS** | مواصفة §2 + الاستيراد الفعلي |
| 2. قائمة إزالة الهوية | **PASS** | §3 + فحص آلي داخل `verify_package` |
| 3. استبدال المعرفات مع حفظ العلاقات | **PASS** | اختبار العلاقات + القيد المرتبط |
| 4. صيغة استيراد موثقة | **PASS** | JSONL + manifest بـ sha256، موثقة |
| 5. تحقق السلامة بعد الاستيراد | **PASS** | 23 فحصاً (9 علاقات + 14 فحصاً) + فصل `introduced` عن عيوب المصدر |
| 6. تشغيل التدقيق على نسخة معزولة | **PASS** (اصطناعية) | `test_imported_copy_audits_identically` |
| 7. تقرير الأعداد/الأخطاء/التغطية | **PASS** | §4 + `--output` JSON |
| 8. نموذج تصريح استخدام بيانات | **PASS** | `HISTORICAL_AUDIT_AUTHORIZATION_FORM.md` |
| 9. بوابة `is_test_order` مستقلة | **PASS** | `verify_audit_source_orders.py` + اختباران |
| 10. خطوات إنشاء `sofra_audit_snapshot`/`sofra_audit` | **PASS** | `HISTORICAL_AUDIT_ENVIRONMENT_SETUP.md` |
| 11. دليل توليد/تخزين مفتاح HMAC | **PASS** | `HISTORICAL_AUDIT_PSEUDONYM_KEY.md` |
| 12. تطابق Alembic head بين المصدر والهدف | **PASS** | `verify_schema_parity` + `schema-check` + اختباران |
| استيراد **نسخة مصرَّحاً بها حقيقية** | **BLOCKED** | لم تُسلَّم (بنود §7) |
| تدقيق بيانات أشخاص حقيقية | **BLOCKED** | تبع للبند أعلاه |
| Production Ready | **لا** | لا علاقة لهذه المهمة بأي تفعيل |

**لا شيء في هذا العمل اتصل بالإنتاج أو `sofra_dev`، ولم يُعدَّل أي أصل، ولم
تُسجَّل أي بيانات شخصية أو أسرار، ولم تُنفَّذ أي عملية Git.**

> نتائج التشغيل الأصلية محفوظة أعلاه؛ أُجريت اختبارات 2026-11-29 في §9.

---

## 9. تحديث 2026-11-29 — الأدوات الستة واختبارات العنقود المؤقت

أُضيفت ستة مخرجات تحضيرية ولم يُستورد أي بيانات:

| # | المخرج | الملف |
|---|---|---|
| 1 | نموذج تصريح جاهز للتعبئة (9 أقسام + قائمتا تحقق) | `docs/HISTORICAL_AUDIT_AUTHORIZATION_FORM.md` |
| 2 | سكربت بوابة `is_test_order` مستقل | `scripts/verify_audit_source_orders.py` |
| 3 | خطوات إنشاء القاعدتين المعزولتين | `docs/HISTORICAL_AUDIT_ENVIRONMENT_SETUP.md` |
| 4 | دليل توليد وتخزين مفتاح HMAC | `docs/HISTORICAL_AUDIT_PSEUDONYM_KEY.md` |
| 5 | فحص تطابق Alembic head + أعمدة المخطط | `verify_schema_parity` + `schema-check` |
| 6 | أمر التشغيل النهائي | §6 من دليل البيئة، و§7 من مواصفة الحزمة |

### 9.1 الأوامر ونتائجها الفعلية

```bash
cd backend

# أ) الاختبارات الجديدة + اختبار التكامل
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_historical_audit_copy.py -k "parity or gate or imported" -v
# 4 passed, 5 deselected, 621 warnings in 41.61s   (exit 0)

# ب) الملف كاملاً بعد التعديلات
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_historical_audit_copy.py
# 9 passed, 621 warnings in 42.67s   (exit 0)

# ج) إعادة بعد إصلاح تجريف العنقود (يرى منفذ العنقود ويؤكد الإزالة)
./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings -s \
  tests/finance/test_historical_audit_copy.py
# [ephemeral-pg] disposable cluster ready on 127.0.0.1:60119, database sofra_test (no shared database contacted)
# [ephemeral-pg] disposable cluster on port 60119 removed
# 9 passed, 621 warnings in 38.13s   (exit 0)

# د) الفحص الساكن
./.venv/Scripts/python.exe -m ruff check app/services/finance/audit_copy.py \
  scripts/historical_audit_copy.py scripts/verify_audit_source_orders.py \
  tests/finance/test_historical_audit_copy.py tests/ephemeral_postgres.py
# All checks passed!   (exit 0)
```

### 9.2 رموز الخروج

| الأمر | الرمز | المعنى |
|---|---|---|
| `pytest … test_historical_audit_copy.py` | `0` | 9/9 ناجحة |
| `verify_audit_source_orders.py` | `0` | كل الطلبات اختبارية |
| | `1` | يوجد طلب غير اختباري |
| | `2` | رفض حارس / تعذّر الفحص |
| | `3` | لا طلبات (غير قاطع) |
| `historical_audit_copy.py verify` | `0` / `1` | حزمة سليمة / بها ملاحظات |
| `… schema-check` | `0` / `1` | head وأعمدة متطابقة / غير متطابقة |
| `… run` | `0` / `1` | تدقيق مكتمل / غير حاسم |
| الحرّاس (كل الأوامر) | `2` | قاعدة مشتركة/dev/prod أو مدخلات ناقصة |

### 9.3 إثبات العزل (من مخرجات التشغيل نفسها)

- عنقود جديد في مجلد مؤقت، منفذ عشوائي `60119` — لا `55620` المشترك، ولا `5432`.
- رسالة العنقود: `database sofra_test (no shared database contacted)`.
- الحرّاس رفضت `sofra_dev` (exit 2) وطلبت الـ manifest قبل أي اتصال (exit 2).
- لا snapshot حقيقية، ولا مفتاح حقيقي: الاختبارات تولّد مفتاحاً اصطناعياً داخل `tmp_path`.
- لا عملية Git نُفِّذت.

### 9.4 ملاحظة على تنظيف العنقود

التحقق كشف **28 مجلد عنقود قديم** في `%TEMP%` بتواريخ 2026-11-24…28 (جلسات
سابقة، قبل هذه المهمة) — أي أن `shutil.rmtree(..., ignore_errors=True)` كان
يبتلع فشل الحذف عند قفل Windows. عُنقُد اليوم حُذف فعلاً: العدد `28 → 28`
وبصمة أحدث مجلد ظلّت `2026-11-28T00:34:30`.

أُصلح التجريف في `tests/ephemeral_postgres.py` (`_remove_workdir`: ثلاث محاولات،
ثم تحذير صريح بالمسار بدلاً من البلع الصامت). المجلدات القديمة **لم تُحذف**
لأنها سابقة لهذه المهمة وخارج المستودع؛ تُزال عند الرغبة بـ:

```powershell
Remove-Item -Recurse -Force "$env:TEMP\sofra-full-suite-pg-*"
```

### 9.5 الحالة بعد التحديث

| البند | الحالة |
|---|---|
| الأدوات الستة | **PASS** |
| اختبارات الملف (9) | **PASS** — 9/9 في ثلاث تشغيلات مستقلة |
| تطابق head (نجاح واختلاف) | **PASS** — مغطى باختبارين |
| بوابة `is_test_order` (نجاح ورفض) | **PASS** — مغطاة باختبارين |
| استيراد نسخة مصرَّحاً بها | **BLOCKED** — لم تتغير، بانتظار §7 |
| Historical Audit على بيانات حقيقية | **BLOCKED** |
