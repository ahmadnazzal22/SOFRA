import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:sofra_client/features/auth/data/auth_api.dart';
import 'package:sofra_client/features/auth/data/auth_models.dart';
import 'package:sofra_client/features/auth/data/auth_session.dart';
import 'package:sofra_client/features/auth/data/auth_token_store.dart';

void main() {
  late List<http.Request> requests;

  AuthApi buildApi(Future<http.Response> Function(http.Request) handler) {
    requests = [];
    return AuthApi(
      baseUrl: 'https://api.sofra.test',
      client: MockClient((request) {
        requests.add(request);
        return handler(request);
      }),
    );
  }

  http.Response tokenResponse({
    String access = 'access-new',
    String refresh = 'refresh-new',
  }) => http.Response(
    jsonEncode({
      'access_token': access,
      'token_type': 'bearer',
      'expires_in': 120,
      'refresh_token': refresh,
      'session_id': '3f0f0a1e-1c7b-4a8d-9e5f-2b6c8d9e0f11',
    }),
    200,
    headers: {'content-type': 'application/json'},
  );

  AuthTokens expiredTokens() => AuthTokens(
    accessToken: 'access-expired',
    refreshToken: 'refresh-old',
    sessionId: '3f0f0a1e-1c7b-4a8d-9e5f-2b6c8d9e0f11',
    expiresAt: DateTime.now().toUtc().subtract(const Duration(minutes: 1)),
  );

  test(
    'adopt persists the refresh token and session, never the access token',
    () async {
      final api = buildApi((_) async => tokenResponse());
      final store = InMemoryAuthTokenStore();
      final session = AuthSession(api, store);

      await session.adopt(
        AuthTokens(
          accessToken: 'access-1',
          refreshToken: 'refresh-1',
          sessionId: 'session-1',
          expiresAt: DateTime.now().toUtc().add(const Duration(seconds: 120)),
        ),
      );

      expect(
        store.session,
        const StoredSession(refreshToken: 'refresh-1', sessionId: 'session-1'),
      );
      expect(session.isSignedIn, isTrue);
      session.dispose();
    },
  );

  test(
    'an expired access token is refreshed and the rotation is persisted',
    () async {
      final store = InMemoryAuthTokenStore(
        const StoredSession(
          refreshToken: 'refresh-old',
          sessionId: 'session-1',
        ),
      );
      final api = buildApi((_) async => tokenResponse());
      final session = AuthSession(api, store);
      await session.adopt(expiredTokens());

      final token = await session.requireAccessToken();

      expect(token, 'access-new');
      expect(requests.single.url.path, '/auth/refresh');
      expect(jsonDecode(requests.single.body), {
        'refresh_token': 'refresh-old',
      });
      expect(store.session!.refreshToken, 'refresh-new');
      session.dispose();
    },
  );

  test('concurrent callers share one refresh request', () async {
    final handlerStarted = Completer<void>();
    final api = buildApi((_) async {
      handlerStarted.complete();
      await Future<void>.delayed(const Duration(milliseconds: 30));
      return tokenResponse();
    });
    final store = InMemoryAuthTokenStore(
      const StoredSession(refreshToken: 'refresh-old', sessionId: 'session-1'),
    );
    final session = AuthSession(api, store);
    await session.adopt(expiredTokens());

    final futures = List.generate(5, (_) => session.requireAccessToken());
    final tokens = await Future.wait(futures);

    expect(tokens.toSet(), {'access-new'});
    expect(requests.where((r) => r.url.path == '/auth/refresh'), hasLength(1));
    expect(handlerStarted.isCompleted, isTrue);
    session.dispose();
  });

  test('refresh reuse (401) clears the session terminally', () async {
    final store = InMemoryAuthTokenStore(
      const StoredSession(refreshToken: 'refresh-old', sessionId: 'session-1'),
    );
    final api = buildApi(
      (_) async => http.Response(
        jsonEncode({'detail': 'Refresh session is unavailable.'}),
        401,
        headers: {'content-type': 'application/json'},
      ),
    );
    final session = AuthSession(api, store);
    await session.adopt(expiredTokens());

    await expectLater(
      session.requireAccessToken(),
      throwsA(
        isA<AuthException>().having(
          (e) => e.failure,
          'failure',
          AuthFailure.unauthenticated,
        ),
      ),
    );

    expect(session.isSignedIn, isFalse);
    expect(store.session, isNull);
    expect(store.clearCount, greaterThan(0));
    session.dispose();
  });

  test(
    'a transient refresh failure keeps the credentials for a retry',
    () async {
      final store = InMemoryAuthTokenStore(
        const StoredSession(
          refreshToken: 'refresh-old',
          sessionId: 'session-1',
        ),
      );
      final api = buildApi((_) async => throw http.ClientException('offline'));
      final session = AuthSession(api, store);
      await session.adopt(expiredTokens());

      await expectLater(
        session.requireAccessToken(),
        throwsA(
          isA<AuthException>().having(
            (e) => e.failure,
            'failure',
            AuthFailure.network,
          ),
        ),
      );

      expect(session.isSignedIn, isTrue);
      expect(store.session!.refreshToken, 'refresh-old');
      session.dispose();
    },
  );

  test('restore rebuilds an expired session and loads the profile', () async {
    final store = InMemoryAuthTokenStore(
      const StoredSession(refreshToken: 'refresh-old', sessionId: 'session-1'),
    );
    final api = buildApi((request) async {
      if (request.url.path == '/auth/refresh') return tokenResponse();
      return http.Response(
        jsonEncode({
          'id': 'b1f2b7d2-4a43-4a1d-a2b0-4f1b1a7c6d22',
          'phone_e164': '+962791234567',
          'status': 'active',
          'phone_verified_at': '2026-11-16T08:00:00Z',
          'global_role': 'customer',
        }),
        200,
        headers: {'content-type': 'application/json'},
      );
    });
    final session = AuthSession(api, store);

    expect(await session.restore(), isTrue);
    expect(session.isSignedIn, isTrue);
    expect(session.user!.phoneE164, '+962791234567');
    expect(requests.map((r) => r.url.path), ['/auth/refresh', '/auth/me']);
    session.dispose();
  });

  test('restore clears a revoked session and reports failure', () async {
    final store = InMemoryAuthTokenStore(
      const StoredSession(refreshToken: 'refresh-old', sessionId: 'session-1'),
    );
    final api = buildApi(
      (_) async => http.Response(
        jsonEncode({'detail': 'Refresh session is unavailable.'}),
        401,
        headers: {'content-type': 'application/json'},
      ),
    );
    final session = AuthSession(api, store);

    expect(await session.restore(), isFalse);
    expect(session.isSignedIn, isFalse);
    expect(store.session, isNull);
    session.dispose();
  });

  test('restore without a stored session is a no-op', () async {
    final api = buildApi((_) async => tokenResponse());
    final session = AuthSession(api, InMemoryAuthTokenStore());

    expect(await session.restore(), isFalse);
    expect(requests, isEmpty);
    session.dispose();
  });

  test('signOut revokes the refresh token even after access expiry', () async {
    final store = InMemoryAuthTokenStore(
      const StoredSession(refreshToken: 'refresh-old', sessionId: 'session-1'),
    );
    final api = buildApi((_) async => http.Response('{}', 200));
    final session = AuthSession(api, store);
    await session.adopt(expiredTokens());

    await session.signOut();

    expect(requests.single.url.path, '/auth/logout');
    expect(jsonDecode(requests.single.body), {'refresh_token': 'refresh-old'});
    expect(session.isSignedIn, isFalse);
    expect(store.session, isNull);
    session.dispose();
  });

  test(
    'signOutEverywhere refreshes an expired token before revoking',
    () async {
      final store = InMemoryAuthTokenStore(
        const StoredSession(
          refreshToken: 'refresh-old',
          sessionId: 'session-1',
        ),
      );
      final api = buildApi((request) async {
        if (request.url.path == '/auth/refresh') {
          return tokenResponse(
            access: 'access-refreshed',
            refresh: 'refresh-rotated',
          );
        }
        return http.Response('{}', 200);
      });
      final session = AuthSession(api, store);
      await session.adopt(expiredTokens());

      await session.signOutEverywhere();

      expect(requests.map((r) => r.url.path), [
        '/auth/refresh',
        '/auth/logout-all',
      ]);
      expect(requests.last.headers['authorization'], 'Bearer access-refreshed');
      expect(session.isSignedIn, isFalse);
      expect(store.session, isNull);
      session.dispose();
    },
  );

  test('signOut clears local credentials when the network is down', () async {
    final store = InMemoryAuthTokenStore(
      const StoredSession(refreshToken: 'refresh-old', sessionId: 'session-1'),
    );
    final api = buildApi((_) async => throw http.ClientException('offline'));
    final session = AuthSession(api, store);
    await session.adopt(expiredTokens());

    await session.signOut();

    expect(session.isSignedIn, isFalse);
    expect(store.session, isNull);
    session.dispose();
  });
}
