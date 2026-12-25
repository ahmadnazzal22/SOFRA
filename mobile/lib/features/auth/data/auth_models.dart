/// Domain models for the SOFRA authentication contract.
///
/// The shapes here mirror `backend/app/schemas/auth.py` exactly so a backend
/// change is caught by the parsing tests instead of silently degrading the UI.
library;

/// Failure categories surfaced to the presentation layer.
///
/// Screens map these to localized messages; the raw backend detail is kept in
/// [AuthException.message] for diagnostics and never rendered as-is.
enum AuthFailure {
  /// Wrong phone/password (HTTP 401 on `/auth/login`).
  invalidCredentials,

  /// The verification or MFA code was rejected.
  invalidCode,

  /// The MFA challenge token expired or was already consumed (HTTP 401).
  expiredChallenge,

  /// The caller has no usable session (HTTP 401 on an authenticated route).
  unauthenticated,

  /// Too many attempts (HTTP 429).
  rateLimited,

  /// The request shape was rejected (HTTP 422).
  validation,

  /// No network route to the API.
  network,

  /// The request exceeded the client timeout.
  timeout,

  /// 5xx response.
  server,

  /// The response body did not match the documented contract.
  malformedResponse,
}

class AuthException implements Exception {
  const AuthException(
    this.failure, {
    this.statusCode,
    this.message,
    this.retryAfterSeconds,
  });

  final AuthFailure failure;
  final int? statusCode;
  final String? message;
  final int? retryAfterSeconds;

  @override
  String toString() =>
      'AuthException(${failure.name}, status: $statusCode, '
      'message: $message, retryAfter: $retryAfterSeconds)';
}

/// A bearer/refresh pair plus the session identifier the backend issued.
///
/// The access token (120 s TTL) is held in memory only; only the refresh token
/// and the session id are persisted by [AuthTokenStore].
class AuthTokens {
  const AuthTokens({
    required this.accessToken,
    required this.refreshToken,
    required this.sessionId,
    required this.expiresAt,
  });

  final String accessToken;
  final String refreshToken;
  final String sessionId;
  final DateTime expiresAt;

  bool isExpiredAt(DateTime now, {Duration skew = const Duration(seconds: 10)}) =>
      !now.isBefore(expiresAt.subtract(skew));
}

class AppUser {
  const AppUser({
    required this.id,
    required this.phoneE164,
    required this.status,
    this.phoneVerified = false,
    this.globalRole,
  });

  final String id;
  final String phoneE164;
  final String status;
  final bool phoneVerified;
  final String? globalRole;

  factory AppUser.fromJson(Map<String, dynamic> json) {
    return AppUser(
      id: _requireString(json, 'id'),
      phoneE164: _requireString(json, 'phone_e164'),
      status: _requireString(json, 'status'),
      phoneVerified: json['phone_verified_at'] != null,
      globalRole: json['global_role'] as String?,
    );
  }
}

String _requireString(Map<String, dynamic> json, String key) {
  final value = json[key];
  if (value is! String || value.isEmpty) {
    throw AuthException(
      AuthFailure.malformedResponse,
      message: 'Missing "$key" in the authentication response.',
    );
  }
  return value;
}

/// Result of `POST /auth/login`, which answers either tokens or an MFA
/// challenge (`MfaChallengeResponse`).
sealed class LoginResult {
  const LoginResult();
}

final class LoginAuthenticated extends LoginResult {
  const LoginAuthenticated(this.tokens);

  final AuthTokens tokens;
}

final class LoginMfaRequired extends LoginResult {
  const LoginMfaRequired({
    required this.challengeToken,
    required this.expiresIn,
  });

  final String challengeToken;
  final Duration expiresIn;
}
