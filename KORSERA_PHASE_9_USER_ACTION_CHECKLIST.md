# KORSERA Phase 9 — User Action Checklist

**Generated:** 2026-11-21  
**Repository:** `C:\dev\SOFRA` | **Branch:** `master` | **Working tree:** 252+ uncommitted/untracked entries preserved  
**Decision today:** **PHASE 9 PARTIALLY COMPLETE** — `PHASE 9: CLOSED` is **not** claimed.

هذه هي اللائحة الوحيدة التي تحتاجها. كل طلب محدد باسم الصلاحية/السر/الموافقة، ومصدره، والإجراء الذي سأتنفذه فور توفيره، والدليل الذي سأحفظه. لا أحتاج جولات متعددة: أرسل الدفعة أدناه دفعة واحدة.

## خلاصة تقنية مهمة (B1/B2)

- CodeQL **متاح مجاناً للمستودعات العامة (public OSS)**، بما في ذلك تحليل CLI ورفع/code scanning.
- المستودعات **private/internal تحتاج GitHub Code Security (GHAS) على خطة Team/Enterprise** وتفعيل Code Security للمستودع.
- لا يوجد `git remote` في هذه المساحة، ولا أداة `gh` مثبتة، لذا لا أستطيع التحقق من إعدادات GitHub الحالية من هنا.
- المصدر الرسمي: <https://docs.github.com/en/code-security/reference/code-scanning/troubleshoot-analysis-errors/private-repository-enablement> و <https://docs.github.com/en/code-security/code-scanning/integrating-with-code-scanning/uploading-a-sarif-file-to-github>.

---

## 1. الجدول المطلوب (مرتب حسب الأولوية، والطلبات المتشابهة مجمّعة)

