import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart';

import '../../../core/api_client.dart';
import '../../auth/data/auth_repository.dart';
import '../../checkout/data/checkout_repository.dart';
import '../../checkout/data/delivery_location.dart';
import '../../checkout/data/location_source.dart';
import '../../checkout/data/orders_repository.dart';
import '../../checkout/models/order_quote.dart';
import '../../checkout/models/order_record.dart';
import '../data/assistant_repository.dart';
import '../data/catalog_repository.dart';
import '../models/catalog_search_result.dart';
import '../models/chat_entry.dart';

enum ChatMode { catalog, assistant, auto }

enum AuthFlowStatus { signedIn, mfaRequired, phoneVerified, error }

/// Result of every sign-in screen action; never carries tokens.
class AuthFlowOutcome {
  const AuthFlowOutcome(this.status, {this.challenge, this.message});

  final AuthFlowStatus status;
  final MfaChallenge? challenge;
  final String? message;

  bool get ok => status == AuthFlowStatus.signedIn;
}

/// Delay before the customer's next tracking refresh.
///
/// The map only needs second-by-second freshness while the courier is on the
/// way to the customer. Before that (accepted/preparing/ready) a 15-second poll
/// keeps the same information with a third of the requests, and a failure backs
/// off exponentially up to 30 seconds so a flaky network cannot turn into a
/// request storm.
Duration trackingPollDelay({String? orderStatus, int failures = 0}) {
  if (failures > 0) {
    return Duration(seconds: min(30, 5 * (1 << min(failures, 3))));
  }
  return orderStatus == 'out_for_delivery'
      ? const Duration(seconds: 5)
      : const Duration(seconds: 15);
}

class ChatViewModel extends ChangeNotifier {
  ChatViewModel(
    this._repository, {
    AssistantRepository? assistantRepository,
    String? assistantAccessToken,
    CheckoutRepository? checkout,
    OrdersRepository? orders,
    AuthRepository? auth,
    SessionController? session,
    LocationSource? location,
    DeliveryLocationStore? deliveryLocationStore,
    DateTime Function()? clock,
    bool pollingEnabled = true,
  })  :
        // ignore: prefer_initializing_formals
        _assistantRepository = assistantRepository,
        // ignore: prefer_initializing_formals
        _checkout = checkout,
        _ordersRepository = orders,
        // ignore: prefer_initializing_formals
        _auth = auth,
        // ignore: prefer_initializing_formals
        _session = session,
        _fallbackAccessToken = assistantAccessToken,
        _location = location ?? const DeviceLocationSource(),
        _locationStore = deliveryLocationStore ??
            SharedPreferencesDeliveryLocationStore(),
        _clock = clock ?? DateTime.now,
        // ignore: prefer_initializing_formals
        _pollingEnabled = pollingEnabled;

  final CatalogRepository _repository;
  final AssistantRepository? _assistantRepository;
  final CheckoutRepository? _checkout;
  final OrdersRepository? _ordersRepository;
  final AuthRepository? _auth;
  final SessionController? _session;
  final LocationSource _location;
  final DeliveryLocationStore _locationStore;
  final String? _fallbackAccessToken;
  final DateTime Function() _clock;
  final bool _pollingEnabled;

  /// Newest usable access token, read at call time so a refreshed token or a
  /// sign-in from inside the conversation is picked up without a rebuild.
  String? get assistantAccessToken =>
      _session?.session?.accessToken ?? _fallbackAccessToken;

  AssistantRepository? get assistantRepository => _assistantRepository;
  DeliveryLocationStore get locationStore => _locationStore;
  LocationSource get locationSource => _location;

  static const String welcomeText =
      'أهلاً بك في سفرة. يمكنك البحث في القوائم المنشورة، وإذا كان المساعد مفعلاً سأحاول مساعدتك بالحوار أيضاً.';

  final List<ChatEntry> _entries = [const ChatEntry(text: welcomeText, isUser: false)];
  final List<Map<String, String>> _assistantHistory = [];
  final Map<String, DraftOrderLine> _draftLines = {};

  bool _isSending = false;
  String? _draftBranchId;
  ChatMode _mode = ChatMode.auto;
  bool _assistantAvailable = false;
  bool _assistantStreaming = false;
  bool _assistantChecked = false;
  bool _isCheckingOut = false;
  String? _checkoutError;
  String? _orderKey;
  OrderQuote? _lastQuote;
  String? _quoteSignature;
  OrderRecord? _lastOrder;
  DeliveryTracking? _lastTracking;
  SavedDeliveryLocation? _savedLocation;
  CatalogSearchFilters _filters = const CatalogSearchFilters();
  List<String> _couponCodes = const [];
  int _loyaltyPoints = 0;
  BranchServiceStatus? _branchStatus;
  AuthProfile? _profile;
  String? _profileError;
  bool _isLoadingProfile = false;

