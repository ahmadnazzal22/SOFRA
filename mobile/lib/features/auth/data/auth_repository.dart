import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import '../../../core/api_client.dart';

/// Every failure the sign-in flow can present to the customer.
///
/// The enum is exhaustive on purpose: the UI maps each case to an actionable
/// Arabic message instead of showing a raw HTTP status.
enum AuthFailure {
  connection,
  timeout,
  invalidCredentials,
  mfaRequired,
  mfaExpired,
  invalidCode,
  invalidPhone,
  weakPassword,
  rateLimited,
  unavailable,
  http,
}

class AuthException implements Exception {
  const AuthException(
    this.failure, {
    this.statusCode,
    this.challengeToken,
    this.expiresIn,
    this.detail,
  });

  final AuthFailure failure;
  final int? statusCode;

  /// Set when [failure] is [AuthFailure.mfaRequired].
  final String? challengeToken;

  /// Lifetime (in seconds) of the MFA challenge returned by the server.
  final int? expiresIn;

  /// Server-provided detail, when it is safe to display. Never contains tokens.
  final String? detail;

  @override
  String toString() => 'AuthException($failure, status: $statusCode)';
}

/// Human-readable, token-free message for every auth failure.
String authFailureMessage(AuthFailure failure, {String? detail}) {
  final serverDetail = detail?.trim();
  if (serverDetail != null && serverDetail.isNotEmpty) return serverDetail;
  return switch (failure) {
    AuthFailure.connection =>
      'تعذّر الاتصال بالخدمة. تحقق من اتصالك وحاول مجدداً.',
    AuthFailure.timeout => 'استغرق الدخول وقتاً أطول من المتوقع.',
    AuthFailure.invalidCredentials => 'رقم الهاتف أو كلمة المرور غير صحيحة.',
    AuthFailure.mfaRequired => 'هذا الحساب يحتاج تحققاً بخطوتين.',
    AuthFailure.mfaExpired =>
      'انتهت صلاحية رمز التحقق بخطوتين. سجّل الدخول من جديد.',
    AuthFailure.invalidCode => 'رمز التحقق غير صحيح. حاول مجدداً.',
    AuthFailure.invalidPhone => 'رقم الهاتف غير صالح. استخدم الصيغة الدولية.',
    AuthFailure.weakPassword => 'كلمة المرور قصيرة جداً (12 حرفاً على الأقل).',
    AuthFailure.rateLimited => 'محاولات كثيرة. انتظر قليلاً ثم حاول مجدداً.',
    AuthFailure.unavailable => 'خدمة التحقق غير متاحة حالياً. حاول لاحقاً.',
    AuthFailure.http => 'تعذّر إكمال الطلب حالياً.',
  };
}

class AuthSession {
  const AuthSession({
    required this.accessToken,
    required this.refreshToken,
    required this.expiresIn,
    required this.sessionId,
  });

  factory AuthSession.fromJson(Map<String, dynamic> json) {
    final access = json['access_token'];
    final refresh = json['refresh_token'];
    final sessionId = json['session_id'];
    if (access is! String || refresh is! String || sessionId is! String) {
      throw const FormatException('Invalid token response.');
    }
    return AuthSession(
      accessToken: access,
      refreshToken: refresh,
      expiresIn: (json['expires_in'] as num?)?.toInt() ?? 120,
      sessionId: sessionId,
    );
  }

  final String accessToken;
  final String refreshToken;
  final int expiresIn;
  final String sessionId;

  Map<String, dynamic> toStorage() => {
    'access_token': accessToken,
    'refresh_token': refreshToken,
    'expires_in': expiresIn,
    'session_id': sessionId,
  };

  factory AuthSession.fromStorage(Map<String, dynamic> json) =>
      AuthSession.fromJson(json);
}

/// The MFA challenge issued by `/auth/login` when a second factor is required.
class MfaChallenge {
  const MfaChallenge({
    required this.token,
    required this.expiresIn,
    required this.issuedAt,
  });

  factory MfaChallenge.fromJson(
    Map<String, dynamic> json, {
    DateTime? now,
  }) {
    final token = json['challenge_token'];
    if (token is! String || token.isEmpty) {
      throw const FormatException('Invalid MFA challenge.');
    }
    final issuedAt = now ?? DateTime.now();
    return MfaChallenge(
      token: token,
      expiresIn: (json['expires_in'] as num?)?.toInt() ?? 300,
      issuedAt: issuedAt,
    );
  }

