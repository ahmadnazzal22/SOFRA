# HISTORICAL AUDIT — مواصفة حزمة البيانات المنزوعة الهوية

**الغرض:** استقبال نسخة تاريخية مصرَّحاً بها من بيانات SOFRA، تحويلها إلى حزمة
منزوعة الهوية، واستيرادها إلى قاعدة معزولة لتشغيل `audit_legacy_refunds`
عليها — دون الاتصال بالإنتاج أو `sofra_dev`، ودون تعديل البيانات الأصلية.

**التنفيذ:** `backend/app/services/finance/audit_copy.py`
**الواجهة:** `backend/scripts/historical_audit_copy.py`
**الاختبارات:** `backend/tests/finance/test_historical_audit_copy.py`

---

## 1. الضمانات

| الضمانة | كيف تُفرض |
|---|---|
| لا اتصال بقاعدة مشتركة/إنتاج | `guard_source` يرفض `sofra_dev`, `sofra`, أي اسم فيه `prod`/`dev`، ويشترط `--source-kind` من {snapshot, replica, imported-copy} و`--authorization-reference` |
| القراءة فقط على المصدر | `SET TRANSACTION READ ONLY` ثم `rollback()` دائماً |
| لا تعديل للأصل | لا `INSERT/UPDATE/DELETE` في مسار البناء إطلاقاً |
| لا أسرار في الحزمة | مفتاح التصعيد لا يُكتب؛ الـ manifest يحمل بصمة المفتاح فقط |
| لا تفعيل أو نشر | لا يلمس Scheduler ولا PayTabs ولا أي بيئة تشغيل |
| لا إصلاح صامت للبيانات | الاستيراد يحافظ على العيوب ليصنّفها التدقيق؛ لا "تنظيف" |

---

## 2. الجداول والحقول المطلوبة

الحزمة **إسقاط تدقيقي** (projection) وليست نسخة كاملة من القاعدة: فقط ما يقرأه
`audit_succeeded_refunds` وما يحتاجه من مفاتيح أجنبية.

### 2.1 `finance_refunds` (المصدر الأساسي)

| الحقل | النوع | لماذا |
|---|---|---|
| `id` | uuid | مفتاح الصف + ربط القيد (`journal.source_id`) |
| `payment_intent_id` | uuid | ربط الدفعة + تجميع المبالغ |
| `order_id` | uuid | فحص اتساق حالة الطلب |
| `amount`, `currency` | numeric(18,3), char(3) | مطابقة المبلغ/العملة |
| `status` | varchar | يُختار `succeeded` فقط |
| `reason` | varchar | لا يُقرأ → يُحجب |
| `commission_policy` | varchar | يُحفظ كما هو (سياسة) |
| `requested_by`, `approved_by`, `approved_at` | varchar, timestamptz | كشف `missing_approval` |
| `provider_reference` | varchar | كشف المرجع المكرر/المساوي لمرجع البيع |
| `failure_code` | varchar | يُحفظ إن طابق نمط الكود الآمن |
| `idempotency_key`, `journal_entry_id` | varchar, uuid | سلامة القيد |
| `created_at`, `updated_at` | timestamptz | نطاق التاريخ + فحص الترتيب |

### 2.2 `finance_payment_intents`

`id, order_id, customer_id, store_id, amount, currency, method, status,
provider_code, provider_reference, idempotency_key, expires_at, created_at,
updated_at` — و`metadata_json` يُستبدل بـ `{}`.

### 2.3 `finance_journal_entries` و`finance_journal_lines`

- الرأس: `id, sequence, reference, currency, idempotency_key, fingerprint,
  occurred_at, recorded_at, actor, source_type, source_id, reason, reversal_of`
  (`reason` و`metadata_json` محجوبان).
- السطور: `id, transaction_id, line_number, account_code, side, amount, memo`
  (`memo` محجوب).
- يُصدَّر فقط قيد الاسترداد: `source_type='refund' AND source_id IN (refunds)`
  أو `idempotency_key = 'refund.settle:<refund_id>'` أو ما يشير إليه
  `finance_refunds.journal_entry_id`.

### 2.4 الآباء المطلوبة للمفاتيح الأجنبية

| الجدول | الحقول المصدرة | ملاحظة |
|---|---|---|
| `users` | `id` فقط | يُولَّد هاتف اصطناعي وكلمة مرور بديلة |
| `orders` | `id, customer_id, branch_id, store_id, status, payment_status, currency, subtotal, delivery_fee, total, promotion_discount, delivery_discount, loyalty_discount, discount_total, loyalty_points_redeemed, is_test_order, idempotency_key, request_hash, created_at, updated_at` | العنوان والموقع والكوبون تُحجب |
| `branches` | `id, brand_id, store_id, name, timezone_name` | الاسم يُستبدل، العنوان يُسقط |
| `stores` | `id, name` | الاسم يُستبدل |
| `brands` | `id, name` | الاسم يُستبدل |

