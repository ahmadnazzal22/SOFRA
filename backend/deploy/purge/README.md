# جدولة تنظيف بيانات المواقع (systemd)

وحدتان منفصلتان بالتصميم: واحدة **تقرأ فقط** (dry-run) وأخرى **تحذف**. لا
يمكن للوحدة الأولى حذف صف واحد، والثانية لا تعمل إلا بعد قرار المالك.

## التثبيت

```bash
install -d -m 0755 /etc/sofra                       # كجذر
install -m 0640 -g sofra purge.env.example /etc/sofra/purge.env
# حرّر /etc/sofra/purge.env وضع DATABASE_URL و SOFRA_PURGE_DATABASE الحقيقيين

install -m 0644 sofra-purge-pings.service \
  sofra-purge-pings.timer sofra-purge-pings-apply.service \
  sofra-purge-pings-apply.timer sofra-purge-alert.service /etc/systemd/system/
systemctl daemon-reload

# 1) التشغيل الآمن: تقرير أسبوعي فقط (بلا حذف) — يُستحسن تفعيله فوراً
systemctl enable --now sofra-purge-pings.timer

# 2) الحذف: لا يُفعَّل إلا بموافقة المالك على سياسة الاحتفاظ.
#    وحدة الحذف مقفلة بقفلين مقصودين:
#    أ) لا قسم [Install] في المؤقت، فـ`systemctl enable` لا يستطيع تسليحه.
#    ب) وحدة الخدمة تحمل ConditionPathExists=/etc/sofra/purge-apply.enabled،
#       فبدون ملف الموافقة لا تُنفّذ شيئاً حتى لو بدأت يدوياً.
# بعد الموافقة:
# install -m 0600 /dev/null /etc/sofra/purge-apply.enabled
# systemctl start sofra-purge-pings-apply.timer
```

إيقاف الجدولة —— التقرير والحذف بأمرين مختلفين:

```bash
# إيقاف التقرير وحده (لا يحذف شيئاً أصلاً)
systemctl disable --now sofra-purge-pings.timer

# إيقاف الحذف فوراً: احذف ملف الموافقة ثم أوقف المؤقت إن كان مسلّحاً
rm -f /etc/sofra/purge-apply.enabled
systemctl stop sofra-purge-pings-apply.timer 2>/dev/null || true
```

## التحقق والتشغيل اليدوي

```bash
systemctl list-timers 'sofra-purge-*'
systemctl start sofra-purge-pings.service          # تقرير فوري
journalctl -u sofra-purge-pings.service -n 50 --no-pager
systemctl start sofra-purge-alert.service          # اختبار قناة التنبيه
```

## المراقبة والتنبيه

- `OnFailure=sofra-purge-alert.service` في الوحدتين: أي فشل (قاعدة غير متاحة،
  اسم قاعدة غير مطابق، دفعة لم تحذف شيئاً) يُسجَّل في journal كخطأ، ويُرسل إلى
  `SOFRA_ALERT_WEBHOOK` إن كان مضبوطاً.
- مؤشرات للتنبيه المقترح: `systemctl --failed`، وغياب تشغيل التقرير الأسبوعي،
  وعدم تغيّر `deleted_pings` بين أسبوعين (قد يعني توقف الأداة).
- مخرجات الوحدة JSON كاملة في journal (`--json`)، وتحتوي الخطة والحذف الفعلي.

## الأمان المدمج في الأداة نفسها

- dry-run افتراضي: `--apply` وحده لا يكفي.
- `--apply` يتطلب `--confirm-database <اسم>` مطابقاً لاسم القاعدة المتصل بها،
  ويرفض `postgres`/`template0`/`template1`.
- نافذة سالبة تُرفض قبل أي اتصال بقاعدة البيانات.
- حذف على دفعات، وكل دفعة تُثبَّت وحدها (يُستأنف التشغيل بإعادة الأمر).
- حذف صفر صفوف من دفعة اختيرت = إحباط فوري بدل حلقة لا نهائية.
- لا يمسّ إلا `order_location_pings`.

## لماذا لا يوجد cron

systemd يوفّر `Persistent=true` (تشغيل بعد انقطاع/إعادة تشغيل)، وتحديد مستخدم
وصلاحيات، و`OnFailure`، وسجل موحّد. إن احتجت cron لبيئة بلا systemd:

```cron
# تقرير أسبوعي (آمن)
30 3 * * 1 cd /opt/sofra/backend && .venv/bin/python -m scripts.purge_location_pings --json >> /var/log/sofra/purge.log 2>&1
```
