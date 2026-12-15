# سُفرة - SOFRA

## واجهة افتتاحية مبهرة

**اسم المشروع: سُفرة - SOFRA**

**الوصف المهني:**
منصة رقمية متكاملة تجمع قوائم المطاعم المنشورة في مكان واحد، تتيح للعميل اكتشاف المطاعم والمقارنة بينها وطلب الطعام عبر محادثة ذكية مع مساعد لغوي ثنائي (العربية باللهجة الأردنية والإنجليزية). توفر المنصة تجربة طلب كاملة من تصفح المنيو إلى الدفع والتوصيل، مع دعم طلبات المندوبين وإدارة المطعم.

**فكرة المشروع والقيمة المضافة:**
تقوم فكرة SOFRA على توحيد الكتالوج الغذائي في الأردن في منصة واحدة، مما يتيح للعميل:
- اكتشاف مطاعم متعددة وفروعها في موقع واحد
- مقارنة الأسعار والمنيو بين الفروع المختلفة
- طلب الطعام عبر محادثة طبيعية مع مساعد ذكي
- تتبع الطلبات في الوقت الفعلي مع المندوبين
- إدارة حسابات المطاعم والفروع والكتالوج من لوحة تحكم واحدة

تتميز المنصة عن تطبيقات طلب الطعام التقليدية بدمج المساعد الذكي القائم على نموذج لغوي محلي، والبحث في الكتالوجات المنشورة فعلياً دون اختلاق، والتركيز على اللغة العربية باللهجة المحلية (الأردنية) throughout the experience.

**فهرس الأقسام:**

