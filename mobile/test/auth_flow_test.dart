import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';

import 'support/fakes.dart';

http.Response _json(Object body, int status) => http.Response(
  jsonEncode(body),
  status,
  headers: const {'content-type': 'application/json; charset=utf-8'},
);

Map<String, dynamic> get _profileJson => {
  'id': 'u1',
  'phone_e164': '+962790000001',
  'status': 'active',
  'phone_verified_at': '2026-11-25T00:00:00Z',
  'global_role': 'customer',
};

void main() {
  test('auth endpoints receive the documented bodies and no stale token', () async {
    final calls = <String>[];
    final bodies = <String, Map<String, dynamic>>{};
    final authorizations = <String, String?>{};
    final client = MockClient((request) async {
      calls.add('${request.method} ${request.url.path}');
      if (request.body.isNotEmpty) {
        bodies[request.url.path] =
            jsonDecode(request.body) as Map<String, dynamic>;
      }
      authorizations[request.url.path] = request.headers['authorization'];
      return switch (request.url.path) {
        '/auth/register' => _json({}, 202),
        '/auth/verify-phone' => _json(_profileJson, 200),
        '/auth/resend-otp' => _json({}, 200),
        '/auth/mfa/verify' => _json(testSession('mfa').toStorage(), 200),
        '/auth/logout' => _json({}, 200),
        '/auth/me' => _json(_profileJson, 200),
        _ => _json({'detail': 'not found'}, 404),
      };
    });
    final session = SessionController(
      storage: MemoryTokenStorage(),
      autoRefresh: false,
    );
    final repository = HttpAuthRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
      session: session,
    );
    session.setSession(testSession('access'));

    await repository.register(
      phone: ' +962790000001 ',
      password: 'correct horse battery',
    );
    final profile = await repository.verifyPhone(
      phone: '+962790000001',
      code: ' 123456 ',
    );
    await repository.resendOtp(phone: '+962790000001', purpose: 'login');
    final mfaSession = await repository.verifyMfa(
      challengeToken: 'challenge-1',
      code: ' 654321 ',
    );
    await repository.logout(refreshToken: 'refresh-explicit');
    final me = await repository.me();

    expect(calls, [
      'POST /auth/register',
      'POST /auth/verify-phone',
      'POST /auth/resend-otp',
      'POST /auth/mfa/verify',
      'POST /auth/logout',
      'GET /auth/me',
    ]);
    expect(bodies['/auth/register']!['phone'], '+962790000001');
    expect(bodies['/auth/register']!['password'], 'correct horse battery');
    expect(bodies['/auth/verify-phone']!['code'], '123456');
    expect(bodies['/auth/resend-otp']!['purpose'], 'login');
    expect(bodies['/auth/mfa/verify'], {
      'challenge_token': 'challenge-1',
      'code': '654321',
    });
    expect(bodies['/auth/logout']!['refresh_token'], 'refresh-explicit');
    expect(authorizations['/auth/register'], isNull);
    expect(authorizations['/auth/mfa/verify'], isNull);
    expect(authorizations['/auth/me'], 'Bearer mfa');
    expect(profile.phoneVerified, isTrue);
    expect(me.globalRole, 'customer');
    expect(mfaSession.accessToken, 'mfa');
  });

  test('login maps an MFA challenge without issuing a token', () async {
    final client = MockClient((request) async => _json({
      'requires_mfa': true,
      'challenge_token': 'challenge-2',
      'expires_in': 300,
    }, 200));
    final session = SessionController(
      storage: MemoryTokenStorage(),
      autoRefresh: false,
    );
    final repository = HttpAuthRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
      session: session,
    );

    await expectLater(
      repository.login(
        phone: '+962790000002',
        password: 'correct horse battery',
      ),
      throwsA(
        isA<AuthException>()
            .having((e) => e.failure, 'failure', AuthFailure.mfaRequired)
            .having((e) => e.challengeToken, 'token', 'challenge-2')
            .having((e) => e.expiresIn, 'expiresIn', 300),
      ),
    );
    expect(session.isSignedIn, isFalse);
  });

  test('concurrent near-expiry token reads share one refresh', () async {
    var now = DateTime.utc(2026, 11, 25, 12, 0);
    final storage = MemoryTokenStorage();
    final session = SessionController(
      storage: storage,
      clock: () => now,
      autoRefresh: false,
    );
    final auth = StubAuthRepository(
      onRefresh: (token) async => testSession('fresh'),
    );
    session.setRepository(auth);
    session.setSession(
      AuthSession(
        accessToken: 'stale',
        refreshToken: 'refresh-stale',
        expiresIn: 120,
        sessionId: '11111111-1111-1111-1111-111111111111',
      ),
    );

    expect(await session.token(), 'stale');
    now = now.add(const Duration(seconds: 110));

    final tokens = await Future.wait([session.token(), session.token()]);
    expect(tokens, ['fresh', 'fresh']);
    expect(auth.refreshes, 1);
    expect(session.session?.accessToken, 'fresh');
    expect(storage.value!['access_token'], 'fresh');
  });

  test('a failed refresh invalidates the stored session', () async {
    var now = DateTime.utc(2026, 11, 25, 12, 0);
    final storage = MemoryTokenStorage();
    final session = SessionController(
      storage: storage,
      clock: () => now,
      autoRefresh: false,
    );
    session.setRepository(
      StubAuthRepository(
        onRefresh: (token) async =>
            throw const AuthException(AuthFailure.invalidCredentials),
      ),
    );
    session.setSession(testSession('doomed'));
    now = now.add(const Duration(seconds: 119));

    expect(await session.token(), isNull);
    expect(session.isSignedIn, isFalse);
    expect(storage.value, isNull);
  });

  test('a transient refresh failure keeps the session and can retry', () async {
    var now = DateTime.utc(2026, 11, 25, 12, 0);
    final storage = MemoryTokenStorage();
    final session = SessionController(
      storage: storage,
      clock: () => now,
      autoRefresh: false,
    );
    var failTransiently = true;
    session.setRepository(
      StubAuthRepository(
        onRefresh: (token) async {
          if (failTransiently) {
            throw const AuthException(AuthFailure.connection);
          }
          return testSession('recovered');
        },
      ),
    );
    session.setSession(testSession('stale'));
    now = now.add(const Duration(seconds: 119));

    // Connection failure: no token this time, but the session (and its
    // 72-hour refresh credential) must survive.
    expect(await session.token(), isNull);
    expect(session.isSignedIn, isTrue);
    expect(storage.value, isNotNull);

    failTransiently = false;
    expect(await session.token(), 'recovered');
    expect(session.session?.accessToken, 'recovered');
  });

  test('a rate-limited refresh failure keeps the session', () async {
    var now = DateTime.utc(2026, 11, 25, 12, 0);
    final storage = MemoryTokenStorage();
    final session = SessionController(
      storage: storage,
      clock: () => now,
      autoRefresh: false,
    );
    session.setRepository(
      StubAuthRepository(
        onRefresh: (token) async =>
            throw const AuthException(AuthFailure.rateLimited, statusCode: 429),
      ),
    );
    session.setSession(testSession('stale'));
    now = now.add(const Duration(seconds: 119));

    expect(await session.token(), isNull);
    expect(session.isSignedIn, isTrue);
    expect(storage.value, isNotNull);
  });

  test('restore keeps a session whose access token already expired', () async {
    final now = DateTime.utc(2026, 11, 25, 12, 0);
    final expired = testSession('expired').toStorage();
    expired['expires_at'] =
        now.subtract(const Duration(seconds: 1)).toIso8601String();
    final storage = MemoryTokenStorage()..value = expired;
    final session = SessionController(
      storage: storage,
      clock: () => now,
      autoRefresh: false,
    );
    final auth = StubAuthRepository(
      onRefresh: (token) async => testSession('fresh'),
    );
    session.setRepository(auth);

    await session.restore();

    // Access lapsed but the refresh credential is still valid: the session
    // is kept and the first token read rotates it.
    expect(session.isSignedIn, isTrue);
    expect(await session.token(), 'fresh');
    expect(auth.refreshes, 1);
  });

  test('restore drops the session when refresh is terminally rejected', () async {
    final now = DateTime.utc(2026, 11, 25, 12, 0);
    final expired = testSession('expired').toStorage();
    expired['expires_at'] =
        now.subtract(const Duration(seconds: 1)).toIso8601String();
    final storage = MemoryTokenStorage()..value = expired;
    final session = SessionController(
      storage: storage,
      clock: () => now,
      autoRefresh: false,
    );
    session.setRepository(
      StubAuthRepository(
        onRefresh: (token) async =>
            throw const AuthException(AuthFailure.invalidCredentials),
      ),
    );

    await session.restore();
    expect(await session.token(), isNull);

    expect(session.isSignedIn, isFalse);
    expect(storage.value, isNull);
  });

  test('me() unauthorized after a transient refresh failure keeps session', () async {
    var now = DateTime.utc(2026, 11, 25, 12, 0);
    final storage = MemoryTokenStorage();
    final session = SessionController(
      storage: storage,
      clock: () => now,
      autoRefresh: false,
    );
    final client = MockClient((request) async {
      if (request.url.path == '/auth/refresh') {
        throw http.ClientException('connection reset', request.url);
      }
      return _json({'detail': 'Unauthorized'}, 401);
    });
    final repository = HttpAuthRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
      session: session,
    );
    session.setSession(testSession('stale'));
    now = now.add(const Duration(seconds: 119));

    await expectLater(
      repository.me(),
      throwsA(
        isA<AuthException>().having(
          (e) => e.failure,
          'failure',
          AuthFailure.invalidCredentials,
        ),
      ),
    );
    // The refresh died in transit, not with a terminal 401: the session
    // (and stored refresh credential) must survive for the next retry.
    expect(session.isSignedIn, isTrue);
    expect(storage.value, isNotNull);
  });

  test('view model drives register, OTP, MFA and server logout', () async {
    final storage = MemoryTokenStorage();
    final session = SessionController(storage: storage, autoRefresh: false);
    final auth = StubAuthRepository(
      onLogin: ({required phone, required password}) async =>
          throw AuthException(
            AuthFailure.mfaRequired,
            challengeToken: 'challenge-3',
            expiresIn: 300,
          ),
      onRegister: ({required phone, required password}) async {},
      onVerifyPhone: ({required phone, required code}) async => const AuthProfile(
        id: 'u1',
        phone: '+962790000001',
        status: 'active',
      ),
      onResendOtp: ({required phone, purpose = 'registration'}) async {},
      onVerifyMfa: ({required challengeToken, required code}) async {
        final next = testSession('verified');
        session.setSession(next);
        return next;
      },
    );
    session.setRepository(auth);
    final model = ChatViewModel(
      FakeCatalogRepository(),
      assistantRepository: FakeAssistantRepository(),
      auth: auth,
      session: session,
      deliveryLocationStore: MemoryDeliveryLocationStore(),
      pollingEnabled: false,
    );

    final mfa = await model.login(
      phone: '+962790000001',
      password: 'correct horse battery',
    );
    expect(mfa.status, AuthFlowStatus.mfaRequired);
    expect(mfa.challenge?.token, 'challenge-3');
    expect(auth.logins, 1);

    final registered = await model.register(
      phone: '+962790000001',
      password: 'correct horse battery',
    );
    expect(registered.status, AuthFlowStatus.mfaRequired);
    expect(registered.challenge, isNull);
    expect(auth.registrations, 1);

    final verifiedPhone = await model.verifyPhone(
      phone: '+962790000001',
      code: '123456',
    );
    expect(verifiedPhone.status, AuthFlowStatus.phoneVerified);
    expect(auth.verifications, 1);

    final resent = await model.resendOtp(phone: '+962790000001');
    expect(resent.status, AuthFlowStatus.mfaRequired);
    expect(auth.resends, 1);

    final signedIn = await model.verifyMfa(
      challengeToken: 'challenge-3',
      code: '654321',
    );
    expect(signedIn.ok, isTrue);
    expect(auth.mfaVerifications, 1);
    expect(model.isSignedIn, isTrue);

    await model.signOut();
    expect(auth.logouts, 1);
    expect(auth.lastLogoutToken, 'refresh-verified');
    expect(model.isSignedIn, isFalse);
    expect(storage.value, isNull);
  });
}
