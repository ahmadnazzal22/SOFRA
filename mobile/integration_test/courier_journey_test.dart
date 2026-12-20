import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:sofra_client/core/api_client.dart';
import 'package:sofra_client/features/courier/data/courier_repository.dart';
import 'package:sofra_client/features/courier/presentation/courier_screen.dart';
import 'package:sofra_client/features/courier/view_models/courier_view_model.dart';

/// The courier journey against a real backend, on a real device.
///
/// Driven by `backend/tests/courier_app_e2e_harness.py`, which boots the
/// disposable `sofra_test` cluster and the FastAPI app, seeds two ready orders
/// offered to this courier, and injects stationary GPS fixes through
/// `adb emu geo fix` while this test runs. Nothing is mocked here: every request
/// goes to the local test server over HTTP.
const String baseUrl = String.fromEnvironment('SOFRA_API_BASE_URL');
const String phone = String.fromEnvironment('SOFRA_E2E_COURIER_PHONE');
const String password = String.fromEnvironment('SOFRA_E2E_PASSWORD');

bool _exists(Finder finder) => finder.evaluate().isNotEmpty;

/// The model under test, so a timeout reports the server state it saw.
CourierViewModel? _model;

String _modelState() {
  final model = _model;
  if (model == null) return 'model=null';
  final deliveries = model.deliveries
      .map((row) => '${row.orderId.substring(0, 8)}:${row.state}')
      .join(',');
  final offers = model.offers.map((row) => row.id.substring(0, 8)).join(',');
  return 'error=${model.error} notice=${model.trackingNotice} '
      'deliveries=[$deliveries] offers=[$offers] online=${model.isOnline}';
}

Future<void> _pumpUntil(
  WidgetTester tester,
  bool Function() done, {
  required String reason,
  Duration timeout = const Duration(seconds: 120),
}) async {
  final deadline = DateTime.now().add(timeout);
  while (DateTime.now().isBefore(deadline)) {
    await tester.pump(const Duration(milliseconds: 200));
    await Future<void>.delayed(const Duration(milliseconds: 100));
    if (done()) return;
  }
  final visible = tester
      .widgetList<Text>(find.byType(Text))
      .map((widget) => widget.data)
      .whereType<String>()
      .join(' | ');
  fail(
    'Timed out after $timeout waiting for: $reason. Visible text: $visible. '
    'Model: ${_modelState()}',
  );
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder.first);
  await tester.pump(const Duration(milliseconds: 150));
  await tester.tap(finder.first);
  await tester.pump(const Duration(milliseconds: 200));
}

