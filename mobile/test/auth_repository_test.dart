import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:sofra_client/features/auth/data/auth_api.dart';
import 'package:sofra_client/features/auth/data/auth_models.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/auth/data/auth_session.dart';
import 'package:sofra_client/features/auth/data/auth_token_store.dart';

void main() {
  group('normalizePhoneInput', () {
    const cases = <String, String>{
      '+962 79 123 4567': '+962791234567',
      '00962791234567': '+962791234567',
      '0791234567': '+962791234567',
      '791234567': '+962791234567',
      '٠٧٩١٢٣٤٥٦٧': '+962791234567',
      '+962-79-123-4567': '+962791234567',
      '+9620791234567': '+962791234567',
      '+971501234567': '+971501234567',
    };

    cases.forEach((input, expected) {
      test('normalizes $input', () {
        expect(normalizePhoneInput(input), expected);
      });
    });

    for (final invalid in ['', '12', 'abc', '+96279']) {
      test('rejects "$invalid"', () {
        expect(
          () => normalizePhoneInput(invalid),
          throwsA(
            isA<AuthException>()
                .having((e) => e.failure, 'failure', AuthFailure.validation),
          ),
        );
      });
    }
  });

  group('AuthRepository', () {
    late List<http.Request> requests;
    late InMemoryAuthTokenStore store;
    late AuthRepository repository;

    Map<String, dynamic> userBody() => {
          'id': 'b1f2b7d2-4a43-4a1d-a2b0-4f1b1a7c6d22',
          'phone_e164': '+962791234567',
          'status': 'active',
          'phone_verified_at': '2026-11-16T08:00:00Z',
          'global_role': null,
        };

    Map<String, dynamic> tokenBody({String refresh = 'refresh-1'}) => {
          'access_token': 'access-1',
          'token_type': 'bearer',
          'expires_in': 120,
          'refresh_token': refresh,
          'session_id': '3f0f0a1e-1c7b-4a8d-9e5f-2b6c8d9e0f11',
        };

    void build(Future<http.Response> Function(http.Request) handler) {
      requests = [];
      store = InMemoryAuthTokenStore();
      final api = AuthApi(
        baseUrl: 'https://api.sofra.test',
        client: MockClient((request) {
          requests.add(request);
          return handler(request);
        }),
      );
      repository = AuthRepository(api, session: AuthSession(api, store));
    }

    http.Response json(Object body, int status) => http.Response(
          jsonEncode(body),
          status,
          headers: {'content-type': 'application/json'},
        );

    test('register posts the normalized phone and accepts 202', () async {
      build((_) async => http.Response('', 202));

      await repository.register(phone: '079 123 4567', password: 'password1234');

      expect(jsonDecode(requests.single.body), {
        'phone': '+962791234567',
        'password': 'password1234',
      });
      expect(requests.single.url.path, '/auth/register');
    });

    test('login adopts the session and loads the profile', () async {
      build((request) async {
        if (request.url.path == '/auth/login') return json(tokenBody(), 200);
        return json(userBody(), 200);
      });

      final result = await repository.login(
        phone: '0791234567',
        password: 'password1234',
      );

      expect(result, isA<LoginAuthenticated>());
      expect(repository.session.isSignedIn, isTrue);
      expect(store.session!.refreshToken, 'refresh-1');
      expect(repository.session.user!.phoneE164, '+962791234567');
    });

    test('login with MFA does not create a session', () async {
      build(
        (_) async => json({
          'requires_mfa': true,
          'challenge_token': 'challenge-token-value',
          'expires_in': 300,
        }, 200),
      );

      final result = await repository.login(
        phone: '0791234567',
        password: 'password1234',
      );

      expect(result, isA<LoginMfaRequired>());
      expect(repository.session.isSignedIn, isFalse);
      expect(store.session, isNull);
    });

    test('verifyMfa creates the session', () async {
      build((request) async {
        if (request.url.path == '/auth/mfa/verify') return json(tokenBody(), 200);
        return json(userBody(), 200);
      });

      await repository.verifyMfa(
        challengeToken: 'challenge-token-value',
        code: '123456',
      );

      expect(repository.session.isSignedIn, isTrue);
      expect(store.session!.refreshToken, 'refresh-1');
    });

    test('verifyPhone attaches the verified user to the session', () async {
      build((_) async => json(userBody(), 200));

      final user = await repository.verifyPhone(
        phone: '0791234567',
        code: '123456',
      );

      expect(user.phoneVerified, isTrue);
      expect(repository.session.user!.id, user.id);
      expect(jsonDecode(requests.single.body)['phone'], '+962791234567');
    });

    test('a network failure during login leaves the client signed out',
        () async {
      build((_) async => throw http.ClientException('offline'));

      await expectLater(
        repository.login(phone: '0791234567', password: 'password1234'),
        throwsA(
          isA<AuthException>()
              .having((e) => e.failure, 'failure', AuthFailure.network),
        ),
      );
      expect(repository.session.isSignedIn, isFalse);
    });
  });
}
