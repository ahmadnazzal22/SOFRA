import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';

import 'package:sofra_client/app.dart';

void main() {
  setUpAll(() {
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  testWidgets('welcome follows a11y guidelines', (tester) async {
    final handle = tester.ensureSemantics();
    await tester.pumpWidget(const SofraApp(initialLocation: '/welcome'));
    await tester.pumpAndSettle();
    await expectLater(tester, meetsGuideline(textContrastGuideline));
    handle.dispose();
  });

  testWidgets('login follows a11y guidelines', (tester) async {
    final handle = tester.ensureSemantics();
    await tester.pumpWidget(const SofraApp(initialLocation: '/login'));
    await tester.pumpAndSettle();
    await expectLater(tester, meetsGuideline(textContrastGuideline));
    handle.dispose();
  });
}
