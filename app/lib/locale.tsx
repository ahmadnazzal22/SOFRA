"use client";

import { useCallback, useEffect, useSyncExternalStore } from "react";

export type Locale = "ar" | "en";

const KEY = "sofra.locale";
const listeners = new Set<() => void>();
const LOCALE_CHANGE = "sofra-locale-change";

function read(): Locale {
  try {
    const stored = window.localStorage.getItem(KEY);
    if (stored === "en" || stored === "ar") return stored;
  } catch {
    /* storage unavailable */
  }
  return "ar";
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function applyDocument(locale: Locale) {
  const root = document.documentElement;
  root.lang = locale;
  root.dir = locale === "ar" ? "rtl" : "ltr";
}

function notify(locale: Locale) {
  applyDocument(locale);
  listeners.forEach((listener) => listener());
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(LOCALE_CHANGE, { detail: { locale } }));
  }
}

/** Current locale outside React (error translation in the fetch client). */
export function currentLocale(): Locale {
  return read();
}

export function setLocale(locale: Locale) {
  try {
    window.localStorage.setItem(KEY, locale);
  } catch {
    // Language preference just won't persist.
  }
  notify(locale);
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (event) => {
    if (event.key === KEY) {
      const stored = event.newValue === "en" ? "en" : "ar";
      notify(stored);
    }
  });
  window.addEventListener(LOCALE_CHANGE, (event) => {
    const locale = (event as CustomEvent<{ locale: Locale }>).detail.locale;
    applyDocument(locale);
  });
}