| Item | What is needed from me | Where to obtain it | Exact action | Evidence after completion |
|---|---|---|---|---|
| **P0-A — B1+B2: المستودع والصلاحيات (دفعة واحدة)** | 1) رابط المستودع على GitHub + هل هو `public` أم `private/internal` + خطة الحساب (Free/Pro/Team/Enterprise). 2) تأكيد تفعيل **Code Security** على المستودع (للخاص). 3) ضبط **Actions → Workflow permissions = Read and write permissions** (لأن `security-events: write` Required للرفع). 4) قرار كتابي: إما أن تنسخ ملف `.github/workflows/quality-gate.yml` بنفسك عبر واجهة GitHub، أو تمنحني موافقة صريحة على `git remote add` + push (لا أفعل ذلك دون إذن). | `https://github.com/<OWNER>/<REPO>/settings` → **Security and quality → Advanced Security → Code Security**؛ و `https://github.com/<OWNER>/<REPO>/settings/actions` → **Workflow permissions**. رخصة Code Security تُطلب من مالك Org/Enterprise عبر نفس الصفحة أو الإدارة. Docs: روابط المصدر أعلاه. | أتحقق من Visibility/الخطة/التفعيل، وأثبت أن الـ workflow المُعدّ يملك `security-events: write` + `actions: read` + `contents: read` (موجود فعلاً في الملف). أرفع **SARIF الحقيقي الناتج عن CodeQL فقط** بعد نجاح التحليل. لن أرفع قالب SARIF التوضيحي ولن أدّعي نجاح رفع قبل ظهور نتيجة فعلية. | `quality/reports/codeql-run-<date>.log`؛ رابط تشغيل الـ workflow؛ رابط **Security → Code scanning** يُظهر النتائج الفعلية؛ تحديث B1/B2 في `KORSERA_PHASE_9_BLOCKER_RESOLUTION_REPORT.md`. |
| **P0-B — B6: تفويض الهجرة (approval مكتوب)** | املأ §7 في `quality/evidence/MIGRATION_APPROVAL_PLAN.md`: اسم البيئة المصرّح بها (غير إنتاجية)، اسم قاعدة البيانات، إصدار PostgreSQL/PostGIS، ناتج `alembic current`، قرار revisions 8–9 (test-only)، ملف الـ backup + SHA-256، نافذة التنفيذ، اسم المنفّذ، اسم مسؤول التراجع، اسم الموافق، والتوقيع/ما يعادله. | مالك البيئة/DBA المعيّن + جدول صيانة معتمد. الخطة جاهزة كاملة في `quality/evidence/MIGRATION_APPROVAL_PLAN.md`. | أتحقق من اكتمال الحقل، أُعيد قراءة `alembic current` على الهدف، أُجرّب upgrade/downgrade على نسخة disposable مستعادة، ثم أنفّذ **فقط بعد موافقتك الكتابية**. لا ألمس أي قاعدة مشتركة/إنتاجية قبل ذلك. | نسخة موقّعة من خطة الهجرة؛ `quality/reports/migration-<env>-precheck.log`؛ `migration-<env>-rehearsal.log`؛ `migration-<env>-apply.log`؛ `migration-<env>-rollback.log` (إن لزم). |
| **P0-C — B7: دفعة الأسرار (بدون إرسال القيم إليّ)** | 1) اسم البيئة لكل سر. 2) أكواد مزوّدي الدفع في الإنتاج + adapter لكل كود (الحالي المسجّل محلياً هو `test` فقط). 3) مصدر سر الـ webhook لكل مزوّد: `FINANCE_WEBHOOK_SECRET_<PROVIDER_CODE>` أو `FINANCE_WEBHOOK_SECRET`. 4) قرار OTP: WhatsApp أو SMS/Twilio (console-only مرفوض للـ live). 5) حقن أسرار المصادقة المولّدة محلياً: `AUTH_JWT_SIGNING_SECRET`، `AUTH_OTP_HMAC_SECRET`، `AUTH_MFA_ENCRYPTION_KEY` (أو `..._FILE`) — كل ≥32 بايت ومستقلة. 6) بيانات `DATABASE_URL` للبيئة المصرّح بها + تأكيد «لا هجرة على shared/prod». 7) قرار bootstrap admin. **لا ترسل القيم في المحادثة أو ملف.** | مدير الأسرار المعتمد لدى جهتك (GitHub Secrets / Vault / Azure Key Vault — حدد المسار الدقيق). رموز Meta من Meta Cloud API dashboard؛ بيانات Twilio من Twilio Console؛ قيم قاعدة البيانات من DBA. القائمة الكاملة في `quality/evidence/PROVIDER_SECRET_INVENTORY.md`. | أتحقق من الوجود/الطول/الاختلاف دون طباعة القيم، وأشغّل مسار webhook موقّع اختباري عبر adapter معتمد، وأسجّل النتائج. استخدمتُ بالفعل أسماء runtime الصحيحة في القوالب. | `quality/reports/secrets-presence-<env>.json` (قيم منطقية فقط: present/length/distinct)؛ `webhook-readiness-<env>.log`؛ تحديث `PROVIDER_SECRET_INVENTORY.md`. |
| **P0-D — B8: صورة الإنتاج الفعلية** | مرجع الصورة المنشورة `<registry>/<repo>:<tag>` + وصول read-only لديها (أو إخراج `docker image inspect`). بديل: موافقة صريحة لتعديل `backend/Dockerfile` لإضافة Node + Chromium وإعادة بناء الصورة (لا أنشر دون إذن). | Registry الخاص بك / منصّة النشر. محلياً: `backend/Dockerfile` يعتمد `python:3.14-slim` **بدون Node وبدون Chromium**، ولا توجد صورة backend محلية (`docker image ls` يُظهر فقط `sofra/postgres:...` و rancher proxy). | أفحص الصورة المقدّمة بأوامر read-only: `docker image inspect <image>` و `docker run --rm <image> sh -c 'node --version; npx playwright --version; ls /app/app/assets/pdf/render.js /app/app/assets/fonts/Amiri-Regular.ttf'`. إن لم تتوفر، أثبت الفجوة وأطلب الإذن اللازم. | `quality/reports/b8-image-inspection.log` يُظهر وجود/غياب Node وChromium والخط/Renderer؛ تحديث B8. لا أدّعي اكتمال B8 قبل نجاح تشغيل PDF من داخل الصورة. |
| **P0-E — B9: توقيع المحاسب** | اسم المحاسب/المالك المالي المستقل + صلاحيته + نسخة موقّعة من `quality/evidence/ACCOUNTANT_REVIEW_PACK.md` (قائمة التحقق + §7 مع الاسم والدور والتوقيع والتاريخ + جدول القيم الموقّع). | المحاسب المعيّن من قِبل جهتك. الحزمة جاهزة الآن بـ Chart of Accounts والسياسات وقائمة التحقق ومكان التوقيع. | أتحقق من وجود التوقيع/المرفق دون توقيع نيابة عن أحد، ثم أُحدّث B9 و`PRODUCTION_ACTIVATION_GATE`. | `quality/evidence/ACCOUNTANT_REVIEW_PACK.md` موقّع؛ `quality/reports/accountant-signoff-verification.json`. |
| **P1-F — Live B3/B5: بيئة وحسابات non-production** | عناوين `SOFRA_BASE_URL` / `SOFRA_BACKEND_URL` لبيئة غير إنتاجية مصرّح بها؛ حساب admin اختباري مع MFA مُفعّل؛ حساب غير admin للتحقق من 403؛ بيانات ledger synthetic (≥12 قيد متوازن + الشجرة المعتمدة) محمّلة في تلك البيئة؛ قرار قناة OTP. | مالك البيئة non-production. الخطوات الدقيقة في `quality/evidence/LIVE_B3_B5_RUNBOOK.md`. | أتحقق من Presence دون طباعة، أشغّل `auth.spec.ts` و`finance-dashboard-synthetic.spec.ts` كما هما بدون تعديل، وأحفظ الأدلة. | `quality/reports/live-auth-browser.log` (5 passed)؛ `live-auth-summary.json`؛ `live-finance-browser.log` (1 passed)؛ `live-finance-summary.json` (10×200 + RBAC 403). |

