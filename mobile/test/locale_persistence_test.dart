import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:sofra_client/core/locale/locale_controller.dart';

void main() {
  testWidgets('locale persists across controller instances', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final c1 = await LocaleController.create();
    await c1.setLocale(const Locale('en'));
    final c2 = await LocaleController.create();
    // Mock prefs persists in-memory within test process.
    expect(c2.locale.languageCode, 'en');
  });
}