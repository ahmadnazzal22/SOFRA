# HISTORICAL AUDIT — إنشاء البيئة المعزولة والتحقق منها

هذا الدليل ينشئ قاعدتين فقط:

| القاعدة | الدور | المحتوى |
|---|---|---|
| `sofra_audit_snapshot` | المصدر | نسخة/لقطة يسلّمها المالك، تُستعاد على مضيف معزول |
| `sofra_audit` | الهدف | مخطط فارغ بنفس head، يستقبل الحزمة المنزوعة الهوية |

**قاعدة صارمة:** لا يُنشأ أي منهما بالاتصال بالإنتاج أو `sofra_dev`. اللقطة
تُنتَج بأدوات المالك على نسخة ثانوية، وتُسلَّم كملف؛ ونحن نستعيدها فقط.

---

## 0. المتطلبات

- PostgreSQL 18 (نفس إصدار المخطط) على مضيف معزول، منفذ خاص (مثال `55432`).
- دور تطبيق `sofra` (NOSUPERUSER) + دور استعادة/مالك للأغراض الإدارية.
- امتداد PostGIS متاح على المضيف.
- ملف اعتماد محمي (`PGPASSFILE` أو `.pgpass`) — **لا كلمات مرور في الأوامر**.
- الملفات التالية في مجلد محمي خارج المستودع (مثال `/secure/handover`):
  `sofra_snapshot.dump`، ومفتاح التصعيد.

```bash
export PGHOST=127.0.0.1 PGPORT=55432 PGUSER=sofra_audit_owner
export PGPASSFILE=/secure/handover/pgpass
export HANDOVER=/secure/handover
```

---

## 1. استلام اللقطة (مسؤولية المالك)

1. تُنتَج اللقطة من نسخة ثانوية/Replica، لا من العقدة الأساسية.
2. تُسلَّم كملف `pg_dump -Fc` (أو نسخة قاعدة فيزيائية مُدارة من المالك).
3. تُرفق معها: رقم التصريح، الفترة، وإقرار `is_test_order`.

> لا نطلب ولا نستخدم اتصالاً مباشراً بمصدر الإنتاج في أي خطوة.

---

## 2. إنشاء `sofra_audit_snapshot`

```bash
createdb -O sofra sofra_audit_snapshot
pg_restore --no-owner --no-privileges --exit-on-error \
  -d sofra_audit_snapshot "$HANDOVER/sofra_snapshot.dump"
psql -d sofra_audit_snapshot -v ON_ERROR_STOP=1 \
  -c 'CREATE EXTENSION IF NOT EXISTS postgis;'
psql -d sofra_audit_snapshot -v ON_ERROR_STOP=1 \
  -c 'GRANT USAGE ON SCHEMA public TO sofra;' \
  -c 'GRANT SELECT ON ALL TABLES IN SCHEMA public TO sofra;'
```

**تحقق فوري (قراءة فقط):**

```bash
# head واحد فقط — يجب أن يطبع سطراً واحداً
psql -At -d sofra_audit_snapshot -c 'SELECT version_num FROM alembic_version;'

# بوابة is_test_order (سكربت مستقل، لا يطبع أي معرّف)
python scripts/verify_audit_source_orders.py \
  --source-url "postgresql+psycopg://sofra@127.0.0.1:55432/sofra_audit_snapshot" \
  --confirm-source-database sofra_audit_snapshot \
  --output "$HANDOVER/order-gate.json"
```

- `PASS` (exit 0) = كل الطلبات اختبارية.
- `FAIL` (exit 1) = توقف: النسخة لا تُحمَّل في المخطط الحالي.
- `exit 3` = لا طلبات: غير قاطع، راجع النطاق.

> ملاحظة: مخطط SOFRA الحالي يفرض `orders.is_test_order = true` بقيد `CHECK`، لذا
> الخطر الحقيقي هو لقطة من مخطط أقدم أو استعادة عطّلت triggers. البوابة تغطي هذه
> الحالة وتُثبت الشرط قبل التصدير.

---

## 3. إنشاء `sofra_audit` (فارغة، بنفس المخطط)

لا يُستخدم `alembic upgrade` هنا: حرّاس المشروع تمنع أي قاعدة غير `sofra_test`.
البديل المعتمد: نسخ **المخطط فقط** من اللقطة (التي تحمل نفس head).

```bash
createdb -O sofra sofra_audit

pg_dump --schema-only --no-owner --no-privileges --no-comments \
  -d sofra_audit_snapshot -f "$HANDOVER/schema.sql"

psql -d sofra_audit -v ON_ERROR_STOP=1 -f "$HANDOVER/schema.sql"

# الصلاحيات لدور التطبيق
psql -d sofra_audit -v ON_ERROR_STOP=1 \
  -c 'GRANT USAGE ON SCHEMA public TO sofra;' \
  -c 'GRANT ALL ON ALL TABLES IN SCHEMA public TO sofra;' \
  -c 'GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO sofra;'

# سطر head الوحيد (يُقرأ من المصدر، لا يُخمَّن)
HEAD=$(psql -At -d sofra_audit_snapshot -c 'SELECT version_num FROM alembic_version;')
psql -d sofra_audit -v ON_ERROR_STOP=1 \
  -c "INSERT INTO alembic_version (version_num) VALUES ('$HEAD');"
```

