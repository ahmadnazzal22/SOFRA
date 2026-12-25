import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'auth_models.dart';

/// Thin, typed client for the FastAPI authentication surface.
///
/// Every method maps transport and HTTP failures onto [AuthException] so the
/// session layer can decide between "retry", "re-authenticate" and "show an
/// error" without inspecting status codes itself.
class AuthApi {
  AuthApi({
    required String baseUrl,
    http.Client? client,
    this.timeout = const Duration(seconds: 15),
  })  : _base = Uri.parse(baseUrl),
        _client = client ?? http.Client(),
        _ownsClient = client == null;

  final Uri _base;
  final http.Client _client;
  final bool _ownsClient;
  final Duration timeout;

  static const Map<String, String> _jsonHeaders = {
    'Content-Type': 'application/json',
    'Accept': 'application/json',
  };

  Uri _uri(String path, [Map<String, String>? query]) =>
      _base.replace(path: path, queryParameters: query);

  /// `POST /auth/register` answers 202 once the OTP has been dispatched.
  Future<void> register({required String phone, required String password}) async {
    final response = await _send(
      'POST',
      '/auth/register',
      body: {'phone': phone, 'password': password},
    );
    _expectSuccess(response, successStatuses: const {202});
  }

  /// `POST /auth/verify-phone` consumes the registration OTP and returns the
  /// verified user.
  Future<AppUser> verifyPhone({required String phone, required String code}) async {
    final response = await _send(
      'POST',
      '/auth/verify-phone',
      body: {'phone': phone, 'code': code},
    );
    _expectSuccess(
      response,
      failureOverrides: const {401: AuthFailure.invalidCode},
    );
    return AppUser.fromJson(_decodeObject(response));
  }

  /// `POST /auth/resend-otp` is rate limited to one send per minute and three
  /// per hour by the backend.
  Future<void> resendOtp({required String phone}) async {
    final response = await _send(
      'POST',
      '/auth/resend-otp',
      body: {'phone': phone, 'purpose': 'registration'},
    );
    _expectSuccess(response, successStatuses: const {202});
  }

  Future<LoginResult> login({
    required String phone,
    required String password,
  }) async {
    final response = await _send(
      'POST',
      '/auth/login',
      body: {'phone': phone, 'password': password},
    );
    _expectSuccess(
      response,
      failureOverrides: const {401: AuthFailure.invalidCredentials},
    );
    final body = _decodeObject(response);
    if (body['requires_mfa'] == true) {
      final challenge = body['challenge_token'];
      if (challenge is! String || challenge.isEmpty) {
        throw const AuthException(
          AuthFailure.malformedResponse,
          message: 'MFA challenge without a challenge token.',
        );
      }
      final expires = body['expires_in'];
      return LoginMfaRequired(
        challengeToken: challenge,
        expiresIn: Duration(
          seconds: expires is int && expires > 0 ? expires : 300,
        ),
      );
    }
    return LoginAuthenticated(_tokensFrom(body));
  }

  /// `POST /auth/mfa/verify` exchanges an MFA challenge token plus a TOTP code
  /// for a normal token pair.
  Future<AuthTokens> verifyMfa({
    required String challengeToken,
    required String code,
  }) async {
    final response = await _send(
      'POST',
      '/auth/mfa/verify',
      body: {'challenge_token': challengeToken, 'code': code},
    );
    _expectSuccess(
      response,
      failureOverrides: const {401: AuthFailure.expiredChallenge},
    );
    return _tokensFrom(_decodeObject(response));
  }

  /// `POST /auth/refresh` rotates the refresh token. A 401 means the session
  /// was revoked or the refresh token was already rotated (reuse detection).
  Future<AuthTokens> refresh(String refreshToken) async {
    final response = await _send(
      'POST',
      '/auth/refresh',
      body: {'refresh_token': refreshToken},
    );
    _expectSuccess(response);
    return _tokensFrom(_decodeObject(response));
  }

  /// `POST /auth/logout`. Sending the refresh token lets the backend revoke a
  /// session even after the 120-second access token expired; the access token
  /// (when still valid) identifies the session via `get_optional_session`.
  Future<void> logout({String? refreshToken, String? accessToken}) async {
    final response = await _send(
      'POST',
      '/auth/logout',
      bearer: accessToken,
      body: refreshToken == null ? null : {'refresh_token': refreshToken},
    );
    // A revoked/expired session must still clear local state; 401 is a success
    // for logout semantics.
    _expectSuccess(response, successStatuses: const {200, 401});
  }

  Future<void> logoutAll(String accessToken) async {
    final response = await _send(
      'POST',
      '/auth/logout-all',
      bearer: accessToken,
    );
    _expectSuccess(response);
  }