  final String token;
  final int expiresIn;
  final DateTime issuedAt;

  DateTime get expiresAt => issuedAt.add(Duration(seconds: expiresIn));

  Duration remaining({DateTime? now}) {
    final left = expiresAt.difference(now ?? DateTime.now());
    return left.isNegative ? Duration.zero : left;
  }

  bool isExpired({DateTime? now}) => remaining(now: now) == Duration.zero;
}

class AuthProfile {
  const AuthProfile({
    required this.id,
    required this.phone,
    required this.status,
    this.globalRole,
    this.phoneVerified = false,
    this.username,
    this.fullName,
  });

  final String id;
  final String phone;
  final String status;
  final String? globalRole;
  final bool phoneVerified;
  final String? username;
  final String? fullName;

  factory AuthProfile.fromJson(Map<String, dynamic> json) {
    final id = json['id'];
    final phone = json['phone_e164'];
    final status = json['status'];
    if (id is! String || status is! String) {
      throw const FormatException('Invalid profile response.');
    }
    return AuthProfile(
      id: id,
      phone: phone is String ? phone : '',
      status: status,
      globalRole: json['global_role'] as String?,
      phoneVerified: json['phone_verified_at'] != null,
      username: json['username'] as String?,
      fullName: json['full_name'] as String?,
    );
  }
}

/// Injectable secure-storage seam. No token is ever logged or exposed to UI.
abstract interface class TokenStorage {
  Future<Map<String, dynamic>?> read();
  Future<void> write(Map<String, dynamic> session);
  Future<void> clear();
}

class FlutterSecureTokenStorage implements TokenStorage {
  const FlutterSecureTokenStorage({FlutterSecureStorage? storage})
    : _storage = storage ?? const FlutterSecureStorage();

  static const String key = 'sofra.session.v1';

  final FlutterSecureStorage _storage;

  @override
  Future<Map<String, dynamic>?> read() async {
    final raw = await _storage.read(key: key);
    if (raw == null || raw.isEmpty) return null;
    try {
      final decoded = jsonDecode(raw);
      return decoded is Map<String, dynamic> ? decoded : null;
    } on FormatException {
      return null;
    }
  }

  @override
  Future<void> write(Map<String, dynamic> session) =>
      _storage.write(key: key, value: jsonEncode(session));

  @override
  Future<void> clear() => _storage.delete(key: key);
}

/// Holds the signed-in session and hands out access tokens.
///
/// * Tokens are persisted through an injectable [TokenStorage].
/// * Access tokens expire after 120s. [token] refreshes ~15s before expiry and
///   a timer proactively rotates the token while the app is alive.
/// * Concurrent callers share one refresh future, so a burst of 401s cannot
///   rotate the token twice. Only a terminal 401 rejection invalidates the
///   session; transient failures (connection/timeout/429/5xx) keep the
///   session and retry on a bounded timer.
class SessionController extends ChangeNotifier {
  SessionController({
    AuthRepository? repository,
    TokenStorage? storage,
    DateTime Function()? clock,
    Duration? refreshLeadTime,
    bool autoRefresh = true,
  })  :
        // ignore: prefer_initializing_formals
        _repository = repository,
        _storage = storage ?? const FlutterSecureTokenStorage(),
        _now = clock ?? DateTime.now,
        _refreshLeadTime = refreshLeadTime ?? const Duration(seconds: 15),
        // ignore: prefer_initializing_formals
        _autoRefresh = autoRefresh;

  AuthRepository? _repository;
  final TokenStorage _storage;
  final DateTime Function() _now;
  final Duration _refreshLeadTime;
  final bool _autoRefresh;

  /// Consecutive transient refresh failures (connection/timeout/429/5xx).
  /// Reset on every successful rotation; bounded so a dead backend cannot
  /// spin the timer forever. The session itself is kept: only a terminal
  /// rejection (401) may discard the 72-hour refresh credential.
  int _transientRefreshRetries = 0;
  static const int _maxTransientRefreshRetries = 15;
  static const Duration _transientRefreshRetryDelay = Duration(seconds: 20);