bool _buttonEnabled(WidgetTester tester, Finder finder) {
  if (!_exists(finder)) return false;
  return tester.widget<FilledButton>(finder.first).onPressed != null;
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('the courier completes the full journey over HTTP', (
    tester,
  ) async {
    expect(baseUrl, isNotEmpty, reason: 'SOFRA_API_BASE_URL is required');

    // 1. Real login and role verification through the production API client.
    // The product access token is deliberately short-lived (120s). The full
    // journey (build + two deliveries) can outlive it, so the provider re-reads
    // a mutable token that we refresh via the real login endpoint when needed.
    final api = ApiClient(baseUrl: baseUrl);
    addTearDown(api.close);
    var accessToken = '';
    Future<void> loginForToken() async {
      final session = await api.postJson(
        '/auth/login',
        body: {'phone': phone, 'password': password},
        auth: false,
      );
      final token = session['access_token'];
      expect(token, isA<String>(), reason: 'login must return an access token');
      accessToken = token! as String;
    }
    await loginForToken();
    Future<String?> tokenProvider({bool forceRefresh = false}) async =>
        accessToken;
    final authed = ApiClient(baseUrl: baseUrl, tokenProvider: tokenProvider);
    addTearDown(authed.close);
    final me = await authed.getJson('/auth/me');
    debugPrint('COURIER_E2E login ok role=${me['global_role']}');
    expect(me['global_role'], 'courier', reason: 'the seeded account is a courier');

    final repository = CourierRepository(
      baseUrl: baseUrl,
      token: tokenProvider,
    );

    final model = CourierViewModel(api: repository);
    _model = model;
    addTearDown(model.dispose);
    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(useMaterial3: true),
        home: CourierScreen(repository: repository, viewModel: model),
      ),
    );

    // 2. Online state and server-issued offers.
    await _pumpUntil(
      tester,
      () => _exists(find.text('عروض جديدة')),
      reason: 'offers issued by the store',
    );
    expect(find.text('متصل — تستقبل عروضاً'), findsOneWidget);
    expect(
      find.widgetWithText(FilledButton, 'قبول المهمة'),
      findsNWidgets(2),
      reason: 'two ready orders were offered',
    );
    debugPrint('COURIER_E2E offers visible');

    // 3. Offline stops offers; online brings the same server offer back.
    await _tap(tester, find.byType(Switch));
    await _pumpUntil(
      tester,
      () => _exists(find.text('غير متصل')),
      reason: 'offline switch',
    );
    expect(find.text('عروض جديدة'), findsNothing);
    await _tap(tester, find.byType(Switch));
    await _pumpUntil(
      tester,
      () => _exists(find.text('عروض جديدة')),
      reason: 'offers after going online again',
    );
    debugPrint('COURIER_E2E availability round trip ok');

    // 4. Accept an offer: it leaves the offer list and becomes a task.
    await _tap(tester, find.widgetWithText(FilledButton, 'قبول المهمة'));
    await _pumpUntil(
      tester,
      () => _exists(find.text('مهامي')),
      reason: 'the accepted trip appears in the task list',
    );
    expect(
      find.widgetWithText(FilledButton, 'قبول المهمة'),
      findsOneWidget,
      reason: 'only the remaining offer stays',
    );
    debugPrint('COURIER_E2E offer accepted');

    // 5. Safe-stop evidence from the device unlocks pickup.
    await _pumpUntil(
      tester,
      () => _exists(find.text('تحقّق من التوقف')),
      reason: 'stop verification action',
    );
    await _tap(tester, find.text('تحقّق من التوقف'));
    await _pumpUntil(
      tester,
      () => _exists(find.textContaining('قرينة من الجهاز')),
      reason: 'safe-stop evidence from injected fixes',
    );
    await _tap(tester, find.widgetWithText(FilledButton, 'تأكيد الاستلام'));
    await _pumpUntil(
      tester,
      () => _exists(find.text('بدء إرسال الموقع')),
      reason: 'picked up state',
    );
    debugPrint('COURIER_E2E picked up');

    // 6. Foreground position reporting while the screen is open.
    await _tap(tester, find.text('بدء إرسال الموقع'));
    await _pumpUntil(
      tester,
      () => _exists(find.textContaining('يُرسل موقعك')),
      reason: 'position reports accepted by the server',
    );
    debugPrint('COURIER_E2E location reporting');

    // 7. Deliver: the trip closes and leaves the list.
    await _pumpUntil(
      tester,
      () => _buttonEnabled(
        tester,
        find.widgetWithText(FilledButton, 'تم التسليم'),
      ),
      reason: 'delivery allowed after stationary evidence',
    );
    await _tap(tester, find.widgetWithText(FilledButton, 'تم التسليم'));
    await _pumpUntil(
      tester,
      () => !_exists(find.text('بدء إرسال الموقع')),
      reason: 'delivered trip leaves the task list',
    );
    debugPrint('COURIER_E2E delivered');

    // Refresh the real access token before the second branch (the product
    // token TTL is 120s by policy; the full journey legitimately exceeds it).
    await loginForToken();
    debugPrint('COURIER_E2E re-login ok for second branch');

    // 8. Second offer: accept, pick up, then record a failed delivery.
    // The offers section sits at the top of the list, but the journey's taps
    // scrolled it down past the trip cards (and drags starting mid-list are
    // absorbed by the maps). Jump the scroll position back to the top until
    // the offers section builds.
    for (var drag = 0; drag < 10; drag++) {
      if (_exists(find.widgetWithText(FilledButton, 'قبول المهمة'))) break;
      final scrollable = tester.state<ScrollableState>(
        find.byType(Scrollable).first,
      );
      scrollable.position.jumpTo(0);
      await tester.pump(const Duration(milliseconds: 300));
    }
    await _pumpUntil(
      tester,
      () => _exists(find.widgetWithText(FilledButton, 'قبول المهمة')),
      reason: 'second offer still listed',
    );
    await _tap(tester, find.widgetWithText(FilledButton, 'قبول المهمة'));
    // The assigned trip card lands at the bottom of the list; jump there so
    // its stop-verification button builds.
    for (var drag = 0; drag < 10; drag++) {
      if (_exists(find.text('تحقّق من التوقف'))) break;
      final scrollable = tester.state<ScrollableState>(
        find.byType(Scrollable).first,
      );
      scrollable.position.jumpTo(scrollable.position.maxScrollExtent);
      await tester.pump(const Duration(milliseconds: 300));
    }
    await _pumpUntil(
      tester,
      () => _exists(find.text('تحقّق من التوقف')),
      reason: 'stop verification for the second trip',
    );
    await _tap(tester, find.text('تحقّق من التوقف'));
    await _pumpUntil(
      tester,
      () => _exists(find.textContaining('قرينة من الجهاز')),
      reason: 'second safe-stop evidence',
    );
    // Stop evidence takes ~30s of stationary readings; the 120s access token
    // from the branch re-login may have expired again by confirmation time.
    await loginForToken();
    await _tap(tester, find.widgetWithText(FilledButton, 'تأكيد الاستلام'));
    await _pumpUntil(
      tester,
      () => _exists(find.widgetWithText(OutlinedButton, 'تعذّر التسليم')),
      reason: 'failure action after pickup',
    );
    debugPrint('COURIER_E2E second picked up ${_modelState()}');
    await _tap(tester, find.widgetWithText(OutlinedButton, 'تعذّر التسليم'));
    await _pumpUntil(
      tester,
      () => _exists(find.text('رفض العميل الاستلام')),
      reason: 'approved failure reasons',
    );
    await _tap(tester, find.text('رفض العميل الاستلام'));
    debugPrint('COURIER_E2E failure sheet reason selected');
    await _tap(tester, find.widgetWithText(FilledButton, 'تسجيل تعذّر التسليم'));
    debugPrint('COURIER_E2E failure submitted ${_modelState()}');
    await _pumpUntil(
      tester,
      () => _exists(find.textContaining('سُجّل تعذّر التسليم')),
      reason: 'failure recorded and sent to review',
    );
    debugPrint('COURIER_E2E failure recorded');
    debugPrint('COURIER_E2E_PASS');
    // Let in-flight native map creation settle while the tree is still
    // mounted; tearing down mid-creation trips a plugin-side assertion.
    for (var settle = 0; settle < 6; settle++) {
      await tester.pump(const Duration(milliseconds: 500));
    }
  });
}
