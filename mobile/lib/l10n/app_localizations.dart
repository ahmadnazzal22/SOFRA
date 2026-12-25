import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:intl/intl.dart' as intl;

import 'app_localizations_ar.dart';
import 'app_localizations_en.dart';

// ignore_for_file: type=lint

/// Callers can lookup localized strings with an instance of AppLocalizations
/// returned by `AppLocalizations.of(context)`.
///
/// Applications need to include `AppLocalizations.delegate()` in their app's
/// `localizationDelegates` list, and the locales they support in the app's
/// `supportedLocales` list. For example:
///
/// ```dart
/// import 'l10n/app_localizations.dart';
///
/// return MaterialApp(
///   localizationsDelegates: AppLocalizations.localizationsDelegates,
///   supportedLocales: AppLocalizations.supportedLocales,
///   home: MyApplicationHome(),
/// );
/// ```
///
/// ## Update pubspec.yaml
///
/// Please make sure to update your pubspec.yaml to include the following
/// packages:
///
/// ```yaml
/// dependencies:
///   # Internationalization support.
///   flutter_localizations:
///     sdk: flutter
///   intl: any # Use the pinned version from flutter_localizations
///
///   # Rest of dependencies
/// ```
///
/// ## iOS Applications
///
/// iOS applications define key application metadata, including supported
/// locales, in an Info.plist file that is built into the application bundle.
/// To configure the locales supported by your app, you’ll need to edit this
/// file.
///
/// First, open your project’s ios/Runner.xcworkspace Xcode workspace file.
/// Then, in the Project Navigator, open the Info.plist file under the Runner
/// project’s Runner folder.
///
/// Next, select the Information Property List item, select Add Item from the
/// Editor menu, then select Localizations from the pop-up menu.
///
/// Select and expand the newly-created Localizations item then, for each
/// locale your application supports, add a new item and select the locale
/// you wish to add from the pop-up menu in the Value field. This list should
/// be consistent with the languages listed in the AppLocalizations.supportedLocales
/// property.
abstract class AppLocalizations {
  AppLocalizations(String locale)
    : localeName = intl.Intl.canonicalizedLocale(locale.toString());

  final String localeName;

  static AppLocalizations of(BuildContext context) {
    return Localizations.of<AppLocalizations>(context, AppLocalizations)!;
  }

  static const LocalizationsDelegate<AppLocalizations> delegate =
      _AppLocalizationsDelegate();

  /// A list of this localizations delegate along with the default localizations
  /// delegates.
  ///
  /// Returns a list of localizations delegates containing this delegate along with
  /// GlobalMaterialLocalizations.delegate, GlobalCupertinoLocalizations.delegate,
  /// and GlobalWidgetsLocalizations.delegate.
  ///
  /// Additional delegates can be added by appending to this list in
  /// MaterialApp. This list does not have to be used at all if a custom list
  /// of delegates is preferred or required.
  static const List<LocalizationsDelegate<dynamic>> localizationsDelegates =
      <LocalizationsDelegate<dynamic>>[
        delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
      ];

  /// A list of this localizations delegate's supported locales.
  static const List<Locale> supportedLocales = <Locale>[
    Locale('ar'),
    Locale('en'),
  ];

  /// No description provided for @appTitle.
  ///
  /// In ar, this message translates to:
  /// **'سُفرة'**
  String get appTitle;

  /// No description provided for @appTagline.
  ///
  /// In ar, this message translates to:
  /// **'اطلبها بطريقتك'**
  String get appTagline;

  /// No description provided for @welcomeTitle.
  ///
  /// In ar, this message translates to:
  /// **'أهلاً بك في سُفرة'**
  String get welcomeTitle;

  /// No description provided for @welcomeSubtitle.
  ///
  /// In ar, this message translates to:
  /// **'سوق طعام ذكي يتحدث معك'**
  String get welcomeSubtitle;

  /// No description provided for @getStarted.
  ///
  /// In ar, this message translates to:
  /// **'ابدأ'**
  String get getStarted;

  /// No description provided for @login.
  ///
  /// In ar, this message translates to:
  /// **'تسجيل الدخول'**
  String get login;

  /// No description provided for @register.
  ///
  /// In ar, this message translates to:
  /// **'إنشاء حساب'**
  String get register;

  /// No description provided for @phone.
  ///
  /// In ar, this message translates to:
  /// **'رقم الهاتف'**
  String get phone;

  /// No description provided for @password.
  ///
  /// In ar, this message translates to:
  /// **'كلمة المرور'**
  String get password;

  /// No description provided for @verifyPhone.
  ///
  /// In ar, this message translates to:
  /// **'تحقق من رقم الهاتف'**
  String get verifyPhone;

  /// No description provided for @otpCode.
  ///
  /// In ar, this message translates to:
  /// **'رمز التحقق'**
  String get otpCode;

