import 'dart:async';

import 'package:flutter/material.dart';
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
DateTime _clock() => now;

DeliveryTracking _tracking({
  String orderId = '11112222',
  String state = 'assigned',
  String orderStatus = 'ready',
  String? acceptedAt,
  int? remaining,
  int? eta,
  String? total,
  int? itemCount,
}) => DeliveryTracking(
  orderId: orderId,
  orderStatus: orderStatus,
  state: state,
  courier: const CourierInfo(id: 'c1', phone: '+962790000009'),
  assignedAt: '2026-11-25T10:00:00Z',
  acceptedAt: acceptedAt,
  deliveryAddress: 'الزرقاء - الجديدة',
  deliveryLatitude: 32.0728,
  deliveryLongitude: 36.088,
  total: total,
  currency: total == null ? null : 'JOD',
  itemCount: itemCount,
  remainingDistanceM: remaining,
  estimatedMinutesRemaining: eta,
  etaBasis: eta == null
      ? 'insufficient_movement'
      : 'observed_speed_straight_line',
);

class _FakeApi implements CourierApi {
  @override
  dynamic noSuchMethod(Invocation invocation) => null;

  _FakeApi(this.rows);

  List<DeliveryTracking> rows;
  final List<String> calls = [];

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
  Future<List<DeliveryTracking>> deliveries() async => rows;

  @override
  Future<DeliveryTracking> delivery(String orderId) async {
    calls.add('delivery:$orderId');
    return rows.first;
  }

  @override
  Future<DeliveryTracking> accept(String orderId) async {
    calls.add('accept:$orderId');
    return _tracking(orderId: orderId, acceptedAt: '2026-11-25T10:01:00Z');
  }

  @override
  Future<DeliveryTracking> failDelivery(
    String orderId, {
    required DeliveryFailureReason reason,
    String? note,
    String? idempotencyKey,
    String? locationExceptionId,
  }) async {
    calls.add('fail:$orderId:${reason.wire}');
    return _tracking(
      orderId: orderId,
      state: 'delivery_failed',
      orderStatus: 'delivery_failed',
    );
  }

  @override
  Future<DeliveryTracking> requestGpsException(
    String orderId, {
    required String reason,
    String? idempotencyKey,
  }) async {
    calls.add('gps:$orderId');
    return _tracking(orderId: orderId, state: 'picked_up');
  }

  @override
  Future<LocationExceptionReceipt> recordLocationException(
    String orderId, {
    required String reason,
    String? note,
    String? idempotencyKey,
  }) async {
    calls.add('location-exception:$orderId');
    return const LocationExceptionReceipt(
      id: 'exc-1',
      proximityState: 'unknown',
    );
  }

  @override
  Future<DeliveryTracking> pickup(String orderId, {String? idempotencyKey}) async {
    calls.add('pickup:$orderId');
    return _tracking(
      orderId: orderId,
      state: 'picked_up',
      orderStatus: 'out_for_delivery',
      acceptedAt: '2026-11-25T10:01:00Z',
    );
  }

  @override
  Future<DeliveryTracking> complete(
    String orderId, {
    String? reason,
    String? idempotencyKey,
    String? locationExceptionId,
    String proofType = 'none',
    String? proofReference,
  }) async {
    calls.add('complete:$orderId');
    return _tracking(
      orderId: orderId,
      state: 'delivered',
      orderStatus: 'delivered',
    );
  }

  @override
  Future<DeliveryTracking> reportLocation({
    required String orderId,
    required double latitude,
    required double longitude,
    double? accuracyM,
    DateTime? recordedAt,
  }) async {
    calls.add('report:$orderId');
    return _tracking(
      orderId: orderId,
      state: 'picked_up',
      orderStatus: 'out_for_delivery',
      acceptedAt: '2026-11-25T10:01:00Z',
      remaining: 800,
      eta: 3,
    );
  }
}

class _FakeLocation implements LocationSource {
  @override
  bool get isDeviceLocation => true;

  @override
  Future<GeoFix> current() async =>
      const GeoFix(latitude: 32.071, longitude: 36.087, accuracyM: 6);
}

class _SilentStream implements CourierLocationStream {
  final _controller = StreamController<GeoFix>();
  bool cancelled = false;

  _SilentStream() {
    _controller.onCancel = () => cancelled = true;
  }

  @override
  Stream<GeoFix> positions() => _controller.stream;
}

CourierViewModel _model(CourierApi api, {CourierLocationStream? stream}) =>
    CourierViewModel(
      api: api,
      stream: stream ?? _SilentStream(),
      locationSource: _FakeLocation(),
      clock: _clock,
    );