`orders.payment_status` ضروري: بدونه يتخطى التدقيق فحص اتساق الطلب بصمت.

---

## 3. قائمة تحقق إزالة الهوية

| الحقل | المعالجة | التصنيف |
|---|---|---|
| `users.phone_e164` | رقم اصطناعي `+9627########` مشتق من المفتاح | بيانات شخصية |
| `users.password_hash` | `!de-identified-no-login` | سرّ |
| `users.role_id`, `phone_verified_at` | `NULL` | ربط هوية |
| `orders.delivery_address` | `[redacted]` | بيانات شخصية/موقع |
| `orders.latitude/longitude`, `delivery_location` | `0`, `POINT(0 0)` | موقع |
| `orders.coupon_code`, `promotion_snapshot`, `delivery_fee_breakdown`, `cancel_request_reason` | إسقاط/`NULL` | قد تحمل هوية |
| `orders.idempotency_key`, `request_hash` | رمز HMAC (يحفظ التمايز) | معرّف قابل للربط |
| `finance_payment_intents.provider_reference` | `ref_<hmac24>` | معرّف مزوّد |
| `finance_payment_intents.metadata_json` | `{}` | حرّ |
| `finance_journal_entries.actor`, `reference` | `operator_<hmac8>` / `jref_<hmac24>` | هوية موظف |
| `finance_journal_entries.reason`, `metadata_json` | `NULL` / `{}` | حرّ |
| `finance_journal_lines.memo` | `NULL` | حرّ |
| `finance_refunds.reason` | `[redacted]` | حرّ |
| `finance_refunds.requested_by/approved_by` | `operator_<hmac8>` (و`NULL` يبقى `NULL`) | هوية موظف |
| `stores/branches/brands.name` | `store_/branch_/brand_<hmac24>` | هوية تجارية |
| `branches.address`, `city`, `district`, `contact_label`, `location` | غير مصدَّرة | هوية تجارية/موقع |
| جداول غير مصدَّرة | `finance_webhook_events` (body موقّع)، `payment_attempts`, `payment_status_events`, `finance_audit_log`, settlements/commissions/COD/chargebacks, catalog, delivery, notifications, loyalty, chat | أسرار/بيانات شخصية لا يحتاجها التدقيق |

**تحقق آلي:** `verify_package` يرفض أي حزمة تحتوي `@` أو `http(s)://` أو
`Bearer ` أو `sk_live` أو `BEGIN PRIVATE KEY`، أو رقماً بشكل هاتف لا يبدأ
بـ `+9627`، أو عنوان طلب غير محجوب، أو كلمة مرور غير البديلة.

---

## 4. استبدال المعرفات

- **المعرّف:** `UUID( HMAC-SHA256(key, "uuid\0" + lower(original))[:16] )` بإصدار 5.
- **العلاقات:** نفس الأصل → نفس البديل في كل الجداول، لذلك تبقى المفاتيح الأجنبية
  و`journal.source_id == str(refund.id)` و`refund.settle:<id>` صحيحة.
- **النصوص:** `prefix + HMAC(...)[:24]` — يحفظ التساوي (كشف المرجع المكرر) دون
  حفظ القيمة.
- **المفتاح:** `SOFRA_AUDIT_PSEUDONYM_KEY` أو `--pseudonym-key-file`، ≥ 32 بايت،
  لا افتراضي ضعيف. يُحفظ خارج المستودع، ولا يُطبع ولا يُسجَّل.
- **البصمة:** `manifest.pseudonymization.key_id = sha256(key)[:12]` للتحقق من
  أن الحزمتين استخدمتا نفس المفتاح دون كشفه.

---

## 5. صيغة الحزمة

```
package/
  manifest.json
  brands.jsonl
  stores.jsonl
  branches.jsonl
  users.jsonl
  orders.jsonl
  finance_payment_intents.jsonl
  finance_journal_entries.jsonl
  finance_journal_lines.jsonl
  finance_refunds.jsonl
```

- **JSONL** (سطر JSON واحد لكل صف، UTF-8، مفاتيح مرتبة) — لا CSV: يفقد الأنواع
  ويسمح بأخطاء quoting، ولا dump SQL: يحمل grants/owners وتعليقات قد تسرّب.
- **الأنواع:** UUID كنص canonical، المبالغ كنص عشري بلا أس، التواريخ ISO-8601 UTC
  مع إزاحة، القيم المنطقية JSON.
