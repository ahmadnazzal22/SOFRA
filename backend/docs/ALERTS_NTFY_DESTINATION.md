# ALERTS — وجهة ntfy المؤمّنة

التنبيهات تُنتَج محلياً (سجل منظّم + Prometheus) وتُسلَّم — عند ضبط وجهة — عبر
HTTP. الوجهة المقصودة هي **ntfy** (خادم مستضاف ذاتياً أو خدمة تدعم التوكن).

**الحالة الآن: BLOCKED** — `SOFRA_ALERT_WEBHOOK_URL` و`SOFRA_ALERT_WEBHOOK_TOKEN`
غير مضبوطين، فلا توجد وجهة تشغيلية. هذا المستند يحدد العقد والخطوات والتحقق.

---

## 1. قواعد الوجهة (إلزامية)

| القاعدة | السبب |
|---|---|
| `https` فقط خارج loopback | التوكن يمر في ترويسة؛ `http` العام مرفوض في الكود |
| اسم Topic **غير قابل للتخمين** (≥ 24 حرفاً عشوائياً) | `ntfy.sh` العام بلا مصادقة يعني أي شخص يعرف الاسم يقرأ التنبيهات |
| خادم مستضاف ذاتياً أو توكن وصول إلزامي | منع التسريب والقراءة العامة |
| لا بيانات شخصية أو مبالغ أو مراجع مزوّد في أي تنبيه | التنبيهات تحمل أكواداً وأعداداً فقط |
| التوكن في خزان أسرار، لا في Git ولا في تذكرة | تسريب التوكن = تسريب كل التنبيهات |

> **ممنوع** استخدام topic عام على `ntfy.sh` بلا توكن. الكود يرفض `http` العام
> ويقبل `https` لأي مضيف، لكن الأمان التشغيلي مسؤولية الوجهة.

---

## 2. المتغيرات

| المتغير | الوظيفة | مثال (بلا سرّ) |
|---|---|---|
| `SOFRA_ALERT_WEBHOOK_URL` | عنوان **الـ topic** الكامل | `https://ntfy.internal.example/sofra-ops-<24-random>` |
| `SOFRA_ALERT_WEBHOOK_TOKEN` | توكن وصول ntfy (`tk_…`) يُرسل كـ`Authorization: Bearer` | يُضبط في Secret store فقط |
| `SOFRA_ALERT_WEBHOOK_TIMEOUT_SECONDS` | مهلة الطلب الواحد (افتراضي 5، حد 0.5–30) | `5` |

غياب `SOFRA_ALERT_WEBHOOK_URL` = السجل المحلي فقط، بلا فشل. عنوان غير صالح =
تدهور إلى السجل المحلي بسطر خطأ واحد، دون إسقاط الطلب أو الـ Scheduler.

---

## 3. ما يُرسَل فعلاً

`POST` واحد إلى عنوان الـ topic، بجسم JSON وترويسات ntfy:

```
Content-Type: application/json
Authorization: Bearer <token>        # عند ضبطه فقط
X-Title: SOFRA finance: <summary>    # ≤ 200 حرف
X-Priority: 5 | 3 | 2                # critical | warning | info
X-Tags: rotating_light | warning | information_source
X-Message: <state>: <code> (<severity>)
```

```json
{
  "schema": 1,
  "source": "sofra.finance.reconciliation",
  "state": "raised | reminder | resolved",
  "occurred_at": "2026-11-29T10:00:00+00:00",
  "code": "scheduler_not_running",
  "severity": "critical",
  "summary": "The reconciliation scheduler is enabled but its thread is not running.",
  "detail": {}
}
```

`detail` يحمل أعداداً/مدداً/أسماء أصناف استثناءات فقط. لا مرجع دفع، لا مبلغ،
لا هاتف، لا مفتاح، ولا عنوان الوجهة نفسه.

---

## 4. دلالات التسليم وإعادة المحاولة

