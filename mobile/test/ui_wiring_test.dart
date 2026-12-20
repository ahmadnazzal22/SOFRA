import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/auth/presentation/sign_in_sheet.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';

import 'support/fakes.dart';

Finder _field(String label) {
  return find.byWidgetPredicate(
    (widget) => widget is TextField && widget.decoration?.labelText == label,
  );
}

ChatViewModel _model({
  required StubAuthRepository auth,
  required SessionController session,
  required FakeAssistantRepository assistant,
}) =>
    ChatViewModel(
      FakeCatalogRepository(),
      assistantRepository: assistant,
      auth: auth,
      session: session,
      location: const FixedLocationSource(
        GeoFix(latitude: 31.95, longitude: 35.91),
        isDeviceLocation: true,
      ),
      deliveryLocationStore: MemoryDeliveryLocationStore(),
      pollingEnabled: false,
    );

void main() {
  testWidgets('the app probes the injected assistant once with the live token', (
    WidgetTester tester,
  ) async {
    final assistant = FakeAssistantRepository();
    final session = SessionController(
      storage: MemoryTokenStorage(),
      autoRefresh: false,
    )..setSession(testSession('injected'));

    await tester.pumpWidget(
      SofraApp(
        repository: FakeCatalogRepository(),
        assistantRepository: assistant,
        auth: StubAuthRepository(),
        session: session,
        deliveryLocationStore: MemoryDeliveryLocationStore(),
        pollingEnabled: false,
      ),
    );
    await tester.pumpAndSettle();

    expect(session.restored, isTrue);
    expect(assistant.capabilityTokens, ['injected']);
  });

  testWidgets('the sign-in sheet routes login, MFA and pop result through the model', (
    WidgetTester tester,
  ) async {
    final storage = MemoryTokenStorage();
    final session = SessionController(storage: storage, autoRefresh: false);
    final auth = StubAuthRepository(
      onLogin: ({required phone, required password}) async {
        throw AuthException(
          AuthFailure.mfaRequired,
          challengeToken: 'challenge-ui',
          expiresIn: 300,
        );
      },
      onVerifyMfa: ({required challengeToken, required code}) async {
        final next = testSession('verified-ui');
        session.setSession(next);
        return next;
      },
    );
    session.setRepository(auth);
    final assistant = FakeAssistantRepository();
    final model = _model(
      auth: auth,
      session: session,
      assistant: assistant,
    );
    bool? result;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () async {
                result = await showModalBottomSheet<bool>(
                  context: context,
                  isScrollControlled: true,
                  builder: (_) => SignInSheet(viewModel: model),
                );
              },
              child: const Text('open sign in'),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('open sign in'));
    await tester.pumpAndSettle();

    expect(find.text('تسجيل الدخول'), findsOneWidget);
    await tester.enterText(_field('رقم الهاتف'), '+962790000001');
    await tester.enterText(_field('كلمة المرور'), 'correct horse battery');
    await tester.tap(find.widgetWithText(FilledButton, 'دخول'));
    await tester.pumpAndSettle();

    expect(find.text('التحقق بخطوتين'), findsOneWidget);
    expect(auth.logins, 1);
    await tester.enterText(_field('رمز التحقق'), '654321');
    await tester.tap(find.widgetWithText(FilledButton, 'تحقق'));
    await tester.pumpAndSettle();

    expect(result, isTrue);
    expect(auth.mfaVerifications, 1);
    expect(model.isSignedIn, isTrue);
    expect(assistant.capabilityTokens, contains('verified-ui'));
    expect(storage.value, isNotNull);
  });

  testWidgets('the profile sheet loads the injected account endpoint', (
    WidgetTester tester,
  ) async {
    final auth = StubAuthRepository(onMe: () async => testProfile());
    final session = SessionController(
      storage: MemoryTokenStorage(),
      autoRefresh: false,
    )..setSession(testSession('profile'));

    await tester.pumpWidget(
      SofraApp(
        repository: FakeCatalogRepository(),
        assistantRepository: FakeAssistantRepository(),
        auth: auth,
        session: session,
        deliveryLocationStore: MemoryDeliveryLocationStore(),
        pollingEnabled: false,
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('الحساب'));
    await tester.pumpAndSettle();

    expect(find.text('الحساب'), findsWidgets);
    expect(find.text('رقم الهاتف'), findsOneWidget);
    expect(find.text('+962790000001'), findsOneWidget);
    expect(find.text('customer'), findsOneWidget);
  });
}