  final List<OrderRecord> _orders = [];
  String? _orderError;
  OrderRecord? _selectedOrder;
  Timer? _pollTimer;
  String? _pollOrderId;
  int _pollFailures = 0;
  int _keySequence = 0;

  static const Duration pollInterval = Duration(seconds: 5);

  List<ChatEntry> get entries => List.unmodifiable(_entries);
  List<DraftOrderLine> get draftLines => List.unmodifiable(_draftLines.values);
  bool get isSending => _isSending;
  bool get hasDraft => _draftLines.isNotEmpty;
  ChatMode get mode => _mode;
  bool get assistantAvailable => _assistantAvailable;
  bool get isSignedIn => _session?.isSignedIn ?? false;
  AuthRepository? get authRepository => _auth;
  bool get isCheckingOut => _isCheckingOut;
  String? get checkoutError => _checkoutError;
  bool get locationIsDevice => _location.isDeviceLocation;
  OrderQuote? get lastQuote => _lastQuote;
  OrderRecord? get lastOrder => _lastOrder;
  DeliveryTracking? get lastTracking => _lastTracking;
  SavedDeliveryLocation? get savedLocation => _savedLocation;
  CatalogSearchFilters get filters => _filters;
  BranchServiceStatus? get branchStatus => _branchStatus;
  AuthProfile? get profile => _profile;
  String? get profileError => _profileError;
  bool get isLoadingProfile => _isLoadingProfile;
  List<OrderRecord> get orders => List.unmodifiable(_orders);
  String? get orderError => _orderError;
  OrderRecord? get selectedOrder => _selectedOrder;
  bool get isPolling => _pollTimer != null;
  Duration get nextPollDelay => trackingPollDelay(
    orderStatus: _lastTracking?.orderStatus,
    failures: _pollFailures,
  );

  void setMode(ChatMode mode) {
    if (_mode == mode) return;
    _mode = mode;
    notifyListeners();
  }

  void setFilters(CatalogSearchFilters filters) {
    _filters = filters;
    notifyListeners();
  }

  int quantityFor(String itemId) => _draftLines[itemId]?.quantity ?? 0;

  /// Loads the persisted session and delivery point once at startup.
  Future<void> restore() async {
    await _session?.restore();
    try {
      _savedLocation = await _locationStore.read();
    } catch (_) {
      _savedLocation = null;
    }
    await _ensureAssistantChecked();
    notifyListeners();
  }

  Future<void> setDeliveryLocation(SavedDeliveryLocation location) async {
    await _locationStore.save(location);
    _savedLocation = location;
    _invalidateQuote();
    notifyListeners();
  }

  Future<void> _ensureAssistantChecked() async {
    final repository = _assistantRepository;
    if (_assistantChecked || repository == null) return;
    _assistantChecked = true;
    try {
      final caps = await repository.capabilities(
        accessToken: assistantAccessToken,
      );
      _assistantAvailable = caps.chat;
      _assistantStreaming = caps.streaming;
    } catch (_) {
      _assistantAvailable = false;
    }
    notifyListeners();
  }

  Future<AssistantChatResult> _chatWithAssistant(
    String message,
    String token,
  ) async {
    final repository = _assistantRepository!;
    final history = List<Map<String, String>>.from(_assistantHistory);
    try {
      return await repository.chat(
        message: message,
        history: history,
        accessToken: token,
      );
    } on AssistantApiException catch (error) {
      if (error.statusCode != 401) rethrow;
      final refreshed = await _refreshAccessToken();
      if (refreshed == null || refreshed == token) rethrow;
      return repository.chat(
        message: message,
        history: history,
        accessToken: refreshed,
      );
    }
  }

  Future<String?> _refreshAccessToken() async {
    try {
      return await _session?.token(forceRefresh: true);
    } on AuthException {
      return null;
    }
  }

