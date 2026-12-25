import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/core/locale/locale_controller.dart';

void main() {
  setUpAll(() {
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  testWidgets('Arabic locale sets RTL direction', (tester) async {
    await tester.pumpWidget(const SofraApp(initialLocation: '/welcome'));
    await tester.pumpAndSettle();
    final dir = tester.widget<Directionality>(find.byType(Directionality).first);
    expect(dir.textDirection, TextDirection.rtl);
  });

  testWidgets('English locale sets LTR direction', (tester) async {
    final controller = LocaleController();
    await controller.setLocale(const Locale('en'));
    await tester.pumpWidget(SofraApp(
      initialLocation: '/welcome',
      localeController: controller,
    ));
    await tester.pumpAndSettle();
    final dir = tester.widget<Directionality>(find.byType(Directionality).first);
    expect(dir.textDirection, TextDirection.ltr);
  });

  testWidgets('language switch updates direction live', (tester) async {
    final controller = LocaleController();
    await tester.pumpWidget(SofraApp(
      initialLocation: '/welcome',
      localeController: controller,
    ));
    await tester.pumpAndSettle();
    expect(tester.widget<Directionality>(find.byType(Directionality).first).textDirection,
        TextDirection.rtl);
    await controller.setLocale(const Locale('en'));
    await tester.pump();
    await tester.pumpAndSettle();
    expect(tester.widget<Directionality>(find.byType(Directionality).first).textDirection,
        TextDirection.ltr);
  });
}