  AuthSession? _session;
  DateTime? _expiresAt;
  Timer? _refreshTimer;
  Future<AuthSession?>? _refreshInFlight;
  bool _restored = false;

  AuthRepository? get repository => _repository;
  bool get isSignedIn => _session != null;
  AuthSession? get session => _session;
  DateTime? get expiresAt => _expiresAt;
  bool get restored => _restored;

  /// True once the token is inside the proactive refresh window or expired.
  bool get needsRefresh {
    final expires = _expiresAt;
    if (expires == null) return false;
    return !_now().isBefore(expires.subtract(_refreshLeadTime));
  }

  /// Late binding avoids a circular construction with the HTTP repository.
  void setRepository(AuthRepository repository) {
    _repository = repository;
  }

  /// Loads a previously persisted session. Safe to call once at startup.
  Future<void> restore() async {
    if (_restored) return;
    _restored = true;
    try {
      final stored = await _storage.read();
      if (stored == null) return;
      final restored = AuthSession.fromStorage(stored);
      final savedAt = stored['expires_at'];
      final expiresAt = savedAt is String
          ? DateTime.tryParse(savedAt)
          : _now().add(Duration(seconds: restored.expiresIn));
      // An expired access token is not a dead session: the refresh token
      // lives far longer (72h server-side) than the 120s access token.
      // Keep the session; token()/_armRefresh refreshes on first use.
      _apply(restored, expiresAt: expiresAt, notify: false);
      notifyListeners();
    } catch (_) {
      // A corrupt or inaccessible store is equivalent to being signed out.
      await clearStorage();
    }
  }

  void setSession(AuthSession? session, {DateTime? expiresAt}) {
    _apply(session, expiresAt: expiresAt, notify: true);
  }

  void _apply(AuthSession? session, {DateTime? expiresAt, required bool notify}) {
    _session = session;
    if (session != null) _transientRefreshRetries = 0;
    _expiresAt = session == null
        ? null
        : expiresAt ?? _now().add(Duration(seconds: session.expiresIn));
    if (session != null) {
      unawaited(
        _storage.write({
          ...session.toStorage(),
          'expires_at': _expiresAt!.toUtc().toIso8601String(),
        }).catchError((_) {}),
      );
    } else {
      unawaited(clearStorage());
    }
    _armRefresh();
    if (notify) notifyListeners();
  }

  void _armRefresh() {
    _refreshTimer?.cancel();
    _refreshTimer = null;
    if (!_autoRefresh || _session == null || _expiresAt == null) return;
    final delay = _expiresAt!.difference(_now()) - _refreshLeadTime;
    if (delay <= Duration.zero) {
      // Already inside the refresh window (e.g. restored after the 120s
      // access token lapsed): rotate now instead of leaving a dead token.
      _refreshTimer = Timer(Duration.zero, () {
        unawaited(token(forceRefresh: true).catchError((_) async => null));
      });
      return;
    }
    _refreshTimer = Timer(delay, () {
      unawaited(token(forceRefresh: true).catchError((_) async => null));
    });
  }

  /// Schedules a bounded retry after a transient refresh failure. The
  /// session is deliberately kept: a dropped connection or a 429 must not
  /// discard a still-valid 72-hour refresh credential.
  void _armRefreshRetry() {
    _refreshTimer?.cancel();
    _refreshTimer = null;
    if (!_autoRefresh || _session == null) return;
    if (_transientRefreshRetries >= _maxTransientRefreshRetries) return;
    _transientRefreshRetries++;
    _refreshTimer = Timer(_transientRefreshRetryDelay, () {
      unawaited(token(forceRefresh: true).catchError((_) async => null));
    });
  }

  /// Only a terminal rejection (401: unknown/revoked/reused refresh token)
  /// may discard the session. Connection, timeout, rate-limit and 5xx
  /// failures are transient and must be retried, not punished with logout.
  bool _isTerminalRefreshFailure(AuthException failure) =>
      failure.statusCode == 401 ||
      failure.failure == AuthFailure.invalidCredentials;

