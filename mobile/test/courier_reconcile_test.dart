import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';
import 'package:sofra_client/features/checkout/models/order_record.dart';
import 'package:sofra_client/features/courier/data/courier_location_stream.dart';
import 'package:sofra_client/features/courier/data/courier_offer.dart';
import 'package:sofra_client/features/courier/data/courier_repository.dart';
import 'package:sofra_client/features/courier/view_models/courier_view_model.dart';

late DateTime now;
DateTime _clock() => now;

DeliveryTracking _tracking({
  String orderId = 'o1',
  String state = 'assigned',
  String orderStatus = 'ready',
  String? acceptedAt,
  String? latestRecordedAt,
}) => DeliveryTracking(
  orderId: orderId,
  orderStatus: orderStatus,
  state: state,
  courier: const CourierInfo(id: 'c1', phone: '+962790000009'),
  assignedAt: '2026-11-25T10:00:00Z',
  acceptedAt: acceptedAt,
  latestLocation: latestRecordedAt == null
      ? null
      : DeliveryLocation(
          latitude: 32.07,
          longitude: 36.08,
          recordedAt: latestRecordedAt,
        ),
  deliveryAddress: 'الزرقاء - الجديدة',
  remainingDistanceM: 900,
);

class _Api implements CourierApi {
  @override
  dynamic noSuchMethod(Invocation invocation) => null;

  final List<String> calls = [];
  List<DeliveryTracking> rows = const [];
  DeliveryTracking? fresh;
  Object? reportFailure;
  Object? pickupFailure;
  Object? completeFailure;
  Completer<void>? pickupGate;
  Completer<void>? completeGate;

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
    final value = fresh;
    if (value == null) {
      throw const CourierException(
        'لم نتمكن من قراءة الحالة.',
        kind: CourierFailureKind.timeout,
      );
    }
    return value;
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
    final failure = pickupFailure;
    if (failure != null) throw failure;
    final gate = pickupGate;
    if (gate != null) await gate.future;
    return _tracking(
      orderId: orderId,
      state: 'picked_up',
      orderStatus: 'out_for_delivery',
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
    final failure = completeFailure;
    if (failure != null) throw failure;
    final gate = completeGate;
    if (gate != null) await gate.future;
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
    final failure = reportFailure;
    if (failure != null) throw failure;
    return _tracking(
      orderId: orderId,
      state: 'picked_up',
      orderStatus: 'out_for_delivery',
      latestRecordedAt: recordedAt?.toIso8601String(),
    );
  }
}

class _Stream implements CourierLocationStream {
  final _controller = StreamController<GeoFix>();

  @override
  Stream<GeoFix> positions() => _controller.stream;

  void emit(GeoFix fix) => _controller.add(fix);
}

class _Location implements LocationSource {
  @override
  bool get isDeviceLocation => true;

  @override
  Future<GeoFix> current() async => _fix();
}

GeoFix _fix({double speed = 0, double? accuracy = 6, DateTime? at}) => GeoFix(
  latitude: 32.07,
  longitude: 36.08,
  accuracyM: accuracy,
  capturedAt: at ?? now,
  speedMps: speed,
  speedAccuracyMps: 0.3,
);

CourierViewModel _model(
  _Api api, {
  CourierLocationStream? stream,
  Duration interval = const Duration(seconds: 10),
}) => CourierViewModel(
  api: api,
  stream: stream ?? _Stream(),
  locationSource: _Location(),
  clock: _clock,
  minReportInterval: interval,
);

void _stopped(CourierViewModel model) {
  for (var i = 0; i < 3; i++) {
    now = now.add(const Duration(seconds: 3));
    model.recordReading(_fix(at: now));
  }
}

