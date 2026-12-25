import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:sofra_client/features/auth/data/auth_api.dart';
import 'package:sofra_client/features/auth/data/auth_models.dart';

void main() {
  late List<http.Request> requests;

  AuthApi buildApi(
    Future<http.Response> Function(http.Request request) handler, {
    Duration timeout = const Duration(seconds: 5),
  }) {
    requests = [];
    return AuthApi(
      baseUrl: 'https://api.sofra.test',
      timeout: timeout,
      client: MockClient((request) {
        requests.add(request);
        return handler(request);
      }),
    );
  }

  Map<String, dynamic> tokenBody({
    String access = 'access-1',
    String refresh = 'refresh-1',
    String session = '3f0f0a1e-1c7b-4a8d-9e5f-2b6c8d9e0f11',
  }) =>
      {
        'access_token': access,
        'token_type': 'bearer',
        'expires_in': 120,
        'refresh_token': refresh,
        'session_id': session,
      };

  http.Response json(Object body, int status) => http.Response(
        jsonEncode(body),
        status,
        headers: {'content-type': 'application/json'},
      );

  test('login returns a token pair for a non-MFA account', () async {
    final api = buildApi((_) async => json(tokenBody(), 200));

    final result = await api.login(phone: '+962791234567', password: 'password1234');

    expect(result, isA<LoginAuthenticated>());
    final tokens = (result as LoginAuthenticated).tokens;
    expect(tokens.accessToken, 'access-1');
    expect(tokens.refreshToken, 'refresh-1');
    expect(tokens.sessionId, '3f0f0a1e-1c7b-4a8d-9e5f-2b6c8d9e0f11');
    expect(
      tokens.expiresAt.difference(DateTime.now().toUtc()).inSeconds,
      inInclusiveRange(100, 120),
    );
    expect(requests.single.url.path, '/auth/login');
    expect(jsonDecode(requests.single.body), {
      'phone': '+962791234567',
      'password': 'password1234',
    });
    api.dispose();
  });

  test('login surfaces the MFA challenge instead of throwing', () async {
    final api = buildApi(
      (_) async => json({
        'requires_mfa': true,
        'challenge_token': 'challenge-token-value',
        'expires_in': 300,
      }, 200),
    );

    final result = await api.login(phone: '+962791234567', password: 'password1234');

    expect(result, isA<LoginMfaRequired>());
    final challenge = result as LoginMfaRequired;
    expect(challenge.challengeToken, 'challenge-token-value');
    expect(challenge.expiresIn, const Duration(seconds: 300));
    api.dispose();
  });

  test('login maps 401 to invalidCredentials', () async {
    final api = buildApi(
      (_) async => json({'detail': 'Invalid phone number or password.'}, 401),
    );

    await expectLater(
      api.login(phone: '+962791234567', password: 'wrong-password'),
      throwsA(
        isA<AuthException>()
            .having((e) => e.failure, 'failure', AuthFailure.invalidCredentials)
            .having((e) => e.statusCode, 'statusCode', 401),
      ),
    );
    api.dispose();
  });

  test('an invalid OTP maps to invalidCode', () async {
    final api = buildApi(
      (_) async => json({'detail': 'The verification code is invalid or expired.'}, 401),
    );

    await expectLater(
      api.verifyPhone(phone: '+962791234567', code: '000000'),
      throwsA(
        isA<AuthException>()
            .having((e) => e.failure, 'failure', AuthFailure.invalidCode),
      ),
    );
    api.dispose();
  });

  test('verify-phone parses the user payload', () async {
    final api = buildApi(
      (_) async => json({
        'id': 'b1f2b7d2-4a43-4a1d-a2b0-4f1b1a7c6d22',
        'phone_e164': '+962791234567',
        'status': 'active',
        'phone_verified_at': '2026-11-16T08:00:00Z',
        'global_role': null,
      }, 200),
    );

    final user = await api.verifyPhone(phone: '+962791234567', code: '123456');

    expect(user.phoneE164, '+962791234567');
    expect(user.phoneVerified, isTrue);
    expect(user.status, 'active');
    api.dispose();
  });

  test('an expired MFA challenge maps to expiredChallenge', () async {
    final api = buildApi(
      (_) async => json({'detail': 'MFA challenge expired.'}, 401),
    );

    await expectLater(
      api.verifyMfa(challengeToken: 'challenge-token-value', code: '123456'),
      throwsA(
        isA<AuthException>()
            .having((e) => e.failure, 'failure', AuthFailure.expiredChallenge),
      ),
    );
    api.dispose();
  });

  test('a reused refresh token maps to unauthenticated', () async {
    final api = buildApi(
      (_) async => json({'detail': 'Refresh session is unavailable.'}, 401),
    );

    await expectLater(
      api.refresh('rotated-refresh-token'),
      throwsA(
        isA<AuthException>()
            .having((e) => e.failure, 'failure', AuthFailure.unauthenticated),
      ),
    );
    api.dispose();
  });

  test('rate limiting keeps the Retry-After header', () async {
    final api = buildApi(
      (_) async => http.Response(
        jsonEncode({'detail': 'Please try again later.'}),
        429,
        headers: {'content-type': 'application/json', 'retry-after': '42'},
      ),
    );

    await expectLater(
      api.resendOtp(phone: '+962791234567'),
      throwsA(
        isA<AuthException>()
            .having((e) => e.failure, 'failure', AuthFailure.rateLimited)
            .having((e) => e.retryAfterSeconds, 'retryAfterSeconds', 42),
      ),
    );
    api.dispose();
  });

  test('5xx responses map to server failures', () async {
    final api = buildApi((_) async => http.Response('boom', 503));

    await expectLater(
      api.refresh('refresh-token'),
      throwsA(
        isA<AuthException>().having((e) => e.failure, 'failure', AuthFailure.server),
      ),
    );
    api.dispose();
  });

  test('a non-JSON token response is rejected as malformed', () async {
    final api = buildApi((_) async => http.Response('<html></html>', 200));

    await expectLater(
      api.login(phone: '+962791234567', password: 'password1234'),
      throwsA(
        isA<AuthException>().having(
          (e) => e.failure,
          'failure',
          AuthFailure.malformedResponse,
        ),
      ),
    );
    api.dispose();
  });

  test('a missing refresh token is rejected instead of cached', () async {
    final api = buildApi(
      (_) async => json({
        'access_token': 'access-only',
        'session_id': '3f0f0a1e-1c7b-4a8d-9e5f-2b6c8d9e0f11',
      }, 200),
    );

    await expectLater(
      api.login(phone: '+962791234567', password: 'password1234'),
      throwsA(
        isA<AuthException>().having(
          (e) => e.failure,
          'failure',
          AuthFailure.malformedResponse,
        ),
      ),
    );
    api.dispose();
  });

  test('connection failures map to network errors', () async {
    final api = buildApi((_) async => throw http.ClientException('refused'));

    await expectLater(
      api.me('access-token'),
      throwsA(
        isA<AuthException>().having((e) => e.failure, 'failure', AuthFailure.network),
      ),
    );
    api.dispose();
  });

  test('slow responses map to timeouts', () async {
    final api = buildApi(
      (_) async {
        await Future<void>.delayed(const Duration(milliseconds: 80));
        return json(tokenBody(), 200);
      },
      timeout: const Duration(milliseconds: 10),
    );

    await expectLater(
      api.refresh('refresh-token'),
      throwsA(
        isA<AuthException>().having((e) => e.failure, 'failure', AuthFailure.timeout),
      ),
    );
    api.dispose();
  });

  test('logout treats an already-dead session as success', () async {
    final api = buildApi((_) async => json({'detail': 'Not authenticated.'}, 401));

    await api.logout(refreshToken: 'refresh-token');

    expect(requests.single.url.path, '/auth/logout');
    api.dispose();
  });

  test('logout sends the refresh token so an expired access token can revoke', () async {
    final api = buildApi((_) async => json({'revoked': true}, 200));

    await api.logout(refreshToken: 'refresh-token');

    expect(jsonDecode(requests.single.body), {'refresh_token': 'refresh-token'});
    expect(requests.single.headers['Authorization'], isNull);
    api.dispose();
  });
}