  /// Invalidates local state (and storage) after a failed refresh or a 401.
  void invalidate({bool notify = true}) {
    if (_session == null && _expiresAt == null) {
      // Still clear persisted tokens: they may be the ones that just failed.
      unawaited(clearStorage());
      return;
    }
    _apply(null, notify: notify);
  }

  Future<void> clearStorage() async {
    try {
      await _storage.clear();
    } catch (_) {
      // Storage may be unavailable on a locked device; local state still clears.
    }
  }

  Future<String?> token({bool forceRefresh = false}) async {
    final current = _session;
    if (current == null) return null;
    if (!forceRefresh && !needsRefresh) return current.accessToken;
    return _refresh(current);
  }

  Future<String?> _refresh(AuthSession current) async {
    final inFlight = _refreshInFlight;
    if (inFlight != null) return (await inFlight)?.accessToken;
    final repository = _repository;
    if (repository == null) {
      invalidate();
      return null;
    }
    final future = repository.refresh(current.refreshToken);
    _refreshInFlight = future;
    try {
      final next = await future;
      _apply(next, notify: true);
      return next.accessToken;
    } on AuthException catch (failure) {
      if (_isTerminalRefreshFailure(failure)) {
        invalidate();
      } else {
        _armRefreshRetry();
      }
      return null;
    } catch (_) {
      _armRefreshRetry();
      return null;
    } finally {
      _refreshInFlight = null;
    }
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    super.dispose();
  }
}

abstract interface class AuthRepository {
  Future<AuthSession> login({
    required String phone,
    required String password,
  });

  Future<AuthSession> loginCourier({
    required String username,
    required String password,
  });

  Future<void> register({required String phone, required String password});

  Future<AuthProfile> verifyPhone({required String phone, required String code});

  Future<void> resendOtp({required String phone, String purpose = 'registration'});

  /// Completes an MFA challenge. Throws [AuthFailure.mfaExpired] when the
  /// challenge is no longer valid and the customer must sign in again.
  Future<AuthSession> verifyMfa({
    required String challengeToken,
    required String code,
  });

  Future<void> logout({String? refreshToken});

  Future<AuthProfile> me();

  Future<AuthSession> refresh(String refreshToken);

  void dispose();
}

class HttpAuthRepository implements AuthRepository {
  HttpAuthRepository({
    required String baseUrl,
    SessionController? session,
    http.Client? client,
    TokenStorage? storage,
    DateTime Function()? clock,
  })  : _session = session ?? SessionController(storage: storage, clock: clock) {
    _session.setRepository(this);
    _api = ApiClient(
      baseUrl: baseUrl,
      client: client,
      tokenProvider: ({bool forceRefresh = false}) =>
          _session.token(forceRefresh: forceRefresh),
    );
  }

  late final ApiClient _api;
  final SessionController _session;

  AuthException _map(ApiException error, {String? operation}) {
    final detail = error.detail;
    final lower = detail?.toLowerCase() ?? '';
    switch (error.failure) {
      case ApiFailure.connection:
        return AuthException(AuthFailure.connection, detail: detail);
      case ApiFailure.timeout:
        return AuthException(AuthFailure.timeout, detail: detail);
      case ApiFailure.unauthorized:
        if (operation == 'mfa' &&
            (lower.contains('expired') || lower.contains('challenge'))) {
          return AuthException(
            AuthFailure.mfaExpired,
            statusCode: error.statusCode,
            detail: detail,
          );
        }
        return AuthException(
          AuthFailure.invalidCredentials,
          statusCode: error.statusCode,
          detail: detail,
        );
      case ApiFailure.http:
        final failure = switch (error.statusCode) {
          401 when operation == 'mfa' => AuthFailure.invalidCode,
          400 when lower.contains('verification') || lower.contains('mfa') =>
            AuthFailure.invalidCode,
          422 when lower.contains('phone') => AuthFailure.invalidPhone,
          422 when lower.contains('password') => AuthFailure.weakPassword,
          429 => AuthFailure.rateLimited,
          503 => AuthFailure.unavailable,
          _ => AuthFailure.http,
        };
        return AuthException(
          failure,
          statusCode: error.statusCode,
          detail: detail,
        );
      case ApiFailure.malformedResponse:
        return AuthException(AuthFailure.http, detail: detail);
    }
  }