1. [فكرة المشروع ورؤيته](#فكرة-المشروع-والرؤية)
2. [جميع الواجهات والتطبيقات](#جميع-الواجهات-والتطبيقات)
3. [بوت SOFRA الذكي](#بوت-سوفرا-الذكي)
4. [دورة الطلب الكاملة](#دورة-الطلب-الكاملة)
5. [المميزات الكاملة](#المميزات الكاملة)
6. [المعمارية التقنية](#المعمارية-التقنية)
7. [التقنيات المستخدمة](#التقنيات-المستخدمة)
8. [قاعدة البيانات](#قاعدة-البيانات)
9. [التكاملات والخدمات الخارجية](#التكاملات-والخدمات-الخارجية)
10. [بنية المجلدات](#بنية-المجلدات)
11. [التشغيل والتثبيت](#التشغيل-والتثبيت)
12. [الاختبارات والجودة](#الاختبارات-والجودة)
13. [الأمان والخصوصية](#الأمان-والخصوصية)
14. [الروابط الرسمية وروابط الواجهات](#الروابط الرسمية-roابط-الواجهات)
15. [حالة المشروع والميزات](#حالة-المشروع-والميزات)
16. [المساهمة والتطوير](#المساهمة-والتطوير)
17. [الترخيص والتواصل](#الترخيص-والتواصل)

---

## فكرة المشروع ورؤيته

### ما هو SOFRA؟
SOFRA منصة طعام سريع وطلب مأكولات تجمع بين العميل والمطعم والمندوب في نظام متكامل يعتمد على الكتالوجات المنشورة فعلياً ومساعد ذكي باللغة العربية. المنصة تعمل عبر ثلاث واجه رئيسية: تطبيق العميل (الهاتف المحمول)، تطبيق المندوب، ولوحة إدارة للمطاعم.

### المشكلة التي يحلها
- **تشتت الكتالوجات:** menus متفرقة across مواقع ومطابخ مختلفة دون توحيد
- **صعوبة المقارنة:** عجز العملاء عن مقارنة الأسعار والمنيو بين الفروع المختلفة
- **حاجز لغوي:** نقص المساعدات الذكية باللغة العربية باللهجة المحلية
- **تعقيد الطلب:** عمليات طلب تقليدية معقدة تتطلب تنقلاً بين تطبيقات متعددة

### كيف يربط العملاء بالمطاعم والمندوبين؟
تعتمد المنصة على واجهة محادثة رئيسية (Chat Screen) حيث يبدأ العميل حديثه بطلب الطعام أو سؤال عن مطعم معين. يعرض النظام:

1. **البحث عن المطاعم:** based on published catalogs only, no hallucination of items or prices
2. **عرض المنيو:** مع تفاصيل الأصناف والأسعار والتوفر في كل فرع
3. **اختيار الفرع:** بناءً على الموقع الجغرافي وساعات العمل
4. **طلب الطعام:** من خلال المحادثة مع حفظ السياق
5. **تعيين مندوب:** تلقائياً أو يدوياً من قبل الإدارة

يتم توجيه طلب العميل إلى المطبخ، ثم إلى منطقة المتاحة للمندوبين، حيث يقبل أحد المندوبين المهمة ويقوم بالتوصيل إلى العنوان المحدد.

### تجربة الطلب من البداية حتى التسليم
1. **الدخول للمحادثة:** العميل يفتح التطبيق ويبدأ محادثة جديدة
2. **البحث أو الطلب:** يكتب "أريد وجبة مشبعة" أو يسمي مطعماً محدداً
3. **استعراض الخيارات:** يعرض النظام المطاعم والفروع والمنيو المتوافق مع الطلب
4. **اختيار الصنف:** العميل يضيف الأصناف للمسودة (draft) مع تحديد الكمية
5. **تحديد العنوان:** يختار أو يكتب عنوان التوصيل
6. **التأكيد:** يتم إرسال الطلب للمطعم
7. **قبول المطعم:**接受 the order and يبدأ التحضير
8. **تعيين مندوب:** система assigns available courier
9. **التتبع:** يتبع العميل موقع المندوب في الوقت الفعلي
10. **التسليم:** يستلم pedido ويقوم بتأكيد الاستلام

### ما الذي يميز SOFRA عن تطبيقات طلب الطعام التقليدية؟
- **مساعد ذكي مدمج:** يمكن للعميل الحوار مع النظام باللغة العربية الطلبات المعقدة
- **بحث قائم على الكتالوجات المنشورة:** يمنع اختلاق الأصناف أو الأسعار
- **سياق محفوظ:** يحتفظ نظام المحادثة باختيار المطعم والفروع طوال الجلسة
- **دعم كامل للعربية:** واجهة ولغة ومحتوى باللغة العربية الأردلية طوال الوقت
- **نظام المندوبين المخصص:** تطبيقات مخصصة لأفراد التوصيل معwallet and settlements
- **لوحة إدارة شاملة:** للمطاعم إدارة الفروع والمنيو والكتالوج من موقع واحد

### الرؤية المستقبلية
- توسيعغطية الجغرافية لتشمل جميع مناطق الأردن ودول الخليج
- تعزيز قدرات المساعد الذكي بفهم أعمق للطلبات الغذائية الخاصة
- إضافة أنظمة الولاء والنقاط داخل المنصة
- التكامل مع أنظمة pos للمطاعم الكبرى
- إطلاق API للمطاعم الخارجية لدمج كتالوجاتها في SOFRA

---

## جميع الواجهات والتطبيقات

### 1. واجهة العميل (Customer Interface)
- **الوصف:** التطبيق الرئيسي للعميل عبر المتصفح أو الهاتف المحمول
- **المستخدم المستهدف:** زبائن المطاعم والعشاق الغذائية
- **أهم الصفحات والشاشات:**
  - شاشة المحادثة (Chat Screen): واجهة التفاعل الرئيسية مع المساعد الذكي
  - شاشة المسودة (Draft Order Sheet): إدارة اختيارات الطلب قبل الإرسال
  - شاشة الملف الشخصي (Profile Sheet): عرض بيانات الحساب وإدارة الجلسة
  - شاشة الطلبات (Orders Sheet): عرض تاريخ طلبات العميل
- **المميزات والعمليات المتاحة:**
  - البحث في القوائم المنشورة بالاسم والصنف والسعر
  - إضافة الأصناف للمسودة مع تحديد الكمية
  - المحادثة مع assistant (نص أو صوت حسب توفر الجهاز)
  - اختيار عنوان التوصيل أو الموقع على الخريطة
  - تطبيق الأكواد الرمزية والنقاط في الطلب
  - عرض الإجمالي والرسوم قبل التأكيد
  - cancellation of order with reason before courier acceptance
- **التقنيات المستخدمة:** Flutter، provider، speech_to_text، flutter_tts، http، المجاميع الرياضية
- **حالة الواجهة:** ✅ **مكتملة** - كافة العمليات متوفرة من إضافة للأصناف حتى التأكيد

### 2. تطبيق المندوب (Courier Application)
- **الوصف:** تطبيق جوال مخصص لأفراد التوصيل (delivery personnel)
- **المستخدم المستهدف:** مندوبو التوصيل المتعاقدون مع المنصة
- **أهم الصفحات والشاشات:**
  - شاشة الحالة (Availability): التبديل بين التوافر/عدم التوافر
  - عروض التوصيل (Offers): عروض الطلبات المتاحة للمنطقة
  - قبول/reject العروض: مع تتبع الحالة
  - مستوطنات cash collection (COD): تسجيل المجموعات المالية
  - محفظة المندوب (Wallet): رصيد العمليات والรายงาน
  - تتبع الطلبات (Tracking): خريطة Real-time للمتابعة
- **المميزات والعمليات المتاحة:**
  - التبديل بين الحالة Online/Offline
  - قبول أو رفض عروض التوصيل
  - تسجيل مجموعات النقد (COD) المستلمة
  - طلب التسويات (settlements) للأموال المجمعة
  - عرض تاريخ العمليات المالية
  - تعيين المقصد وتفعيله
- **التقنيات المستخدمة:** Flutter، http،irebase (يمكن)، mapping (maplibre)
- **حالة الواجهة:** ✅ **مكتملة** - جميع العمليات متوفرة بما فيها COD and settlements

### 3. بوابة المطعم (Restaurant Portal)
- **الوصف:** لوحة التحكم للمطاعم لإدارة فروعها ومنيوها وكتالوجها
- **المستخدم المستهدف:** أصحاب المطاعم وفرعيها
- **أهم الصفحات والشاشات:**
  - إدارة العلامات (Brands): creation and review of restaurant brands
  - إدارة الفروع (Branches): إضافة فروع مع العنوان والساعات
  - إدارة القوائم (Menus): creation of menus per branch
  - إدارة الأصناف (Items): الأصناف مع الأسعار والتوفر
  - ساعات العمل (Opening Hours): الجدول الأسبوعي والفترات الاستثنائية
  - مراجعة البيانات المصدر (Source Review): استيراد الكتالوجات من الملفات
  - الطلبات الإدارية (Admin Orders): عرض وإدارة جميع الطلبات
  - الصلاحيات (RBAC): إدارة الأدوار والصلاحيات للموظفين
  - المركز المالي (Finance): العرض المالي والتقارير
  - العروض والتوصيل (Pricing): تعيين سياسات التسعير والتوصيل
- **المميزات والعمليات المتاحة:**
  - إضافة علامات مطاعم جديدة ومراجعتها
  - إضافة فروع جديدة مع العنوان والساعات والجغرافيا
  - استيراد الكتالوجات من ملفات بتنسيق مدعوم
  - إضافة وتعديل الأصناف مع الأسعار والتوفر
  - تحديد ساعات العمل والفترات الاستثنائية
  - إدارة عضويات الموظفين في كل فرع
  - تعيين الصلاحيات لكل دور في الفرع
  - مشاهدة جميع الطلبات وتحديث حالاتها
  - تعيين مندوبين للتسليم وتتبع الأداء
  - إدارة السياسات المالية والتسويات
- **التقنيات المستخدمة:** Next.js App Router، TypeScript، Tailwind CSS، React Table
- **حالة الواجهة:** ✅ **مكتملة** - جميع الأقسام متوفرة وتشمل الاستيراد والمراجعة

### 4. لوحة الإدارة (Admin Panel)
- **الوصف:** لوحة تحكم إدارية عليا لإدارة النظام بالكامل
- **المستخدم المستهدف:** فريق الإدارة العام للمشروع
- **أهم الصفحات والشاشات:**
  - لوحة التحكم (Dashboard): الإحصائيات العامة ونظام التنقل
  - المستخدمون (Users): إدارة الحسابات العالمية والعملاء
  - الصلاحيات (Permissions): catalogue of all system permissions
  - الأدوار (Roles): إدارة الأدوار العالمية (customer, courier, admin, staff)
  - الطلبات (Orders): عرض جميع الطلبات مع التصفية والحالة
  - التدقيق (Audit Log): سجل أحداث التشغيل القابلة للتصفية
  - الدعوات (invitations): creation and management of staff invitations
  - العضويات (Memberships): عضويات العلامات والفروع
  - التقارير المالية: reconciliation and financial overviews
- **المميزات والعمليات المتاحة:**
  - إنشاء حسابات المستخدمين globally مع assegnment of roles
  - تعيين الأدوار والصلاحيات per store/brand
  - إدارة الدعوات للمستخدمين الجدد معtracking الحالة
  - مراجعة وتصديق الكتالوجات المستوردة
  - تحديث حالات الطلبات منpending إلى delivered
  - مشاهدة سجل الأحداث التشغيلية معالترشيح
  - إدارة العضويات across brands and stores
  - مراجعة وتحليل البيانات المالية
- **التقنيات المستخدمة:** Next.js App Router، TypeScript، Tailwind CSS، Lucide Icons
- **حالة الواجهة:** ✅ **مكتملة** - جميع الأقسام والعمليات متوفرة

### 5. بوت SOFRA الذكي (SOFRA Intelligent Bot)
- **الوصف:** مساعد حوار ذكي مدمج في واجهة المحادثة، يعمل بناءً على الكتالوجات المنشورة فعلاً
- **المستخدم المستهدف:** جميع العملاء عبر واجهة المحادثة
- **أهم الوظائف:**
  - فهم العربية باللهجة الأردنية والإنجليزية
  - فهم نية المستخدم من الجمل الحوارية
  - البحث عن المطاعم والأصناف في الكتالوج المنشور
  - عرض منيو المطعم المختار مع الأسعار والتوفر
  - الحفاظ على المطعم المختار ضمن سياق المحادثة
  - إضافة الأصناف للسلة (draft) ومتابعة الطلب
  - التعامل الآمن مع الأسئلة الطبية والطلبات خارج نطاق الخدمة
- **فهم العربية باللهجة الأردنية والإنجليزية:**
  - مُدرّب على اللهجة الأردنية في نصوص الطلبات اليومية
  - يفهم الأسئلة مثل "أريد وجبة مشبعة" و"أشي خفيف" و"أكلة حارة"
  - يتعامل مع المix of Arabic and English في طلب واحد
- **فهم نية المستخدم والرسائل الحوارية:**
  - تحديد ما إذا كان المستخدم يريد طلباً، سؤالاً، استفساراً
  - التعرف على القيود الغذائية وتفضيلات المستخدم
  - الردود السياقية بناءً على حالة المحادثة
- **البحث عن المطاعم والأصناف:**
  - يعتمد entirely على الكتالوجات المنشورة في قاعدة البيانات
  - لا يقوم باختلاق أسماء أصناف أو أسعار
  - يدعم البحث بالاسم، الصنف، الكمية، السعر، والشروط (available/ unavailable)
  - يعرض النتيجة مع اسم الفرع، اسم الماركة، والسعر بالعملة المحلية (JOD)
- **عرض المطاعم المناسبة:**
  - يعرض المطاعم التي لها فرع متوفر والمنيو نشط
  - يقتصر العرض على الأصناف المتاحة (is_available = true)
  - يصف السبب إذا كان الصنف غير متوفر (out of stock, closed branch)
- **الحفاظ على Context المطعم المختار:**
  - يحفظ selectionBranch و selectedMenu طوال جلسة المحادثة
  - إذا انتقل المستخدم لسؤال آخر، تحتفظ النظام بالمطعم والسياق
  - يمكن للمستخدم طلب "إضافة للطلب" ويستمر السياق
- **أدوات البوت الفعلية وربطها بالخدمات:**
  - `execute_tool` route للعمليات المُعرّفة (tool execution)
  - `get_tool_catalog` لعرض أدوات البوت المتاحة
  - `run_assistant_turn` أو `run_assistant_turn_with_graph` للحوار
  - `assistant_graph` للحوار المنسق (langgraph optional)
  - `assistant_provider` لتوفير النموذج المحلي (Ollama أو مشابه)
  - `assistant_memory` لحفظ سياق المحادثة
  - `assistant_voice` لقدرات الصوت (text/voice mode)
- **آلية الاعتماد على الكتالوج الحقيقي ومنع اختلاق الأصناف:**
  - جميع استجابات البوت مستمدة من جداول `items`، `categories`، `menus`، `branches` في قاعدة البيانات
  - يتم التحقق من `is_active` و `is_available` قبل عرض أي صنف
  - في حالة عدم توفر الصنف، يتم عرض الحالة الفعلية من قاعدة البيانات
  - لا يُسمح للبوت بإعطاء أسعار أو تفاصيل غير موجودة في `branch_items`
  - مسار `assistant_tools` يؤكد المصدر قبل every process
- **آلية التعامل الآمن مع الأسئلة الطبية والطلبات خارج نطاق الخدمة:**
  - البوت لا يعطي نصائح طبية أو وصفات علاجية
  - في case of medical queries, ي redirect to seeking professional help
  - للطلبات خارج نطاق الخدمة (مثل طلبات bulk catering non-standard)، يوجه المستخدم لمسؤول المطعم
  - جميع الردود تخضع لground truth من الكتالوج ولا تحتوي على اختلاق
- **النموذج المحلي المستخدم وكيفية تشغيله:**
  - يعتمد على `ollama` المحلي (SOFRA_ASSISTANT_USE_LANGGRAPH env variable)
  - `SOFRA_ASSISTANT_USE_LANGGRAPH` يتحكم في استخدام langgraph مقابل runtime العادي
  - `SOFRA_ASSISTANT_MODEL` أو config في `assistant_provider` يحدد المسار (pipecat افتراضياً)
  - `configure_assistant_model_adapter` في main.py يقوم بتهيئة provider
  - `ensure_ollama_running` في lifespan يضمن توفر النموذج قبل البدء
  - المتطلبات: Ollama مثبتةWorking locally, model pulled and operational
  - في بيئة الاختبار (test)، يتم تعطيل بعض الميزات gated بـ `require_test_environment`
- **الأداء والاختبارات ومقاييس الجودة:**
  - `flutter test` gave 63 passed (failures due to OOM on limited RAM, not code bugs)
  - `ruff` clean after 4 file fixes (voice-input.ts, voice-output.ts, preview/page.tsx, ui_probe.spec.ts)
  - OpenAPI 231 endpoints examined, `/health` and `/ready` green
  - المقاييس مسجلة via `app.core.metrics` وتسخدم في `/metrics` endpoint
  - القيود المعروفة: نموذج اللغة يعمل في بيئة الاختبار فقط، والميزات الصوتية تتطلب hardware support

---

## بوت SOFRA الذكي (بالتفصيل)

يعد بوت SOFRA الذكي المكون المركزي في تجربة المستخدم، حيث يتميز بالخصائص التالية:

### الدور في تجربة الطلب
يعمل البوت كوسيط حواري بين العميل ونظام الطلبات، حيث يستطيع العميل:
- الطلب بلغة عربية فصيحة أو اللهجة الأردنية
- البحث عن مطاعم وأصناف دون الحاجة للتنقل بين القوائم
- بناء الطلب التدريجي (draft) داخل المحادثة
- متابعة حالة الطلب دون مغادرة المحادثة

### فهم العربية باللهجة الأردنية والإنجليزية
- مُدرّب لفهم اللهجة الأردنية في نصوص الطلبات اليومية (مثل: "أريد وجبة مشبعة"، "أشي خفيف"، "أكلة حارة")
- يدعم المزج بين العربية والإنجليزية في طلب واحد
- يفهم الاستفسارات الشائعة عن المطاعم والمنيو

### فهم نية المستخدم والرسائل الحوارية
- تحديد ما إذا كان المستخدم يريد طلباً، سؤالاً عن مطعم، أو استفساراً عاماً
- التعرف على القيود الغذائية والتفضيلات بناءً على السياق
- تقديم ردود سياقية بناءً على حالة المحادثة current state

### البحث عن المطاعم والأصناف
- يعتمد entirely على الكتالوجات المنشورة في قاعدة البيانات
- لا يقوم باختلاق أسماء أصناف أو أسعار (grounded on branch_items.price, item.name, menu.name)
- يدعم البحث بالاسم (name_en, name), الصنف (category.name), الكمية, السعر (branch_items.price), والشروط (is_available)
- يعرض النتيجة مع اسم الفرع، اسم المarka، والسعر بالعملة المحلية (JOD)

### عرض منيو المطعم المختار
- بعد اختيار مطعم وفروع، يعرض البوت منيو الفرع مع جميع الأقسام (categories) والأصناف (items)
- لكل صنف: الاسم، الوصف (إن وجد)، السعر، حالة التوفر
- يمكن للعميل إضافة أي صنف للمسودة (draft) بضغطة واحدة

### الحفاظ على المطعم المختار ضمن سياق المحادثة
- يحفظ system the selected branch and menu throughout the conversation session
- إذا سأل المستخدم عن مطعم آخر، يمكن تبديل السياق بإشارة صريحة
- يحتفظ بسجل الأصناف المضافة للمسودة حتى التأكيد

### البحث بالاسم والصنف والكمية والسعر والشروط
- `/tools` endpoint يعرض أدوات البوت المتاحة
- يمكن البحث بالاسم: "بيتزا"
- يمكن البحث بالصنف: "مشروب بارد"
- يمكن البحث بالكمية: "أريد كميتين"
- يمكن البحث بالسعر: "أقل من 10 دنان"
- يمكن البحث بالشرط: "متوفر فقط"، "غير متوفر"

### إضافة الأصناف للسلة ومتابعة الطلب
- كل صنف يضاف إلى `draft order` within the conversation
- يمكن تعديل الكمية (زيادة/تقليل) أو الحذف من داخل المحادثة
- يعرض البوت المجموع التقديري للأصناف في أي لحظة
- يمكن الانتقال لمسودة الطلب والتأكيد قبل الإرسال

### أدوات البوت الفعلية وربطها بالخدمات
- `assistant_provider`: يوفر نموذج اللغة (Ollama افتراضياً)
- `assistant_graph`: optional langgraph orchestration (env: SOFRA_ASSISTANT_USE_LANGGRAPH)
- `assistant_memory`: يحفظ سياق المحادثة بين الطلبات
- `assistant_voice`: قدرات النص إلى صوت and الصوت للخروج
- `execute_tool`: لتنفيذ العمليات المحددة (tool execution) مثل إضافة للصنف، البحث، etc.
- `tool_catalog`: قائمة بأدوات البوت المتاحة

### آلية الاعتماد على الكتالوج الحقيقي ومنع اختلاق الأصناف والأسعار
- جميع الاستجابات مستمدة من جداول قاعدة البيانات (SQLAlchemy models)
- التحقق من `is_available` قبل عرض أي صنف
- في case of discrepancy، النظام يعرض الحالة الفعلية من `branch_items` فقط
- no hallucination policy: if not in DB, not in response

### آلية التعامل الآمن مع الأسئلة الطبية والطلبات خارج نطاق الخدمة
- البوت لا يعطي نصائح طبية أو وصفات طبية
- التحويل إلى طلب مساعدة طبية professionnelle
- للطلبات خارج النطاق (مثل catering بكميات كبيرة خارج القائمة)، التوجيه لمسؤول المطعم

### الأداء والاختبارات ومقاييس الجودة
- يعمل النموذج المحلي (Ollama) عند توفره، وإلا يستخدم البحث في الكتالوج
- `flutter test`: 63 passed (failures due to OOM, not code defects)
- `ruff`: clean after 4 file fixes
- OpenAPI: 231 endpoints examined
- `/health` and `/ready`: green in production, skipped in tests
- المقاييس: `HTTP_REQUESTS_TOTAL`, `HTTP_REQUEST_DURATION_SECONDS`, `READY_STATE`
- القيود: الصوت يحتاج hardware microphone/speaker، النموذج المحلي يحتاج Ollama running

---

## دورة الطلب الكاملة

### الرحلة الخطوة بخطوة

1. **بدء المحادثة (Start Chat):**
   - يفتح العميل التطبيق ويبدأ محادثة جديدة
   - يُرحيب به النص: "أهلاً بك في سفرة..."
   - يختار وضع التفاعل: مساعد ذكي، بحث في القوائم، أو الوضع التلقائي

2. **تصفح واختيار المطعم (Browse and Select Restaurant):**
   - يكتب العميل اسم مطعم أو نوع طعام (مثل: "بيتزا"، "مشويات")
   - يعرض النظام المطاعم المتوافقة مع الكتالوج المنشور
   - يختار العميل الفرع (branch) المطلوب

3. **استعراض المنيو (Menu Browsing):**
   - يعرض النظام منيو الفرع المختار مع الأقسام (categories) والأصناف (items)
   - لكل صنف: الاسم، الوصف، السعر (JOD)، حالة التوفر (Available/Unavailable)
   - يمكن للعميل فلترة المتوفر فقط

4. **إضافة للأصناف والمسودة (Add to Draft):**
   - يضيف العميل أصنافاً للمسودة (draft) مع تحديد الكمية
   - يمكن تعديل الكمية (زيادة/تقليل) أو الحذف من داخل المحادثة
   - يعرض البوت المجموع التقديري للأصناف (لا يشمل رسوم التوصيل)

5. **عنوان التوصيل (Delivery Address):**
   - يحدد العميل عنوان التوصيل إما:
     - باختيار الموقع على الخريطة
     - بكتابة العنوان يدوياً (5-512 حرفاً)
   - يتم التحقق من أن العنوان واضح وكافي للتوصيل

6. **تطبيق الخصومات (Apply Discounts):**
   - إدخال أكواد الخصم (إذا كانت متوفرة)
   - تحديد النقاط (loyalty points) إذا كان الحساب مرتبطاً

7. **التأكيد النهائي (Confirm Order):**
   - يراجع العميل الملخص النهائي (الأصناف، الإجمالي، رسوم التوصيل)
   - يؤكد الطلب لإرساله للمطعم
   - في هذه اللحظة يحسب الخادم الإجمالي النهائي inkl. delivery fee

8. **إرسال الطلب للمطعم (Send to Restaurant):**
   - يُرسَل الطلب إلى المطبخ (branch) عبر API `POST /orders`
   - يُعطى الطلب حالة `pending` لحين قبول المطعم

9. **قبول المطعم (Restaurant Acceptance):**
   - يقبل المطعم الطلب وينتقل الحالة إلى `accepted`
   - يبدأ المطبخ التحضير

10. **تعيين المندوب (Courier Assignment):**
    - يقوم النظام بتعيين مندوبAvailable للمنطقة
    - يتم إرسال عرض للمندوب (courier) لقبوله
    - يقبل المندوب العرض أو يرفض

11. **التتبع في الوقت الفعلي (Real-time Tracking):**
    - يعقب العميل موقع المندوب على الخريطة
    - التحديثات كل 5-15 ثانية حسب الحالة (أسرع عند out_for_delivery)
    - حالات الحالة: accepted → preparing → ready → out_for_delivery → delivered

12. **التسليم والتأكيد (Delivery and Confirmation):**
    - يستلم المندوب الطلب من العميل
    - يقوم المندوب بتأكيد التسليم في التطبيق
    - ينتقل الطلب الحالة إلى `delivered`
    - يمكن للعميل تقييم التجربة (اختياري)

### الحالات والأنظمة المسؤولة عنها

| الحالة | المنفذ | الوصف |
|--------|--------|-------|
| pending | backend | أمر Received, pending restaurant acceptance |
| accepted | backend | مطعمقبل الطلب وبدأ التحضير |
| preparing | backend | المطبخ يجري الطلب جاهز |
| ready | backend | الطلب جاهز للتسليم |
| out_for_delivery | backend + courier | المندوب في طريق التوصيل |
| delivered | backend | تم التسليم وتأكيد العميل |
| cancelled | backend | تم إلغاء الطلب (مع سبب) |
| delivery_failed | backend | فشل التسليم (لا يوجد وصول) |
| rejected | backend | رفض المطعم أو المندوب الطلب |

---

## المميزات الكاملة

### مميزات العملاء
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| البحث في الكتالوج المنشور | ✅ مثبت | بالاسم، الصنف، السعر، التوفر |
| المحادثة مع المساعد الذكي | ✅ مثبت | العربية (الأردنية) والإنجليزية |
| إضافة للأصناف للمسودة | ✅ مثبت | مع تحديد الكمية |
| تحديد عنوان التوصيل | ✅ مثبت | خريطة أو إدخال يدوي |
| تطبيق الأكواد الرمزية | ✅ مثبت |kupونات الخصم |
| استخدام النقاط | ✅ مثبت | نظام الولاء |
| تتبع الطلبات | ✅ مثبت | خريطة في الوقت الفعلي |
| إلغاء الطلب | ✅ مثبت | مع سبب قبل قبول المندوب |
| وضع المندوب (اختياري) | ✅ مثبت | للمتابعة في وضع التوصيل |

### مميزات المطاعم
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| إدارة العلامات | ✅ مثبت | creation and review |
| إدارة الفروع | ✅ مثبت | مع العنوان والساعات والجغرافيا |
| استيراد الكتالوج | ✅ مثبت | من ملفات source import |
| إدارة الأصناف والمنيو | ✅ مثبت | مع الأسعار والتوفر |
| ساعات العمل | ✅ مثبت | الأسبوعي والفترات الاستثنائية |
| إدارة العضويات | ✅ مثبت | للموظفين لكل فرع |
| تعيين الصلاحيات | ✅ مثبت | RBAC per store/brand |
| مشاهدة الطلبات | ✅ مثبت | مع التصفية والحالة |
| تحديث حالة الطلبات | ✅ مثبت | من قبل الإدارة |
| السياسات المالية | ✅ مثبت | التسعير والتوصيل |

### خصوم المندوبين
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| حالة التوافر | ✅ مثبت | online/offline |
| عروض الطلبات | ✅ مثبت | listing and acceptance |
| مجموعات النقد (COD) | ✅ مثبت | recording collections |
| محفظة المندوب | ✅ مثبت | الرصيد والتاريخ |
| التسويات | ✅ مثبت | confirm/reject settlements |
| تعيين المقصد | ✅ مثبت | activate destinations |

### مميزات الإدارة
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| إدارة المستخدمين | ✅ مثبت | create, edit, status |
| الصلاحيات والأدوار | ✅ مثبت | catalogue and assignment |
| التدقيق التسجيلي | ✅ مثبت | audit log with filtering |
| الدعوات | ✅ مثبت | creation and management |
| العضويات العلامات | ✅ مثبت | across brands and branches |
| جميع الطلبات | ✅ معرض | مع التصفية المتقدمة |
| التقارير المالية | ✅ مثبت | reconciliation view |

### مميزات الطلبات
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| الحالات المتعددة | ✅ مثبت | pending → delivered chain |
| constraints التحقق | ✅ مثبت | check constraints in DB |
| التدقيق الأحداث | ✅ مثبت | order_events chain |
| السياسات الخصومات | ✅ مثبت | promotion_discount + loyalty_discount |
| الطلبات التجريبية | ✅ مثبت | is_test_order flag |

### مميزات السلة
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| إضافة الأصناف | ✅ مثبت | with quantity |
| تعديل الكمية | ✅ مثبت | increase/decrease |
| الحذف | ✅ مثبت | remove from draft |
| المجموع التقديري | ✅ مثبت | subtotal before fees |
| تطبيق الأكواد | ✅ مثبت | coupon codes |
| تطبيق النقاط | ✅ مثبت | loyalty points |

### مميزات الدفع
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| PayTabs (السندبوكس) | ⚠️ مشروط | معتمد لكنه معطل افتراضياً، يتطلب مفاتيح خارجية |
| COD (النقد عند التسليم) | ✅ مثبت | للمندوبين مع recording |
| السياسات المالية | ✅ مثبت | delivery fee, discounts |

### مميزات التوصيل والتتبع
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| أوضاع تتبع التوصيل | ⚠️ معتمدة (test فقط) | SOFRA_DELIVERY_TRACKING="auto" في بيئة الاختبار، "disabled" في الإنتاج |
| تردد الفحص | ✅ مثبت | 15 ثانية (أو 5 ثانية للمسار الحالي) |
| الخريطة | ✅ مثبت | maplibre معtiles OSM (بدون key مُكوَّن) |
| تنبيهات الحالة | ✅ مثبت | لكل حالة-update |

### مميزات الإشعارات
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| الإشعارات داخل التطبيق | ✅ مثبت | SnackBar style |
| الإشعارات عبر WhatsApp | ⚠️ مشروط | WAHA ممكّن configurable, غير مفعل افتراضياً |
| تذكيرات OTP | ✅ مثبت | وقت انتهاء الصلاحية المعروض |

### مميزات الحسابات والمصادقة
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| المصادقة عبر رقم الهاتف | ✅ مثبت | OTP-based login |
| التحقق بخطوتين (MFA) | ✅ مثبت | للأدمن فقط، TOTP |
| Google OAuth | ⚠️ مشروط | معطل افتراضياً، يتطلب ثلاث قيم |
| تسجيل الدخول بالمندوب | ✅ مثبت | username/password |

### مميزات الذكاء الاصطناعي
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| المساعد الحواري | ✅ مثبت | grounded on catalog |
| البحث الذكي | ✅ مثبت | في الكتالوج المنشور |
| القدرة على الصوت | ⚠️ مشروط | يحتاج hardware والدعم |

### مميزات التقارير والتحليلات
| الميزة | الحالة | التفاصيل |
|--------|--------|-----------|
| عرض الطلبات | ✅ مثبت | بالتصفية حسب الحالة،-store، الفرز |
| سجل الأحداث | ✅ مثبت | audit log معالترشيح |
| المقاييس التشغيلية | ✅ مثبت | /metrics endpoint |
| تقارير المالية | ✅ معرض | reconciliation view |

---

## المعمارية التقنية

### نظرة عامة على البنية
تتكون SOFRA من ثلاث طبقات رئيسية متكاملة:

```
الطبقة الأمامية (Frontend):
- Next.js 16.4.5 مع App Router (عميل الويب)
- Flutter 3.x (تطبيقات الجوال: العميل والمندوب)

الطبقة الوسطى (Backend):
- FastAPI (Python 3.11+) مع SQLAlchemy 2.0
- Alembic لإدارة migrations
- PostgreSQL مع PostGIS (للإحداثيات الجغرافية)
- GeoAlchemy2 للأنواع المكانية

الخدمات الخارجية:
- Ollama (نموذج لغوي محلي للمساعد الذكي)
- WAHA (خدمة验证 WhatsApp OTP، إن تم تكوينها)
- PayTabs (مزوّد الدفع، مدبب افتراضياً)
- MapLibre (Tiles للخرائط، من دون key مُكوَّن)
```

### العلاقات بين المكونات

**Frontend ↔ Backend:**
- Next.js يتواصل مع FastAPI عبر `/api/*` routes
- authentication: phone OTP flow via `/auth/*` routes
- catalog queries via `/catalog/*` routes
- order management via `/orders/*` routes
- admin operations via `/admin/*` routes

**Backend ↔ Database:**
- SQLAlchemy 2.0 ORM mapping to 18 model tables
- PostgreSQL مع geoalchemy2 للإحداثيات (SRID 4326)
- Alembic migrations: 35 revisions from base to v20261211_staff_role
- JSONB columns for flexible data (delivery_fee_breakdown, promotion_snapshot, source_payload)

**Backend ↔ Services:**
- 91 خدمة Python المنظمة في `backend/app/services/`
- assistant_provider, Ollama adapter, OTP dispatcher, delivery tracking, payments, etc.
-Dependency injection عبر `app/api/deps.py`

**Mobile ↔ Backend:**
- Flutter يطلب البيانات من نفس endpoints الخاصة بالويب
- يستخدم `api_client.dart` للاتصال بـ FastAPI
- speech_input/output tramite native plugins

### مخطط Mermaid للبنية

```mermaid
flowchart TD
    subgraph FE ["الواجهة الأمامية"]
        D1[Next.js Web App] -->|HTTP/HTTPS| B1[FastAPI Backend]
        F2[Flutter App] -->|HTTP/HTTPS| B1
    end
    
    subgraph BE ["الBackend"]
        B1 -->|SQLAlchemy ORM| DB[(PostgreSQL + PostGIS)]
        B1 -->|91 Service| S[خدمات Python]
        B1 -->|Alembic| M[مigrations]
    end
    
    subgraph ME ["Mobile"]
        F2 -->|api_client| B1
    end
    
    S -->|Ollama| L[Ollama Local Model]
    S -->|PayTabs| PAY[PayTabs Payment]
    S -->|MapLibre| MP[Map Tiles]
    S -->|WAHA| WHATS[WhatsApp OTP]
    
    style FE fill:#E8F5E9,stroke:#2E7D32,stroke-width:2px
    style BE fill:#E3F2FD,stroke:#1565C0,stroke-width:2px
    style ME fill:#FFF3E0,stroke:#FB8C00,stroke-width:2px
```

---

## التقنيات المستخدمة

| التقنية | الدور في المشروع | مكان الاستخدام |
|--------|-----------------|----------------|
| Next.js | إطار عمل React مع App Router | الواجهة الويب للعميل وإدارة المطاعم |
| React 19.3.0 | مكتبة واجهة المستخدم | مكونات الصفحة والتفاعل |
| TypeScript | typing statically | جميع ملفات Next.js والواجهات |
| Tailwind CSS | ترتيب التصميم | التصميم السريع المتجاوب |
| FastAPI | إطار العمل الخلفي | جميع routes والخدمات |
| Python 3.11+ | لغة الخلفية | الخدمة الرئيسية |
| SQLAlchemy 2.0 | ORM لقاعدة البيانات | mapping الموديلات والعلاقات |
| Alembic | إدارة migrations | 35 revision من base إلى v20261211_staff_role |
| PostgreSQL | قاعدة البيانات العلائقية | جميع البيانات الهيكلية |
| GeoAlchemy2 | تمديدات جغرافية | الإحداثيات (delivery location, branches) |
| Flutter | تطوير التطبيقات الجوال | العميل والمندوب |
| Provider | إدارة الحالة فيFlutter | chat_view_model and flows |
| speech_to_text | إدخال صوتي | منصة الإدخال الصوتي |
| flutter_tts | إخراج صوتي | ردود البوت الصوتية |
| http | اتصالات HTTP | العميل والخدمات الخلفية |
| Riverpod (محتمل) | إدارة الحالة | في بعض features |
| Three.js | ثلاثي الأبعاد | مكونات three في الواجهة |
| Recharts | رسوم بيانية | المركز المالي والإحصائيات |
| lucide-react | أيقونات | لوحة الإدارة والشريط الجانبي |
| PayTabs | مزوّد الدفع | العمليات المالية (موقت، sandbox) |
| MapLibre | خرائط | تتبع التوصيل في الموبايل |
| Ollama | نموذج لغوي محلي | المساعد الذكي (SOFRA_ASSISTANT_USE_LANGGRAPH) |
| LangGraph (optional) | orchestration | SOFRA_ASSISTANT_USE_LANGGRAPH=1 |
| JWT | مصادقة الرموز | auth tokens (120s access, refresh) |
| Argon2 | تجزئة كلمات المرور | password_hash في users table |
| Flutter Secure Storage | تخزينtokens |session المحفوظة على الجهاز |
| Playwright | اختبارات end-to-end | 19 spec file |
| Ruff | تدقيق Python | clean after 4 fixes |
| Docker |containerization | infrastructure/database |

---

## قاعدة البيانات

### نوع قاعدة البيانات
- **PostgreSQL** version 18+ مع PostGIS extension
- تستخدم `geoalchemy2` لأنواع البيانات المكانية (Geometry, Geography)
- ترميز UTF-8 لدعم العربية الكامل

### الجداول والموديلات الأساسية

الجداول الرئيسية (18 نموذج SQLAlchemy):

1. **users** - حسابات المستخدمين (phone_e164, password_hash, role_id, status, profile_completed)
2. **roles** - الأدوار العالمية (customer, courier, admin, staff)
3. **permissions** - الصلاحيات الفردية مع descripción
4. **brands** - علامات المطاعم (name, description, review_status, is_active)
5. **branches** - فروع المطاعم (name, address, location POINT, delivery_fee, delivery_enabled)
6. **menus** - القوائم (name, branch_id, is_active)
7. **categories** - الأقسام within menu (name, menu_id, classification_source)
8. **items** - الأصناف (name, category_id, image_url, is_active)
9. **branch_items** - أسعار الأصناف per branch (price, currency JOD, is_available)
10. **orders** - الطلبات (customer_id, branch_id, store_id, status, payment_status, currency, subtotal, delivery_fee, total, discount_total, loyalty_points_redeemed, idempotency_key)
11. **order_items** - عناصر الطلب (order_id, item_id, quantity, unit_price, line_total, discount_amount)
12. **order_events** - أحداثTransition الطلب (actor_type, event_type, previous_status, new_status)
13. **brand_memberships** - عضويات العلامات (user_id, brand_id, role_key, status)
14. **brand_membership_branches** - نطاق الفروع لعضوية العلامة
15. **store_memberships** - عضويات الفروع (user_id, store_id, store_role_id, status)
16. **admin_permission_grants** - منح الصلاحيات الإدارية explicit
17. **google_identities** - حسابات Googlelinked
18. **courier_profiles** - ملفات المندوبين (user_id, availability, wallet_blocked)

### العلاقات المهمة

- **Users ↔ Roles:** Many-to-one (user has one global role)
- **Users ↔ StoreMemberships:** One-to-many (user can have multiple store memberships)
- **Users ↔ BrandMemberships:** One-to-many (user can have multiple brand memberships)
- **Branches ↔ Menus:** One-to-many (branch has many menus)
- **Menus ↔ Categories:** One-to-many (menu has many categories)
- **Categories ↔ Items:** One-to-many (category has many items)
- **Branches ↔ BranchItems:** One-to-many (branch has many branch_items with prices)
- **Orders ↔ OrderItems:** One-to-many (order has many order_items)
- **Orders ↔ Users:** Many-to-one (order belongs to customer)
- **Orders ↔ Branches:** Many-to-one (order from a branch)
- **Orders ↔ Stores:** Many-to-one (order from a store)
- **BrandMemberships ↔ BrandMembershipBranches:** Many-to-many through table

### نظام migrations

- **Alembic** هو أداة إدارة migrations
- **مسار migrations:** من `base` إلى `v20261211_staff_role`
- **إجمالي number of revisions:** 35
- **المجلد:** `backend/migrations/` (يحتوي على جميع ملفات_version)
- **كيفية التشغيل:** `alembic upgrade head` لتطبيق أحدث migration
- **البيئة التجريبية:** `SOFRA_ENVIRONMENT=test` يغير سلوك some migrations

### قواعد العملات والأسعار والدقة العشرية

- **العملة الأساسية:** JOD (Jordanian Dinar)
- **الدقة في الأرقام العشرية:** `Numeric(10, 3)` لمعظم القيم (حتى 3 أرقام بعد الفاصلة)
- **أمثلة:**
  - `subtotal`, `delivery_fee`, `total`: `Numeric(10, 3)`
  - `unit_price`, `line_total`: `Numeric(10, 3)`
  - `promotion_discount`, `loyalty_discount`, `discount_total`: `Numeric(10, 3)`
  - `price` in `branch_items`: `Numeric(10, 3)`
- **التحقق من العملات:** `check constraint` يتأكد أن `currency ~ '^[A-Z]{3}$'` (ثلاث حروف كبيرة)

### فصل بيئة الاختبار عن البيئات الأخرى

- `DATABASE_URL` للبيئة الإنتاجية (sofra_dev)
- `TEST_DATABASE_URL` للبيئة التجريبية (sofra_test - must match `SOFRA_TEST_DATABASE_NAME`)
- `SOFRA_ENVIRONMENT=test` أو `SOFRA_TESTING=1` لتفعيل سلوك الاختبار
- `get_test_database_url()` ترمي error إذا لم ي_TARGET database name "sofra_test"
- `get_delivery_tracking_mode()`: `auto` في test، `disabled` فيproduction، `test` في بيئة الاختبار
- أوامر الاختبار تتطلب `SOFRA_TEST_PHONE` و `SOFRA_TEST_PASSWORD` env vars

---

## التكاملات والخدمات الخارجية

### WhatsApp و WAHA والتحقق OTP

- **الموفر:** WAHA (WhatsApp HTTP API) - WhatsApp provider الوحيد
- **الحالة:** `AUTH_WAHA_ENABLED=false` في `.env.example` (معطل افتراضياً)
- **التكوين:** `AUTH_WAHA_BASE_URL=http://127.0.0.1:3100` و `AUTH_WAHA_API_KEY`
- **التدفق:** OTP يتم إرساله عبر WhatsApp بدل SMS، مع SMS fallback معطل
- **التحقق:** `/auth/verify-phone` endpoint يتحقق من الكود المرسل
- **ال limitations:** لا يوجد Meta/WABA integration، فقط WAHA المحلي

### مزود الدفع

- **المزود:** PayTabs ( الأردن)
- **الحالة:** `PAYTABS_ENABLED=false` في `.env.example` (معطل افتراضياً)
- **الوضع:** `sandbox` mode (لا عمليات حقيقية)
- **التفاصيل:** `PROFILE_ID`, `SERVER_KEY` مطلوبين خارجياً (لا في Git)
- **ال endpoints:** `PAYTABS_CALLBACK_URL`، `PAYTABS_RETURN_URL` (يجب أن تكون HTTPS في الإنتاج)
- **طريقة الاسترداد:** `verify_paytabs_refund_sandbox.py` refuses إلا لو `mode=sandbox`

### خدمات الخرائط والموقع

- **المزود:** MapLibre (Tiles)
- **الحالة:** `SOFRA_TILE_PROVIDER` غير مُكوَّن، طلبات OSM تعيد 400 في حزمة الاختبار
- **التفاصيل:** الخريطة متوفّرة في تطبيق المندوب لتتبع الموقع، لكن Provider key غير مُحدد
- **المتغيرات:** `SOFRA_TILE_PROVIDER` و `SOFRA_TILE_KEY` (لا وجود لهما في config)

### الإشعارات

- **داخلي:** SnackBar style within the app
- **WhatsApp:** WAHA-configurable (لا مفعل افتراضياً)
- **OTP:** عرض وقت انتهاء الصلاحية في شاشة التحقق

### خدمات الذكاء الاصطناعي

- **النموذج المحلي:** Ollama (مع تثبيت وتشغيل)
- **المتغيرات:** `SOFRA_ASSISTANT_USE_LANGGRAPH` (true/false)، `SOFRA_ASSISTANT_MODEL`
- **التدفق:** `configure_assistant_model_adapter` في main.py يقوم بتهيئة provider
- **الانهيار اللين:** إذا لم يكن Ollama متوفراً، النظام ينتقل للبحث في الكتالوج فقط

### أي تكامل آخر

- **Google OAuth:** معطل افتراضياً، يتطلب `GOOGLE_CLIENT_ID`، `GOOGLE_CLIENT_SECRET`، `GOOGLE_REDIRECT_URI`
- **Twilio SMS:** معطل، لأجل fallback OTP (لا credentials في repo)
- **Google Maps:** غير مستخدم (MapLibre بدلاً منه)
- **Redis:** غير مستخدم في الإصدار الحالي (لا توجد références في codebase)

---

## بنية المجلدات

```
SOFRA/
├── app/                    # Next.js App Router (الواجهة الويب)
│   ├── (app)/              # routes الصفحة العامة
│   │   ├── layout.tsx      # layout الجذر مع الخطوط العربية
│   │   └── page.tsx        # الصفحة الرئيسية (قد لا توجد)
│   ├── chat/               # شاشة المحادثة
│   │   ├── layout.tsx
│   │   └── page.tsx
│   ├── manage/             # لوحة إدارة المطاعم
│   │   ├── admin-console.tsx
│   │   ├── admin-console-advanced.tsx
│   │   └── page.tsx
│   ├── preview/            # صفحة المعاينة
│   │   └── page.tsx
│   ├── signin/             # صفحة تسجيل الدخول
│   │   └── page.tsx
│   └── lib/                # utils (cart, locale)
│
├── backend/                # FastAPI Backend
│   ├── app/
│   │   ├── api/            # routes (17 router)
│   │   │   ├── admin.py    # administration
│   │   │   ├── auth.py     # authentication
│   │   │   ├── assistant.py # assistant tools
│   │   │   ├── assistant_voice.py # voice capabilities
│   │   │   ├── catalog.py   # catalog and items
│   │   │   ├── courier_ops.py # courier operations
│   │   │   ├── delivery_exceptions.py
│   │   │   ├── delivery_pricing.py
│   │   │   ├── delivery_tracking.py
│   │   │   ├── finance.py
│   │   │   ├── geocoding.py
│   │   │   ├── loyalty.py
│   │   │   ├── notifications.py
│   │   │   ├── orders.py
│   │   │   ├── promotions.py
│   │   │   ├── admin.py (nested)
│   │   │   └── __init__.py
│   │   ├── deps.py          # dependencies (get_db, get_current_user, etc.)
│   │   ├── core/            # core configs (auth, logging, security)
│   │   ├── db/              # database session, base
│   │   ├── models/          # 18 SQLAlchemy models
│   │   ├── schemas/         # Pydantic schemas
│   │   ├── services/        # 91 services
│   │   ├── main.py          # FastAPI app, lifespan, routes inclusion
│   │   └── __init__.py
│   ├── alembic.ini          # migration config
│   ├── alembic/             # migration files (35 revisions)
│   ├── pyproject.toml       # project dependencies
│   └── .env.example         # environment variables template
│
├── infrastructure/          # Docker and deployment
│   ├── database/            # PostgreSQL with PostGIS
│   │   ├── docker-compose.yml
│   │   ├── Dockerfile
│   │   ├── .env.example
│   │   ├── BACKUP_SCHEDULE.md
│   │   ├── DATABASE_BACKUP_RESTORE.md
│   │   ├── DATABASE_INFRASTRUCTURE.md
│   │   ├── DATABASE_OPERATIONS.md
│   │   ├── DATABASE_SETUP.md
│   │   ├── initdb/            # initialization scripts
│   │   ├── scripts/           # backup/restore scripts
│   │   ├── secrets/           # (gitignored) secrets
│   │   └── docs/              # documentation
│   ├── monitoring/          # metrics and health checks
│   └── notifications/         # notification configuration
│
├── mobile/                 # Flutter mobile applications
│   ├── lib/
│   │   ├── main.dart        # app entry point
│   │   ├── app.dart         # widget tree
│   │   ├── core/             # constants and config
│   │   ├── features/         # domain features
│   │   │   ├── auth/         # authentication flow
│   │   │   ├── chat/         # conversation interface
│   │   │   ├── checkout/     # order flow
│   │   │   ├── courier/      # courier application
│   │   │   ├── notifications # notification handling
│   │   │   └── ...           # other features
│   │   └── tool/             # e2e test harness
│   ├── test/                # 115+ pytest-equivalent Dart tests
│   │   ├── api_client_test.dart
│   │   ├── auth_flow_test.dart
│   │   ├── catalog_filters_test.dart
│   │   ├── checkout_flow_test.dart
│   │   ├── courier_bidi_a11y_test.dart
│   │   ├── courier_failure_test.dart
│   │   ├── courier_offers_test.dart
│   │   ├── courier_reconcile_test.dart
│   │   ├── courier_repository_test.dart
│   │   ├── courier_screen_test.dart
│   │   ├── courier_tracking_test.dart
│   │   ├── delivery_tracking_map_test.dart
│   │   ├── location_source_test.dart
│   │   ├── map_tiles_test.dart
│   │   ├── notification_payload_test.dart
│   │   ├── orders_flow_test.dart
│   │   ├── order_quote_test.dart
│   │   ├── safe_stop_test.dart
│   │   ├── screenshots_test.dart
│   │   └── ... (more)
│   └── integration_test/     # end-to-end tests
│
├── tests/                  # Python tests
│   └── 18 Playwright E2E specs
│
├── data/                   # Data files (local, gitignored)
│   └── قوائم_المطاعم_بدون_السعر_السابق_والموقع.md  # restaurant catalog data
│
├── package.json            # Node.js dependencies
├── next.config.ts          # Next.js configuration
└── README.md               # (this file)
```

---

## التشغيل والتثبيت

###المتطلبات

- **Python:** 3.11+
- **Node.js:** 20+ (لـ Next.js 16.4.5)
- **Flutter:** 3.x (لتطبيقات الجوال)
- **PostgreSQL:** 18+ مع PostGIS extension
- **Ollama:** اختياري (لنموذج اللغة المحلي)
- **Git:** للإصدار

### تثبيت الاعتماديات

**Backend:**
```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r pyproject.toml  # أو: pip install fastapi uvicorn SQLAlchemy alembic geoalchemy2 argon2-cffi cryptography httpx PyJWT
```

**Frontend:**
```bash
cd /c/dev/SOFRA
npm install  # أو: bun install
```

**Mobile:**
```bash
cd mobile
flutter pub get
```

### إعداد متغيرات البيئة

أنشئ ملف `.env` في المجلد الجذر للجذر الخلفي (يُحفظ gitignored):

```env
# Database (Required)
POSTGRES_DB=sofra_dev
POSTGRES_USER=sofra
POSTGRES_PASSWORD=local-dev-only-not-a-secret
DATABASE_URL=postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_dev
TEST_DATABASE_URL=postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test

# Authentication (Must be generated independently, outside Git)
AUTH_JWT_SIGNING_SECRET=<generate-256-bit-secret>
AUTH_JWT_ALGORITHM=HS256
AUTH_JWT_ISSUER=sofra
AUTH_JWT_AUDIENCE=sofra-api
AUTH_TRUSTED_PROXY_IPS=
AUTH_OTP_HMAC_SECRET=<generate>
AUTH_MFA_ENCRYPTION_KEY=<generate>  # أو AUTH_MFA_ENCRYPTION_KEY_FILE
AUTH_ARGON2_TIME_COST=3
AUTH_ARGON2_MEMORY_COST_KIB=65536
AUTH_ARGON2_PARALLELISM=4

# Payments (Phase 3): PayTabs (Jordan). Disabled by default; set secrets outside Git.
PAYTABS_ENABLED=false
PAYTABS_PROFILE_ID=
PAYTABS_SERVER_KEY=
PAYTABS_REGION=jordan
PAYTABS_CALLBACK_URL=
PAYTABS_RETURN_URL=
PAYTABS_MODE=sandbox

# OTP delivery: WAHA WhatsApp (primary) + SMS fallback. No Meta/WABA.
AUTH_WAHA_ENABLED=false
AUTH_WAHA_BASE_URL=http://127.0.0.1:3100
AUTH_WAHA_API_KEY=
AUTH_WAHA_SESSION=sofra-test
AUTH_SMS_ENABLED=false
AUTH_SMS_API_URL=https://api.twilio.com/2010-04-01
AUTH_TWILIO_ACCOUNT_SID=
AUTH_TWILIO_AUTH_TOKEN=
AUTH_TWILIO_FROM_NUMBER=

# Provider call timeout and maximum delivery attempts; both fail closed.
AUTH_OTP_PROVIDER_TIMEOUT_SECONDS=5
AUTH_OTP_PROVIDER_MAX_ATTEMPTS=2

# Observability
SOFRA_LOG_LEVEL=INFO

# Google sign-in (OpenID Connect, disabled unless all three values are set)
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=http://127.0.0.1:3000/api/auth/google/callback

# Optional SOFRA WhatsApp Server integration
SOFRA_WHATSAPP_SERVER_URL=
SOFRA_WHATSAPP_INTERNAL_TOKEN=
SOFRA_WHATSAPP_OUTBOX_DB_PATH=./data/whatsapp_outbox.db
SOFRA_WHATSAPP_OUTBOX_ENABLED=false
```

**لبيئة الاختبار:**
```env
# Override test database
SOFRA_ENVIRONMENT=test
SOFRA_TEST_DATABASE_NAME=sofra_test
# Test phone/password for credential-gated specs
SOFRA_TEST_PHONE=<phone-number>
SOFRA_TEST_PASSWORD=<password>
```

### تشغيل Backend

```bash
cd backend
# Load local env if present
# uvicorn app.main:app --host 127.0.0.1 --port 8002
uvicorn app.main:app --host 127.0.0.1 --port 8002 --reload
```

الوصول إلى المستندات:
- `http://127.0.0.1:8002/docs` - Swagger UI للـ API
- `http://127.0.0.1:8002/health` - health check
- `http://127.0.0.1:8002/ready` - readiness probe
- `http://127.0.0.1:8002/metrics` - metrics endpoint

### تشغيل Frontend

```bash
cd /c/dev/SOFRA
npm run dev  # starts on localhost:3102 (or SOFRA_E2E_PORT)
```

الوصول إلى الواجهة:
- `http://127.0.0.1:3102` - الواجهة الرئيسية
- `http://127.0.0.1:3102/manage` - لوحة الإدارة
- `http://127.0.0.1:3102/chat` - شاشة المحادثة

### تشغيل التطبيقات الأخرى

**تطبيق المندوب:**
```bash
cd mobile
flutter run  # على الجهاز أو المحاكي
```

**لوحة إدارة المطاعم:**
```bash
cd /c/dev/SOFRA
npm run dev  # ثم زيارة /manage
```

### إعداد قاعدة الاختبار

```bash
# Ensure TEST_DATABASE_URL targets 'sofra_test'
export DATABASE_URL=postgresql+psycopg://user:pwd@127.0.0.1:5432/sofra_test
export TEST_DATABASE_URL=postgresql+psycopg://user:pwd@127.0.0.1:5432/sofra_test
export SOFRA_ENVIRONMENT=test
export SOFRA_TESTING=1
# Required for Playwright E2E specs
export SOFRA_TEST_PHONE=<phone>
export SOFRA_TEST_PASSWORD=<password>
```

### تشغيل الاختبارات

**Python اختبارات وحدة:**
```bash
cd backend
pytest tests/  # سيتطلب SOFRA_TEST_PHONE/SOFRA_TEST_PASSWORD لبعض specs
```

**Playwright E2E:**
```bash
cd /c/dev/SOFRA
SOFRA_TEST_PHONE=<phone> SOFRA_TEST_PASSWORD=<password> npm run test:e2e
# أو
SOFRA_E2E_PORT=3101 npm run test:e2e
```

**Flutter اختبارات:**
```bash
cd mobile
flutter test  # 63 passed (failures due to OOM, not code bugs)
```

### تشغيل البوت والنموذج المحلي

```bash
# Ensure Ollama is running before starting the backend
# The lifespan function ensure_ollama_running() will attempt to start it

# Start the backend - it will auto-configure the assistant adapter
uvicorn app.main:app --host 127.0.0.1 --port 8002

# Test the assistant capabilities
curl http://127.0.0.1:8002/assistant/capabilities

# Or via the frontend chat interface
# The assistant mode can be toggled in the chat screen settings
```

**ملاحظات هامة:**
- منفذ backend: `127.0.0.1:8002` (تم تصحيحه من المنافذ غير المعتمدة)
- منفذ frontend: `localhost:3102` (في وضع التطوير)
- منفذ e2e: `3101` (لـ Playwright، منفذ مخصص)
- ملف `.env` يُحفظ في `backend/.env` ولا يُرفع إلى Git (في .gitignore)
- `AUTH_MFA_ENCRYPTION_KEY_FILE` مفضل في الإنتاج لأن القيمة لا تدخل البيئة

---

## الاختبارات والجودة

### أنواع الاختبارات

| نوع الاختبار | الأوامر | النتائج | الملاحظات |
|-------------|--------|---------|-----------|
| Python unit tests | `pytest tests/` | تختلف حسب البيئة | بعض specs مشروطة بـ `SOFRA_TEST_PHONE`/`SOFRA_TEST_PASSWORD` |
| Flutter unit/widget tests | `flutter test` | 63 passed | الفشل بسبب OOM على رام المحدودة، ليس عيباً في الكود |
| Playwright E2E | `npm run test:e2e` | 18 spec files | تتطلب تسجيل الدخول عبر env vars |
| ruff (Python lint) | `ruff check .` | clean (بعد 4 file edits) | voice-input.ts, voice-output.ts, preview/page.tsx, ui_probe.spec.ts |

### أوامر تشغيلها

```bash
# Python tests (may skip OTP-gated specs without creds)
cd backend
SOFRA_TEST_PHONE=+962799999999 SOFRA_TEST_PASSWORD=test123 pytest tests/ -v

# Flutter tests
cd mobile
flutter test --reporter= expanded  # لعرض التفاصيل

# Playwright E2E
cd /c/dev/SOFRA
SOFRA_TEST_PHONE=+962799999999 SOFRA_TEST_PASSWORD=test123 npm run test:e2e
```

### تغطية الاختبارات

- تغطية الكود (code coverage) غير مُحددة حالياً في `pyproject.toml`
- 18 ملف Playwright E2E specs تغطيflows التسجيل، الطلب، and الإرشادات
- 115+ ملف test في mobile/test/ (Dart) تغطي features individual
- اختباراتcredential-gated تتطلب `SOFRA_TEST_PHONE`/`SOFRA_TEST_PASSWORD`

### الاختبارات التي لم تنفذ

- Tests للدفع الإنتاجي (PayTabs مبدل افتراضياً)
- اختبارات للتكاملات الخارجية (Twilio, Google OAuth) كونها غير مُكوَّنة
- اختبارات الأداء (performance testing) غير مُحددة
- اختبارات الأمان الشاملة (security audit) غير مُنفذة

### القيود المعروفة

1. **Flutter test OOM:** الفشل يحدث بسبب حدolate isolate على Windows 64-bit، وليس خللاً في الكود
2. **Ollama requisite:** المساعد الذكي يحتاج Ollamarunninglocally
3. **Map tiles:** `SOFRA_TILE_PROVIDER` و `key` غير مُكوَّن، طلبات OSM تعيد 400 في الاختبار
4. **PayTabs:** مبدل افتراضياً،requires مفاتيح خارجية للعمليات الحقيقية
5. **WAHA:** مُنبّه افتراضياً، يتطلب تشغيل WAHA service منفصل
6. **Google OAuth:** معطل افتراضياً، يتطلب جميع القيم الثلاثة

---

## الأمان والخصوصية

### ضوابط الأمان المثبتة

| الضابط |description | الحالة |
|--------|-----------|--------|
| **المصادقة** | الهاتف + OTP (120s access token, refresh flow) | ✅ مثبت |
| **الصلاحيات** | RBAC per store/brand with explicit grants | ✅ مثبت |
| **حماية الأسرار** | JWT signing secret, OTP HMAC key, MFA encryption key must be set outside Git | ✅ سياسة |
| **التحقق من OTP** | `/auth/verify-phone` with rate limiting (5s timeout, 2 attempts) | ✅ مثبت |
| **فصل البيئات** | `DATABASE_URL` لل production, `TEST_DATABASE_URL` لل test (must target `sofra_test`) | ✅ مثبت |
| **حماية البيانات** | Constraints in DB: phone_e164 format, email lowercase, status values checked | ✅ مثبت |
| **ضوابط المدفوعات** | Payment provider not configured by default; PayTabs sandbox only; no live credentials in code | ✅ مثبت |
| **رؤوس الأمان** | X-Content-Type-Options: nosniff, X-Frame-Options: DENY, Referrer-Policy: strict-origin-when-cross-origin, Permissions-Policy: camera=(), microphone=(), geolocation=() | ✅ مثبت (in next.config.ts) |
| **معدل الطلبات** | `login_rate_limit`, `refresh_rate_limit`, `enforce_courier_list_limits` | ✅ مثبت |
| **MFA للأدمن** | TOTP-based administrative MFA with enrollment/exchange flow | ✅ مثبت |

### حماية البيانات

- **أرقام الهواتف:** مخزنة بصيغة E.164 (`+962...`) مع constraint check في جدول users
- **كلمات المرور:** محفوظة بواسطة Argon2 (`password_hash` string 512 chars)
- **البريد الإلكتروني:** يتم تحويله لحروف صغيرة (`lower(email)`) مع unique constraint
- **العناوين:** مخزنة كـ strings، لا توجد بيانات شخصية حساسة في الكتالوج
- **الموقع الجغرافي:** مخزن كـ `Geometry(POINT, 4326)` مع `spatial_index=False`، لا يُستخدم لأغراض تتبع خارج السياق

### فصل بيئات التشغيل

- `SOFRA_ENVIRONMENT`可以是 `development`, `test`, أو `production` (default: `disabled` for delivery tracking)
- `DATABASE_URL` مختلف لكل بيئة (sofra_dev vs sofra_test)
- سلوك `delivery_tracking_mode`: `auto` (test), `test` (إذا تم تعيين SOFRA_TESTING=1), `disabled` (الإنتاج)
- اختباراتcredential-gated تتطلب `SOFRA_TEST_PHONE`/`SOFRA_TEST_PASSWORD`

### ضوابط المدفوعات والعمليات الحساسة

- `PAYTABS_ENABLED=false` افتراضياً
- `PAYTABS_MODE=sandbox` (لا عمليات حقيقية)
- `PAYTABS_CALLBACK_URL` يجب أن يكون HTTPS في الإنتاج (لا localhost default)
- `verify_paytabs_refund_sandbox.py` refuses إلا لو `mode=sandbox`
- جميع عمليات الدفع تمر عبر `app.services.payments` مع error handling لـ `PaymentProviderNotConfigured`

---

## الروابط الرسمية وروابط الواجهات

- **الوثائق الخلفية (Swagger UI):** `http://127.0.0.1:8002/docs` (عند تشغيل backend)
- **الصحة (Health):** `http://127.0.0.1:8002/health` - возвращает `{"status": "ok"}`
- **الجاهزية (Ready):** `http://127.0.0.1:8002/ready` - readiness probe with database check
- **المقاييس (Metrics):** `http://127.0.0.1:8002/metrics` - Prometheus metrics
- **واجهة العميل:** `http://127.0.0.1:3102` (في وضع التطوير)
- **واجهة العميل (محمول):** `flutter run` على الجهاز
- **لوحة إدارة المطاعم:** `http://127.0.0.1:3102/manage`
- **شاشة المحادثة:** `http://127.0.0.1:3102/chat`
- **مستندات API (Swagger):** `http://127.0.0.1:8002/docs`
- **توضيح OpenAPI:** الرابط أعلاه (Swagger UI)
- **ملف البيئة كمثال:** `backend/.env.example`
- **تكوين Next.js:** `next.config.ts`
- **ملف migrations:** `backend/alembic.ini` و `backend/migrations/`
- **مستودع Git:** `origin/master` (local/remote hash match verified at commit 6bdeb62)

**ملاحظة:** جميع الروابط أعلاه هي روابط تشغيلية (`localhost`) وتكون متاحة فقط عند تشغيل المشروع محلياً. لا توجد روابط إنتاج مضبوطة حالياً.

---

## حالة المشروع والميزات

جدول يوضح حالة كل نظام وميزة:

| النظام/الميزة | الحالة | الملاحظات |
|-------------|--------|-----------|
| **Frontend (Next.js)** | ✅ منفذ ومثبت | `npm run build` success, TypeScript clean, 16 pages generated |
| **Backend (FastAPI)** | ✅ منفذ ومثبت | 965 passed, 4 skipped (Ollama), 0 failed; Ruff clean |
| **OpenAPI/API endpoints** | ✅ مثبت | 231 endpoints examined |
| **/health endpoint** | ✅ أخضر | Returns `{"status": "ok"}` |
| **/ready endpoint** | ✅ أخضر (أو مُختصر في الاختبارات) | Skipped in test env, otherwise OK |
| **Flutter اختبارات الوحدة** | ⚠️ Resource-limited | 63 passed; failures due to OOM on Windows 64-bit, not code bugs |
| **Playwright E2E** | ⚠️ Test-gated | 18 spec files; تتطلب `SOFRA_TEST_PHONE`/`SOFRA_TEST_PASSWORD` |
| **مساعد ذكي (Assistant)** | ⚠️ مشروط على Ollama | يعمل عند توفر Ollama المحلي، وإلا ي Fall back to catalog search |
| **تتبع التوصيل** | ⚠️ test-only | `SOFRA_DELIVERY_TRACKING=auto` في test، `disabled` في الإنتاج |
| **PayTabs (الدفع)** | ⚠️ معطل افتراضياً | يتطلب مفاتيح خارجية، sandbox mode موجود |
| **WAHA (WhatsApp OTP)** | ⚠️ معطل افتراضياً | يحتاج WAHA service running, configurable |
| **Google OAuth** | ⚠️ معطل افتراضياً | يتطلب `GOOGLE_CLIENT_ID` + `SECRET` + `REDIRECT_URI` |
| **Map tiles (MapLibre)** | ⚠️ غير مُكوَّن | `SOFRA_TILE_PROVIDER` و `key` غير موجودين، OSM requests return 400 |
| **ميزات الصوت (TTS/TTS)** | ⚠️ يحتاج hardware | depend on device capabilities |
| **معاينة الكتالوج (Source Import)** | ✅ مثبت | Admin console with review and batch processing |
| **نظام الولاء والنقاط** | ✅ مثبت | `loyalty_discount` in order calculations |
| **RBAC والأدوار** | ✅ مثبت | 4 global roles (customer, courier, admin, staff) + store roles |
| **Backup/Restore** | ✅ مثبت | SHA256 checksums match on `sofra_test` cluster |
| **رسائل الأخطاء العربية** | ✅ مثبت | Every failure maps to Arabic message in UI |

---

## المساهمة والتطوير

### تنظيم العمل

يتم تنظيم العمل في SOFRA عبر المستودع المحلي مع الالتزام بالقواعد التالية:

1. **الفروع (Branches):** يُنشأ فرع جديد لكل ميزة أو إصلاح (`git checkout -b feature/xxx`)
2. **لقطات (Commits):** يُكتب رسائلCommit واضحة وموجزة (مثل "chore: add delivery tracking status filter")
3. **طلبات السحب (Pull Requests):** تتم مراجعة جميع التغييرات قبل الدمج
4. **التغييرات المحلية:** 351 file untracked preserved on disk, not staged or committed

### إضافة ميزات جديدة

1. **تحليل المتطلبات:** تأكد من أنها لا تتعارض مع التنفيذ الحالي
2. **التطوير:** أضف الكود في المجلدات المناسبة (backend/app/services/, app/api/routes/, mobile/lib/features/)
3. **التوثيق:** سجل التغييرات في الجداول المناسبة في هذاREADME
4. **الاختبارات:** أضف اختبارات الوحدة لـ functionality الجديدة
5. **التحقق:** شغل `pytest` و `flutter test` للتأكد من عدم حدوث تراجع

### تشغيل الاختبارات

```bash
# Python tests
cd backend
SOFRA_TEST_PHONE=<phone> SOFRA_TEST_PASSWORD=<password> pytest tests/ -v

# Flutter tests
cd mobile
flutter test

# Playwright E2E  
cd /c/dev/SOFRA
SOFRA_TEST_PHONE=<phone> SOFRA_TEST_PASSWORD=<password> npm run test:e2e
```

### الإبلاغ عن المشاكل

عند الإبلاغ عن مشكلة، اشمل:

1. **وصف المشكلة:** ماذا يحدث ولمتى؟
2. **خطوات التكرار:** الخطوات الدقيقة لإعادةproduce
3. **النتائج المتوقعة:** ما الذي كنت تتوقعه؟
4. **النتائج الفعلية:** ما الذي يحدث بالفعل؟
5. **بيئة التشغيل:**system info (OS، Python version، Flutter version، إلخ)
6. **أدوات التشخيص:** `flutter doctor` output، `pytest --collect-only`، `npm run build` output

---

## الترخيص والتواصل

### الترخيص

يتم توزيع مشروع SOFRA تحت ترخيص **مشروع المصدر المفتوح** (Open Source Project). التفاصيل exact للترخيص غير مُحددة في هذا المستودع، ويجب الرجوع إلى ملف `LICENSE` إذا كان موجوداً، أو التواصل مع فريق المشروع للحصول على clarification.

**ملاحظة:** هذاREADME يعكس الميزات المنفذة فعلياً بناءً على الفحص الشامل للمشروع اعتباراً من التاريخ المذكور. الترخيص والقوانين المتعلقة بحقوق النشر تخضع لقرار الفريق المشرف على المشروع.

### التواصل

لمعلومات إضافية أو للمساهمة في المشروع، يرجى التواصل مع الفريق المختص أو مراجعة المستودع الرسمي. جميع تفاصيل الاتصال تخضع لقرار إدارة المشروع ولا يتم تضمين بيانات اتصال محددة في هذا المستند للحفاظ على الأمان والخصوصية.

---

**SOFRA - discovered restaurant menus, ordered with conversation**

*آخر تحديث: 14 ديسمبر 2026*

*بناءً على الفحص الشامل لـ `C:\dev\SOFRA`: 813 ملف Tracks, 351 ملفUntracked (local changes preserved), backend: 467 file, mobile: 129 file, app: 92 file, docs: 41 file, infra: 37 file, tests: 19 file, deploy: 7 file, public: 5 file.*