/// Three stationary readings spanning 6 s: the only state that unlocks an
/// action.
void _feedStopped(CourierViewModel model) {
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

void _feedMoving(CourierViewModel model) {
  model.recordReading(
    GeoFix(
      latitude: 32.07,
      longitude: 36.08,
      accuracyM: 6,
      capturedAt: now,
      speedMps: 9,
      speedAccuracyMps: 0.3,
    ),
  );
}

Future<void> _pump(WidgetTester tester, CourierViewModel model) async {
  tester.view.physicalSize = const Size(900, 2200);
  tester.view.devicePixelRatio = 2.0;
  addTearDown(() {
    tester.view.resetPhysicalSize();
    tester.view.resetDevicePixelRatio();
  });
  await tester.pumpWidget(
    MaterialApp(
      home: CourierScreen(repository: model.api, viewModel: model),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _tapVisible(WidgetTester tester, String label) async {
  final finder = find.text(label);
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

FilledButton _buttonFor(WidgetTester tester, String label) =>
    tester.widget<FilledButton>(
      find.ancestor(of: find.text(label), matching: find.byType(FilledButton)),
    );

void main() {
  setUp(() {
    now = DateTime.utc(2026, 11, 25, 10);
  });

  testWidgets('an assigned delivery shows its trip facts', (tester) async {
    final api = _FakeApi([
      _tracking(remaining: 1500, eta: 6, total: '2.750', itemCount: 3),
    ]);
    await _pump(tester, _model(api));

    expect(find.text('وضع المندوب'), findsOneWidget);
    expect(find.text('الزرقاء - الجديدة'), findsOneWidget);
    expect(find.text('جاهز للتوصيل'), findsOneWidget);
    expect(find.text(distanceText(1500)), findsOneWidget);
    expect(find.text(minutesText(6)), findsOneWidget);
    expect(find.text(amountText('2.750')), findsOneWidget);
    expect(find.text(countText(3, 'أصناف')), findsOneWidget);
    expect(find.text('قبول'), findsOneWidget);
    expect(find.text('تأكيد الاستلام'), findsOneWidget);
    expect(find.text('إيقاف الإرسال'), findsNothing);
  });

  testWidgets('an ETA the server could not justify is shown as unavailable', (
    tester,
  ) async {
    await _pump(tester, _model(_FakeApi([_tracking(remaining: 900)])));

    expect(find.text('غير متاح — لا حركة كافية بعد'), findsOneWidget);
  });

  testWidgets('an accepted delivery hides the accept action', (tester) async {
    await _pump(
      tester,
      _model(_FakeApi([_tracking(acceptedAt: '2026-11-25T10:01:00Z')])),
    );

    expect(find.text('قبول'), findsNothing);
    expect(find.text('تأكيد الاستلام'), findsOneWidget);
  });

  testWidgets('pickup is disabled while the vehicle is moving', (tester) async {
    final model = _model(_FakeApi([_tracking()]));
    _feedMoving(model);
    await _pump(tester, model);

    expect(find.text('المركبة تتحرك — التأكيد معطّل'), findsOneWidget);
    expect(_buttonFor(tester, 'تأكيد الاستلام').onPressed, isNull);
  });

  testWidgets('pickup stays disabled until three readings confirm a stop', (
    tester,
  ) async {
    final api = _FakeApi([_tracking()]);
    final model = _model(api);
    // Two readings are not enough.
    for (var i = 0; i < 2; i++) {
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
    await _pump(tester, model);

    expect(_buttonFor(tester, 'تأكيد الاستلام').onPressed, isNull);
    expect(find.textContaining('2/3'), findsOneWidget);
    expect(api.calls.where((call) => call.startsWith('pickup')), isEmpty);
  });

  testWidgets('a confirmed stop unlocks pickup', (tester) async {
    final api = _FakeApi([_tracking()]);
    final model = _model(api);
    _feedStopped(model);
    await _pump(tester, model);

    expect(find.text('متوقف — التأكيد متاح'), findsOneWidget);
    expect(_buttonFor(tester, 'تأكيد الاستلام').onPressed, isNotNull);

    await _tapVisible(tester, 'تأكيد الاستلام');
    await tester.pumpAndSettle();

    expect(api.calls, contains('pickup:11112222'));
    expect(find.text('في الطريق إليك'), findsOneWidget);
  });

  testWidgets('completing the delivery calls the server and clears the row', (
    tester,
  ) async {
    final api = _FakeApi([
      _tracking(
        state: 'picked_up',
        orderStatus: 'out_for_delivery',
        acceptedAt: '2026-11-25T10:01:00Z',
      ),
    ]);
    final model = _model(api);
    _feedStopped(model);
    await _pump(tester, model);

    await _tapVisible(tester, 'تم التسليم');
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد'));
    await tester.pumpAndSettle();

    expect(api.calls, contains('complete:11112222'));
    expect(find.text('لا توجد توصيلات مسندة إليك حالياً.'), findsOneWidget);
  });

  testWidgets('an unknown GPS state offers an explicit stop check', (
    tester,
  ) async {
    await _pump(tester, _model(_FakeApi([_tracking()])));

    expect(find.text('بانتظار قراءة موقع'), findsOneWidget);
    expect(find.text('تحقّق من التوقف'), findsOneWidget);
  });

  testWidgets('an empty list says so instead of showing an empty card', (
    tester,
  ) async {
    await _pump(tester, _model(_FakeApi(const [])));

    expect(find.text('لا توجد توصيلات مسندة إليك حالياً.'), findsOneWidget);
  });

  testWidgets('leaving the app mid-trip warns that reporting stopped', (
    tester,
  ) async {
    final api = _FakeApi([
      _tracking(
        state: 'picked_up',
        orderStatus: 'out_for_delivery',
        acceptedAt: '2026-11-25T10:01:00Z',
      ),
    ]);
    final model = _model(api, stream: _SilentStream());
    _feedStopped(model);
    await _pump(tester, model);

    await _tapVisible(tester, 'بدء إرسال الموقع');
    await tester.pumpAndSettle();
    expect(find.text('إيقاف الإرسال'), findsOneWidget);

    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();

    expect(
      find.textContaining('توقف إرسال الموقع أثناء خروجك من التطبيق'),
      findsOneWidget,
    );
  });

  testWidgets('no background warning when nothing was being reported', (
    tester,
  ) async {
    await _pump(tester, _model(_FakeApi([_tracking(remaining: 900)])));

    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();

    expect(
      find.textContaining('توقف إرسال الموقع أثناء خروجك من التطبيق'),
      findsNothing,
    );
  });
}
