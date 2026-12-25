import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:sofra_client/app.dart';

void main() {
  setUpAll(() {
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });

  final routes = <String, String>{
    '/welcome': 'welcome',
    '/login': 'login',
    '/register': 'register',
    '/chat': 'chat',
    '/profile': 'profile',
    '/location': 'location',
    '/cart': 'cart',
    '/orders': 'orders',
    '/checkout': 'checkout fallback',
    '/payment': 'payment fallback',
    '/order-result': 'result fallback',
    '/orders/track': 'tracking fallback',
  };

  for (final entry in routes.entries) {
    testWidgets('route ${entry.key} renders without blank screen', (tester) async {
      await tester.pumpWidget(SofraApp(initialLocation: entry.key));
      await tester.pumpAndSettle();
      expect(find.byType(Scaffold), findsAtLeastNWidgets(1));
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('direct /profile renders profile content', (tester) async {
    await tester.pumpWidget(const SofraApp(initialLocation: '/profile'));
    await tester.pumpAndSettle();
    expect(find.text('SOFRA Customer'), findsOneWidget);
    expect(find.text('customer@sofra.app'), findsOneWidget);
  });
}