void main() {
  setUp(() {
    now = DateTime.utc(2026, 11, 25, 10);
  });

  test('a 409 on a location report refetches and keeps the trip alive', () async {
    final api = _Api()
      ..reportFailure = const CourierException(
        'تغيّرت حالة هذا الطلب. جارٍ التحقق.',
        kind: CourierFailureKind.conflict,
        statusCode: 409,
      )
      ..fresh = _tracking(
        state: 'picked_up',
        orderStatus: 'out_for_delivery',
      );
    final model = _model(api);

    await model.startTracking('o1');

    expect(api.calls, contains('delivery:o1'));
    expect(model.isTracking, isTrue);
    expect(model.hasQueuedFix, isFalse);
    expect(model.reportError, isNull);
    expect(model.trackingNotice, contains('متأخرة'));
    model.dispose();
  });

  test('a 409 whose state is terminal stops tracking and removes the row', () async {
    final api = _Api()
      ..rows = [_tracking(state: 'picked_up', orderStatus: 'out_for_delivery')]
      ..reportFailure = const CourierException(
        'تغيّرت حالة هذا الطلب. جارٍ التحقق.',
        kind: CourierFailureKind.conflict,
      )
      ..fresh = _tracking(state: 'delivered', orderStatus: 'delivered');
    final model = _model(api);

    await model.startTracking('o1');

    expect(model.isTracking, isFalse);
    expect(model.deliveries, isEmpty);
    model.dispose();
  });

  test('a 422 reading is discarded without stopping the trip', () async {
    final api = _Api()
      ..reportFailure = const CourierException(
        'رفض الخادم هذه القراءة. لم تتغيّر حالة الطلب.',
        kind: CourierFailureKind.invalid,
        statusCode: 422,
      );
    final model = _model(api);

    await model.startTracking('o1');

    expect(model.isTracking, isTrue);
    expect(model.reportError, isNull);
    expect(model.trackingNotice, contains('رفضها الخادم'));
    expect(api.calls.where((call) => call.startsWith('delivery')), isEmpty);
    model.dispose();
  });

  test('a 429 blocks new reports until Retry-After elapses', () async {
    final stream = _Stream();
    final api = _Api()
      ..reportFailure = const CourierException(
        'عدد كبير من تحديثات الموقع. سنعيد المحاولة بعد 20 ثانية.',
        kind: CourierFailureKind.throttled,
        statusCode: 429,
        retryAfter: Duration(seconds: 20),
      );
    final model = _model(api, stream: stream, interval: Duration.zero);

    await model.startTracking('o1');
    expect(model.reportError, contains('20'));
    expect(api.calls.where((call) => call.startsWith('report')), hasLength(1));

    api.reportFailure = null;
    now = now.add(const Duration(seconds: 5));
    stream.emit(_fix(at: now));
    await Future<void>.delayed(Duration.zero);

    expect(
      api.calls.where((call) => call.startsWith('report')),
      hasLength(1),
      reason: 'still inside the Retry-After window',
    );

    now = now.add(const Duration(seconds: 25));
    stream.emit(_fix(at: now));
    await Future<void>.delayed(Duration.zero);

    expect(api.calls.where((call) => call.startsWith('report')), hasLength(2));
    expect(model.reportError, isNull);
    model.dispose();
  });

  test('a timed-out pickup refetches and resolves as applied', () async {
    final api = _Api()
      ..pickupFailure = const CourierException(
        'تأخّر رد الخادم ولم نعرف النتيجة.',
        kind: CourierFailureKind.timeout,
      )
      ..fresh = _tracking(
        state: 'picked_up',
        orderStatus: 'out_for_delivery',
      );
    final model = _model(api);
    _stopped(model);

    await model.pickup('o1');

    expect(api.calls, contains('delivery:o1'));
    expect(model.error, isNull);
    expect(model.deliveries.single.state, 'picked_up');
    model.dispose();
  });

  test('a timed-out pickup that never reached the server is offered again', () async {
    final api = _Api()
      ..pickupFailure = const CourierException(
        'تأخّر رد الخادم ولم نعرف النتيجة.',
        kind: CourierFailureKind.timeout,
      )
      ..fresh = _tracking();
    final model = _model(api);
    _stopped(model);

    await model.pickup('o1');

    expect(model.error, contains('لم يصل'));
    expect(model.deliveries.single.state, 'assigned');
    model.dispose();
  });

  test('a timed-out completion that landed is not resent', () async {
    final api = _Api()
      ..rows = [_tracking(state: 'picked_up', orderStatus: 'out_for_delivery')]
      ..completeFailure = const CourierException(
        'تأخّر رد الخادم ولم نعرف النتيجة.',
        kind: CourierFailureKind.timeout,
      )
      ..fresh = _tracking(state: 'delivered', orderStatus: 'delivered');
    final model = _model(api);
    _stopped(model);

    await model.complete('o1');

    expect(
      api.calls.where((call) => call.startsWith('complete')),
      hasLength(1),
      reason: 'no blind resend',
    );
    expect(model.deliveries, isEmpty);
    expect(model.closedNotice, isNotNull);
    model.dispose();
  });

  test('a duplicate pickup tap issues one request', () async {
    final api = _Api()..pickupGate = Completer<void>();
    final model = _model(api);
    _stopped(model);

    final first = model.pickup('o1');
    final second = model.pickup('o1');
    api.pickupGate!.complete();
    await Future.wait([first, second]);

    expect(api.calls.where((call) => call == 'pickup:o1'), hasLength(1));
    model.dispose();
  });

  test('a duplicate completion tap issues one request', () async {
    final api = _Api()..completeGate = Completer<void>();
    final model = _model(api);
    _stopped(model);

    final first = model.complete('o1');
    final second = model.complete('o1');
    api.completeGate!.complete();
    await Future.wait([first, second]);

    expect(api.calls.where((call) => call == 'complete:o1'), hasLength(1));
    model.dispose();
  });

  test('a delivery action is refused while the vehicle is moving', () async {
    final api = _Api();
    final model = _model(api);
    model.recordReading(_fix(speed: 9));

    await model.pickup('o1');

    expect(api.calls, isEmpty);
    expect(model.error, contains('تتحرك'));
    model.dispose();
  });

  test('transient network failures never stop the trip or the queue', () async {
    final api = _Api()
      ..reportFailure = const CourierException(
        'لا يوجد اتصال بالخادم.',
        kind: CourierFailureKind.network,
      );
    final model = _model(api);

    await model.startTracking('o1');

    expect(model.isTracking, isTrue);
    expect(model.hasQueuedFix, isTrue);
    expect(model.trackingOrderId, 'o1');
    model.dispose();
  });
}