- **`manifest.json`:**
  `format`, `created_at`, `source {kind, authorization_reference, schema_revision,
  database_class}`, `scope {refund_statuses, created_before, limit, counts}`,
  `pseudonymization`, `redactions`, `exclusions`, و`tables[{name, file, rows,
  sha256, columns}]`.
- **التحقق قبل أي تحميل:** مجموعة الملفات مطابقة تماماً، `sha256` لكل ملف، عدد
  الأسطر = `rows`، الأعمدة = المواصفة، ورفض أي عمود/ملف زائد.

---

## 6. التحقق بعد الاستيراد

**بنية الاستيراد (يجب أن تكون صفراً):** يتيم في كل علاقة (`refund→intent/order`,
`intent→order/customer`, `order→branch/store`, `line→journal`)، عدم تطابق
`journal.source_id` مع الـ refund، أعداد الجداول مقابل الـ manifest، صف طلب غير
اختباري، عنوان غير محجوب، كلمة مرور غير بديلة.

**جودة بيانات المصدر (تُحفظ وتُصنَّف، لا تُصلَح):** قيد غير متوازن، مرجع مكرر،
قيد مفقود، مبلغ غير موجب، دقة > 3 منازل، عملة مختلفة، مجموع استرداد > الدفعة،
تاريخ مستقبلي/مستحيل، `updated_at < created_at`.

**التغطية:** عدد الاستردادات، الحالات، العملات، السنوات، نطاق التاريخ، عدد
المراجع والقيم وقيود اليومية، وعدد الدفعات/الطلبات/القيود/السطور.

---

## 7. دليل التشغيل

**المتطلبات المسبقة**

1. نسخة مصرَّحاً بها (snapshot/replica) على مضيف معزول، وقرار تصريح مكتوب.
2. قاعدة هدف **فارغة** بنفس إصدار المخطط (head)، باسم يطابق
   `sofra_test|sofra_audit|sofra_copy(_suffix)?`.
3. مفتاح تصعيد ≥ 32 بايت في ملف خارج المستودع.

**الأوامر**

```bash
# 0) بوابة الطلبات الاختبارية (قراءة فقط، سكربت مستقل)
python scripts/verify_audit_source_orders.py \
  --source-url "$SOFRA_AUDIT_SOURCE_URL" \
  --confirm-source-database sofra_audit_snapshot \
  --output /secure/order-gate.json

# 1) بناء الحزمة (قراءة فقط)
python scripts/historical_audit_copy.py build \
  --source-url "$SOFRA_AUDIT_SOURCE_URL" \
  --confirm-source-database sofra_audit_snapshot \
  --source-kind snapshot \
  --authorization-reference CHG-1234 \
  --output /secure/audit-package \
  --pseudonym-key-file /secure/audit-pseudonym.key \
  [--created-before 2026-01-01T00:00:00+00:00] [--limit N]

# 2) فحص الحزمة بلا قاعدة
python scripts/historical_audit_copy.py verify --package /secure/audit-package

# 3) تطابق Alembic head وعمود المخطط بين المصدر والهدف
python scripts/historical_audit_copy.py schema-check \
  --package /secure/audit-package \
  --target-url "postgresql+psycopg://sofra@127.0.0.1:5432/sofra_audit" \
  --confirm-target-database sofra_audit

# 4) تحميل + تحقق + تدقيق على القاعدة المعزولة
python scripts/historical_audit_copy.py run \
  --package /secure/audit-package \
  --target-url "postgresql+psycopg://sofra@127.0.0.1:5432/sofra_audit" \
  --confirm-target-database sofra_audit \
  --output /secure/audit-report.json
```

إنشاء البيئة خطوة-بخطوة (بلا اتصال بالإنتاج):
`backend/docs/HISTORICAL_AUDIT_ENVIRONMENT_SETUP.md`.

**رموز الخروج:** `0` تدقيق قاطع ونظيف، `1` نتائج/عيوب، `2` رفض حارس أو حزمة
غير صالحة، `3` لا استردادات (غير قاطع).

---

## 8. القيود المعروفة

- كل صف `verified` يبقى بحاجة إلى استعلام `GET` واحد على PayTabs قبل اعتباره
  مسوّى؛ الحزمة لا تحمل بيانات مزوّد.
- المعرفات في الحزمة بدائل؛ لا يمكن مطابقة النتائج بالأصل دون المفتاح (بالتصميم).
- الحزمة إسقاط تدقيقي: لا تُستخدم لأي غرض آخر غير هذا التدقيق.
- مخطط SOFRA الحالي يفرض `orders.is_test_order = true`؛ نسخة تحتوي طلبات حقيقية
  بهذه العلامة `false` سترفض عند التحميل (وهذا مكشوف لا مُصلَح).
- لا تُصدَّر جداول webhook لأنها تحمل body موقّعاً ورأس توقيع.
