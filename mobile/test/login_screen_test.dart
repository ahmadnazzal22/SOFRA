import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/auth/data/auth_api.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/auth/data/auth_session.dart';
import 'package:sofra_client/features/auth/data/auth_token_store.dart';
import 'package:sofra_client/features/auth/presentation/login_screen.dart';
import 'package:sofra_client/features/auth/presentation/mfa_screen.dart';
import 'package:sofra_client/features/chat/presentation/chat_screen.dart';
import 'package:sofra_client/l10n/app_localizations.dart';

void main() {
  setUpAll(() {
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  AuthRepository buildRepository(
    Future<http.Response> Function(http.Request) handler,
  ) {
    final api = AuthApi(
      baseUrl: 'https://api.sofra.test',
      client: MockClient(handler),
    );
    return AuthRepository(
      api,
      session: AuthSession(api, InMemoryAuthTokenStore()),
    );
  }

  Future<void> pumpLogin(
    WidgetTester tester,
    AuthRepository repository,
  ) async {
    await tester.pumpWidget(
      SofraApp(initialLocation: '/login', authRepository: repository),
    );
    await tester.pumpAndSettle();
  }

  Future<void> submit(WidgetTester tester) async {
    final fields = find.descendant(
      of: find.byType(LoginScreen),
      matching: find.byType(TextField),
    );
    await tester.enterText(fields.at(0), '0791234567');
    await tester.enterText(fields.at(1), 'password1234');
    await tester.tap(
      find.descendant(
        of: find.byType(LoginScreen),
        matching: find.byType(FilledButton),
      ),
    );
    await tester.pumpAndSettle();
  }

  testWidgets('invalid credentials show a localized error and stay on login', (
    tester,
  ) async {
    final repository = buildRepository(
      (_) async => http.Response(
        jsonEncode({'detail': 'Invalid phone number or password.'}),
        401,
        headers: {'content-type': 'application/json'},
      ),
    );
    await pumpLogin(tester, repository);

    final l10n = AppLocalizations.of(tester.element(find.byType(LoginScreen)));
    await submit(tester);

    expect(find.byKey(const Key('login-error')), findsOneWidget);
    expect(find.text(l10n.invalidPhoneOrPassword), findsOneWidget);
    expect(find.byType(ChatScreen), findsNothing);
  });

  testWidgets('a successful login opens the chat', (tester) async {
    final repository = buildRepository((request) async {
      if (request.url.path == '/auth/login') {
        return http.Response(
          jsonEncode({
            'access_token': 'access-1',
            'token_type': 'bearer',
            'expires_in': 120,
            'refresh_token': 'refresh-1',
            'session_id': '3f0f0a1e-1c7b-4a8d-9e5f-2b6c8d9e0f11',
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response(
        jsonEncode({
          'id': 'b1f2b7d2-4a43-4a1d-a2b0-4f1b1a7c6d22',
          'phone_e164': '+962791234567',
          'status': 'active',
          'phone_verified_at': '2026-11-16T08:00:00Z',
          'global_role': null,
        }),
        200,
        headers: {'content-type': 'application/json'},
      );
    });
    await pumpLogin(tester, repository);

    await submit(tester);

    expect(find.byType(ChatScreen), findsOneWidget);
  });

  testWidgets('an MFA account is routed to the challenge screen', (tester) async {
    final repository = buildRepository(
      (_) async => http.Response(
        jsonEncode({
          'requires_mfa': true,
          'challenge_token': 'challenge-token-value',
          'expires_in': 300,
        }),
        200,
        headers: {'content-type': 'application/json'},
      ),
    );
    await pumpLogin(tester, repository);

    await submit(tester);

    expect(find.byType(MfaScreen), findsOneWidget);
  });

  testWidgets('the MFA screen reports an expired challenge', (tester) async {
    final repository = buildRepository((request) async {
      if (request.url.path == '/auth/login') {
        return http.Response(
          jsonEncode({
            'requires_mfa': true,
            'challenge_token': 'challenge-token-value',
            'expires_in': 300,
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response(
        jsonEncode({'detail': 'MFA challenge expired.'}),
        401,
        headers: {'content-type': 'application/json'},
      );
    });
    await pumpLogin(tester, repository);
    await submit(tester);

    await tester.enterText(
      find.descendant(
        of: find.byType(MfaScreen),
        matching: find.byType(TextField),
      ),
      '123456',
    );
    await tester.pump();
    await tester.tap(
      find.descendant(
        of: find.byType(MfaScreen),
        matching: find.byType(FilledButton),
      ),
    );
    await tester.pumpAndSettle();

    final l10n = AppLocalizations.of(tester.element(find.byType(MfaScreen)));
    expect(find.byKey(const Key('mfa-error')), findsOneWidget);
    expect(find.text(l10n.invalidOrExpiredCode), findsOneWidget);
  });
}