  /// No description provided for @sendCode.
  ///
  /// In ar, this message translates to:
  /// **'إرسال الرمز'**
  String get sendCode;

  /// No description provided for @resendCode.
  ///
  /// In ar, this message translates to:
  /// **'إعادة إرسال الرمز'**
  String get resendCode;

  /// No description provided for @confirm.
  ///
  /// In ar, this message translates to:
  /// **'تأكيد'**
  String get confirm;

  /// No description provided for @cancel.
  ///
  /// In ar, this message translates to:
  /// **'إلغاء'**
  String get cancel;

  /// No description provided for @save.
  ///
  /// In ar, this message translates to:
  /// **'حفظ'**
  String get save;

  /// No description provided for @logout.
  ///
  /// In ar, this message translates to:
  /// **'تسجيل الخروج'**
  String get logout;

  /// No description provided for @profile.
  ///
  /// In ar, this message translates to:
  /// **'الملف الشخصي'**
  String get profile;

  /// No description provided for @settings.
  ///
  /// In ar, this message translates to:
  /// **'الإعدادات'**
  String get settings;

  /// No description provided for @language.
  ///
  /// In ar, this message translates to:
  /// **'اللغة'**
  String get language;

  /// No description provided for @arabic.
  ///
  /// In ar, this message translates to:
  /// **'العربية'**
  String get arabic;

  /// No description provided for @english.
  ///
  /// In ar, this message translates to:
  /// **'English'**
  String get english;

  /// No description provided for @orderHistory.
  ///
  /// In ar, this message translates to:
  /// **'سجل الطلبات'**
  String get orderHistory;

  /// No description provided for @cart.
  ///
  /// In ar, this message translates to:
  /// **'السلة'**
  String get cart;

  /// No description provided for @chat.
  ///
  /// In ar, this message translates to:
  /// **'المحادثة'**
  String get chat;

  /// No description provided for @home.
  ///
  /// In ar, this message translates to:
  /// **'الرئيسية'**
  String get home;

  /// No description provided for @location.
  ///
  /// In ar, this message translates to:
  /// **'الموقع'**
  String get location;

  /// No description provided for @selectLocation.
  ///
  /// In ar, this message translates to:
  /// **'اختر موقعك'**
  String get selectLocation;

  /// No description provided for @movePin.
  ///
  /// In ar, this message translates to:
  /// **'حرّك الدبوس'**
  String get movePin;

  /// No description provided for @useMyLocation.
  ///
  /// In ar, this message translates to:
  /// **'استخدم موقعي'**
  String get useMyLocation;

  /// No description provided for @permissionDenied.
  ///
  /// In ar, this message translates to:
  /// **'تم رفض الإذن'**
  String get permissionDenied;

  /// No description provided for @locationUnavailable.
  ///
  /// In ar, this message translates to:
  /// **'الموقع غير متاح'**
  String get locationUnavailable;

  /// No description provided for @emptyState.
  ///
  /// In ar, this message translates to:
  /// **'لا توجد بيانات حالياً'**
  String get emptyState;

  /// No description provided for @errorState.
  ///
  /// In ar, this message translates to:
  /// **'حدث خطأ. حاول مجدداً.'**
  String get errorState;

  /// No description provided for @offlineState.
  ///
  /// In ar, this message translates to:
  /// **'أنت غير متصل. تحقق من الاتصال.'**
  String get offlineState;

  /// No description provided for @loading.
  ///
  /// In ar, this message translates to:
  /// **'جارٍ التحميل…'**
  String get loading;

  /// No description provided for @retry.
  ///
  /// In ar, this message translates to:
  /// **'إعادة المحاولة'**
  String get retry;

  /// No description provided for @noResults.
  ///
  /// In ar, this message translates to:
  /// **'لم أجد نتائج مطابقة.'**
  String get noResults;

  /// No description provided for @draftOrder.
  ///
  /// In ar, this message translates to:
  /// **'مسودة الطلب'**
  String get draftOrder;

  /// No description provided for @estimatedTotal.
  ///
  /// In ar, this message translates to:
  /// **'المجموع التقديري للأصناف'**
  String get estimatedTotal;

  /// No description provided for @addToDraft.
  ///
  /// In ar, this message translates to:
  /// **'أضف'**
  String get addToDraft;

  /// No description provided for @availableNow.
  ///
  /// In ar, this message translates to:
  /// **'متاح الآن'**
  String get availableNow;

  /// No description provided for @unavailableNow.
  ///
  /// In ar, this message translates to:
  /// **'غير متاح حالياً'**
  String get unavailableNow;

  /// No description provided for @quantity.
  ///
  /// In ar, this message translates to:
  /// **'الكمية'**
  String get quantity;

  /// No description provided for @speak.
  ///
  /// In ar, this message translates to:
  /// **'تشغيل الرد صوتياً'**
  String get speak;

