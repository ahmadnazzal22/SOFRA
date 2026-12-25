import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// The durable part of a session.
///
/// Access tokens live for 120 seconds and are deliberately **not** persisted:
/// the refresh token is the only long-lived credential, and it is rotated by
/// the backend on every use. Keeping the access token in memory means a stolen
/// device backup contains nothing usable after a refresh cycle.
class StoredSession {
  const StoredSession({
    required this.refreshToken,
    required this.sessionId,
  });

  final String refreshToken;
  final String sessionId;

  @override
  bool operator ==(Object other) =>
      other is StoredSession &&
      other.refreshToken == refreshToken &&
      other.sessionId == sessionId;

  @override
  int get hashCode => Object.hash(refreshToken, sessionId);
}

abstract interface class AuthTokenStore {
  Future<StoredSession?> read();

  Future<void> write(StoredSession session);

  Future<void> clear();
}

/// Secure-storage backed token store (Keychain on iOS, EncryptedSharedPreferences
/// on Android).
class SecureAuthTokenStore implements AuthTokenStore {
  SecureAuthTokenStore({FlutterSecureStorage? storage})
      : _storage = storage ?? const FlutterSecureStorage();

  static const _refreshKey = 'sofra_refresh_token';
  static const _sessionKey = 'sofra_session_id';

  final FlutterSecureStorage _storage;

  @override
  Future<StoredSession?> read() async {
    final refresh = await _storage.read(key: _refreshKey);
    final session = await _storage.read(key: _sessionKey);
    if (refresh == null || refresh.isEmpty || session == null || session.isEmpty) {
      return null;
    }
    return StoredSession(refreshToken: refresh, sessionId: session);
  }

  @override
  Future<void> write(StoredSession session) async {
    await _storage.write(key: _refreshKey, value: session.refreshToken);
    await _storage.write(key: _sessionKey, value: session.sessionId);
  }

  @override
  Future<void> clear() async {
    await _storage.delete(key: _refreshKey);
    await _storage.delete(key: _sessionKey);
  }
}

/// Deterministic store for tests and for previews without platform channels.
class InMemoryAuthTokenStore implements AuthTokenStore {
  InMemoryAuthTokenStore([StoredSession? initial]) : _session = initial;

  StoredSession? _session;

  StoredSession? get session => _session;

  int writeCount = 0;
  int clearCount = 0;

  @override
  Future<StoredSession?> read() async => _session;

  @override
  Future<void> write(StoredSession session) async {
    _session = session;
    writeCount++;
  }

  @override
  Future<void> clear() async {
    _session = null;
    clearCount++;
  }
}
