import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:google_fonts/google_fonts.dart';

import 'package:sofra_client/features/orders/data/ordering_repository.dart';
import 'package:sofra_client/features/orders/presentation/cart_screen.dart';
import 'package:sofra_client/features/orders/presentation/checkout_screen.dart';

import 'order_test_helpers.dart';

void main() {
  setUpAll(() {
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  testWidgets('cart loads the durable draft, updates quantities and totals', (
    tester,
  ) async {
    final draft = FakeDraftStore([testLine()]);
    final session = await signedInSession();
    await tester.pumpWidget(
      orderHarness(
        child: const CartScreen(),
        repository: FakeOrderingRepository(),
        draftStore: draft,
        session: session,
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('سلة الطلب'), findsOneWidget);
    expect(find.text('Test Dish'), findsOneWidget);
    expect(find.text('5.000 د.أ'), findsNWidgets(2));

    await tester.tap(find.byTooltip('+'));
    await tester.pumpAndSettle();
    expect(find.text('3'), findsOneWidget);
    expect(find.text('7.500 د.أ'), findsNWidgets(2));
    expect(draft.saves, 1);

    await tester.tap(find.byTooltip('−'));
    await tester.pumpAndSettle();
    expect(find.text('2'), findsOneWidget);

    await tester.tap(find.text('إفراغ السلة'));
    await tester.pumpAndSettle();
    expect(draft.clears, 1);
    expect(find.text('سلتك فارغة'), findsOneWidget);
  });

  testWidgets('checkout sends the authoritative quote to create a cash order', (
    tester,
  ) async {
    useLargeView(tester);
    final repository = FakeOrderingRepository();
    final session = await signedInSession();
    await tester.pumpWidget(
      orderHarness(
        child: CheckoutScreen(
          lines: [testLine()],
          locationService: FakeLocationService(),
        ),
        repository: repository,
        draftStore: FakeDraftStore([testLine()]),
        session: session,
        extraRoutes: [
          GoRoute(
            path: '/order-result',
            builder: (_, _) => const Scaffold(body: Text('result-route')),
          ),
        ],
      ),
    );
    await tester.pumpAndSettle();

    expect(repository.quoteCalls, 1);
    expect(find.text('6.500 د.أ'), findsWidgets);

    await tester.enterText(find.byType(TextField).first, 'Amman — Test 12');
    await tester.tap(find.text('تأكيد الطلب'));
    await tester.pumpAndSettle();

    expect(repository.createCalls, 1);
    expect(repository.lastRequest!.branchId, 'branch-1');
    expect(repository.lastRequest!.lines.single.quantity, 2);
    expect(repository.lastRequest!.paymentMethod, 'cash_on_delivery');
    expect(repository.lastExpectedTotal, '6.500');
    expect(repository.lastOrderKey, startsWith('checkout:'));
    expect(find.text('result-route'), findsOneWidget);
  });

  testWidgets('card checkout starts a linked payment attempt', (tester) async {
    useLargeView(tester);
    final repository = FakeOrderingRepository();
    final session = await signedInSession();
    await tester.pumpWidget(
      orderHarness(
        child: CheckoutScreen(
          lines: [testLine()],
          locationService: FakeLocationService(),
        ),
        repository: repository,
        draftStore: FakeDraftStore([testLine()]),
        session: session,
        extraRoutes: [
          GoRoute(
            path: '/payment',
            builder: (_, _) => const Scaffold(body: Text('payment-route')),
          ),
        ],
      ),
    );
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField).first, 'Amman — Test 12');
    await tester.tap(find.text('بطاقة'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد الطلب'));
    await tester.pumpAndSettle();

    expect(repository.lastRequest!.paymentMethod, 'card');
    expect(repository.paymentCalls, 1);
    expect(repository.lastPaymentKey, startsWith('payment:'));
    expect(find.text('payment-route'), findsOneWidget);
  });

  testWidgets('an expired session keeps the checkout on screen with guidance', (
    tester,
  ) async {
    useLargeView(tester);
    final repository = FakeOrderingRepository()
      ..createError = const OrderingException(OrderingFailure.unauthorized);
    final session = await signedInSession();
    await tester.pumpWidget(
      orderHarness(
        child: CheckoutScreen(
          lines: [testLine()],
          locationService: FakeLocationService(),
        ),
        repository: repository,
        draftStore: FakeDraftStore([testLine()]),
        session: session,
      ),
    );
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField).first, 'Amman — Test 12');
    await tester.tap(find.text('تأكيد الطلب'));
    await tester.pumpAndSettle();

    expect(
      find.text('انتهت صلاحية الجلسة. سجّل الدخول مجدداً.'),
      findsOneWidget,
    );
  });

  testWidgets('cart renders localized LTR copy in English', (tester) async {
    final session = await signedInSession();
    await tester.pumpWidget(
      orderHarness(
        child: const CartScreen(),
        repository: FakeOrderingRepository(),
        draftStore: FakeDraftStore([testLine()]),
        session: session,
        locale: const Locale('en'),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Your cart'), findsOneWidget);
    expect(find.text('Continue to checkout'), findsOneWidget);
    expect(
      Directionality.of(tester.element(find.text('Your cart'))),
      TextDirection.ltr,
    );
  });
}