  /// No description provided for @stopSpeaking.
  ///
  /// In ar, this message translates to:
  /// **'إيقاف القراءة'**
  String get stopSpeaking;

  /// No description provided for @listen.
  ///
  /// In ar, this message translates to:
  /// **'تحدث إلى سفرة'**
  String get listen;

  /// No description provided for @stopListening.
  ///
  /// In ar, this message translates to:
  /// **'إيقاف الاستماع'**
  String get stopListening;

  /// No description provided for @searchHint.
  ///
  /// In ar, this message translates to:
  /// **'اكتب أو احكِ شو نفسك فيه'**
  String get searchHint;

  /// No description provided for @restaurant.
  ///
  /// In ar, this message translates to:
  /// **'مطعم'**
  String get restaurant;

  /// No description provided for @menu.
  ///
  /// In ar, this message translates to:
  /// **'قائمة'**
  String get menu;

  /// No description provided for @itemDetails.
  ///
  /// In ar, this message translates to:
  /// **'تفاصيل الصنف'**
  String get itemDetails;

  /// No description provided for @orderStatus.
  ///
  /// In ar, this message translates to:
  /// **'حالة الطلب'**
  String get orderStatus;

  /// No description provided for @orderHistoryEmpty.
  ///
  /// In ar, this message translates to:
  /// **'لا توجد طلبات سابقة.'**
  String get orderHistoryEmpty;

  /// No description provided for @welcomeOnboarding1.
  ///
  /// In ar, this message translates to:
  /// **'ابحث عن وجبتك بالطريقة التي تريدها'**
  String get welcomeOnboarding1;

  /// No description provided for @welcomeOnboarding2.
  ///
  /// In ar, this message translates to:
  /// **'تحدث، واكتب، أو اطلب من المساعد'**
  String get welcomeOnboarding2;

  /// No description provided for @welcomeOnboarding3.
  ///
  /// In ar, this message translates to:
  /// **'تتبع طلبك من البداية للنهاية'**
  String get welcomeOnboarding3;

  /// No description provided for @skip.
  ///
  /// In ar, this message translates to:
  /// **'تخطي'**
  String get skip;

  /// No description provided for @next.
  ///
  /// In ar, this message translates to:
  /// **'التالي'**
  String get next;

  /// No description provided for @done.
  ///
  /// In ar, this message translates to:
  /// **'تم'**
  String get done;

  /// No description provided for @invalidPhoneOrPassword.
  ///
  /// In ar, this message translates to:
  /// **'رقم الهاتف أو كلمة المرور غير صحيحة.'**
  String get invalidPhoneOrPassword;

  /// No description provided for @registrationSuccess.
  ///
  /// In ar, this message translates to:
  /// **'تم إرسال رمز التحقق.'**
  String get registrationSuccess;

  /// No description provided for @phoneVerified.
  ///
  /// In ar, this message translates to:
  /// **'تم التحقق من رقم الهاتف.'**
  String get phoneVerified;

  /// No description provided for @verifyPhoneSubtitle.
  ///
  /// In ar, this message translates to:
  /// **'أدخل الرمز المكوّن من 6 أرقام المرسل إلى هاتفك.'**
  String get verifyPhoneSubtitle;

  /// No description provided for @invalidOrExpiredCode.
  ///
  /// In ar, this message translates to:
  /// **'رمز التحقق غير صالح أو منتهي الصلاحية.'**
  String get invalidOrExpiredCode;

  /// No description provided for @codeResent.
  ///
  /// In ar, this message translates to:
  /// **'تم إرسال رمز جديد.'**
  String get codeResent;

  /// No description provided for @authRateLimited.
  ///
  /// In ar, this message translates to:
  /// **'محاولات كثيرة. يُرجى المحاولة بعد قليل.'**
  String get authRateLimited;

  /// No description provided for @authNetworkError.
  ///
  /// In ar, this message translates to:
  /// **'تعذر الاتصال بالخدمة. تحقق من اتصالك وحاول مجدداً.'**
  String get authNetworkError;

  /// No description provided for @authUnexpectedError.
  ///
  /// In ar, this message translates to:
  /// **'حدث خطأ ما. يُرجى المحاولة مجدداً.'**
  String get authUnexpectedError;

  /// No description provided for @sessionExpired.
  ///
  /// In ar, this message translates to:
  /// **'انتهت صلاحية الجلسة. يُرجى تسجيل الدخول مجدداً.'**
  String get sessionExpired;

  /// No description provided for @passwordTooShort.
  ///
  /// In ar, this message translates to:
  /// **'يجب أن تكون كلمة المرور 12 حرفاً على الأقل.'**
  String get passwordTooShort;

  /// No description provided for @invalidPhone.
  ///
  /// In ar, this message translates to:
  /// **'أدخل رقم هاتف صحيحاً.'**
  String get invalidPhone;

  /// No description provided for @mfaTitle.
  ///
  /// In ar, this message translates to:
  /// **'التحقق بخطوتين'**
  String get mfaTitle;

