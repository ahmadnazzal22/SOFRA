/**
 * Bilingual message catalogue. Arabic is the default; every string has an
 * English counterpart. Keys are dotted and grouped by feature area.
 */

export type Locale = "ar" | "en";

export type Direction = "rtl" | "ltr";

export const LOCALES: Locale[] = ["ar", "en"];

export const DEFAULT_LOCALE: Locale = "ar";

export function directionOf(locale: Locale): Direction {
  return locale === "ar" ? "rtl" : "ltr";
}

type Entry = { ar: string; en: string };

export const MESSAGES = {
  "app.name": { ar: "سُفرة", en: "SOFRA" },
  "app.partner": { ar: "بوابة الشركاء", en: "Partner Portal" },
  "app.tagline": {
    ar: "لوحة إدارة المطعم — الفروع والقوائم والموظفون",
    en: "Restaurant dashboard — branches, menus and staff",
  },

  "nav.overview": { ar: "نظرة عامة", en: "Overview" },
  "nav.branches": { ar: "الفروع", en: "Branches" },
  "nav.menu": { ar: "القوائم", en: "Menus" },
  "nav.orders": { ar: "الطلبات", en: "Orders" },
  "nav.staff": { ar: "الموظفون", en: "Staff" },
  "nav.settings": { ar: "الإعدادات", en: "Settings" },

  "orders.title": { ar: "الطلبات", en: "Orders" },
  "orders.subtitle": {
    ar: "تابع الطلبات الواردة وأدر دورة حياتها مع إسناد المندوب.",
    en: "Track incoming orders, manage their lifecycle and assign couriers.",
  },
  "orders.refresh": { ar: "تحديث", en: "Refresh" },
  "orders.autoRefresh": { ar: "تحديث تلقائي كل 5 ثوانٍ", en: "Auto-refresh every 5s" },
  "orders.updatedAt": { ar: "آخر تحديث", en: "Last updated" },
  "orders.filterActive": { ar: "الطلبات النشطة", en: "Active orders" },
  "orders.filterAll": { ar: "كل الطلبات", en: "All orders" },
  "orders.filterCompleted": { ar: "المكتملة", en: "Completed" },
  "orders.emptyTitle": { ar: "لا توجد طلبات هنا", en: "No orders here" },
  "orders.emptyBody": {
    ar: "ستظهر الطلبات الجديدة هنا تلقائياً.",
    en: "New orders will appear here automatically.",
  },
  "orders.order": { ar: "طلب", en: "Order" },
  "orders.placedAt": { ar: "وقت الطلب", en: "Placed" },
  "orders.branch": { ar: "الفرع", en: "Branch" },
  "orders.customer": { ar: "العميل", en: "Customer" },
  "orders.phone": { ar: "الهاتف", en: "Phone" },
  "orders.address": { ar: "عنوان التوصيل", en: "Delivery address" },
  "orders.note": { ar: "ملاحظة العميل", en: "Customer note" },
  "orders.items": { ar: "الأصناف", en: "Items" },
  "orders.subtotal": { ar: "المجموع الفرعي", en: "Subtotal" },
  "orders.deliveryFee": { ar: "رسوم التوصيل", en: "Delivery fee" },
  "orders.total": { ar: "الإجمالي", en: "Total" },
  "orders.payment": { ar: "الدفع", en: "Payment" },
  "orders.paymentMethod": { ar: "طريقة الدفع", en: "Payment method" },
  "orders.paymentStatus": { ar: "حالة الدفع", en: "Payment status" },
  "orders.testOrder": { ar: "طلب تجريبي", en: "Test order" },
  "orders.details": { ar: "تفاصيل الطلب", en: "Order details" },
  "orders.timeline": { ar: "سجل الطلب", en: "Order history" },
  "orders.accept": { ar: "قبول الطلب", en: "Accept" },
  "orders.reject": { ar: "رفض", en: "Reject" },
  "orders.prepare": { ar: "بدء التحضير", en: "Start preparing" },
  "orders.ready": { ar: "جاهز للتوصيل", en: "Mark ready" },
  "orders.waitingCourier": { ar: "بانتظار مندوب", en: "Waiting for a courier" },
  "orders.courierAssigned": { ar: "تم إسناد المندوب", en: "Courier assigned" },
  "orders.assignCourier": { ar: "إسناد مندوب", en: "Assign courier" },
  "orders.selectCourier": { ar: "اختر مندوباً", en: "Select a courier" },
  "orders.noCouriers": { ar: "لا يوجد مندوبون مسجلون لهذا المطعم.", en: "No couriers are registered for this store." },
  "orders.requestCourier": { ar: "أرسل للمندوبين", en: "Offer to couriers" },
  "orders.requestingCourier": { ar: "جارٍ النشر…", en: "Offering…" },
  "orders.offerPublished": { ar: "معروض على المندوبين", en: "Offered to couriers" },
  "orders.trackCourier": { ar: "تتبع المندوب", en: "Track courier" },
  "delivery.headingToRestaurant": { ar: "في الطريق إلى المطعم", en: "Heading to restaurant" },
  "delivery.pickedUp": { ar: "تم استلام الطلب", en: "Picked up" },
  "delivery.headingToCustomer": { ar: "في الطريق إلى العميل", en: "Heading to customer" },
  "delivery.delivered": { ar: "تم التسليم", en: "Delivered" },
  "delivery.failed": { ar: "تعذر التسليم", en: "Delivery failed" },
  "delivery.cancelled": { ar: "أُلغيت المهمة", en: "Delivery cancelled" },
  "orders.courierPosition": { ar: "موقع المندوب", en: "Courier position" },
  "orders.courierPositionStale": { ar: "الموقع غير محدّث", en: "Position not updated" },
  "orders.courierNotAssigned": { ar: "لم يُسند مندوب بعد", en: "No courier assigned yet" },
  "orders.courierAccuracy": { ar: "دقة الموقع", en: "Position accuracy" },
  "orders.assign": { ar: "إسناد", en: "Assign" },
  "orders.assigning": { ar: "جارٍ الإسناد…", en: "Assigning…" },
  "orders.rejectTitle": { ar: "رفض الطلب", en: "Reject order" },
  "orders.rejectReason": { ar: "سبب الرفض", en: "Reason for rejection" },
  "orders.reasonPlaceholder": { ar: "اكتب سبباً واضحاً للعميل.", en: "Write a clear reason for the customer." },
  "orders.confirmReject": { ar: "تأكيد الرفض", en: "Confirm rejection" },
  "orders.cancelRequest": { ar: "طلب إلغاء من العميل", en: "Customer cancellation request" },
  "orders.approveCancellation": { ar: "قبول الإلغاء", en: "Approve cancellation" },
  "orders.rejectCancellation": { ar: "رفض الإلغاء", en: "Reject cancellation" },
  "orders.actionFailed": { ar: "تعذّر تنفيذ الإجراء. حدّث الصفحة وحاول مجدداً.", en: "Couldn't complete that action. Refresh and try again." },
  "orders.loadFailed": { ar: "تعذّر تحميل الطلبات.", en: "Couldn't load orders." },
  "orders.actor.customer": { ar: "العميل", en: "Customer" },
  "orders.actor.store": { ar: "المطعم", en: "Restaurant" },
  "orders.actor.courier": { ar: "المندوب", en: "Courier" },
  "orders.actor.admin": { ar: "الإدارة", en: "Admin" },
  "orders.actor.system": { ar: "النظام", en: "System" },
  "order.status.pending": { ar: "بانتظار القبول", en: "Pending" },
  "order.status.accepted": { ar: "مقبول", en: "Accepted" },
  "order.status.preparing": { ar: "قيد التحضير", en: "Preparing" },
  "order.status.ready": { ar: "جاهز", en: "Ready" },
  "order.status.out_for_delivery": { ar: "في الطريق", en: "Out for delivery" },
  "order.status.delivered": { ar: "تم التسليم", en: "Delivered" },
  "order.status.rejected": { ar: "مرفوض", en: "Rejected" },
  "order.status.cancelled": { ar: "ملغى", en: "Cancelled" },
  "order.payment.cash_on_delivery": { ar: "الدفع عند التسليم", en: "Cash on delivery" },
  "order.payment.card": { ar: "بطاقة", en: "Card" },
  "order.paymentStatus.pending": { ar: "بانتظار الدفع", en: "Awaiting payment" },
  "order.paymentStatus.paid": { ar: "مدفوع", en: "Paid" },
  "order.paymentStatus.failed": { ar: "فشل الدفع", en: "Payment failed" },
  "order.paymentStatus.refunded": { ar: "مسترد", en: "Refunded" },
  "order.paymentStatus.cancelled": { ar: "ملغى", en: "Cancelled" },
  "nav.signOut": { ar: "تسجيل الخروج", en: "Sign out" },
  "nav.openNav": { ar: "فتح القائمة", en: "Open navigation" },
  "nav.closeNav": { ar: "إغلاق القائمة", en: "Close navigation" },
  "nav.skipToContent": { ar: "تخطَّ إلى المحتوى", en: "Skip to content" },

  "topbar.store": { ar: "المطعم", en: "Restaurant" },
  "topbar.selectStore": { ar: "اختر مطعماً", en: "Select a restaurant" },
  "topbar.language": { ar: "اللغة", en: "Language" },
  "topbar.arabic": { ar: "العربية", en: "Arabic" },
  "topbar.english": { ar: "English", en: "English" },

  "auth.title": { ar: "تسجيل الدخول", en: "Sign in" },
  "auth.subtitle": {
    ar: "أدخل بيانات حسابك للوصول إلى لوحة إدارة مطعمك.",
    en: "Enter your account details to reach your restaurant dashboard.",
  },
  "auth.phone": { ar: "رقم الهاتف", en: "Phone number" },
  "auth.phonePlaceholder": { ar: "+9627XXXXXXXX", en: "+9627XXXXXXXX" },
  "auth.password": { ar: "كلمة المرور", en: "Password" },
  "auth.signIn": { ar: "دخول", en: "Sign in" },
  "auth.signingIn": { ar: "جارٍ الدخول…", en: "Signing in…" },
  "auth.required": {
    ar: "أدخل رقم الهاتف وكلمة المرور.",
    en: "Enter your phone number and password.",
  },
  "auth.heroTitle": {
    ar: "أدر مطعمك من مكان واحد",
    en: "Run your restaurant from one place",
  },
  "auth.heroBody": {
    ar: "أضف فروعك، نظّم قوائمك وأسعار كل فرع، وأدر بيانات فريقك — بواجهة عربية أولاً.",
    en: "Add branches, organise menus and per-branch prices, and manage your team — Arabic-first.",
  },
  "auth.heroPoint1": { ar: "فروع متعددة لمطعم واحد", en: "Many branches, one restaurant" },
  "auth.heroPoint2": { ar: "قوائم وأسعار لكل فرع", en: "Per-branch menus and prices" },
  "auth.heroPoint3": { ar: "صلاحيات دقيقة لكل دور", en: "Fine-grained role permissions" },
  "auth.notPartnerTitle": {
    ar: "لا يوجد مطعم مرتبط بحسابك",
    en: "No restaurant is linked to your account",
  },
  "auth.notPartnerBody": {
    ar: "حسابك صالح لكنه غير مرتبط بأي مطعم. تواصل مع فريق سُفرة لإضافتك إلى مطعمك.",
    en: "Your account is valid but is not linked to a restaurant. Contact SOFRA to be added to your restaurant.",
  },
  "auth.sessionExpired": {
    ar: "انتهت صلاحية الجلسة. سجّل الدخول من جديد.",
    en: "Your session has expired. Sign in again.",
  },

  "common.loading": { ar: "جارٍ التحميل…", en: "Loading…" },
  "common.retry": { ar: "إعادة المحاولة", en: "Try again" },
  "common.save": { ar: "حفظ", en: "Save" },
  "common.saving": { ar: "جارٍ الحفظ…", en: "Saving…" },
  "common.saved": { ar: "تم الحفظ", en: "Saved" },
  "common.cancel": { ar: "إلغاء", en: "Cancel" },
  "common.close": { ar: "إغلاق", en: "Close" },
  "common.create": { ar: "إضافة", en: "Add" },
  "common.creating": { ar: "جارٍ الإضافة…", en: "Adding…" },
  "common.edit": { ar: "تعديل", en: "Edit" },
  "common.optional": { ar: "اختياري", en: "Optional" },
  "common.required": { ar: "مطلوب", en: "Required" },
  "common.none": { ar: "لا شيء", en: "None" },
  "common.active": { ar: "نشِط", en: "Active" },
  "common.inactive": { ar: "غير نشِط", en: "Inactive" },
  "common.yes": { ar: "نعم", en: "Yes" },
  "common.no": { ar: "لا", en: "No" },
  "common.actions": { ar: "إجراءات", en: "Actions" },
  "common.back": { ar: "رجوع", en: "Back" },
  "common.view": { ar: "عرض", en: "View" },
  "common.unknown": { ar: "غير معروف", en: "Unknown" },

  "error.network": {
    ar: "تعذّر الاتصال بالخدمة. تحقّق من اتصالك وجرّب مرة أخرى.",
    en: "Couldn't reach the service. Check your connection and try again.",
  },
  "error.unauthorized": {
    ar: "يلزم تسجيل الدخول للمتابعة.",
    en: "Sign in to continue.",
  },
  "error.forbidden": {
    ar: "لا تملك صلاحية لهذا الإجراء.",
    en: "You don't have permission for this action.",
  },
  "error.notFound": {
    ar: "لم نعثر على العنصر المطلوب.",
    en: "We couldn't find what you asked for.",
  },
  "error.conflict": {
    ar: "هذا السجل موجود مسبقاً.",
    en: "That record already exists.",
  },
  "error.validation": {
    ar: "تحقّق من الحقول المُعلَّمة ثم أعد المحاولة.",
    en: "Check the highlighted fields and try again.",
  },
  "error.server": {
    ar: "حدث خطأ في الخدمة. جرّب مرة أخرى بعد قليل.",
    en: "Something went wrong on the service. Try again shortly.",
  },
  "error.generic": {
    ar: "لم تكتمل العملية. حاول مرة أخرى.",
    en: "The request didn't complete. Try again.",
  },

  "state.errorTitle": { ar: "تعذّر تحميل البيانات", en: "Couldn't load the data" },
  "state.errorBody": {
    ar: "حدث خطأ أثناء جلب المعلومات. يمكنك إعادة المحاولة.",
    en: "Something went wrong while fetching. You can try again.",
  },
  "state.deniedTitle": { ar: "صلاحية غير كافية", en: "Insufficient permission" },
  "state.deniedBody": {
    ar: "دورك الحالي في هذا المطعم لا يسمح بالوصول إلى هذا القسم.",
    en: "Your current role in this restaurant doesn't allow access to this section.",
  },
  "state.notFoundTitle": { ar: "غير موجود", en: "Not found" },
  "state.notFoundBody": {
    ar: "العنصر المطلوب غير متاح أو لا تملك صلاحية الوصول إليه.",
    en: "The item is unavailable or you don't have access to it.",
  },

  "overview.title": { ar: "نظرة عامة", en: "Overview" },
  "overview.subtitle": {
    ar: "ملخّص مطعمك وصلاحياتك الحالية.",
    en: "A summary of your restaurant and your current permissions.",
  },
  "overview.statBranches": { ar: "الفروع", en: "Branches" },
  "overview.statRole": { ar: "دورك", en: "Your role" },
  "overview.statStatus": { ar: "حالة المطعم", en: "Restaurant status" },
  "overview.statPermissions": { ar: "الصلاحيات", en: "Permissions" },
  "overview.quickTitle": { ar: "إجراءات سريعة", en: "Quick actions" },
  "overview.quickBranches": { ar: "إدارة الفروع", en: "Manage branches" },
  "overview.quickBranchesBody": {
    ar: "أضف فرعاً أو عدّل بيانات الفروع الحالية.",
    en: "Add a branch or edit existing branch details.",
  },
  "overview.quickMenu": { ar: "إدارة القوائم", en: "Manage menus" },
  "overview.quickMenuBody": {
    ar: "أنشئ قوائم وأصنافاً وحدّد أسعار كل فرع.",
    en: "Create menus and items, and set per-branch prices.",
  },
  "overview.quickStaff": { ar: "دليل الموظفين", en: "Staff directory" },
  "overview.quickStaffBody": {
    ar: "اطّلع على أعضاء فريق مطعمك وأدوارهم.",
    en: "See your restaurant's team members and their roles.",
  },
  "overview.branchList": { ar: "فروع المطعم", en: "Restaurant branches" },
  "overview.viewBranch": { ar: "فتح الفرع", en: "Open branch" },
  "overview.noBranches": {
    ar: "لا توجد فروع بعد. أضف أول فرع للبدء.",
    en: "No branches yet. Add your first branch to get started.",
  },
  "overview.ordersTitle": { ar: "الطلبات", en: "Orders" },
  "overview.ordersBody": {
    ar: "استقبل الطلبات وتابع تحضيرها وأسند التوصيل للمندوبين.",
    en: "Receive orders, follow preparation and assign delivery couriers.",
  },
  "overview.reportsTitle": { ar: "التقارير غير متاحة بعد", en: "Reports aren't available yet" },
  "overview.reportsBody": {
    ar: "تعتمد التقارير على بيانات الطلبات، وسوف تُتاح بعد اعتماد واجهة الطلبات.",
    en: "Reports depend on order data and will be available once the orders API is approved.",
  },

  "store.select": { ar: "اختر مطعماً", en: "Select a restaurant" },
  "store.switch": { ar: "تبديل المطعم", en: "Switch restaurant" },
  "store.active": { ar: "نشِط", en: "Active" },
  "store.inactive": { ar: "موقوف", en: "Inactive" },
  "store.branchCount": { ar: "عدد الفروع", en: "Branches" },
  "store.role": { ar: "الدور", en: "Role" },
  "store.noStoresTitle": { ar: "لا توجد مطاعم", en: "No restaurants" },
  "store.noStoresBody": {
    ar: "حسابك غير مرتبط بأي مطعم حتى الآن.",
    en: "Your account isn't linked to a restaurant yet.",
  },

  "branches.title": { ar: "الفروع", en: "Branches" },
  "branches.subtitle": {
    ar: "فروع مطعمك وبياناتها الأساسية.",
    en: "Your restaurant's branches and their core details.",
  },
  "branches.add": { ar: "إضافة فرع", en: "Add branch" },
  "branches.emptyTitle": { ar: "لا توجد فروع", en: "No branches yet" },
  "branches.emptyBody": {
    ar: "أضف فرعاً لبدء إدارة القوائم والمواعيد.",
    en: "Add a branch to start managing menus and hours.",
  },
  "branches.colName": { ar: "الفرع", en: "Branch" },
  "branches.colArea": { ar: "المنطقة", en: "Area" },
  "branches.colReview": { ar: "المراجعة", en: "Review" },
  "branches.colStatus": { ar: "الحالة", en: "Status" },
  "branches.createTitle": { ar: "إضافة فرع جديد", en: "Add a new branch" },
  "branches.fieldName": { ar: "اسم الفرع", en: "Branch name" },
  "branches.fieldBrand": { ar: "العلامة التجارية", en: "Brand" },
  "branches.fieldTimezone": { ar: "المنطقة الزمنية", en: "Timezone" },
  "branches.fieldAddress": { ar: "العنوان", en: "Address" },
  "branches.fieldLat": { ar: "خط العرض", en: "Latitude" },
  "branches.fieldLng": { ar: "خط الطول", en: "Longitude" },
  "branches.createSubmit": { ar: "إضافة الفرع", en: "Add branch" },
  "branches.createSuccess": { ar: "تمت إضافة الفرع.", en: "Branch added." },
  "branches.noBrands": {
    ar: "لا توجد علامة تجارية متاحة. تُدار العلامات من فريق سُفرة.",
    en: "No brand is available. Brands are managed by SOFRA.",
  },
  "branches.brandNote": {
    ar: "تُدار العلامات التجارية من فريق سُفرة؛ اختر علامة موجودة لفرعك.",
    en: "Brands are managed by SOFRA; pick an existing brand for your branch.",
  },
  "branches.locationPair": {
    ar: "أدخل خط العرض وخط الطول معاً أو اتركهما فارغين.",
    en: "Provide both latitude and longitude, or leave both empty.",
  },

  "review.approved": { ar: "معتمد", en: "Approved" },
  "review.pending": { ar: "قيد المراجعة", en: "Pending review" },
  "review.rejected": { ar: "مرفوض", en: "Rejected" },
  "review.draft": { ar: "مسودة", en: "Draft" },
  "review.unknown": { ar: "غير محدّد", en: "Unspecified" },

  "branch.tabProfile": { ar: "الملف", en: "Profile" },
  "branch.tabLocation": { ar: "الموقع", en: "Location" },
  "branch.tabHours": { ar: "ساعات العمل", en: "Opening hours" },
  "branch.tabSettings": { ar: "الإعدادات", en: "Settings" },
  "branch.profileTitle": { ar: "بيانات الفرع", en: "Branch details" },
  "branch.profileSaved": { ar: "تم تحديث بيانات الفرع.", en: "Branch details updated." },
  "branch.locationTitle": { ar: "موقع الفرع", en: "Branch location" },
  "branch.locationSaved": { ar: "تم تحديث الموقع.", en: "Location updated." },
  "branch.locationCurrent": { ar: "الإحداثيات الحالية", en: "Current coordinates" },
  "branch.locationNone": {
    ar: "لم يُحدَّد موقع بعد.",
    en: "No location has been set yet.",
  },
  "branch.locationHint": {
    ar: "أدخل الإحداثيات العشرية (مثال: 31.9539 و 35.9106).",
    en: "Enter decimal coordinates (e.g. 31.9539 and 35.9106).",
  },
  "branch.hoursTitle": { ar: "ساعات العمل", en: "Opening hours" },
  "branch.hoursEmpty": {
    ar: "لا توجد ساعات عمل مسجّلة لهذا الفرع.",
    en: "No opening hours recorded for this branch.",
  },
  "branch.hoursAdd": { ar: "إضافة فترة", en: "Add interval" },
  "branch.hoursAddSuccess": { ar: "تمت إضافة الفترة.", en: "Interval added." },
  "branch.hoursUpdateSuccess": { ar: "تم تحديث الفترة.", en: "Interval updated." },
  "branch.hoursInvalid": {
    ar: "يجب أن يختلف وقت الفتح عن وقت الإغلاق.",
    en: "Opening and closing times must differ.",
  },
  "branch.hoursColDay": { ar: "اليوم", en: "Day" },
  "branch.hoursColOpens": { ar: "الفتح", en: "Opens" },
  "branch.hoursColCloses": { ar: "الإغلاق", en: "Closes" },
  "branch.settingsTitle": { ar: "إعدادات الفرع", en: "Branch settings" },
  "branch.settingsTimezone": { ar: "المنطقة الزمنية", en: "Timezone" },
  "branch.settingsSaved": { ar: "تم تحديث الإعدادات.", en: "Settings updated." },
  "branch.settingsHint": {
    ar: "تُستخدم المنطقة الزمنية لتفسير ساعات العمل.",
    en: "The timezone is used to interpret opening hours.",
  },
  "branch.notFoundTitle": { ar: "الفرع غير موجود", en: "Branch not found" },
  "branch.notFoundBody": {
    ar: "قد يكون الفرع محذوفاً أو لا تملك صلاحية الوصول إليه.",
    en: "The branch may be removed or you don't have access to it.",
  },
  "branch.profileSubtitle": {
    ar: "الاسم والعنوان الظاهر للعملاء.",
    en: "The name and address shown to customers.",
  },
  "branch.locationSubtitle": {
    ar: "الإحداثيات المستخدمة للخريطة والتوصيل.",
    en: "The coordinates used for the map and delivery.",
  },
  "branch.hoursSubtitle": {
    ar: "الفترات التي يستقبل فيها الفرع الطلبات.",
    en: "The intervals during which the branch accepts orders.",
  },
  "branch.settingsSubtitle": {
    ar: "المنطقة الزمنية المستخدمة لتفسير ساعات العمل.",
    en: "The timezone used to interpret opening hours.",
  },
  "branch.reviewLabel": { ar: "حالة المراجعة", en: "Review status" },
  "branch.hoursToggle": { ar: "تفعيل الفترة", en: "Enable interval" },
  "branch.readOnlyNote": {
    ar: "يمكنك الاطّلاع على البيانات، لكن دورك الحالي لا يسمح بتعديل هذا القسم.",
    en: "You can view this data, but your current role can't edit this section.",
  },

  "menu.title": { ar: "القوائم", en: "Menus" },
  "menu.subtitle": {
    ar: "قوائم الفرع المختار وأصنافها وأسعارها.",
    en: "The selected branch's menus, items and prices.",
  },
  "menu.selectBranch": { ar: "الفرع", en: "Branch" },
  "menu.noBranch": {
    ar: "اختر فرعاً لعرض قوائمه.",
    en: "Select a branch to view its menus.",
  },
  "menu.emptyTitle": { ar: "لا توجد قوائم", en: "No menus yet" },
  "menu.emptyBody": {
    ar: "أضف أول قائمة لهذا الفرع.",
    en: "Add this branch's first menu.",
  },
  "menu.add": { ar: "إضافة قائمة", en: "Add menu" },
  "menu.createTitle": { ar: "قائمة جديدة", en: "New menu" },
  "menu.fieldName": { ar: "اسم القائمة", en: "Menu name" },
  "menu.fieldDescription": { ar: "الوصف", en: "Description" },
  "menu.fieldSort": { ar: "الترتيب", en: "Sort order" },
  "menu.createSuccess": { ar: "تمت إضافة القائمة.", en: "Menu added." },
  "menu.updateSuccess": { ar: "تم تحديث القائمة.", en: "Menu updated." },
  "menu.hidden": { ar: "مخفية", en: "Hidden" },
  "menu.imported": { ar: "من استيراد", en: "Imported" },
  "menu.importedHint": {
    ar: "أُضيف هذا الصنف من بيانات مستوردة، ويمكنك تعديله بحرية.",
    en: "This item came from imported data; you can edit it freely.",
  },
  "menu.editedManually": { ar: "معدّل", en: "Edited" },
  "menu.editedManuallyHint": {
    ar: "عُدّل يدوياً، ولن تستبدله أي عملية استيراد لاحقة.",
    en: "Edited by hand; later imports will not overwrite it.",
  },
  "menu.visible": { ar: "ظاهرة", en: "Visible" },
  "menu.categoriesEmpty": {
    ar: "لا توجد أقسام في هذه القائمة.",
    en: "This menu has no categories yet.",
  },
  "menu.addCategory": { ar: "إضافة قسم", en: "Add category" },
  "menu.categoryTitle": { ar: "قسم جديد", en: "New category" },
  "menu.categoryName": { ar: "اسم القسم", en: "Category name" },
  "menu.categorySuccess": { ar: "تمت إضافة القسم.", en: "Category added." },
  "menu.categoryUpdateSuccess": { ar: "تم تحديث القسم.", en: "Category updated." },
  "menu.itemsEmpty": { ar: "لا توجد أصناف في هذا القسم.", en: "No items in this category." },
  "menu.addItem": { ar: "إضافة صنف", en: "Add item" },
  "menu.itemTitle": { ar: "صنف جديد", en: "New item" },
  "menu.itemName": { ar: "اسم الصنف", en: "Item name" },
  "menu.itemDescription": { ar: "الوصف", en: "Description" },
  "menu.itemImage": { ar: "رابط الصورة", en: "Image URL" },
  "menu.itemSuccess": { ar: "تمت إضافة الصنف.", en: "Item added." },
  "menu.itemUpdateSuccess": { ar: "تم تحديث الصنف.", en: "Item updated." },
  "menu.priceTitle": { ar: "سعر الفرع", en: "Branch price" },
  "menu.price": { ar: "السعر", en: "Price" },
  "menu.currency": { ar: "العملة", en: "Currency" },
  "menu.available": { ar: "متاح", en: "Available" },
  "menu.unavailable": { ar: "غير متاح", en: "Unavailable" },
  "menu.noPrice": { ar: "لم يُحدَّد سعر", en: "No price set" },
  "menu.priceSuccess": { ar: "تم تحديث السعر.", en: "Price updated." },
  "menu.priceInvalid": {
    ar: "أدخل سعراً أكبر من صفر بثلاث خانات عشرية كحد أقصى.",
    en: "Enter a price greater than zero, up to three decimals.",
  },
  "menu.branchMenu": { ar: "قوائم الفرع", en: "Branch menus" },
  "menu.catalogTitle": { ar: "أصناف القائمة", en: "Menu items" },
  "menu.selectMenu": { ar: "اختر قائمة", en: "Select a menu" },
  "menu.selectMenuHint": {
    ar: "اختر قائمة من القائمة الجانبية لعرض أقسامها وأصنافها وأسعار الفرع.",
    en: "Select a menu on the side to view its categories, items and branch prices.",
  },
  "menu.setPrice": { ar: "تحديد السعر", en: "Set price" },
  "menu.itemCount": { ar: "{count} صنف", en: "{count} items" },
  "menu.categoryCount": { ar: "{count} قسم", en: "{count} categories" },
  "menu.show": { ar: "إظهار", en: "Show" },
  "menu.hide": { ar: "إخفاء", en: "Hide" },

  "staff.title": { ar: "الموظفون", en: "Staff" },
  "staff.subtitle": {
    ar: "أعضاء فريق مطعمك وأدوارهم.",
    en: "Your restaurant's team members and their roles.",
  },
  "staff.emptyTitle": { ar: "لا يوجد موظفون", en: "No staff yet" },
  "staff.emptyBody": {
    ar: "لم يُضَف أي عضو إلى هذا المطعم بعد.",
    en: "No member has been added to this restaurant yet.",
  },
  "staff.colMember": { ar: "العضو", en: "Member" },
  "staff.colRole": { ar: "الدور", en: "Role" },
  "staff.colStatus": { ar: "الحالة", en: "Status" },
  "staff.colJoined": { ar: "تاريخ الإضافة", en: "Added" },
  "staff.readOnly": {
    ar: "هذا الدليل للاطّلاع فقط. تُدار الدعوات من فريق سُفرة.",
    en: "This directory is read-only. Invitations are managed by SOFRA.",
  },
  "staff.inviteBlockedTitle": {
    ar: "دعوة الموظفين غير متاحة",
    en: "Staff invitations aren't available",
  },
  "staff.inviteBlockedBody": {
    ar: "لا تملك صلاحية إدارة العضويات؛ يتولّى فريق سُفرة دعوة الموظفين وإسناد أدوارهم.",
    en: "You don't have the membership-management permission; SOFRA invites staff and assigns their roles.",
  },
  "memberStatus.active": { ar: "نشِط", en: "Active" },
  "memberStatus.suspended": { ar: "موقوف مؤقتاً", en: "Suspended" },
  "memberStatus.revoked": { ar: "ملغى", en: "Revoked" },

  "settings.title": { ar: "الإعدادات", en: "Settings" },
  "settings.subtitle": {
    ar: "صلاحياتك، حسابك، وتفضيلات العرض.",
    en: "Your permissions, account and display preferences.",
  },
  "settings.permissionsTitle": { ar: "صلاحياتك في هذا المطعم", en: "Your permissions in this restaurant" },
  "settings.permissionsBody": {
    ar: "تُحدَّد الصلاحيات لكل مطعم حسب دورك.",
    en: "Permissions are granted per restaurant according to your role.",
  },
  "settings.noPermissions": {
    ar: "لا توجد صلاحيات إضافية لدورك.",
    en: "Your role has no additional permissions.",
  },
  "settings.accountTitle": { ar: "الحساب", en: "Account" },
  "settings.accountPhone": { ar: "رقم الهاتف", en: "Phone number" },
  "settings.accountStatus": { ar: "حالة الحساب", en: "Account status" },
  "settings.accountRole": { ar: "الدور العام", en: "Global role" },
  "settings.languageTitle": { ar: "اللغة والاتجاه", en: "Language & direction" },
  "settings.languageBody": {
    ar: "الواجهة تدعم العربية (من اليمين إلى اليسار) والإنجليزية.",
    en: "The interface supports Arabic (right-to-left) and English.",
  },
  "settings.restaurantTitle": { ar: "المطعم", en: "Restaurant" },
  "settings.ordersTitle": { ar: "الطلبات", en: "Orders" },
  "settings.ordersBody": {
    ar: "إدارة الطلبات وإسناد المندوبين متاحة من صفحة الطلبات.",
    en: "Order management and courier assignment are available on the Orders page.",
  },
  "settings.reportsTitle": { ar: "التقارير", en: "Reports" },
  "settings.reportsBody": {
    ar: "غير متاحة: تعتمد على بيانات الطلبات.",
    en: "Unavailable: depends on order data.",
  },
  "settings.permissionCount": { ar: "{count} صلاحية", en: "{count} permissions" },

  "perm.orders.read": { ar: "عرض الطلبات", en: "View orders" },
  "perm.orders.manage": { ar: "إدارة الطلبات", en: "Manage orders" },
  "perm.menu.read": { ar: "عرض القوائم", en: "View menus" },
  "perm.menu.manage": { ar: "إدارة القوائم", en: "Manage menus" },
  "perm.store.profile.read": { ar: "عرض بيانات المطعم", en: "View store profile" },
  "perm.store.profile.manage": { ar: "تعديل بيانات المطعم", en: "Manage store profile" },
  "perm.staff.read": { ar: "عرض الموظفين", en: "View staff" },
  "perm.reports.read": { ar: "عرض التقارير", en: "View reports" },
  "perm.store.settings.manage": { ar: "إدارة إعدادات المطعم", en: "Manage store settings" },
  "perm.memberships.manage": { ar: "إدارة العضويات (سُفرة فقط)", en: "Manage memberships (SOFRA only)" },
} as const satisfies Record<string, Entry>;

export type MessageKey = keyof typeof MESSAGES;

export function translate(
  locale: Locale,
  key: MessageKey,
  params?: Record<string, string | number>,
): string {
  let value: string = MESSAGES[key][locale];
  if (params) {
    for (const [name, replacement] of Object.entries(params)) {
      value = value.replaceAll(`{${name}}`, String(replacement));
    }
  }
  return value;
}
