import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/core/bidi.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';
import 'package:sofra_client/features/checkout/models/order_record.dart';
import 'package:sofra_client/features/courier/data/courier_location_stream.dart';
import 'package:sofra_client/features/courier/data/courier_offer.dart';
import 'package:sofra_client/features/courier/data/courier_repository.dart';
import 'package:sofra_client/features/courier/presentation/courier_screen.dart';
import 'package:sofra_client/features/courier/view_models/courier_view_model.dart';

late DateTime now;

DeliveryTracking _tracking() => DeliveryTracking(
  orderId: '11112222',
  orderStatus: 'out_for_delivery',
  state: 'picked_up',
  courier: const CourierInfo(id: 'c1', phone: '+962790000009'),
  assignedAt: '2026-11-25T10:00:00Z',
  acceptedAt: '2026-11-25T10:01:00Z',
  deliveryAddress: 'الزرقاء - الجديدة',
  total: '2.750',
  currency: 'JOD',
  itemCount: 3,
  remainingDistanceM: 1500,
  estimatedMinutesRemaining: 6,
  etaBasis: 'observed_speed_straight_line',
);

class _Api implements CourierApi {
  @override
  dynamic noSuchMethod(Invocation invocation) => null;

  @override
  Future<CourierAvailability> availability() async =>
      const CourierAvailability();

  @override
  Future<CourierAvailability> setAvailability({required bool online}) async =>
      CourierAvailability(
        status: online ? 'online' : 'offline',
        receivingOffers: online,
      );

  @override
  Future<List<CourierOffer>> offers() async => const [];

  @override
  Future<DeliveryTracking> acceptOffer(String offerId) async =>
      throw UnimplementedError('offers are not exercised in this test');

  @override
  Future<List<DeliveryTracking>> deliveries() async => [_tracking()];

  @override
  Future<DeliveryTracking> delivery(String orderId) async => _tracking();

  @override
  Future<DeliveryTracking> accept(String orderId) async => _tracking();

  @override
  Future<DeliveryTracking> pickup(String orderId, {String? idempotencyKey}) async =>
      _tracking();

  @override
  Future<DeliveryTracking> complete(
    String orderId, {
    String? reason,
    String? idempotencyKey,
    String? locationExceptionId,
    String proofType = 'none',
    String? proofReference,
  }) async => _tracking();

  @override
  Future<DeliveryTracking> failDelivery(
    String orderId, {
    required DeliveryFailureReason reason,
    String? note,
    String? idempotencyKey,
    String? locationExceptionId,
  }) async => _tracking();

  @override
  Future<DeliveryTracking> requestGpsException(
    String orderId, {
    required String reason,
    String? idempotencyKey,
  }) async => _tracking();

  @override
  Future<LocationExceptionReceipt> recordLocationException(
    String orderId, {
    required String reason,
    String? note,
    String? idempotencyKey,
  }) async => const LocationExceptionReceipt(
    id: 'exc-1',
    proximityState: 'unknown',
  );

  @override
  Future<DeliveryTracking> reportLocation({
    required String orderId,
    required double latitude,
    required double longitude,
    double? accuracyM,
    DateTime? recordedAt,
  }) async => _tracking();
}

class _Stream implements CourierLocationStream {
  final _controller = StreamController<GeoFix>();

  @override
  Stream<GeoFix> positions() => _controller.stream;
}

class _Location implements LocationSource {
  @override
  bool get isDeviceLocation => true;

  @override
  Future<GeoFix> current() async => GeoFix(
    latitude: 32.07,
    longitude: 36.08,
    accuracyM: 6,
    capturedAt: now,
    speedMps: 0,
    speedAccuracyMps: 0.3,
  );
}

CourierViewModel _model() => CourierViewModel(
  api: _Api(),
  stream: _Stream(),
  locationSource: _Location(),
  clock: () => now,
);

void _stopped(CourierViewModel model) {
  for (var i = 0; i < 3; i++) {
    now = now.add(const Duration(seconds: 3));
    model.recordReading(
      GeoFix(
        latitude: 32.07,
        longitude: 36.08,
        accuracyM: 6,
        capturedAt: now,
        speedMps: 0,
        speedAccuracyMps: 0.3,
      ),
    );
  }
}