  /// No description provided for @mfaSubtitle.
  ///
  /// In ar, this message translates to:
  /// **'أدخل الرمز المكوّن من 6 أرقام من تطبيق المصادقة.'**
  String get mfaSubtitle;

  /// No description provided for @nearbyBranches.
  ///
  /// In ar, this message translates to:
  /// **'الفروع القريبة: {count}'**
  String nearbyBranches(int count);

  /// No description provided for @locationNoBranches.
  ///
  /// In ar, this message translates to:
  /// **'لا توجد فروع قريبة ضمن النطاق.'**
  String get locationNoBranches;

  /// No description provided for @locationServicesDisabled.
  ///
  /// In ar, this message translates to:
  /// **'خدمات الموقع غير مفعّلة.'**
  String get locationServicesDisabled;

  /// No description provided for @locationSearching.
  ///
  /// In ar, this message translates to:
  /// **'جارٍ تحديد موقعك…'**
  String get locationSearching;

  /// No description provided for @tapMapToChoose.
  ///
  /// In ar, this message translates to:
  /// **'اضغط على الخريطة لتحديد موقع التوصيل.'**
  String get tapMapToChoose;

  /// No description provided for @noBranchesOnMap.
  ///
  /// In ar, this message translates to:
  /// **'لا توجد فروع معروضة على الخريطة بعد.'**
  String get noBranchesOnMap;

  /// No description provided for @tilesUnconfigured.
  ///
  /// In ar, this message translates to:
  /// **'بلاطات الخريطة غير مهيأة في هذا الإصدار.'**
  String get tilesUnconfigured;

  /// No description provided for @cartTitle.
  ///
  /// In ar, this message translates to:
  /// **'سلة الطلب'**
  String get cartTitle;

  /// No description provided for @cartEmpty.
  ///
  /// In ar, this message translates to:
  /// **'سلتك فارغة'**
  String get cartEmpty;

  /// No description provided for @cartEmptyHint.
  ///
  /// In ar, this message translates to:
  /// **'أضف أطباقاً من البحث لبدء طلب جديد.'**
  String get cartEmptyHint;

  /// No description provided for @cartClear.
  ///
  /// In ar, this message translates to:
  /// **'إفراغ السلة'**
  String get cartClear;

  /// No description provided for @cartReviewHint.
  ///
  /// In ar, this message translates to:
  /// **'راجع الكميات ثم تابع إلى الدفع.'**
  String get cartReviewHint;

  /// No description provided for @continueToCheckout.
  ///
  /// In ar, this message translates to:
  /// **'متابعة إلى الدفع'**
  String get continueToCheckout;

  /// No description provided for @checkoutTitle.
  ///
  /// In ar, this message translates to:
  /// **'إتمام الطلب'**
  String get checkoutTitle;

  /// No description provided for @checkoutSubtitle.
  ///
  /// In ar, this message translates to:
  /// **'أدخل عنوان التوصيل وطريقة الدفع.'**
  String get checkoutSubtitle;

  /// No description provided for @deliveryAddress.
  ///
  /// In ar, this message translates to:
  /// **'عنوان التوصيل'**
  String get deliveryAddress;

  /// No description provided for @deliveryAddressHint.
  ///
  /// In ar, this message translates to:
  /// **'المدينة، الشارع، رقم المبنى'**
  String get deliveryAddressHint;

  /// No description provided for @orderNote.
  ///
  /// In ar, this message translates to:
  /// **'ملاحظة للمطعم'**
  String get orderNote;

  /// No description provided for @contactPhone.
  ///
  /// In ar, this message translates to:
  /// **'رقم التواصل'**
  String get contactPhone;

  /// No description provided for @paymentMethod.
  ///
  /// In ar, this message translates to:
  /// **'طريقة الدفع'**
  String get paymentMethod;

  /// No description provided for @cashOnDelivery.
  ///
  /// In ar, this message translates to:
  /// **'الدفع عند التسليم'**
  String get cashOnDelivery;

  /// No description provided for @cardPayment.
  ///
  /// In ar, this message translates to:
  /// **'بطاقة'**
  String get cardPayment;

  /// No description provided for @placeOrder.
  ///
  /// In ar, this message translates to:
  /// **'تأكيد الطلب'**
  String get placeOrder;

  /// No description provided for @placingOrder.
  ///
  /// In ar, this message translates to:
  /// **'جارٍ إرسال الطلب…'**
  String get placingOrder;

  /// No description provided for @quoteFailed.
  ///
  /// In ar, this message translates to:
  /// **'تعذّر حساب رسوم التوصيل. تحقق من الموقع وحاول مجدداً.'**
  String get quoteFailed;

  /// No description provided for @locationFetching.
  ///
  /// In ar, this message translates to:
  /// **'جارٍ تحديد موقعك…'**
  String get locationFetching;

