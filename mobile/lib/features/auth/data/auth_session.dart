import 'dart:async';

import 'package:flutter/foundation.dart';

import 'auth_api.dart';
import 'auth_models.dart';
import 'auth_token_store.dart';

/// Holds the client session: token rotation, expiry and re-authentication.
///
/// Design points that mirror the backend contract in
/// `backend/app/services/refresh.py`:
///
/// * **Single-flight refresh** — concurrent callers share one refresh future,
///   so a burst of requests can never rotate the same refresh token twice
///   (the second use would be treated as reuse and revoke the session).
/// * **Rotation persisted first** — the new refresh token is written to secure
///   storage before the new access token is handed out, so a crash mid-refresh
///   leaves the *new*, still-valid token on disk.
/// * **Reuse/revocation is terminal** — a 401 from `/auth/refresh` clears the
///   session locally. Transient network failures keep the session so the user
///   can retry without re-entering credentials.
class AuthSession extends ChangeNotifier {
  AuthSession(this._api, this._store, {DateTime Function()? clock})
    : _now = clock ?? (() => DateTime.now().toUtc());

  final AuthApi _api;
  final AuthTokenStore _store;
  final DateTime Function() _now;

  AuthTokens? _tokens;
  AppUser? _user;
  Future<AuthTokens>? _refreshInFlight;
  bool _restoring = false;
  bool _disposed = false;

  bool get isSignedIn => _tokens != null;

  AppUser? get user => _user;

  String? get sessionId => _tokens?.sessionId;

  bool get isRestoring => _restoring;

  /// Called once at startup: silently restores a persisted session.
  ///
  /// Returns `true` when a session became usable. A revoked refresh token
  /// clears local state and returns `false`; a network failure leaves the
  /// stored token untouched and also returns `false` so the UI can retry.
  Future<bool> restore() async {
    if (_tokens != null) return true;
    final stored = await _store.read();
    if (stored == null) return false;
    _restoring = true;
    _notify();
    try {
      final tokens = await refreshTokens();
      _user = await _api.me(tokens.accessToken);
      _notify();
      return true;
    } on AuthException catch (error) {
      if (error.failure == AuthFailure.unauthenticated ||
          error.failure == AuthFailure.invalidCredentials) {
        await _clearLocal();
      }
      return false;
    } finally {
      _restoring = false;
      _notify();
    }
  }

  /// Adopts the token pair returned by `/auth/login` or `/auth/mfa/verify`.
  Future<void> adopt(AuthTokens tokens) async {
    await _store.write(
      StoredSession(
        refreshToken: tokens.refreshToken,
        sessionId: tokens.sessionId,
      ),
    );
    _tokens = tokens;
    _notify();
  }

  /// Updates the cached user (e.g. after `/auth/verify-phone`).
  void setUser(AppUser user) {
    _user = user;
    _notify();
  }

  Future<AppUser> fetchMe() async {
    final token = await requireAccessToken();
    final user = await _api.me(token);
    _user = user;
    _notify();
    return user;
  }

  /// Returns a valid access token, refreshing when it is missing or close to
  /// expiry. Concurrent calls coalesce into one refresh request.
  Future<String> requireAccessToken() async {
    final current = _tokens;
    if (current != null && !current.isExpiredAt(_now())) {
      return current.accessToken;
    }
    final tokens = await refreshTokens();
    return tokens.accessToken;
  }

  /// Refreshes regardless of the cached token's freshness (used after a 401).
  Future<AuthTokens> refreshTokens() {
    final inFlight = _refreshInFlight;
    if (inFlight != null) return inFlight;
    final future = _refreshOnce();
    _refreshInFlight = future;
    return future.whenComplete(() {
      if (identical(_refreshInFlight, future)) _refreshInFlight = null;
    });
  }

  Future<AuthTokens> _refreshOnce() async {
    final stored = await _store.read();
    if (stored == null) {
      await _clearLocal();
      throw const AuthException(
        AuthFailure.unauthenticated,
        message: 'No stored refresh token.',
      );
    }
    try {
      final tokens = await _api.refresh(stored.refreshToken);
      // Rotation first: persist the new refresh token before exposing the new
      // access token, so a failed write cannot leave a stale token in storage.
      await _store.write(
        StoredSession(
          refreshToken: tokens.refreshToken,
          sessionId: tokens.sessionId,
        ),
      );
      _tokens = tokens;
      _notify();
      return tokens;
    } on AuthException catch (error) {
      if (error.failure == AuthFailure.unauthenticated) {
        // Reuse detection or explicit revocation: the session is gone.
        await _clearLocal();
        throw AuthException(
          AuthFailure.unauthenticated,
          statusCode: error.statusCode,
          message: error.message,
          retryAfterSeconds: error.retryAfterSeconds,
        );
      }
      rethrow;
    }
  }

  /// Revokes the current session server-side, then clears local state.
  ///
  /// The local state is cleared even when the network call fails so "log out"
  /// can never leave usable credentials on the device.
  Future<void> signOut() async {
    final tokens = _tokens;
    final stored = await _store.read();
    final refresh = tokens?.refreshToken ?? stored?.refreshToken;
    final access = tokens != null && !tokens.isExpiredAt(_now())
        ? tokens.accessToken
        : null;
    try {
      await _api.logout(refreshToken: refresh, accessToken: access);
    } on AuthException {
      // Offline logout still signs the device out locally.
    }
    await _clearLocal();
  }

  /// Revokes every session for the user, then clears local state.
  ///
  /// The access token is refreshed first when it has expired: sending a dead
  /// bearer would 401 and leave every other device signed in while this one
  /// reports success.
  Future<void> signOutEverywhere() async {
    try {
      final token = await requireAccessToken();
      await _api.logoutAll(token);
    } on AuthException {
      // Offline or revoked: fall through to local cleanup; the caller reports
      // the failure.
    }
    await _clearLocal();
  }

  Future<void> _clearLocal() async {
    _tokens = null;
    _user = null;
    await _store.clear();
    _notify();
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _api.dispose();
    super.dispose();
  }
}