  Future<void> send(String text) async {
    final query = text.trim();
    if (query.isEmpty || _isSending) return;

    _entries.add(ChatEntry(text: query, isUser: true));
    _isSending = true;
    notifyListeners();

    try {
      await _ensureAssistantChecked();
      final token = assistantAccessToken;
      final preferAssistant = _mode == ChatMode.assistant ||
          (_mode == ChatMode.auto && _assistantAvailable && token != null);
      if (preferAssistant && _assistantRepository != null && token != null) {
        if (_assistantStreaming) {
          final historyForRequest = List<Map<String, String>>.from(_assistantHistory);
          _assistantHistory.add({'role': 'user', 'content': query});
          final buffer = StringBuffer();
          _entries.add(const ChatEntry(text: '...', isUser: false));
          try {
            await for (final chunk in _assistantRepository.chatStream(
              message: query,
              history: historyForRequest,
              accessToken: token,
            )) {
              buffer.write(chunk);
              if (_entries.isNotEmpty && !_entries.last.isUser) {
                _entries.removeLast();
              }
              _entries.add(ChatEntry(text: buffer.toString(), isUser: false));
              notifyListeners();
            }
          } on AssistantApiException {
            // Keep partial answer visible if any; record it so context is not lost.
            if (buffer.isNotEmpty) {
              _assistantHistory.add({'role': 'assistant', 'content': buffer.toString()});
              if (_assistantHistory.length > 8) {
                _assistantHistory.removeRange(0, _assistantHistory.length - 8);
              }
              return;
            }
            rethrow;
          } catch (_) {
            if (buffer.isNotEmpty) {
              _assistantHistory.add({'role': 'assistant', 'content': buffer.toString()});
              if (_assistantHistory.length > 8) {
                _assistantHistory.removeRange(0, _assistantHistory.length - 8);
              }
              return;
            }
            throw const AssistantApiException(AssistantApiFailure.connection);
          }
          final finalText = buffer.toString().trim().isEmpty
              ? 'لم يصل رد من المساعد.'
              : buffer.toString();
          if (buffer.toString().trim().isEmpty) {
            if (_entries.isNotEmpty && !_entries.last.isUser) {
              _entries.removeLast();
            }
            _entries.add(ChatEntry(text: finalText, isUser: false));
          }
          _assistantHistory.add({'role': 'assistant', 'content': finalText});
          if (_assistantHistory.length > 8) {
            _assistantHistory.removeRange(0, _assistantHistory.length - 8);
          }
          return;
        }
        final result = await _chatWithAssistant(query, token);
        _assistantHistory.add({'role': 'user', 'content': query});
        _assistantHistory.add({'role': 'assistant', 'content': result.answer});
        if (_assistantHistory.length > 8) {
          _assistantHistory.removeRange(0, _assistantHistory.length - 8);
        }
        _entries.add(ChatEntry(text: result.answer, isUser: false));
        return;
      }

      final results = await _repository.search(query, filters: _filters);
      _entries.add(
        ChatEntry(
          text: results.isEmpty
              ? 'لم أجد نتيجة مطابقة في القوائم المنشورة.'
              : 'وجدت هذه النتائج المطابقة من بيانات المطاعم المنشورة:',
          results: results,
          isUser: false,
        ),
      );
    } on AssistantApiException catch (error) {
      try {
        final results = await _repository.search(query, filters: _filters);
        final fallback = switch (error.failure) {
          AssistantApiFailure.unavailable =>
            'المساعد غير متاح حالياً، سأبحث لك في القوائم المنشورة.',
          AssistantApiFailure.timeout =>
            'استغرق المساعد وقتاً طويلاً، سأبحث لك في القوائم المنشورة.',
          _ => 'تعذر استخدام المساعد الآن، سأبحث لك في القوائم المنشورة.',
        };
        _entries.add(ChatEntry(text: fallback, isUser: false));
        _entries.add(
          ChatEntry(
            text: results.isEmpty
                ? 'لم أجد نتيجة مطابقة في القوائم المنشورة.'
                : 'وجدت هذه النتائج المطابقة من بيانات المطاعم المنشورة:',
            results: results,
            isUser: false,
          ),
        );
      } catch (_) {
        _entries.add(
          const ChatEntry(
            text: 'تعذر إكمال طلبك حالياً. حاول مرة أخرى.',
            isUser: false,
            isError: true,
          ),
        );
      }
    } on CatalogApiException catch (error) {
      final message = switch (error.failure) {
        CatalogApiFailure.connection =>
          'تعذر الاتصال بالخدمة. تحقق من اتصالك وحاول مجدداً.',
        CatalogApiFailure.timeout =>
          'استغرق البحث وقتاً أطول من المتوقع. حاول مرة أخرى.',
        CatalogApiFailure.http =>
          error.detail ?? 'تعذر إكمال البحث (رمز الخدمة ${error.statusCode ?? 'غير معروف'}).',
        CatalogApiFailure.malformedResponse =>
          'تعذر قراءة نتائج البحث. حاول مرة أخرى لاحقاً.',
      };
      _entries.add(ChatEntry(text: message, isUser: false, isError: true));
    } finally {
      _isSending = false;
      notifyListeners();
    }
  }