  /// No description provided for @locationRequired.
  ///
  /// In ar, this message translates to:
  /// **'يلزم تحديد موقعك لإتمام الطلب.'**
  String get locationRequired;

  /// No description provided for @locationRetry.
  ///
  /// In ar, this message translates to:
  /// **'تحديد الموقع مرة أخرى'**
  String get locationRetry;

  /// No description provided for @subtotalLabel.
  ///
  /// In ar, this message translates to:
  /// **'المجموع الفرعي'**
  String get subtotalLabel;

  /// No description provided for @deliveryFeeLabel.
  ///
  /// In ar, this message translates to:
  /// **'رسوم التوصيل'**
  String get deliveryFeeLabel;

  /// No description provided for @totalLabel.
  ///
  /// In ar, this message translates to:
  /// **'الإجمالي'**
  String get totalLabel;

  /// No description provided for @estimatedDistance.
  ///
  /// In ar, this message translates to:
  /// **'المسافة'**
  String get estimatedDistance;

  /// No description provided for @orderPlacedTitle.
  ///
  /// In ar, this message translates to:
  /// **'تم استلام طلبك'**
  String get orderPlacedTitle;

  /// No description provided for @orderPlacedBody.
  ///
  /// In ar, this message translates to:
  /// **'تابع حالة الطلب والتوصيل من هنا.'**
  String get orderPlacedBody;

  /// No description provided for @trackOrder.
  ///
  /// In ar, this message translates to:
  /// **'تتبع الطلب'**
  String get trackOrder;

  /// No description provided for @backToOrders.
  ///
  /// In ar, this message translates to:
  /// **'كل الطلبات'**
  String get backToOrders;

  /// No description provided for @ordersTitle.
  ///
  /// In ar, this message translates to:
  /// **'طلباتي'**
  String get ordersTitle;

  /// No description provided for @ordersEmpty.
  ///
  /// In ar, this message translates to:
  /// **'لا توجد طلبات بعد'**
  String get ordersEmpty;

  /// No description provided for @ordersEmptyHint.
  ///
  /// In ar, this message translates to:
  /// **'ستظهر طلباتك هنا بعد إتمام أول طلب.'**
  String get ordersEmptyHint;

  /// No description provided for @ordersRefresh.
  ///
  /// In ar, this message translates to:
  /// **'تحديث الطلبات'**
  String get ordersRefresh;

  /// No description provided for @orderStatusLabel.
  ///
  /// In ar, this message translates to:
  /// **'حالة الطلب'**
  String get orderStatusLabel;

  /// No description provided for @deliveryStatusLabel.
  ///
  /// In ar, this message translates to:
  /// **'حالة التوصيل'**
  String get deliveryStatusLabel;

  /// No description provided for @courierLabel.
  ///
  /// In ar, this message translates to:
  /// **'المندوب'**
  String get courierLabel;

  /// No description provided for @noCourierYet.
  ///
  /// In ar, this message translates to:
  /// **'لم يُسند مندوب بعد.'**
  String get noCourierYet;

  /// No description provided for @lastUpdated.
  ///
  /// In ar, this message translates to:
  /// **'آخر تحديث'**
  String get lastUpdated;

  /// No description provided for @paymentTitle.
  ///
  /// In ar, this message translates to:
  /// **'إتمام الدفع بالبطاقة'**
  String get paymentTitle;

  /// No description provided for @paymentSubtitle.
  ///
  /// In ar, this message translates to:
  /// **'افتح صفحة الدفع الآمنة ثم عد للتحقق من النتيجة.'**
  String get paymentSubtitle;

  /// No description provided for @openPaymentPage.
  ///
  /// In ar, this message translates to:
  /// **'نسخ رابط الدفع'**
  String get openPaymentPage;

  /// No description provided for @paymentLinkCopied.
  ///
  /// In ar, this message translates to:
  /// **'تم نسخ رابط الدفع.'**
  String get paymentLinkCopied;

  /// No description provided for @checkPayment.
  ///
  /// In ar, this message translates to:
  /// **'تحققت من الدفع'**
  String get checkPayment;

  /// No description provided for @paymentPending.
  ///
  /// In ar, this message translates to:
  /// **'بانتظار تأكيد الدفع.'**
  String get paymentPending;

  /// No description provided for @paymentPaid.
  ///
  /// In ar, this message translates to:
  /// **'تم الدفع بنجاح.'**
  String get paymentPaid;

  /// No description provided for @paymentFailed.
  ///
  /// In ar, this message translates to:
  /// **'لم يكتمل الدفع. يمكنك إعادة المحاولة.'**
  String get paymentFailed;

  /// No description provided for @paymentCheckFailed.
  ///
  /// In ar, this message translates to:
  /// **'تعذّر التحقق من حالة الدفع. حاول مجدداً.'**
  String get paymentCheckFailed;

