import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:sofra_client/app.dart';

void main() {
  testWidgets('the saved locale is restored once preferences load', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({'sofra_locale': 'en'});

    await tester.pumpWidget(const SofraApp());
    await tester.pumpAndSettle();

    expect(find.text('Welcome to SOFRA'), findsOneWidget);
    expect(
      Directionality.of(tester.element(find.text('Welcome to SOFRA'))),
      TextDirection.ltr,
    );
  });

  testWidgets('without a saved locale the app stays Arabic', (tester) async {
    SharedPreferences.setMockInitialValues({});

    await tester.pumpWidget(const SofraApp());
    await tester.pumpAndSettle();

    expect(find.text('أهلاً بك في سُفرة'), findsOneWidget);
  });
}