**تحقق أن الهدف فارغ فعلاً:**

```bash
psql -At -d sofra_audit -c \
  'SELECT count(*) FROM finance_refunds;'   # يجب 0
psql -At -d sofra_audit -c 'SELECT count(*) FROM orders;'  # يجب 0
```

> `pg_dump --schema-only` لا ينسخ البيانات، لذا الهدف فارغ بالبناء. لا تُستخدم
> `CREATE DATABASE … TEMPLATE` لأنها تنسخ البيانات وتفشل مع وجود اتصالات.

---

## 4. إثبات تطابق Alembic head بين المصدر والهدف

الفحص يقرأ head المصدر من `manifest` الحزمة (وقت التصدير) ويقارنه بـ:

1. وجود **سطر واحد** في `alembic_version` بالهدف،
2. تطابق القيمة مع head المصدر،
3. وجود الجداول التسعة المطلوبة،
4. وجود كل عمود تكتبه الحزمة في كل جدول.

```bash
python scripts/historical_audit_copy.py schema-check \
  --package "$HANDOVER/audit-package" \
  --target-url "postgresql+psycopg://sofra@127.0.0.1:55432/sofra_audit" \
  --confirm-target-database sofra_audit
```

- `clean: true` و exit 0 = تطابق كامل.
- `target_head_mismatch` / `target_head_not_single` / `table_missing:*` /
  `column_missing:*` = توقف، لا تحميل.

نفس الفحص يُنفَّذ تلقائياً داخل `run`، فلا يمكن تحميل حزمة في مخطط مختلف.

---

## 5. المفتاح (ملخص — التفاصيل في دليل المفتاح)

```bash
python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(48)).decode())" \
  > "$HANDOVER/audit-pseudonym.key"
chmod 600 "$HANDOVER/audit-pseudonym.key"   # أو icacls على Windows
```

يُحفظ خارج المستودع، ولمالك معلوم، ولا يُطبع ولا يُرفق.

---

## 6. الأمر النهائي بعد توفير كل المدخلات

```bash
cd backend

# 1) بوابة الطلبات الاختبارية (قراءة فقط)
./.venv/Scripts/python.exe scripts/verify_audit_source_orders.py \
  --source-url "$SOFRA_AUDIT_SOURCE_URL" \
  --confirm-source-database sofra_audit_snapshot \
  --output "$HANDOVER/order-gate.json"

# 2) بناء الحزمة المنزوعة الهوية (قراءة فقط على المصدر)
./.venv/Scripts/python.exe scripts/historical_audit_copy.py build \
  --source-url "$SOFRA_AUDIT_SOURCE_URL" \
  --confirm-source-database sofra_audit_snapshot \
  --source-kind snapshot \
  --authorization-reference "<رقم التصريح>" \
  --output "$HANDOVER/audit-package" \
  --pseudonym-key-file "$HANDOVER/audit-pseudonym.key"

# 3) فحص الحزمة بلا قاعدة
./.venv/Scripts/python.exe scripts/historical_audit_copy.py verify \
  --package "$HANDOVER/audit-package"

# 4) تطابق المخطط (المصدر مقابل الهدف)
./.venv/Scripts/python.exe scripts/historical_audit_copy.py schema-check \
  --package "$HANDOVER/audit-package" \
  --target-url "$SOFRA_AUDIT_TARGET_URL" \
  --confirm-target-database sofra_audit

# 5) التحميل والتحقق والتدقيق (القاعدة المعزولة فقط)
./.venv/Scripts/python.exe scripts/historical_audit_copy.py run \
  --package "$HANDOVER/audit-package" \
  --target-url "$SOFRA_AUDIT_TARGET_URL" \
  --confirm-target-database sofra_audit \
  --output "$HANDOVER/audit-report.json"
```

**شروط النجاح:** بوابة `PASS`، `verify` بلا ملاحظات، `schema-check` نظيف،
`run` بـ `introduced = {}` وتقرير محفوظ. أي فشل = توقف، لا "إصلاح" للبيانات.

---

## 7. بعد الانتهاء

```bash
dropdb sofra_audit
dropdb sofra_audit_snapshot
shred -u "$HANDOVER/audit-pseudonym.key"   # أو Delete-Secure على Windows
```

يُوثَّق الإتلاف (التاريخ، المنفّذ، أسماء القواعد) في نفس تذكرة التصريح — بلا أي
محتوى بيانات.

---

## 8. ما لا يُفعل

- لا اتصال بمصدر الإنتاج ولا `sofra_dev` (الحرّاس ترفضهما قبل فتح الاتصال).
- لا `CREATE DATABASE … TEMPLATE sofra_test` (تنسخ بيانات وتفشل مع الاتصالات).
- لا `alembic upgrade` لقاعدة غير `sofra_test` (حرّاس المشروع).
- لا `TRUNCATE`/`DELETE` على المصدر — المصدر للقراءة فقط.
- لا كلمات مرور أو مفاتيح داخل الأوامر أو المستودع أو التذاكر.
- لا إعادة استخدام حزمة قديمة بعد تغيير المخطط (head سيتغير).