  /// No description provided for @paymentStatusUnpaid.
  ///
  /// In ar, this message translates to:
  /// **'غير مدفوع'**
  String get paymentStatusUnpaid;

  /// No description provided for @paymentStatusPending.
  ///
  /// In ar, this message translates to:
  /// **'بانتظار الدفع'**
  String get paymentStatusPending;

  /// No description provided for @paymentStatusPaid.
  ///
  /// In ar, this message translates to:
  /// **'مدفوع'**
  String get paymentStatusPaid;

  /// No description provided for @paymentStatusFailed.
  ///
  /// In ar, this message translates to:
  /// **'فشل الدفع'**
  String get paymentStatusFailed;

  /// No description provided for @paymentStatusRefunded.
  ///
  /// In ar, this message translates to:
  /// **'مسترد'**
  String get paymentStatusRefunded;

  /// No description provided for @statusPending.
  ///
  /// In ar, this message translates to:
  /// **'بانتظار القبول'**
  String get statusPending;

  /// No description provided for @statusAccepted.
  ///
  /// In ar, this message translates to:
  /// **'مقبول'**
  String get statusAccepted;

  /// No description provided for @statusPreparing.
  ///
  /// In ar, this message translates to:
  /// **'قيد التحضير'**
  String get statusPreparing;

  /// No description provided for @statusReady.
  ///
  /// In ar, this message translates to:
  /// **'جاهز'**
  String get statusReady;

  /// No description provided for @statusOutForDelivery.
  ///
  /// In ar, this message translates to:
  /// **'في الطريق'**
  String get statusOutForDelivery;

  /// No description provided for @statusDelivered.
  ///
  /// In ar, this message translates to:
  /// **'تم التسليم'**
  String get statusDelivered;

  /// No description provided for @statusRejected.
  ///
  /// In ar, this message translates to:
  /// **'مرفوض'**
  String get statusRejected;

  /// No description provided for @statusCancelled.
  ///
  /// In ar, this message translates to:
  /// **'ملغى'**
  String get statusCancelled;

  /// No description provided for @statusAssigned.
  ///
  /// In ar, this message translates to:
  /// **'أُسند للمندوب'**
  String get statusAssigned;

  /// No description provided for @statusPickedUp.
  ///
  /// In ar, this message translates to:
  /// **'استلم المندوب الطلب'**
  String get statusPickedUp;

  /// No description provided for @statusHeadingToCustomer.
  ///
  /// In ar, this message translates to:
  /// **'المندوب في الطريق إليك'**
  String get statusHeadingToCustomer;

  /// No description provided for @statusFailed.
  ///
  /// In ar, this message translates to:
  /// **'تعذّر التوصيل'**
  String get statusFailed;

  /// No description provided for @orderErrorNetwork.
  ///
  /// In ar, this message translates to:
  /// **'تعذّر الاتصال بالخدمة. تحقق من اتصالك.'**
  String get orderErrorNetwork;

  /// No description provided for @orderErrorSession.
  ///
  /// In ar, this message translates to:
  /// **'انتهت صلاحية الجلسة. سجّل الدخول مجدداً.'**
  String get orderErrorSession;

  /// No description provided for @orderErrorConflict.
  ///
  /// In ar, this message translates to:
  /// **'تغيّرت حالة الطلب. حدّث الصفحة وحاول مجدداً.'**
  String get orderErrorConflict;

  /// No description provided for @orderErrorGeneric.
  ///
  /// In ar, this message translates to:
  /// **'تعذّر إتمام العملية. حاول مجدداً.'**
  String get orderErrorGeneric;

  /// No description provided for @loginRequiredForOrders.
  ///
  /// In ar, this message translates to:
  /// **'يلزم تسجيل الدخول لعرض الطلبات وإتمام الشراء.'**
  String get loginRequiredForOrders;

  /// No description provided for @paymentStatusLabel.
  ///
  /// In ar, this message translates to:
  /// **'حالة الدفع'**
  String get paymentStatusLabel;

  /// No description provided for @deliveriesTitle.
  ///
  /// In ar, this message translates to:
  /// **'التوصيلات'**
  String get deliveriesTitle;

  /// No description provided for @refresh.
  ///
  /// In ar, this message translates to:
  /// **'تحديث'**
  String get refresh;

  /// No description provided for @tabOffers.
  ///
  /// In ar, this message translates to:
  /// **'العروض'**
  String get tabOffers;

  /// No description provided for @tabActive.
  ///
  /// In ar, this message translates to:
  /// **'الحالي'**
  String get tabActive;

  /// No description provided for @noOffers.
  ///
  /// In ar, this message translates to:
  /// **'لا توجد عروض حالياً.'**
  String get noOffers;

  /// No description provided for @noActiveDelivery.
  ///
  /// In ar, this message translates to:
  /// **'لا يوجد توصيل نشط.'**
  String get noActiveDelivery;

  /// No description provided for @acceptOffer.
  ///
  /// In ar, this message translates to:
  /// **'قبول'**
  String get acceptOffer;

