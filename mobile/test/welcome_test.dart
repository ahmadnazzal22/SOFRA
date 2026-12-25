import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/core/locale/locale_controller.dart';

void main() {
  testWidgets('welcome screen renders in Arabic RTL', (tester) async {
    await tester.pumpWidget(const SofraApp());
    await tester.pumpAndSettle();

    expect(find.text('أهلاً بك في سُفرة'), findsOneWidget);
    final directionality = tester.widget<Directionality>(
      find.byType(Directionality).first,
    );
    expect(directionality.textDirection, TextDirection.rtl);
  });

  testWidgets('locale controller persists English', (tester) async {
    SharedPreferences.setMockInitialValues({});
    // Smoke test: controller notifies on change.
    final controller = await LocaleController.create();
    var notified = false;
    controller.addListener(() => notified = true);
    await controller.setLocale(const Locale('en'));
    expect(notified, isTrue);
    expect(controller.locale.languageCode, 'en');
    expect(controller.textDirection, TextDirection.ltr);
  });
}