  Future<AppUser> me(String accessToken) async {
    final response = await _send(
      'GET',
      '/auth/me',
      bearer: accessToken,
    );
    _expectSuccess(response);
    return AppUser.fromJson(_decodeObject(response));
  }

  void dispose() {
    if (_ownsClient) _client.close();
  }

  // ---------------------------------------------------------------------------
  // Transport
  // ---------------------------------------------------------------------------

  Future<http.Response> _send(
    String method,
    String path, {
    Map<String, dynamic>? body,
    String? bearer,
  }) async {
    final headers = <String, String>{
      ..._jsonHeaders,
      if (bearer != null) 'Authorization': 'Bearer $bearer',
    };
    final uri = _uri(path);
    try {
      final request = http.Request(method, uri)..headers.addAll(headers);
      if (body != null) request.body = jsonEncode(body);
      final streamed = await _client.send(request).timeout(timeout);
      final response = await http.Response.fromStream(streamed);
      return response;
    } on TimeoutException {
      throw const AuthException(AuthFailure.timeout);
    } on http.ClientException catch (error) {
      throw AuthException(AuthFailure.network, message: error.message);
    } on Exception catch (error) {
      throw AuthException(AuthFailure.network, message: error.toString());
    }
  }

  Map<String, dynamic> _decodeObject(http.Response response) {
    try {
      final decoded = jsonDecode(utf8.decode(response.bodyBytes));
      if (decoded is Map<String, dynamic>) return decoded;
    } on FormatException {
      // Fall through to the shared malformed-response failure below.
    }
    throw const AuthException(
      AuthFailure.malformedResponse,
      message: 'The authentication response was not a JSON object.',
    );
  }

  AuthTokens _tokensFrom(Map<String, dynamic> body) {
    final access = body['access_token'];
    final refresh = body['refresh_token'];
    final session = body['session_id'];
    final expiresIn = body['expires_in'];
    if (access is! String || access.isEmpty) {
      throw const AuthException(
        AuthFailure.malformedResponse,
        message: 'Missing access token.',
      );
    }
    if (refresh is! String || refresh.isEmpty) {
      throw const AuthException(
        AuthFailure.malformedResponse,
        message: 'Missing refresh token.',
      );
    }
    if (session is! String || session.isEmpty) {
      throw const AuthException(
        AuthFailure.malformedResponse,
        message: 'Missing session id.',
      );
    }
    final seconds = expiresIn is int && expiresIn > 0 ? expiresIn : 120;
    return AuthTokens(
      accessToken: access,
      refreshToken: refresh,
      sessionId: session,
      expiresAt: DateTime.now().toUtc().add(Duration(seconds: seconds)),
    );
  }

  void _expectSuccess(
    http.Response response, {
    Set<int> successStatuses = const {200},
    Map<int, AuthFailure> failureOverrides = const {},
  }) {
    final status = response.statusCode;
    if (successStatuses.contains(status)) return;

    final detail = _detail(response);
    final retryAfter = int.tryParse(response.headers['retry-after'] ?? '');
    final override = failureOverrides[status];
    if (override != null) {
      throw AuthException(
        override,
        statusCode: status,
        message: detail,
        retryAfterSeconds: retryAfter,
      );
    }
    switch (status) {
      case 401:
      case 403:
        throw AuthException(
          AuthFailure.unauthenticated,
          statusCode: status,
          message: detail,
        );
      case 409:
        throw AuthException(
          AuthFailure.validation,
          statusCode: status,
          message: detail,
        );
      case 422:
        throw AuthException(
          AuthFailure.validation,
          statusCode: status,
          message: detail,
        );
      case 429:
        throw AuthException(
          AuthFailure.rateLimited,
          statusCode: status,
          message: detail,
          retryAfterSeconds: retryAfter,
        );
      default:
        if (status >= 500) {
          throw AuthException(
            AuthFailure.server,
            statusCode: status,
            message: detail,
          );
        }
        throw AuthException(
          AuthFailure.validation,
          statusCode: status,
          message: detail,
        );
    }
  }

  String? _detail(http.Response response) {
    try {
      final decoded = jsonDecode(utf8.decode(response.bodyBytes));
      if (decoded is Map<String, dynamic>) {
        final detail = decoded['detail'];
        if (detail is String) return detail;
        if (detail is List && detail.isNotEmpty) {
          final first = detail.first;
          if (first is Map && first['msg'] is String) {
            return first['msg'] as String;
          }
        }
      }
    } on FormatException {
      return null;
    }
    return null;
  }
}