  /// No description provided for @declineOffer.
  ///
  /// In ar, this message translates to:
  /// **'رفض'**
  String get declineOffer;

  /// No description provided for @cashOnDeliveryAmount.
  ///
  /// In ar, this message translates to:
  /// **'{amount} {currency} · الدفع عند التسليم'**
  String cashOnDeliveryAmount(String amount, String currency);

  /// No description provided for @notePrefix.
  ///
  /// In ar, this message translates to:
  /// **'ملاحظة: {note}'**
  String notePrefix(String note);

  /// No description provided for @offerTaken.
  ///
  /// In ar, this message translates to:
  /// **'هذا العرض لم يعد متاحاً.'**
  String get offerTaken;

  /// No description provided for @courierProfileInactive.
  ///
  /// In ar, this message translates to:
  /// **'ملف المندوب غير مفعّل.'**
  String get courierProfileInactive;

  /// No description provided for @noConnectionRetry.
  ///
  /// In ar, this message translates to:
  /// **'لا يوجد اتصال. حاول مرة أخرى.'**
  String get noConnectionRetry;

  /// No description provided for @deliveriesLoadFailed.
  ///
  /// In ar, this message translates to:
  /// **'تعذر تحميل التوصيلات.'**
  String get deliveriesLoadFailed;

  /// No description provided for @noCourierProfile.
  ///
  /// In ar, this message translates to:
  /// **'لا يوجد ملف مندوب مرتبط بهذا الحساب. اطلب من المطعم تسجيلك مندوباً.'**
  String get noCourierProfile;

  /// No description provided for @deliveryTitle.
  ///
  /// In ar, this message translates to:
  /// **'التوصيل'**
  String get deliveryTitle;

  /// No description provided for @collectAmount.
  ///
  /// In ar, this message translates to:
  /// **'تحصيل {amount} {currency} عند التسليم'**
  String collectAmount(String amount, String currency);

  /// No description provided for @statusPrefix.
  ///
  /// In ar, this message translates to:
  /// **'الحالة: {status}'**
  String statusPrefix(String status);

  /// No description provided for @lastPosition.
  ///
  /// In ar, this message translates to:
  /// **'آخر موقع {latitude}, {longitude}'**
  String lastPosition(String latitude, String longitude);

  /// No description provided for @liveTrackingOn.
  ///
  /// In ar, this message translates to:
  /// **'التتبع مباشر'**
  String get liveTrackingOn;

  /// No description provided for @positionNotUpdated.
  ///
  /// In ar, this message translates to:
  /// **'لم يُحدَّث الموقع مؤخراً'**
  String get positionNotUpdated;

  /// No description provided for @sendLocationNow.
  ///
  /// In ar, this message translates to:
  /// **'إرسال موقعي الآن'**
  String get sendLocationNow;

  /// No description provided for @shareLocationNow.
  ///
  /// In ar, this message translates to:
  /// **'مشاركة موقعي الآن'**
  String get shareLocationNow;

  /// No description provided for @startToRestaurant.
  ///
  /// In ar, this message translates to:
  /// **'التوجه إلى المطعم'**
  String get startToRestaurant;

  /// No description provided for @iPickedUp.
  ///
  /// In ar, this message translates to:
  /// **'استلمت الطلب'**
  String get iPickedUp;

  /// No description provided for @startToCustomer.
  ///
  /// In ar, this message translates to:
  /// **'التوجه إلى العميل'**
  String get startToCustomer;

  /// No description provided for @deliveredCollectCash.
  ///
  /// In ar, this message translates to:
  /// **'تم التسليم — تحصيل المبلغ'**
  String get deliveredCollectCash;

  /// No description provided for @reportProblem.
  ///
  /// In ar, this message translates to:
  /// **'الإبلاغ عن مشكلة'**
  String get reportProblem;

  /// No description provided for @confirmDelivery.
  ///
  /// In ar, this message translates to:
  /// **'تأكيد التسليم'**
  String get confirmDelivery;

  /// No description provided for @receivedBy.
  ///
  /// In ar, this message translates to:
  /// **'استلمها'**
  String get receivedBy;

  /// No description provided for @receivedByHint.
  ///
  /// In ar, this message translates to:
  /// **'اسم من استلم الطلب'**
  String get receivedByHint;

  /// No description provided for @noteOptional.
  ///
  /// In ar, this message translates to:
  /// **'ملاحظة (اختياري)'**
  String get noteOptional;

  /// No description provided for @deliveredNoteHint.
  ///
  /// In ar, this message translates to:
  /// **'مثال: سُلّم إلى حارس المبنى'**
  String get deliveredNoteHint;

  /// No description provided for @collectedCash.
  ///
  /// In ar, this message translates to:
  /// **'حصّل {amount} {currency} نقداً.'**
  String collectedCash(String amount, String currency);