const AR = {
  "brand.home": "سُفرة — الصفحة الرئيسية",
  "skip.content": "تخطَّ إلى المحتوى",
  "lang.switch": "English",
  "lang.switchLabel": "تغيير اللغة إلى الإنجليزية",

  "nav.location": "حدّد موقعك",
  "nav.cart": "السلة",
  "nav.cartCount": "{n} في السلة",
  "nav.account": "الحساب",
  "nav.logout": "تسجيل الخروج",
  "nav.unverified": "جلسة غير مؤكدة",
  "page.title": "سُفرة — محادثة الطلب",
  "nav.locationAria": "موقع التوصيل: {label}",
  "nav.cartAria": "السلة، {n} صنف",

  "rail.cartTitle": "سلتك الآن",
  "rail.empty": "فاضية. أضف صنفاً من نتائج المحادثة ويظهر هنا.",
  "rail.estimated": "تقديري",
  "rail.calc": "حساب الإجمالي",
  "rail.howTitle": "كيف يعمل",
  "rail.howBody":
    "البحث يجري في قوائم الفروع المنشورة، والأسعار والتوفّر تُقرأ منها لحظياً. حساب التوصيل والتأكيد يتمان على الخادم.",
  "rail.howFine":
    "الردود التوليدية غير مفعّلة في هذه البيئة؛ كل نتيجة هنا من بيانات حقيقية، ولا نعرض ردوداً مصطنعة.",

  "thread.aria": "محادثة سُفرة",
  "thread.thinking": "جارٍ البحث",
  "composer.label": "اكتب طلبك",
  "composer.placeholder": "مثال: بدي شي دافي لشخصين بأقل من 5",
  "voice.listen": "اسمع هذا الرد",
  "voice.stop": "إيقاف الرد الصوتي",
  "voice.autoOn": "تشغيل الرد الصوتي التلقائي",
  "voice.autoOff": "إيقاف الرد الصوتي التلقائي",
  "voice.record": "بدء الإدخال الصوتي",
  "voice.stopRecord": "إيقاف التسجيل",
  "voice.cancel": "إلغاء",
  "voice.listening": "أستمع إليك…",
  "voice.outputError": "ما قدر الصوت يشتغل. جرّب مرة ثانية أو اقرأ النص.",
  "composer.send": "إرسال",
  "composer.hint": "سُفرة تبحث في قوائم الفروع المنشورة · الأسعار نهائية على الخادم وقت التأكيد",

  "dish.add": "أضف",
  "dish.added": "تمت الإضافة",
  "dish.blocked": "سلتك من فرع آخر — أفرغها أولاً.",

  "branch.open": "مفتوح",
  "branch.closed": "مغلق",
  "branch.unknown": "غير متاح",
  "branch.addressUnknown": "العنوان غير منشور",
  "branch.delivery": "توصيل {price}",
  "branch.showMenu": "اعرض القائمة",

  "menu.test": "بيانات اختبار",
  "menu.tabs": "أقسام القائمة",
  "menu.switch": "قوائم الفرع",
  "menu.unavailable": "غير متاح",
  "menu.added": "أُضيف {name}",
  "menu.blocked": "سلتك من فرع آخر",
  "menu.note": "الأسعار والتوفّر من قائمة الفرع المنشورة، وتُعاد قراءتها وقت الحساب.",

  "cart.empty": "سلتك فاضية حالياً.",
  "cart.clear": "إفراغ",
  "cart.unit": "{price} للوحدة",
  "cart.total": "المجموع التقديري ({n})",
  "cart.checkout": "احسب الإجمالي وأكمل",
  "cart.fine": "رسوم التوصيل تُحسب على الخادم قبل التأكيد. لا يوجد دفع إلكتروني.",
  "cart.inc": "زيادة {name}",
  "cart.dec": "تقليل {name}",
  "cart.remove": "حذف {name}",

  "quote.subtotal": "المجموع الفرعي",
  "quote.delivery": "رسوم التوصيل",
  "quote.total": "الإجمالي",
  "quote.discount": "الخصم",
  "quote.promotionDiscount": "خصم العروض",
  "quote.deliveryDiscount": "خصم التوصيل",
  "quote.loyaltyDiscount": "خصم نقاط الولاء",
  "quote.discountTotal": "إجمالي الخصم",
  "quote.promotions": "العروض المطبّقة",
  "quote.distance": "مسافة التوصيل {km} كم",
  "quote.zone": "منطقة {zone}",
  "quote.freeDelivery": "توصيل مجاني مؤهّل لهذا الطلب",
  "quote.fuel": "يشمل تعديل وقود بمقدار {amount}",
  "quote.minFee": "الحد الأدنى لرسوم التوصيل {fee}",
  "quote.pointsBalance": "رصيدك {points} نقطة — يمكنك استبدال حتى {max} نقطة مع هذا الطلب.",
  "quote.test": "طلب تجريبي على بيانات اختبار — بلا دفع حقيقي.",
  "quote.confirm": "أكّد الطلب",
  "quote.confirming": "جارٍ التأكيد…",

  "order.cancelRequested": "طلب إلغاء {status}",
  "order.timeline": "سجل الطلب",
  "order.eventActor": "{actor} · {id}",
  "order.awaitingDecision": "طلب الإلغاء بانتظار قرار المطعم.",
  "order.cancelNow": "إلغاء الطلب",
  "order.cancelReasonDefault": "ألغى العميل الطلب قبل قبول المطعم.",
  "order.cancel": "أطلب إلغاء",
  "order.reason": "سبب الإلغاء",
  "order.reasonPlaceholder": "مثال: تغيّرت خطتي",
  "order.sendCancel": "أرسل طلب الإلغاء",
  "order.sending": "جارٍ الإرسال…",
  "order.undo": "تراجع",

  "sheet.title": "موقع التوصيل",
  "sheet.body":
    "نستخدم موقعك لحساب الأقرب ورسوم التوصيل على الخادم. لا يُخزَّن عندنا أكثر من الإحداثيات التي توافق عليها.",
  "sheet.use": "استخدم موقعي الحالي",
  "sheet.close": "إغلاق",
  "sheet.remove": "إزالة الموقع المحفوظ",
  "sheet.denied":
    "ما قدرنا نقرأ موقعك. اسمح للمتصفح بالوصول إلى الموقع من إعدادات الموقع ثم جرّب مرة ثانية.",

  "auth.pitchTitle1": "اطلب بالكلام.",
  "auth.pitchTitle2": "الأسعار من الفرع.",
  "auth.pitchBody":
    "سُفرة ليست متجراً تقلّب صفحاته. تكتب وش تشتهي، فتظهر لك أطباق الفروع المنشورة بأسعارها الحقيقية وتوفّرها، وتبني طلبك وتتابعه في نفس المحادثة.",
  "auth.point1": "أسعار وتوفّر تُقرأ من قائمة الفرع، لا تقديرات.",
  "auth.point2": "رسوم التوصيل والإجمالي يحسبها الخادم قبل التأكيد.",
  "auth.point3": "عربي أولاً، بترتيب RTL كامل من أول شاشة.",
  "auth.finePitch": "الفروع الحالية بيانات اختبارية موسومة، والدفع الإلكتروني غير مفعّل.",
  "auth.loginTitle": "تسجيل الدخول",
  "auth.loginSub": "أدخل رقم هاتفك وكلمة المرور للمتابعة إلى المحادثة.",
  "auth.registerTitle": "إنشاء حساب",
  "auth.registerSub": "رقم هاتف أردني وكلمة مرور من 12 حرفاً على الأقل.",
  "auth.verifyTitle": "تأكيد رقم الهاتف",
  "auth.verifySub": "أدخل الرمز المكوّن من 6 أرقام الذي وصلك للتو.",
  "auth.mfaTitle": "التحقق بخطوتين",
  "auth.mfaSub": "أدخل الرمز من تطبيق المصادقة لإكمال الدخول.",
  "auth.phone": "رقم الهاتف",
  "auth.password": "كلمة المرور",
  "auth.code": "رمز التحقق",
  "auth.login": "دخول إلى سُفرة",
  "auth.register": "إنشاء الحساب",
  "auth.confirm": "تأكيد",
  "auth.toRegister": "ما عندك حساب؟ أنشئ واحداً",
  "auth.toLogin": "عندك حساب؟ سجّل الدخول",
  "auth.resend": "إعادة إرسال الرمز",
  "auth.backToLogin": "رجوع لتسجيل الدخول",
  "auth.registered": "إذا كان التسجيل متاحاً، أرسلنا رمز تحقق من 6 أرقام إلى هاتفك.",
  "auth.resent": "أعدنا إرسال الرمز إن كان الحساب بحاجة تحقق.",
  "auth.mfaNotice": "أدخل رمز التحقق الثنائي من تطبيق المصادقة.",
  "auth.mfaCountdown": "ينتهي الرمز خلال {seconds} ثانية",
  "auth.mfaExpired": "انتهت صلاحية رمز التحقق. سجّل الدخول من جديد للحصول على رمز جديد.",
  "auth.fine":
    "الجلسة محمية بكوكيز HttpOnly، والوصول إلى المحادثة والكتالوج والطلبات يتطلب تسجيل الدخول.",
  "auth.missing": "رقم الهاتف وكلمة المرور مطلوبان.",
  "auth.codeInvalid": "أدخل الرمز المكوّن من 6 أرقام.",
  "auth.busy": "جارٍ التحقق…",
  "auth.google": "المتابعة باستخدام Google",
  "auth.googleCompleteTitle": "أكمل حسابك",
  "auth.googleCompleteSub":
    "تم التحقق من حساب Google. أدخل رقم هاتفك وكلمة مرور لإنشاء حساب سُفرة؛ وسنرسل رمز تحقق إلى الهاتف.",
  "auth.googleLinkRequired":
    "حساب Google هذا غير مرتبط بحساب سُفرة بعد. أدخل رقم هاتفك وكلمة المرور لإنشاء الحساب وربطه، ثم أكّد رمز الهاتف.",
  "auth.googlePhoneRequired":
    "هذا الحساب يحتاج تحقق رقم الهاتف. أكمل التسجيل برقم الهاتف وكلمة المرور ثم أكّد الرمز، وبعدها يعمل الدخول عبر Google.",
  "auth.googleLinked": "تم ربط حساب Google بحسابك.",
  "auth.googleCancelled": "أُلغي الدخول عبر Google.",
  "auth.googleError": "تعذّر إكمال الدخول عبر Google. جرّب مرة أخرى.",
  "auth.googleUnavailable": "الدخول عبر Google غير مهيّأ على هذا النشر.",
  "auth.googleAlreadyLinked": "حساب Google هذا مرتبط بحساب سُفرة آخر.",
  "auth.googleExpired":
    "انتهت صلاحية محاولة الدخول عبر Google أو بدأت من عنوان مختلف. أعد المحاولة من صفحة الدخول نفسها.",
  "auth.googleConfig":
    "الدخول عبر Google غير مهيّأ على هذا العنوان. افتح سُفرة من العنوان المسجّل لدى Google.",
  "auth.googleNoReturn":
    "لم يصل رد من Google إلى سُفرة. أعد المحاولة، وإن تكرر ذلك فتحقّق من حالة نشر تطبيق Google ومن إضافة حسابك إلى مستخدمي الاختبار.",
  "auth.googleReason": "رمز تشخيص Google: {code}",
  "auth.forgotPassword": "نسيت كلمة المرور؟",
  "auth.forgotPasswordTitle": "نسيت كلمة المرور؟",
  "auth.forgotPasswordSub": "أدخل رقم هاتفك المسجل في سُفرة لاستعادة كلمة المرور.",
  "auth.resetPasswordTitle": "إعادة تعيين كلمة المرور",
  "auth.resetPasswordSub": "أدخل الرمز الذي تم إرساله إلى هاتفك عبر واتساب وكلمة المرور الجديدة.",
  "auth.newPassword": "كلمة المرور الجديدة",
  "auth.confirmPassword": "تأكيد كلمة المرور",
  "auth.sendCode": "إرسال رمز التحقق",
  "auth.resetPasswordBtn": "إعادة تعيين كلمة المرور",
  "auth.resetSuccess": "تم إعادة تعيين كلمة المرور بنجاح. تم إبطال جميع الجلسات السابقة.",
  "auth.backToSignin": "العودة إلى تسجيل الدخول",
  "auth.verifyFromLogin": "لم تؤكد رقم هاتفك بعد؟ أكّده الآن",
} as const;