| السلوك | القيمة |
|---|---|
| عدد المحاولات لكل حدث | **واحد** (طلب محدود، بلا حلقة إعادة) |
| إعادة المحاولة | التذكير عند **900s** ما دام التنبيه قائماً |
| عند الفشل | يُسجَّل `webhook_failed` بالصنف فقط، والتنبيه يبقى نشطاً |
| عند التعافي | حدث `resolved` واحد |
| مهلة مستقلة | `timeout` لا يحجب `health()` ولا الـ Scheduler |
| وجهة ميتة | `health` يبقى `critical` ولا يرفع استثناء |

---

## 5. تنبيه توقف عامل الـ Scheduler

| الكود | الشدّة | متى |
|---|---|---|
| `scheduler_not_running` | critical | العلم مفعّل والخيط غير عامل |
| `scheduler_worker_stale` | warning | لا Heartbeat خلال TTL (180s) |
| `scheduler_worker_not_converged` | critical | العامل لم يقرأ حالة Pause الحالية |
| `scheduler_control_unavailable` | critical | تعذّر قراءة التحكّم المركزي |

هذه المسارات مغطّاة في `tests/finance/test_reconciliation_alerts.py` و
`tests/finance/test_scheduler_isolated_worker.py`، والتسليم الفعلي على مأخذ
loopback في `tests/finance/test_alert_webhook_delivery.py`.

---

## 6. خطوات التفعيل (بعد توفير المالك)

1. أنشئ topic عشوائياً على الخادم المستضاف (≥ 24 حرفاً) + توكن كتابة.
2. اضبط `SOFRA_ALERT_WEBHOOK_URL` و`SOFRA_ALERT_WEBHOOK_TOKEN` في Secret store
   الخاص بالبيئة المستهدفة فقط.
3. تحقق من الحالة بلا كشف القيمة:

```bash
cd backend
./.venv/Scripts/python.exe -c "import json;from app.services.finance.reconciliation_alerts import webhook_destination_state as s;print(json.dumps(s(),indent=2))"
# المتوقع: {"configured": true, "valid": true, "scheme": "https", "loopback": false, "token_configured": true}
```

4. اختبار وصول على الجهاز: اشترك في التطبيق على نفس الـ topic، ثم أطلق تنبيهاً
   اختبارياً من بيئة اختبار معزولة:

```bash
./.venv/Scripts/python.exe -c "
from datetime import datetime, timezone
from app.services.finance import reconciliation_alerts as a
d = a.AlertDispatcher(reminder_seconds=900)
a.health({'enabled': True, 'running': False, 'control_available': True}, now=datetime.now(timezone.utc), dispatcher=d)
"
# المتوقع: وصول إشعار بعنوان SOFRA finance: … وأولوية قصوى
```

5. سجّل نتيجة الوصول (نعم/لا + الوقت) في تذكرة التغيير — بلا توكن ولا عنوان كامل.

---

## 7. التحقق المحلي المعزول (بلا وجهة خارجية)

`test_alert_webhook_delivery.py` يرفع مستقبلاً حقيقياً على `127.0.0.1` ويتحقق من:

- raised → reminder@900s → resolved بالترتيب، وبلا تكرار داخل النافذة.
- التوكن في الترويسة فقط، والجسم خالٍ من أي سرّ.
- ترويسات ntfy (`X-Title`, `X-Priority`, `X-Tags`, `X-Message`) لكل شدّة.
- timeout على مستقبل بطيء (< 1.5s) وعدم تعليق `health()`.
- فشل 500 ثم إعادة تسليم عند التذكير التالي فقط.
- رفض 5 وجهات غير آمنة (فارغة، بلا scheme، ftp، http عام، URL فيه credentials).

هذا يثبت **الآلية**، ولا يُعتبر دليلاً على وجهة تشغيلية.

---

## 8. ما ينتظر المالك

| # | المطلوب | النوع |
|---|---|---|
| 1 | خادم ntfy (أو حساب بتوكن) + topic عشوائي | بنية تحتية |
| 2 | توكن وصول كتابة | سرّ |
| 3 | جهاز استقبال مشترك في الـ topic | تشغيلي |
| 4 | موافقة على إرسال تنبيه اختباري واحد حقيقي | موافقة |

بدون 1–4 يبقى البند **BLOCKED**، والآلية **PASS**.