  /// No description provided for @whatHappened.
  ///
  /// In ar, this message translates to:
  /// **'ماذا حدث؟'**
  String get whatHappened;

  /// No description provided for @problemHint.
  ///
  /// In ar, this message translates to:
  /// **'مثال: العميل لا يرد، العنوان غير صحيح'**
  String get problemHint;

  /// No description provided for @report.
  ///
  /// In ar, this message translates to:
  /// **'إبلاغ'**
  String get report;

  /// No description provided for @turnOnLocation.
  ///
  /// In ar, this message translates to:
  /// **'فعّل خدمة الموقع لمشاركة موقعك.'**
  String get turnOnLocation;

  /// No description provided for @locationBlocked.
  ///
  /// In ar, this message translates to:
  /// **'إذن الموقع محظور. فعّله من إعدادات النظام.'**
  String get locationBlocked;

  /// No description provided for @locationPermissionRequired.
  ///
  /// In ar, this message translates to:
  /// **'إذن الموقع مطلوب لمشاركة موقعك.'**
  String get locationPermissionRequired;

  /// No description provided for @gpsTimeout.
  ///
  /// In ar, this message translates to:
  /// **'تعذر الحصول على إشارة GPS. انتقل إلى مكان مفتوح وأعد المحاولة.'**
  String get gpsTimeout;

  /// No description provided for @locationSendFailed.
  ///
  /// In ar, this message translates to:
  /// **'تعذر إرسال الموقع.'**
  String get locationSendFailed;

  /// No description provided for @locationShared.
  ///
  /// In ar, this message translates to:
  /// **'تم مشاركة الموقع.'**
  String get locationShared;

  /// No description provided for @locationSharedApprox.
  ///
  /// In ar, this message translates to:
  /// **'تم مشاركة الموقع (دقة تقريبية).'**
  String get locationSharedApprox;

  /// No description provided for @deliveryChangedElsewhere.
  ///
  /// In ar, this message translates to:
  /// **'تغيّر هذا التوصيل على جهاز آخر. حدّث المهمة.'**
  String get deliveryChangedElsewhere;

  /// No description provided for @notAssignedToYou.
  ///
  /// In ar, this message translates to:
  /// **'أنت غير مسند لهذا التوصيل.'**
  String get notAssignedToYou;

  /// No description provided for @statusChangeRejected.
  ///
  /// In ar, this message translates to:
  /// **'تم رفض تغيير الحالة.'**
  String get statusChangeRejected;

  /// No description provided for @statusNotChangedOffline.
  ///
  /// In ar, this message translates to:
  /// **'لا يوجد اتصال. لم تتغير الحالة.'**
  String get statusNotChangedOffline;

  /// No description provided for @statusUpdateFailed.
  ///
  /// In ar, this message translates to:
  /// **'تعذر تحديث الحالة.'**
  String get statusUpdateFailed;

  /// No description provided for @orderLabel.
  ///
  /// In ar, this message translates to:
  /// **'الطلب {orderId}'**
  String orderLabel(String orderId);

  /// No description provided for @deliveredSuccess.
  ///
  /// In ar, this message translates to:
  /// **'تم التسليم بنجاح.'**
  String get deliveredSuccess;

  /// No description provided for @continueLabel.
  ///
  /// In ar, this message translates to:
  /// **'متابعة'**
  String get continueLabel;

  /// No description provided for @deliveryOffer.
  ///
  /// In ar, this message translates to:
  /// **'عرض توصيل'**
  String get deliveryOffer;

  /// No description provided for @proofRecorded.
  ///
  /// In ar, this message translates to:
  /// **'تم تسجيل إثبات التسليم.'**
  String get proofRecorded;

  /// No description provided for @proofFailed.
  ///
  /// In ar, this message translates to:
  /// **'تعذر تسجيل إثبات التسليم.'**
  String get proofFailed;
}

class _AppLocalizationsDelegate
    extends LocalizationsDelegate<AppLocalizations> {
  const _AppLocalizationsDelegate();

  @override
  Future<AppLocalizations> load(Locale locale) {
    return SynchronousFuture<AppLocalizations>(lookupAppLocalizations(locale));
  }

  @override
  bool isSupported(Locale locale) =>
      <String>['ar', 'en'].contains(locale.languageCode);

  @override
  bool shouldReload(_AppLocalizationsDelegate old) => false;
}

AppLocalizations lookupAppLocalizations(Locale locale) {
  // Lookup logic when only language code is specified.
  switch (locale.languageCode) {
    case 'ar':
      return AppLocalizationsAr();
    case 'en':
      return AppLocalizationsEn();
  }

  throw FlutterError(
    'AppLocalizations.delegate failed to load unsupported locale "$locale". This is likely '
    'an issue with the localizations generation tool. Please file an issue '
    'on GitHub with a reproducible sample app and the gen-l10n configuration '
    'that was used.',
  );
}
