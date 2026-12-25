// Device-level proof that the login screen talks to the real backend.
//
// This does not create an account and never receives an OTP: it submits a
// deliberately wrong password for an unused number and asserts that the API
// answered (401 invalid credentials or 429 rate limit) and that the screen
// stays on the form with a localised error instead of navigating to /chat.
//
// Run against a booted emulator and a local backend:
//   flutter test integration_test/auth_login_test.dart -d emulator-5554
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/auth/presentation/login_screen.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('a wrong password is rejected by the real backend', (
    WidgetTester tester,
  ) async {
    await tester.pumpWidget(const SofraApp(initialLocation: '/login'));
    await tester.pumpAndSettle();

    final fields = find.descendant(
      of: find.byType(LoginScreen),
      matching: find.byType(TextField),
    );
    expect(fields, findsNWidgets(2), reason: 'phone and password fields');

    await tester.enterText(fields.at(0), '0790000001');
    await tester.enterText(fields.at(1), 'not-the-right-password');
    await tester.tap(
      find.descendant(
        of: find.byType(LoginScreen),
        matching: find.byType(FilledButton),
      ),
    );

    // Real round-trip through 10.0.2.2:8000.
    await tester.pumpAndSettle(const Duration(seconds: 20));

    expect(
      find.byKey(const Key('login-error')),
      findsOneWidget,
      reason: 'the backend must answer with a rejected-credentials state',
    );
    expect(
      find.byType(LoginScreen),
      findsOneWidget,
      reason: 'a rejected login must not navigate away from the form',
    );
  });
}
