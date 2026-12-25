// Two-phase device proof that the draft survives a real process death.
//
// Phase 1 (seed) writes a draft into real shared_preferences on the device.
// The host then runs `adb shell am force-stop com.sofra.sofra_client`, which
// kills the process (no graceful shutdown, no test-only state).
// Phase 2 (verify) is a *separate* `flutter test` invocation, so it builds a
// brand-new process that can only see what reached disk, and asserts the
// quantities and the recomputed subtotal.
//
//   flutter test integration_test/draft_persistence_test.dart -d emulator-5554 \
//     --dart-define=SOFRA_DRAFT_PHASE=seed
//   adb shell am force-stop com.sofra.sofra_client
//   flutter test integration_test/draft_persistence_test.dart -d emulator-5554 \
//     --dart-define=SOFRA_DRAFT_PHASE=verify
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/chat/data/draft_store.dart';

const _phase = String.fromEnvironment(
  'SOFRA_DRAFT_PHASE',
  defaultValue: 'seed',
);

final _priceLine = RegExp(r'^(\d+\.\d{3}) د\.أ$');

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('draft phase: $_phase', (WidgetTester tester) async {
    if (_phase == 'seed') {
      await SharedPreferencesDraftStore().clear();
    }

    await tester.pumpWidget(const SofraApp());
    await tester.pumpAndSettle();
    await tester.tap(find.text('ابدأ'));
    await tester.pumpAndSettle();

    if (_phase == 'seed') {
      await tester.tap(find.text('وجبة مشبعة'));
      await tester.pumpAndSettle(const Duration(seconds: 20));
      expect(find.text('أضف').hitTestable(), findsWidgets);

      await tester.tap(find.text('أضف').hitTestable().first);
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('مسودة الطلب'));
      await tester.pumpAndSettle();

      // Quantity 1 → 3 through the sheet controls.
      await tester.tap(find.byTooltip('زيادة الكمية').first);
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('زيادة الكمية').first);
      await tester.pumpAndSettle();

      final sheet = _readSheet(tester);
      expect(sheet.quantities, [3]);
      expect(sheet.total, closeTo(sheet.units.single * 3, 0.001));
      // Give the asynchronous preference write a moment to reach disk before
      // the host force-stops the process.
      await Future<void>.delayed(const Duration(seconds: 1));
      // ignore: avoid_print
      print('SEED ok: units=${sheet.units} quantities=${sheet.quantities} '
          'total=${sheet.total}');
      return;
    }

    // Verification phase: nothing was tapped in this process except «ابدأ»;
    // every line below can only come from storage.
    expect(find.byTooltip('مسودة الطلب'), findsOneWidget);
    expect(find.text('1'), findsWidgets, reason: 'badge shows one draft line');
    await tester.tap(find.byTooltip('مسودة الطلب'));
    await tester.pumpAndSettle();

    expect(find.text('لم تضف أصنافاً إلى المسودة بعد.'), findsNothing);
    final sheet = _readSheet(tester);
    expect(sheet.quantities, [3], reason: 'quantity survived the restart');
    expect(sheet.total, closeTo(sheet.units.single * 3, 0.001));
    // ignore: avoid_print
    print('VERIFY ok: units=${sheet.units} quantities=${sheet.quantities} '
        'total=${sheet.total}');
  });
}

class _SheetState {
  const _SheetState(this.units, this.quantities, this.total);

  final List<double> units;
  final List<int> quantities;
  final double total;
}

/// Reads the draft sheet: unit prices in row order, quantity counters, total.
_SheetState _readSheet(WidgetTester tester) {
  final texts = tester
      .widgetList<Text>(
        find.descendant(
          of: find.byType(BottomSheet),
          matching: find.byType(Text),
        ),
      )
      .map((text) => text.data ?? '')
      .toList();

  final prices = <double>[];
  for (final text in texts) {
    final match = _priceLine.firstMatch(text.trim());
    if (match != null) prices.add(double.parse(match.group(1)!));
  }
  expect(prices.length, greaterThanOrEqualTo(2),
      reason: 'one unit price plus the subtotal');

  final total = prices.removeLast();
  final quantities = texts
      .map((text) => int.tryParse(text.trim()))
      .whereType<int>()
      .toList();
  expect(quantities, isNotEmpty, reason: 'quantity counters are rendered');

  return _SheetState(prices, quantities, total);
}
