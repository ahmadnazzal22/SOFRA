# HISTORICAL AUDIT — توليد مفتاح HMAC وتخزينه

المفتاح هو ما يجعل الحزمة قابلة لإعادة الربط **فقط** لمن يملكه. بلا مفتاح:
الحزمة تبقى صالحة للتدقيق، لكن لا يمكن مطابقة أي معرّف بأصله. هذا هو المقصود.

**مواصفات إلزامية**

| الخاصية | القيمة |
|---|---|
| الخوارزمية | HMAC-SHA256 |
| الطول | **≥ 32 بايت** عشوائية (يُفضَّل 48) |
| المصدر | `secrets.token_bytes` أو `openssl rand` — لا كلمة مرور بشرية |
| الملف | نص/بايت خام، خارج المستودع |
| الصلاحيات | مالك واحد فقط: قراءة/كتابة |
| الاستخدام | `--pseudonym-key-file` (مفضَّل) أو `SOFRA_AUDIT_PSEUDONYM_KEY` |

`build_package` يرفض أي مفتاح أقصر من 32 بايت، ولا يوجد افتراضي ضعيف في الكود.

---

## 1. التوليد

### Python (يعمل على كل الأنظمة)

```powershell
python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(48)).decode())"
```

### OpenSSL

```bash
openssl rand -base64 48
```

### PowerShell صرف

```powershell
$bytes = New-Object byte[] 48
[Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
[Convert]::ToBase64String($bytes)
```

> أي مخرجات أعلاه تحتوي سطراً واحداً. عند الحفظ في ملف، احذف السطر الجديد
> (أو اتركه — المُحمِّل يزيل الفراغات الطرفية).

---

## 2. التخزين خارج المستودع

### Windows

```powershell
$dir = Join-Path $env:USERPROFILE 'sofra-secrets'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$key = Join-Path $dir 'audit-pseudonym.key'
# الصق قيمة مولّدة أعلاه بدل <VALUE>
Set-Content -NoNewline -Encoding ascii -Path $key -Value '<VALUE>'
icacls $key /inheritance:r /grant:r "$($env:USERNAME):(R,W)"
```

### Linux / macOS

```bash
install -d -m 700 "$HOME/.sofra-secrets"
python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(48)).decode())" \
  > "$HOME/.sofra-secrets/audit-pseudonym.key"
chmod 600 "$HOME/.sofra-secrets/audit-pseudonym.key"
```

**مسارات مسموحة:** مجلد المستخدم المحمي، أو خزان أسرار المؤسسة، أو وسيط سري
(secret manager). **مسارات ممنوعة:** داخل `C:\dev\SOFRA`، أو أي مجلد مُتعقَّب،
أو `.env`، أو محرر نصوص سحابي، أو مرفق بريد/تذكرة.

---

## 3. التحقق من الطول دون كشف القيمة

```bash
python -c "import pathlib,sys;print(len(pathlib.Path(sys.argv[1]).read_bytes().strip()))" \
  "$HOME/.sofra-secrets/audit-pseudonym.key"
```

يجب أن يكون `>= 32`. لا تطبع المفتاح ولا أول أحرف منه.

بعد البناء، تحقق من **البصمة** فقط:

```bash
python -c "import json;print(json.load(open('audit-package/manifest.json'))['pseudonymization']['key_id'])"
```

`key_id = sha256(key)[:12]`. حزمتان بنفس `key_id` استخدمتا نفس المفتاح — وهذا
كل ما يُسمح بمقارنته أو تسجيله.

---

## 4. الاستخدام

```bash
python scripts/historical_audit_copy.py build \
  --pseudonym-key-file "$HOME/.sofra-secrets/audit-pseudonym.key" \
  ...
```

`SOFRA_AUDIT_PSEUDONYM_KEY` متاح كبديل، لكنه يظهر في بيئة العملية وقد يُلتقط
في تشخيص؛ لذلك **الملف هو الافتراضي الموصى به**. لا يُمرَّر المفتاح كوسيط
سطر أوامر (يظهر في سجل الأوامر).

---

## 5. النسخ الاحتياطي والاستعادة

- نسخة احتياطية واحدة على الأقل في خزان منفصل، بصلاحية المالك نفسه.
- الاختبار الدوري: بناء حزمة تجريبية والتأكد أن `key_id` مطابق لما هو مسجَّل.
- لا تُحفظ نسخة في المستودع أو في سجل CI.

---

## 6. التدوير (Rotation)

1. مفتاح جديد = **حزمة جديدة**؛ لا يمكن إعادة تشفير حزمة قديمة.
2. ابدأ حزمة بمسار إخراج جديد (`--output` مختلف) — البناء يرفض مجلداً غير فارغ.
3. سجّل `key_id` الجديد في التصريح.
4. بعد نجاح الحزمة الجديدة وتدمير القديمة، أتلف المفتاح القديم.

**تحذير:** خلط مفتاحين في حزمة واحدة مستحيل بالتصميم؛ لا تحاول "تحديث" حزمة.

---

## 7. الفقدان والتدمير

| الحالة | الأثر |
|---|---|
| فقدان المفتاح | لا يمكن مطابقة أي معرّف بأصله؛ التدقيق يبقى صالحاً إحصائياً فقط |
| تسريب المفتاح | يُعد الحزمة مكشوفة؛ أتلف الحزمة والمفتاح، وأعد التصدير بمفتاح جديد |
| انتهاء مدة الاحتفاظ | أتلف الحزمة والمفتاح معاً، ووثّق الإتلاف |

```bash
# Linux
shred -u "$HOME/.sofra-secrets/audit-pseudonym.key"
# Windows
Remove-Item -Force "$env:USERPROFILE\sofra-secrets\audit-pseudonym.key"
```

---

## 8. قائمة تحقق سريعة

- [ ] 48 بايت عشوائية من مولّد تشفيري.
- [ ] ملف خارج المستودع، صلاحية مالك فقط.
- [ ] الطول ≥ 32 (تحقق بالطول فقط).
- [ ] `key_id` مسجَّل في التصريح.
- [ ] لا نسخة في Git، ولا `.env`، ولا محادثة، ولا تذكرة، ولا سجل.
- [ ] نسخة احتياطية واحدة في خزان منفصل.
- [ ] تاريخ إتلاف مخطط.
