// Device-level journey against the real local backend.
//
// The app is pumped with its production wiring (``SofraApp()``), so the
// assistant request leaves the emulator and reaches the API at the configured
// base URL. No fake repository and no test-only state: a draft line asserted
// here is the line the app really keeps in memory.
//
// The assistant requires an authenticated customer, so the journey signs in
// with the disposable E2E account seeded by
// ``backend/scripts/seed_e2e_environment.py``.
//
// The remote provider is a free tier, so a turn can end in a localised
// rate-limit notice instead of catalog results. That is a valid product state
// and the test accepts it, recording which branch happened; what it never
// accepts is a crash, a blank reply or a raw server error. When results do
// arrive, the draft-order flow is asserted for real.
//
// Run against a booted emulator and a backend seeded with the E2E fixture:
//   flutter test integration_test/app_journey_test.dart -d emulator-5554 \
//     --dart-define=SOFRA_API_BASE_URL=http://127.0.0.1:8001
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/auth/presentation/login_screen.dart';
import 'package:sofra_client/features/chat/data/draft_store.dart';

const _customerPhone = '+962790000003';
const _customerPassword = 'E2E-Passw0rd!2026';

const _rateLimited = 'وصلت للحد الأقصى من الرسائل حالياً. جرّب بعد دقيقة.';
const _unavailable =
    'المساعد الذكي غير متاح في هذه البيئة حالياً. جرّب البحث المباشر في القوائم.';
const _signedOut = 'سجّل الدخول أولاً حتى أقدر أحفظ محادثتك وأساعدك بالطلب.';

/// Pumps frames until [finder] matches or [timeout] elapses.
///
/// ``pumpAndSettle`` is bounded by its own pump interval, so it cannot express
/// "wait up to N seconds for a network reply". This loop can.
Future<bool> _waitFor(
  WidgetTester tester,
  Finder finder, {
  Duration timeout = const Duration(seconds: 60),
}) async {
  final deadline = DateTime.now().add(timeout);
  while (DateTime.now().isBefore(deadline)) {
    await tester.pump(const Duration(milliseconds: 250));
    if (finder.evaluate().isNotEmpty) return true;
  }
  return false;
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('sign-in reaches the assistant and a real reply', (
    WidgetTester tester,
  ) async {
    // Start from an empty draft so a previous run cannot change the counts
    // asserted below.
    await SharedPreferencesDraftStore().clear();
    await tester.pumpWidget(const SofraApp(initialLocation: '/login'));
    await tester.pumpAndSettle();

    // The login form itself must render Arabic right-to-left.
    expect(
      Directionality.of(tester.element(find.byType(Scaffold).first)),
      TextDirection.rtl,
    );

    // Real sign-in against the seeded customer.
    final fields = find.descendant(
      of: find.byType(LoginScreen),
      matching: find.byType(TextField),
    );
    await tester.enterText(fields.at(0), _customerPhone);
    await tester.enterText(fields.at(1), _customerPassword);
    await tester.tap(
      find.descendant(
        of: find.byType(LoginScreen),
        matching: find.byType(FilledButton),
      ),
    );
    final sendButton = find.byTooltip('إرسال الطلب');
    final reachedChat = await _waitFor(
      tester,
      sendButton,
      timeout: const Duration(seconds: 40),
    );
    expect(
      find.byKey(const Key('login-error')),
      findsNothing,
      reason: 'the seeded customer must be able to sign in',
    );
    expect(reachedChat, isTrue, reason: 'sign-in must open the chat');

    // A restored conversation hides the quick prompts, so type a request
    // into the composer and send it like a customer would.
    await tester.enterText(find.byType(TextField).last, 'بدي شاورما دجاج');
    await tester.pump();
    await tester.tap(sendButton);
    await tester.pump();
    // Wait for the reply itself: grounded cards, or a localised notice.
    final anyOutcome = find.byWidgetPredicate(
      (widget) =>
          widget is Text &&
          (widget.data == 'أضف' ||
              widget.data == _rateLimited ||
              widget.data == _unavailable ||
              widget.data == _signedOut),
    );
    await _waitFor(tester, anyOutcome, timeout: const Duration(seconds: 75));
    await tester.pumpAndSettle();

    final grounded = find.text('أضف').evaluate().isNotEmpty;
    final throttled = find.text(_rateLimited).evaluate().isNotEmpty;
    final unavailable = find.text(_unavailable).evaluate().isNotEmpty;
    final signedOut = find.text(_signedOut).evaluate().isNotEmpty;
    debugPrint(
      'assistant turn: grounded=$grounded throttled=$throttled '
      'unavailable=$unavailable signedOut=$signedOut',
    );

    expect(signedOut, isFalse, reason: 'the session must survive navigation');
    expect(
      grounded || throttled || unavailable,
      isTrue,
      reason: 'every outcome must be a real answer or a localised notice',
    );

    if (!grounded) {
      // Free-tier limit or an unconfigured provider: no catalog data, so the
      // draft flow cannot be exercised in this run.
      return;
    }

    // Grounded results: add one and open the draft sheet from the badge.
    // Earlier cards stay mounted above the viewport, so target a button that
    // is actually hit-testable instead of the first match.
    final addButton = find.text('أضف').hitTestable();
    expect(addButton, findsWidgets);
    await tester.tap(addButton.first);
    await tester.pumpAndSettle();
    expect(find.byTooltip('مسودة الطلب'), findsOneWidget);
    expect(find.text('1'), findsWidgets);

    await tester.tap(find.byTooltip('مسودة الطلب'));
    await tester.pumpAndSettle();
    expect(find.text('لم تضف أصنافاً إلى المسودة بعد.'), findsNothing);
    expect(find.textContaining('د.أ'), findsWidgets);
  });
}