  @override
  Future<AuthSession> login({
    required String phone,
    required String password,
  }) async {
    try {
      final json = await _api.postJson(
        '/auth/login',
        body: {'phone': phone.trim(), 'password': password},
        auth: false,
      );
      if (json['requires_mfa'] == true) {
        final challenge = json['challenge_token'];
        throw AuthException(
          AuthFailure.mfaRequired,
          challengeToken: challenge is String ? challenge : null,
          expiresIn: (json['expires_in'] as num?)?.toInt(),
        );
      }
      final session = AuthSession.fromJson(json);
      _session.setSession(session);
      return session;
    } on ApiException catch (error) {
      throw _map(error);
    } on FormatException {
      throw const AuthException(AuthFailure.http);
    }
  }

  @override
  Future<AuthSession> loginCourier({
    required String username,
    required String password,
  }) async {
    try {
      final json = await _api.postJson(
        '/auth/courier/login',
        body: {'username': username.trim(), 'password': password},
        auth: false,
      );
      final session = AuthSession.fromJson(json);
      _session.setSession(session);
      return session;
    } on ApiException catch (error) {
      throw _map(error);
    } on FormatException {
      throw const AuthException(AuthFailure.http);
    }
  }

  @override
  Future<void> register({
    required String phone,
    required String password,
  }) async {
    try {
      await _api.postJson(
        '/auth/register',
        body: {'phone': phone.trim(), 'password': password},
        auth: false,
      );
    } on ApiException catch (error) {
      throw _map(error);
    }
  }

  @override
  Future<AuthProfile> verifyPhone({
    required String phone,
    required String code,
  }) async {
    try {
      return AuthProfile.fromJson(
        await _api.postJson(
          '/auth/verify-phone',
          body: {'phone': phone.trim(), 'code': code.trim()},
          auth: false,
        ),
      );
    } on ApiException catch (error) {
      throw _map(error);
    } on FormatException {
      throw const AuthException(AuthFailure.http);
    }
  }

  @override
  Future<void> resendOtp({
    required String phone,
    String purpose = 'registration',
  }) async {
    try {
      await _api.postJson(
        '/auth/resend-otp',
        body: {'phone': phone.trim(), 'purpose': purpose},
        auth: false,
      );
    } on ApiException catch (error) {
      throw _map(error);
    }
  }

  @override
  Future<AuthSession> verifyMfa({
    required String challengeToken,
    required String code,
  }) async {
    try {
      final json = await _api.postJson(
        '/auth/mfa/verify',
        body: {'challenge_token': challengeToken, 'code': code.trim()},
        auth: false,
      );
      final session = AuthSession.fromJson(json);
      _session.setSession(session);
      return session;
    } on ApiException catch (error) {
      throw _map(error, operation: 'mfa');
    } on FormatException {
      throw const AuthException(AuthFailure.http);
    }
  }

  @override
  Future<void> logout({String? refreshToken}) async {
    final token = refreshToken ?? _session.session?.refreshToken;
    if (token == null || token.isEmpty) return;
    try {
      // The body-based logout works even after the 120s access token expires.
      await _api.postJson(
        '/auth/logout',
        body: {'refresh_token': token},
        auth: false,
      );
    } on ApiException catch (error) {
      // A failed server logout must not keep the customer signed in locally.
      throw _map(error);
    }
  }

  @override
  Future<AuthProfile> me() async {
    try {
      return AuthProfile.fromJson(await _api.getJson('/auth/me'));
    } on ApiException catch (error) {
      // No direct invalidate here: ApiClient already force-refreshed once.
      // A terminal refresh rejection invalidates inside SessionController;
      // a transient refresh failure must keep the session for retry.
      throw _map(error);
    } on FormatException {
      throw const AuthException(AuthFailure.http);
    }
  }

  @override
  Future<AuthSession> refresh(String refreshToken) async {
    try {
      final json = await _api.postJson(
        '/auth/refresh',
        body: {'refresh_token': refreshToken},
        auth: false,
      );
      final session = AuthSession.fromJson(json);
      _session.setSession(session);
      return session;
    } on ApiException catch (error) {
      throw _map(error);
    } on FormatException {
      throw const AuthException(AuthFailure.http);
    }
  }

  @override
  void dispose() => _api.close();
}