Future<void> _pump(WidgetTester tester, CourierViewModel model) async {
  // A tall viewport keeps the gated actions inside the semantics tree.
  tester.view.physicalSize = const Size(420, 1000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MaterialApp(
      locale: const Locale('ar', 'JO'),
      supportedLocales: const [Locale('ar', 'JO'), Locale('en')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: CourierScreen(repository: model.api, viewModel: model),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    now = DateTime.utc(2026, 11, 25, 10);
  });

  test('numbers are isolated so the currency never jumps to the wrong side', () {
    expect(isolateLtr('2.750'), '\u20662.750\u2069');
    expect(amountText('2.750'), '\u20662.75\u2069 د.أ');
    expect(amountText('12.000', currency: 'USD'), '\u206612.000\u2069 USD');
    expect(distanceText(850), '\u2066850\u2069 م');
    expect(distanceText(1500), '\u20661.5\u2069 كم');
    expect(minutesText(6), '\u20666\u2069 د');
    expect(countText(3, 'أصناف'), '\u20663\u2069 أصناف');
    expect(currencyLabel(null), 'د.أ');
  });

  test('amountText formats JOD at exactly two decimals regardless of input precision', () {
    expect(amountText('0'), '\u20660.00\u2069 د.أ');
    expect(amountText('15'), '\u206615.00\u2069 د.أ');
    expect(amountText('15.0'), '\u206615.00\u2069 د.أ');
    expect(amountText('15.000'), '\u206615.00\u2069 د.أ');
    expect(amountText('15.005'), '\u206615.01\u2069 د.أ');
    expect(amountText('999.999'), '\u20661000.00\u2069 د.أ');
    expect(amountText('0.5'), '\u20660.50\u2069 د.أ');
  });

  test('amountText preserves non-JOD currency precision', () {
    expect(amountText('12.000', currency: 'USD'), '\u206612.000\u2069 USD');
    expect(amountText('7.5', currency: 'SAR'), '\u20667.5\u2069 SAR');
  });

  testWidgets('the driver screen renders right-to-left', (tester) async {
    final model = _model();
    _stopped(model);
    await _pump(tester, model);

    expect(
      Directionality.of(tester.element(find.text('وضع المندوب'))),
      TextDirection.rtl,
    );
    // The amount keeps its digits and currency around one isolate.
    expect(find.text(amountText('2.750')), findsOneWidget);
    expect(find.text(distanceText(1500)), findsOneWidget);
  });

  testWidgets('delivery actions expose an Arabic accessibility label', (
    tester,
  ) async {
    final handle = tester.ensureSemantics();
    final model = _model();
    _stopped(model);
    await _pump(tester, model);

    final gate = find.byWidgetPredicate(
      (widget) =>
          widget is Semantics &&
          (widget.properties.label ?? '').startsWith('تأكيد تسليم الطلب'),
    );
    expect(
      gate,
      findsOneWidget,
      reason:
          'semantics labels rendered: '
          '${tester.allWidgets.whereType<Semantics>().map((w) => w.properties.label).where((l) => l != null).toList()}',
    );
    final semantics = tester.widget<Semantics>(gate);
    expect(semantics.properties.button, isTrue);
    expect(semantics.properties.enabled, isTrue);
    expect(semantics.properties.onTap, isNotNull);

    final size = tester.getSize(gate);
    expect(size.height, greaterThanOrEqualTo(48));
    expect(size.width, greaterThanOrEqualTo(48));

    handle.dispose();
  });

  testWidgets('the safe-stop gate explains itself in Arabic, not in codes', (
    tester,
  ) async {
    final handle = tester.ensureSemantics();
    final model = _model();
    model.recordReading(
      GeoFix(
        latitude: 32.07,
        longitude: 36.08,
        accuracyM: 85,
        capturedAt: now,
        speedMps: 0,
        speedAccuracyMps: 0.3,
      ),
    );
    await _pump(tester, model);

    expect(find.text('تحقّق التوقف غير متاح'), findsOneWidget);
    expect(find.textContaining('دقة الموقع ضعيفة'), findsOneWidget);

    handle.dispose();
  });
}