### ملاحظة على P0-A (حتى لا تتكرر الجولة)

الطريقة الأسرع والأقل تدخّلاً: أنشئ المستودع على GitHub، ارفع محتوى هذا الفرع بالطريقة المعتمدة لديك، انسخ `.github/workflows/quality-gate.yml`، وفعّل الصلاحيات أعلاه، ثم أرسل لي رابط أول تشغيل. بهذا لا أحتاج إلى إضافة remote أو تنفيذ أي Git write command. إذا فضّلتُ أنا القيام بذلك، اكتب صراحة: «مصرّح بـ git remote add + commit + push لهذا المستودع».

---

## 2. قالب إرسال واحد (انسخه واملأه دفعة واحدة)

```text
REPO_URL=
VISIBILITY=public|private|internal
PLAN=Free|Pro|Team|Enterprise
CODE_SECURITY_ENABLED=yes|no|unknown
ACTIONS_WORKFLOW_PERMISSIONS=read|read-write
P0_A_MODE=owner-copies-workflow|explicit-git-write-approval

B6_ENV_NAME=
B6_DATABASE_NAME=
B6_PG_VERSION_POSTGIS=
B6_CURRENT_REVISION=
B6_TEST_REVISIONS_8_9=exclude|accept
B6_BACKUP_SHA256_LOCATION=
B6_WINDOW=
B6_EXECUTOR=
B6_ROLLBACK_OWNER=
B6_APPROVER_SIGNED=yes|no (attach signed plan)

B7_ENV_TARGET=
B7_PROVIDER_CODES_ADAPTERS=
B7_WEBHOOK_SECRET_SOURCE=
B7_OTP_CHANNEL=whatsapp|sms|other
B7_AUTH_SECRETS_INJECTED=yes|no (do NOT paste values)
B7_DB_CREDS_INJECTED=yes|no
B7_NO_PROD_MIGRATION_CONFIRMED=yes|no
B7_BOOTSTRAP_ADMIN_DECISION=

B8_IMAGE_REF=
B8_REGISTRY_READ_ACCESS=yes|no
B8_APPROVAL_TO_MODIFY_IMAGE=yes|no

B9_ACCOUNTANT_NAME_ROLE=
B9_SIGNED_PACK_ATTACHED=yes|no

LIVE_BASE_URL=
LIVE_BACKEND_URL=
LIVE_ADMIN_ACCOUNT_LABEL=
LIVE_NONADMIN_ACCOUNT_LABEL=
LIVE_LEDGER_FIXTURE_ID=
```

---

## 3. ما الذي أُنجز محلياً بالفعل في هذه الجولة

- B1/B2: تحققتُ من غياب remote و`gh`، وتحققتُ من رخصة CodeQL/OSS من المصادر الرسمية، الـ workflow المُعدّ مكتمل الصلاحيات، وأضفتُ قالب SARIF 2.1.0 صالحاً وموسوماً بوضوح بأنه **ليس نتيجة فحص** (`quality/evidence/CODEQL_SARIF_TEMPLATE.sarif`).
- B6: خطة هجرة كاملة بالنسخة/التغييرات/المخاطر/النسخ الاحتياطي/التراجع/النافذة المقترحة (`quality/evidence/MIGRATION_APPROVAL_PLAN.md`) — **بدون تنفيذ**.
- B7: أصلحتُ أسماء المتغيرات في قوالب `.env.example` لتطابق runtime، ووسّعتُ الجرد بمصدر كل قيمة وبيئتها والتفريق بين ما يُولَّد محلياً وما يأتي من المزوّد — **بدون أي قيمة سرية**.
- B8: فحصتُ `backend/Dockerfile` والصور المحلية؛ الفجوة مؤكدة ومطلوبة بدقة في P0-D — **بدون تعديل صورة**.
- B9: أكملتُ حزمة المحاسب بقائمة تحقق ومكان توقيع/تاريخ — **بدون توقيع**.
- Live B3/B5: runbook تنفيذي بالحسابات والبيانات المطلوبة — **بدون تنفيذ**.

## 4. شرط الإغلاق النهائي

لا يُستخدم `PHASE 9: CLOSED` إلا بعد:**إغلاق B1–B9 فعلياً**، نجاح الفحوصات المتأثرة، اكتمال الاعتمادات البشرية (B6/B9)، واكتمال أدلة التشغيل والأمان والتسليم. حتى ذلك الحين تبقى الحالة الرسمية:

**FINAL STATUS: PARTIALLY COMPLETE**  
**PHASE 9 PARTIALLY COMPLETE**  
**FINANCIAL_CORE_READINESS_GATE = PASS (implementation, non-production)**  
**PRODUCTION_ACTIVATION_GATE = BLOCKED**  
**REAL_AUTHENTICATED_BROWSER_RUN = BLOCKED**  
**PRODUCTION READY = NOT CLAIMED**