  DraftAddResult addToDraft(CatalogSearchResult item) {
    if (!item.isAvailable) return DraftAddResult.unavailable;
    if (!item.canAdd) return DraftAddResult.closedBranch;
    if (_draftBranchId != null && _draftBranchId != item.branchId) {
      return DraftAddResult.differentBranch;
    }

    _draftBranchId = item.branchId;
    _invalidateQuote();
    final current = _draftLines[item.itemId];
    _draftLines[item.itemId] = DraftOrderLine(
      item: item,
      quantity: (current?.quantity ?? 0) + 1,
    );
    _entries.add(
      ChatEntry(text: 'أضفت ${item.itemName} إلى مسودة طلبك.', isUser: false),
    );
    notifyListeners();
    return DraftAddResult.added;
  }

  void changeDraftQuantity(String itemId, int change) {
    final current = _draftLines[itemId];
    if (current == null || change == 0) return;

    final newQuantity = current.quantity + change;
    if (newQuantity <= 0) {
      _draftLines.remove(itemId);
    } else {
      _draftLines[itemId] = current.withQuantity(newQuantity);
    }
    if (_draftLines.isEmpty) _draftBranchId = null;
    _invalidateQuote();
    notifyListeners();
  }

  /// Explicit remove action used by the draft sheet.
  void removeDraftLine(String itemId) {
    if (_draftLines.remove(itemId) == null) return;
    if (_draftLines.isEmpty) _draftBranchId = null;
    _invalidateQuote();
    notifyListeners();
  }

  void _invalidateQuote() {
    _lastQuote = null;
    _quoteSignature = null;
    // Any payload change invalidates the previous key: the backend replays an
    // identical payload hash when the same key is reused.
    _orderKey = null;
  }

  /// Checks branch state through `/branches/{id}/status` before checkout.
  Future<bool> checkBranchOrderability(String? branchId) async {
    final id = branchId ?? _draftBranchId;
    final repository = _repository;
    if (id == null) return false;
    try {
      final status = await repository.branchStatus(id);
      _branchStatus = status;
      if (!status.canAcceptOrders) {
        _checkoutError = status.reason ?? 'الفرع لا يقبل الطلبات حالياً.';
      } else {
        _checkoutError = null;
      }
    } on CatalogApiException {
      // A transient status failure must not invent a closed branch; the quote
      // endpoint remains authoritative.
      _branchStatus = null;
      _checkoutError = null;
    }
    notifyListeners();
    return _branchStatus?.canAcceptOrders ?? true;
  }

  // ----- authentication -------------------------------------------------

  /// Clears conversation, draft and prior session state and re-probes the
  /// assistant so a fresh token takes effect without reopening the screen.
  void _resetAfterAuthChange() {
    _entries
      ..clear()
      ..add(const ChatEntry(text: welcomeText, isUser: false));
    _assistantHistory.clear();
    _draftLines.clear();
    _draftBranchId = null;
    _invalidateQuote();
    _lastOrder = null;
    _lastTracking = null;
    _profile = null;
    _profileError = null;
    _isLoadingProfile = false;
    stopPolling();
    _assistantChecked = false;
    _assistantAvailable = false;
  }

  AuthFlowOutcome _authError(AuthException error) => AuthFlowOutcome(
    AuthFlowStatus.error,
    message: authFailureMessage(error.failure, detail: error.detail),
  );

  Future<AuthFlowOutcome> _completeSignIn(AuthSession session) async {
    _resetAfterAuthChange();
    _entries.add(
      const ChatEntry(
        text: 'تم تسجيل الدخول. يمكنك الآن تأكيد الطلب ومتابعته.',
        isUser: false,
      ),
    );
    await _ensureAssistantChecked();
    notifyListeners();
    return const AuthFlowOutcome(AuthFlowStatus.signedIn);
  }