type Key = keyof typeof AR;

const EN: Record<Key, string> = {
  "brand.home": "SOFRA — home",
  "skip.content": "Skip to content",
  "lang.switch": "العربية",
  "lang.switchLabel": "Switch language to Arabic",

  "nav.location": "Set your location",
  "nav.cart": "Cart",
  "nav.cartCount": "{n} in cart",
  "nav.account": "Account",
  "nav.logout": "Sign out",
  "nav.unverified": "Unverified session",
  "page.title": "SOFRA — ordering conversation",
  "nav.locationAria": "Delivery location: {label}",
  "nav.cartAria": "Cart, {n} items",

  "rail.cartTitle": "Your cart",
  "rail.empty": "Empty. Add a dish from the conversation and it shows up here.",
  "rail.estimated": "Estimated",
  "rail.calc": "Get the total",
  "rail.howTitle": "How it works",
  "rail.howBody":
    "Search runs against published branch menus; prices and availability are read live. Delivery and confirmation are calculated on the server.",
  "rail.howFine":
    "Generative replies are not enabled in this environment. Everything here comes from real data — no invented answers.",

  "thread.aria": "SOFRA conversation",
  "thread.thinking": "Searching",
  "composer.label": "Write your request",
  "composer.placeholder": "e.g. something warm for two under 5",
  "voice.listen": "Listen to this reply",
  "voice.stop": "Stop the spoken reply",
  "voice.autoOn": "Turn on automatic spoken replies",
  "voice.autoOff": "Turn off automatic spoken replies",
  "voice.record": "Start voice input",
  "voice.stopRecord": "Stop recording",
  "voice.cancel": "Cancel",
  "voice.listening": "Listening to you…",
  "voice.outputError": "The spoken reply couldn't play. Try again, or read the text.",
  "composer.send": "Send",
  "composer.hint": "SOFRA searches published branch menus · the server sets the final total",

  "dish.add": "Add",
  "dish.added": "Added",
  "dish.blocked": "Your cart is from another branch — empty it first.",

  "branch.open": "Open",
  "branch.closed": "Closed",
  "branch.unknown": "Unavailable",
  "branch.addressUnknown": "Address not published",
  "branch.delivery": "Delivery {price}",
  "branch.showMenu": "View menu",

  "menu.test": "Test data",
  "menu.tabs": "Menu sections",
  "menu.switch": "Branch menus",
  "menu.unavailable": "Unavailable",
  "menu.added": "Added {name}",
  "menu.blocked": "Your cart is from another branch",
  "menu.note": "Prices and availability come from the published branch menu and are re-read at checkout.",

  "cart.empty": "Your cart is empty.",
  "cart.clear": "Clear",
  "cart.unit": "{price} each",
  "cart.total": "Estimated total ({n})",
  "cart.checkout": "Get the total and continue",
  "cart.fine": "Delivery is calculated on the server before confirmation. There is no online payment.",
  "cart.inc": "Increase {name}",
  "cart.dec": "Decrease {name}",
  "cart.remove": "Remove {name}",

  "quote.subtotal": "Subtotal",
  "quote.delivery": "Delivery",
  "quote.total": "Total",
  "quote.discount": "Discount",
  "quote.promotionDiscount": "Promotions",
  "quote.deliveryDiscount": "Delivery discount",
  "quote.loyaltyDiscount": "Loyalty points",
  "quote.discountTotal": "Total discount",
  "quote.promotions": "Applied promotions",
  "quote.distance": "Delivery distance {km} km",
  "quote.zone": "{zone} zone",
  "quote.freeDelivery": "Free delivery applied to this order",
  "quote.fuel": "Includes a fuel adjustment of {amount}",
  "quote.minFee": "Minimum delivery fee {fee}",
  "quote.pointsBalance": "You have {points} points — up to {max} can be redeemed with this order.",
  "quote.test": "Test order on test data — no real payment.",
  "quote.confirm": "Confirm order",
  "quote.confirming": "Confirming…",

  "order.cancelRequested": "Cancellation {status}",
  "order.timeline": "Order history",
  "order.eventActor": "{actor} · {id}",
  "order.awaitingDecision": "The cancellation request is awaiting the restaurant's decision.",
  "order.cancelNow": "Cancel order",
  "order.cancelReasonDefault": "Customer cancelled before the restaurant accepted.",
  "order.cancel": "Request cancellation",
  "order.reason": "Reason",
  "order.reasonPlaceholder": "e.g. my plans changed",
  "order.sendCancel": "Send cancellation",
  "order.sending": "Sending…",
  "order.undo": "Back",

  "sheet.title": "Delivery location",
  "sheet.body":
    "Your location is used to rank nearby branches and calculate delivery on the server. Only the coordinates you approve are stored.",
  "sheet.use": "Use my current location",
  "sheet.close": "Close",
  "sheet.remove": "Remove saved location",
  "sheet.denied":
    "We couldn't read your location. Allow location access for this site in the browser, then try again.",

  "auth.pitchTitle1": "Order by talking.",
  "auth.pitchTitle2": "Prices from the branch.",
  "auth.pitchBody":
    "SOFRA is not a store you page through. Say what you crave and the published branch dishes appear with their real prices and availability — then build and track the order in the same conversation.",
  "auth.point1": "Prices and availability read from the branch menu, not estimates.",
  "auth.point2": "The server calculates delivery and the total before you confirm.",
  "auth.point3": "Arabic first, with full RTL from the first screen.",
  "auth.finePitch": "Branches are marked test data and online payment is not enabled.",
  "auth.loginTitle": "Sign in",
  "auth.loginSub": "Enter your phone and password to continue to the conversation.",
  "auth.registerTitle": "Create an account",
  "auth.registerSub": "A Jordanian phone number and a password of at least 12 characters.",
  "auth.verifyTitle": "Verify your phone",
  "auth.verifySub": "Enter the 6-digit code that just arrived.",
  "auth.mfaTitle": "Two-step verification",
  "auth.mfaSub": "Enter the code from your authenticator app to finish signing in.",
  "auth.phone": "Phone number",
  "auth.password": "Password",
  "auth.code": "Verification code",
  "auth.login": "Sign in to SOFRA",
  "auth.register": "Create account",
  "auth.confirm": "Confirm",
  "auth.toRegister": "No account? Create one",
  "auth.toLogin": "Already registered? Sign in",
  "auth.resend": "Resend the code",
  "auth.backToLogin": "Back to sign in",
  "auth.registered": "If registration is available, we sent a 6-digit code to your phone.",
  "auth.resent": "We resent the code if the account still needs verification.",
  "auth.mfaNotice": "Enter the two-step code from your authenticator app.",
  "auth.mfaCountdown": "Code expires in {seconds}s",
  "auth.mfaExpired": "The verification code has expired. Sign in again to get a new one.",
  "auth.fine":
    "Sessions use HttpOnly cookies. Reaching the conversation, catalog and orders requires signing in.",
  "auth.missing": "Phone number and password are required.",
  "auth.codeInvalid": "Enter the 6-digit code.",
  "auth.busy": "Checking…",
  "auth.google": "Continue with Google",
  "auth.googleCompleteTitle": "Finish your account",
  "auth.googleCompleteSub":
    "Your Google account is verified. Enter a phone number and password to create your SOFRA account; we will text you a verification code.",
  "auth.googleLinkRequired":
    "This Google account is not linked to a SOFRA account yet. Enter your phone and password to create and link one, then confirm the phone code.",
  "auth.googlePhoneRequired":
    "This account still needs phone verification. Complete sign-up with your phone and password, confirm the code, and Google sign-in will work afterwards.",
  "auth.googleLinked": "Your Google account is linked.",
  "auth.googleCancelled": "Google sign-in was cancelled.",
  "auth.googleError": "Google sign-in could not be completed. Try again.",
  "auth.googleUnavailable": "Google sign-in is not configured on this deployment.",
  "auth.googleAlreadyLinked": "This Google account is linked to another SOFRA account.",
  "auth.googleExpired":
    "The Google sign-in attempt expired or started from a different address. Try again from this sign-in page.",
  "auth.googleConfig":
    "Google sign-in is not configured for this address. Open SOFRA from the address registered with Google.",
  "auth.googleNoReturn":
    "No response arrived from Google. Try again; if it repeats, check the Google app's publishing status and that your account is added as a test user.",
  "auth.googleReason": "Google diagnostic code: {code}",
  "auth.forgotPassword": "Forgot password?",
  "auth.forgotPasswordTitle": "Forgot password?",
  "auth.forgotPasswordSub": "Enter your phone number registered with SOFRA to reset your password.",
  "auth.resetPasswordTitle": "Reset password",
  "auth.resetPasswordSub": "Enter the code sent to your phone via WhatsApp and your new password.",
  "auth.newPassword": "New password",
  "auth.confirmPassword": "Confirm password",
  "auth.sendCode": "Send verification code",
  "auth.resetPasswordBtn": "Reset password",
  "auth.resetSuccess": "Password reset successfully. All previous sessions have been revoked.",
  "auth.backToSignin": "Back to sign in",
  "auth.verifyFromLogin": "Haven't verified your phone? Verify it now",
};

const DICTS: Record<Locale, Record<Key, string>> = { ar: AR, en: EN };

export function translate(locale: Locale, key: Key, vars?: Record<string, string | number>) {
  let value: string = DICTS[locale][key] ?? key;
  if (vars) {
    for (const [name, replacement] of Object.entries(vars)) {
      value = value.replaceAll(`{${name}}`, String(replacement));
    }
  }
  return value;
}

export function useLocale() {
  const locale = useSyncExternalStore(
    subscribe,
    read,
    () => "ar" as Locale,
  );

  useEffect(() => {
    applyDocument(locale);
  }, [locale]);

  const t = useCallback(
    (key: Key, vars?: Record<string, string | number>) => translate(locale, key, vars),
    [locale],
  );

  const toggle = useCallback(() => {
    setLocale(locale === "ar" ? "en" : "ar");
  }, [locale]);

  return { locale, dir: locale === "ar" ? ("rtl" as const) : ("ltr" as const), t, toggle };
}

export type Translate = ReturnType<typeof useLocale>["t"];