  Future<AuthFlowOutcome> login({
    required String phone,
    required String password,
  }) async {
    final repository = _auth;
    if (repository == null || _session == null) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'تسجيل الدخول غير مهيأ في هذا الإصدار.',
      );
    }
    try {
      final session = await repository.login(phone: phone, password: password);
      return await _completeSignIn(session);
    } on AuthException catch (error) {
      if (error.failure == AuthFailure.mfaRequired) {
        final challenge = MfaChallenge(
          token: error.challengeToken ?? '',
          expiresIn: error.expiresIn ?? 300,
          issuedAt: _clock(),
        );
        return AuthFlowOutcome(
          AuthFlowStatus.mfaRequired,
          challenge: challenge,
          message: authFailureMessage(AuthFailure.mfaRequired),
        );
      }
      return _authError(error);
    } catch (_) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'تعذّر إكمال الدخول حالياً.',
      );
    }
  }

  /// Kept for callers that only need an error string.
  Future<String?> signIn(String phone, String password) async {
    final result = await login(phone: phone, password: password);
    return result.ok ? null : result.message;
  }


  Future<AuthFlowOutcome> loginCourier({
    required String username,
    required String password,
  }) async {
    final repository = _auth;
    if (repository == null || _session == null) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'تسجيل الدخول غير متاح حالياً.',
      );
    }
    try {
      final session = await repository.loginCourier(
        username: username,
        password: password,
      );
      return await _completeSignIn(session);
    } on AuthException catch (error) {
      return AuthFlowOutcome(
        AuthFlowStatus.error,
        message: error.failure == AuthFailure.invalidCredentials
            ? 'اسم المستخدم أو كلمة المرور غير صحيحة، أو أن الحساب غير مفعّل كمندوب.'
            : authFailureMessage(error.failure, detail: error.detail),
      );
    } catch (_) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'تعذّر تسجيل دخول المندوب حالياً.',
      );
    }
  }

  Future<AuthFlowOutcome> register({
    required String phone,
    required String password,
  }) async {
    final repository = _auth;
    if (repository == null) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'التسجيل غير مهيأ في هذا الإصدار.',
      );
    }
    try {
      await repository.register(phone: phone, password: password);
      return const AuthFlowOutcome(
        AuthFlowStatus.mfaRequired,
        message: 'أرسلنا رمز تحقق إلى هاتفك. أدخله لإتمام التسجيل.',
      );
    } on AuthException catch (error) {
      return _authError(error);
    } catch (_) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'تعذّر إكمال التسجيل حالياً.',
      );
    }
  }

  Future<AuthFlowOutcome> verifyPhone({
    required String phone,
    required String code,
  }) async {
    final repository = _auth;
    if (repository == null) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'التحقق غير مهيأ في هذا الإصدار.',
      );
    }
    try {
      await repository.verifyPhone(phone: phone, code: code);
      return const AuthFlowOutcome(
        AuthFlowStatus.phoneVerified,
        message: 'تم تأكيد رقم الهاتف. سجّل الدخول بالمتابعة.',
      );
    } on AuthException catch (error) {
      return _authError(error);
    } catch (_) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'تعذّر التحقق من الرمز حالياً.',
      );
    }
  }

  Future<AuthFlowOutcome> resendOtp({required String phone}) async {
    final repository = _auth;
    if (repository == null) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'إعادة الإرسال غير مهيأة في هذا الإصدار.',
      );
    }
    try {
      await repository.resendOtp(phone: phone);
      return const AuthFlowOutcome(
        AuthFlowStatus.mfaRequired,
        message: 'تم إرسال رمز جديد.',
      );
    } on AuthException catch (error) {
      return _authError(error);
    } catch (_) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'تعذّر إرسال الرمز حالياً.',
      );
    }
  }

  Future<AuthFlowOutcome> verifyMfa({
    required String challengeToken,
    required String code,
  }) async {
    final repository = _auth;
    if (repository == null) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'التحقق بخطوتين غير مهيأ في هذا الإصدار.',
      );
    }
    try {
      final session = await repository.verifyMfa(
        challengeToken: challengeToken,
        code: code,
      );
      return await _completeSignIn(session);
    } on AuthException catch (error) {
      return _authError(error);
    } catch (_) {
      return const AuthFlowOutcome(
        AuthFlowStatus.error,
        message: 'تعذّر إكمال التحقق حالياً.',
      );
    }
  }

  Future<void> signOut() async {
    final refreshToken = _session?.session?.refreshToken;
    _session?.invalidate();
    _resetAfterAuthChange();
    notifyListeners();
    final repository = _auth;
    if (repository != null && refreshToken != null) {
      try {
        await repository.logout(refreshToken: refreshToken);
      } catch (_) {
        // Local sign-out always wins; a server failure is non-fatal.
      }
    }
    await _ensureAssistantChecked();
  }

  /// Loads the authenticated profile from `/auth/me` for the account sheet.
  /// A failed refresh already invalidates the session inside the repository;
  /// the error here is only for display.
  Future<void> loadProfile() async {
    final repository = _auth;
    if (repository == null || !isSignedIn) return;
    _isLoadingProfile = true;
    _profileError = null;
    notifyListeners();
    try {
      _profile = await repository.me();
    } on AuthException catch (error) {
      _profileError = authFailureMessage(error.failure, detail: error.detail);
    } catch (_) {
      _profileError = 'تعذّر تحميل بيانات الحساب حالياً.';
    } finally {
      _isLoadingProfile = false;
      notifyListeners();
    }
  }

  // ----- server-authoritative checkout ----------------------------------

  List<({String itemId, int quantity})> get _orderItems => [
    for (final line in _draftLines.values)
      (itemId: line.item.itemId, quantity: line.quantity),
  ];

  String _signature({
    required String branchId,
    required String address,
    required double latitude,
    required double longitude,
    required List<String> coupons,
    required int points,
  }) =>
      jsonEncode({
        'branch': branchId,
        'items': [
          for (final line in _draftLines.values)
            {'id': line.item.itemId, 'q': line.quantity},
        ],
        'address': address.trim(),
        'lat': latitude.toStringAsFixed(6),
        'lng': longitude.toStringAsFixed(6),
        'coupons': coupons,
        'points': points,
      });

  String _newIdempotencyKey() =>
      'app-${_clock().microsecondsSinceEpoch}-${_keySequence++}-'
      '${Random.secure().nextInt(1 << 30).toRadixString(36)}';

  Future<bool> _performQuote({
    required String branchId,
    required String address,
    required double latitude,
    required double longitude,
    required List<String> coupons,
    required int points,
  }) async {
    final checkout = _checkout;
    if (checkout == null) return false;
    final quote = await checkout.quote(
      branchId: branchId,
      items: _orderItems,
      deliveryAddress: address,
      latitude: latitude,
      longitude: longitude,
      couponCodes: coupons,
      loyaltyPoints: points,
    );
    _lastQuote = quote;
    _couponCodes = List.unmodifiable(coupons);
    _loyaltyPoints = points;
    _quoteSignature = _signature(
      branchId: branchId,
      address: address,
      latitude: latitude,
      longitude: longitude,
      coupons: coupons,
      points: points,
    );
    // Every new quote or payload change gets a fresh key: the backend replays
    // an identical payload hash when the previous key is reused.
    _orderKey = _newIdempotencyKey();
    return true;
  }

  /// Coupon/points re-quote used by the checkout summary card.
  Future<bool> requote({
    required String deliveryAddress,
    List<String>? couponCodes,
    int? loyaltyPoints,
  }) async {
    final branchId = _draftBranchId;
    if (branchId == null || _draftLines.isEmpty || _isCheckingOut) return false;
    final coupons = normalizeCouponCodes(couponCodes ?? _couponCodes);
    final points = loyaltyPoints ?? _loyaltyPoints;
    String? validationError;
    if (!isValidDeliveryAddress(deliveryAddress)) {
      validationError = 'أدخل عنوان توصيل واضح (5 إلى 512 حرفاً).';
    } else if (coupons.length > 5) {
      validationError = 'يمكن استخدام 5 أكواد خصم كحد أقصى.';
    } else if (points < 0) {
      validationError = 'عدد النقاط لا يمكن أن يكون سالباً.';
    }
    if (validationError != null) {
      _checkoutError = validationError;
      notifyListeners();
      return false;
    }
    _isCheckingOut = true;
    _checkoutError = null;
    notifyListeners();
    try {
      final fix = await _resolveFix();
      return await _performQuote(
        branchId: branchId,
        address: deliveryAddress,
        latitude: fix.latitude,
        longitude: fix.longitude,
        coupons: coupons,
        points: points,
      );
    } on CheckoutException catch (error) {
      _checkoutError = error.message;
      return false;
    } on LocationUnavailableException catch (error) {
      _checkoutError = error.message;
      return false;
    } finally {
      _isCheckingOut = false;
      notifyListeners();
    }
  }

  Future<GeoFix> _resolveFix() async {
    final saved = _savedLocation;
    if (saved != null) return saved.toGeoFix();
    return _location.current();
  }

  /// Quote -> order -> tracking, all server-authoritative.
  Future<bool> placeOrder({
    required String deliveryAddress,
    List<String>? couponCodes,
    int? loyaltyPoints,
  }) async {
    if (_isCheckingOut) return false;
    final checkout = _checkout;
    final orders = _ordersRepository;
    if (checkout == null || orders == null) {
      _checkoutError = 'إتمام الطلب غير مهيأ في هذا الإصدار.';
      notifyListeners();
      return false;
    }
    final branchId = _draftBranchId;
    if (branchId == null || _draftLines.isEmpty) {
      _checkoutError = 'أضف صنفاً واحداً على الأقل قبل التأكيد.';
      notifyListeners();
      return false;
    }

    String? validationError;
    if (!isSignedIn) {
      validationError = 'سجّل الدخول أولاً لتأكيد الطلب.';
    } else if (!isValidDeliveryAddress(deliveryAddress)) {
      validationError = 'أدخل عنوان توصيل واضح (5 إلى 512 حرفاً).';
    } else if (_draftLines.values.any((line) => line.quantity <= 0)) {
      validationError = 'كمية الأصناف يجب أن تكون أكبر من صفر.';
    } else if (_draftLines.values.any((line) => !line.item.canAdd)) {
      validationError = 'أحد الأصناف غير متاح أو أن الفرع لا يقبل الطلبات.';
    } else if (_branchStatus != null && !_branchStatus!.canAcceptOrders) {
      validationError = _branchStatus!.reason ?? 'الفرع لا يقبل الطلبات حالياً.';
    }

    final coupons = normalizeCouponCodes(couponCodes ?? _couponCodes);
    final points = loyaltyPoints ?? _loyaltyPoints;
    if (validationError == null && coupons.length > 5) {
      validationError = 'يمكن استخدام 5 أكواد خصم كحد أقصى.';
    }
    if (validationError == null && points < 0) {
      validationError = 'عدد النقاط لا يمكن أن يكون سالباً.';
    }
    if (validationError != null) {
      _checkoutError = validationError;
      notifyListeners();
      return false;
    }

    _isCheckingOut = true;
    _checkoutError = null;
    notifyListeners();
    final items = _orderItems;
    try {
      final fix = await _resolveFix();
      final signature = _signature(
        branchId: branchId,
        address: deliveryAddress,
        latitude: fix.latitude,
        longitude: fix.longitude,
        coupons: coupons,
        points: points,
      );
      final quote = _lastQuote;
      final needsQuote = quote == null ||
          _quoteSignature != signature ||
          isQuoteExpired(quote, now: _clock());
      if (needsQuote) {
        await _performQuote(
          branchId: branchId,
          address: deliveryAddress,
          latitude: fix.latitude,
          longitude: fix.longitude,
          coupons: coupons,
          points: points,
        );
      }
      final activeQuote = _lastQuote!;
      final order = await orders.createOrder(
        quote: activeQuote,
        idempotencyKey: _orderKey!,
        items: items,
        deliveryAddress: deliveryAddress,
        latitude: fix.latitude,
        longitude: fix.longitude,
        couponCodes: coupons,
        loyaltyPoints: points,
      );
      _lastOrder = order;
      _entries.add(
        ChatEntry(
          text:
              'تم تأكيد الطلب بإجمالي ${order.total} ${order.currency}. '
              'حالته الآن: ${statusLabel(order.status)}.',
          isUser: false,
        ),
      );
      _draftLines.clear();
      _draftBranchId = null;
      _invalidateQuote();
      _lastTracking = await _fetchTrackingQuietly(orders, order.id);
      if (_pollingEnabled) startPolling(order.id);
      return true;
    } on CheckoutException catch (error) {
      _checkoutError = error.message;
      return false;
    } on ApiException catch (error) {
      _checkoutError = switch (error.failure) {
        ApiFailure.connection => 'تعذّر الاتصال بالخدمة. حاول مرة أخرى.',
        ApiFailure.timeout => 'استغرق الطلب وقتاً أطول من المتوقع.',
        ApiFailure.unauthorized => 'انتهت الجلسة. سجّل الدخول من جديد.',
        ApiFailure.malformedResponse => 'تعذّر قراءة رد الخادم.',
        ApiFailure.http => error.detail ?? 'تعذّر إنشاء الطلب.',
      };
      return false;
    } on LocationUnavailableException catch (error) {
      _checkoutError = error.message;
      return false;
    } on AuthException catch (error) {
      _checkoutError = authFailureMessage(error.failure, detail: error.detail);
      return false;
    } finally {
      _isCheckingOut = false;
      notifyListeners();
    }
  }

  // ----- orders, history and tracking -----------------------------------

  static String statusLabel(String status) => switch (status) {
    'pending' => 'بانتظار قبول المطعم',
    'accepted' => 'تم القبول',
    'preparing' => 'قيد التجهيز',
    'ready' => 'جاهز للتوصيل',
    'out_for_delivery' => 'في الطريق إليك',
    'delivered' => 'تم التسليم',
    // A failed delivery is neither delivered nor cancelled: it waits for the
    // administrative review that the server opened.
    'delivery_failed' => 'تعذّر التسليم — قيد المراجعة',
    'rejected' => 'مرفوض',
    'cancelled' => 'ملغى',
    _ => status,
  };

  Future<void> loadOrders({int limit = 20}) async {
    final orders = _ordersRepository;
    if (orders == null) return;
    _orderError = null;
    notifyListeners();
    try {
      _orders
        ..clear()
        ..addAll(await orders.listOrders(limit: limit));
    } on ApiException catch (error) {
      _orderError = error.detail ?? 'تعذّر تحميل الطلبات. حاول مجدداً.';
    } finally {
      notifyListeners();
    }
  }

  Future<void> openOrder(String orderId) async {
    final orders = _ordersRepository;
    if (orders == null) return;
    _orderError = null;
    try {
      final order = await orders.fetchOrder(orderId);
      _selectedOrder = order;
      _lastOrder = order;
      _lastTracking = await _fetchTrackingQuietly(orders, orderId);
      if (_pollingEnabled && !order.isClosed) startPolling(orderId);
    } on ApiException catch (error) {
      _orderError = error.detail ?? 'تعذّر تحميل تفاصيل الطلب.';
    } finally {
      notifyListeners();
    }
  }

  Future<bool> cancelOrder(String orderId, String reason) async {
    final orders = _ordersRepository;
    if (orders == null || reason.trim().isEmpty) return false;
    try {
      final updated = await orders.cancelOrder(orderId, reason);
      final index = _orders.indexWhere((order) => order.id == updated.id);
      if (index >= 0) _orders[index] = updated;
      if (_selectedOrder?.id == updated.id) _selectedOrder = updated;
      if (_lastOrder?.id == updated.id) _lastOrder = updated;
      if (updated.isClosed && _pollOrderId == updated.id) stopPolling();
      _orderError = null;
      notifyListeners();
      return true;
    } on ApiException catch (error) {
      _orderError = error.detail ?? 'تعذّر إلغاء الطلب. حاول مجدداً.';
      notifyListeners();
      return false;
    }
  }

  void startPolling([String? orderId]) {
    final id = orderId ?? _lastOrder?.id;
    if (id == null) return;
    _pollOrderId = id;
    _pollFailures = 0;
    _schedulePoll(nextPollDelay);
    notifyListeners();
  }

  void stopPolling() {
    _pollTimer?.cancel();
    _pollTimer = null;
    _pollOrderId = null;
    _pollFailures = 0;
  }

  void _schedulePoll(Duration delay) {
    _pollTimer?.cancel();
    _pollTimer = Timer(delay, _onPollTick);
  }

  void _onPollTick() {
    _pollTimer = null;
    unawaited(pollOnce());
  }

  /// One tracking refresh. Exposed so retry/backoff can be tested without
  /// waiting for real timers or platform connectivity.
  Future<void> pollOnce() async {
    final orders = _ordersRepository;
    final id = _pollOrderId ?? _lastOrder?.id;
    if (orders == null || id == null) return;

    final DeliveryTracking tracking;
    try {
      tracking = await orders.fetchDelivery(id);
    } on ApiException catch (error) {
      if (error.statusCode == 404) {
        // No courier has taken the order yet: the expected answer before an
        // assignment, not a connectivity failure. Backing off here would slow
        // down exactly the screen that must notice the courier being assigned.
        _pollFailures = 0;
        if (_pollTimer == null) {
          _schedulePoll(
            trackingPollDelay(orderStatus: _lastTracking?.orderStatus),
          );
        }
        notifyListeners();
        return;
      }
      _scheduleFailedPoll();
      return;
    } catch (_) {
      _scheduleFailedPoll();
      return;
    }

    _lastTracking = tracking;
    OrderRecord? order;
    try {
      order = await orders.fetchOrder(id);
      _lastOrder = order;
    } on ApiException {
      // The delivery read succeeded, so the map is current: a failed order read
      // must not discard that fix nor be counted as a connectivity failure.
    }
    if ((order?.isClosed ?? false) || tracking.isTerminal) {
      stopPolling();
    } else {
      _pollFailures = 0;
      if (_pollTimer == null) {
        _schedulePoll(trackingPollDelay(orderStatus: tracking.orderStatus));
      }
    }
    notifyListeners();
  }

  /// Counts a failed refresh, backs off and keeps the loop alive.
  void _scheduleFailedPoll() {
    _pollFailures += 1;
    if (_pollTimer == null) _schedulePoll(nextPollDelay);
    notifyListeners();
  }

  Future<void> refreshTracking() async {
    final orders = _ordersRepository;
    final order = _lastOrder;
    if (orders == null || order == null) return;
    _lastTracking = await _fetchTrackingQuietly(orders, order.id);
    final refreshed = await _fetchOrderQuietly(orders, order.id);
    if (refreshed != null) _lastOrder = refreshed;
    notifyListeners();
  }

  Future<DeliveryTracking?> _fetchTrackingQuietly(
    OrdersRepository orders,
    String orderId,
  ) async {
    try {
      return await orders.fetchDelivery(orderId);
    } on ApiException {
      // No courier assigned yet (404) or transient failure: not an error for
      // the customer, the order itself was created successfully.
      return null;
    }
  }

  Future<OrderRecord?> _fetchOrderQuietly(
    OrdersRepository orders,
    String orderId,
  ) async {
    try {
      return await orders.fetchOrder(orderId);
    } on ApiException {
      return null;
    }
  }

  @override
  void dispose() {
    stopPolling();
    _repository.dispose();
    _assistantRepository?.dispose();
    _checkout?.close();
    _ordersRepository?.close();
    _auth?.dispose();
    super.dispose();
  }
}
