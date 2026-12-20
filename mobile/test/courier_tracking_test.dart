import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';
import 'package:sofra_client/features/checkout/models/order_record.dart';
import 'package:sofra_client/features/courier/data/courier_location_stream.dart';
import 'package:sofra_client/features/courier/data/courier_offer.dart';
import 'package:sofra_client/features/courier/data/courier_repository.dart';
import 'package:sofra_client/features/courier/view_models/courier_view_model.dart';

DeliveryTracking _tracking({
  String orderId = 'o1',
  String state = 'assigned',
  String orderStatus = 'ready',
  String? latestRecordedAt,
  int pingCount = 0,
}) => DeliveryTracking(
  orderId: orderId,
  orderStatus: orderStatus,
  state: state,
  courier: const CourierInfo(id: 'c1', phone: '+962790000009'),
  assignedAt: '2026-11-25T10:00:00Z',
  latestLocation: latestRecordedAt == null
      ? null
      : DeliveryLocation(
          latitude: 32.07,
          longitude: 36.08,
          recordedAt: latestRecordedAt,
        ),
  pingCount: pingCount,
  deliveryAddress: 'الزرقاء - الجديدة',
  deliveryLatitude: 32.0728,
  deliveryLongitude: 36.088,
  remainingDistanceM: 900,
  estimatedMinutesRemaining: 4,
  etaBasis: 'observed_speed_straight_line',
);

class _FakeApi implements CourierApi {
  @override
  dynamic noSuchMethod(Invocation invocation) => null;

  _FakeApi();

  List<DeliveryTracking> list = const [];
  final List<Map<String, Object?>> reports = [];
  final List<String> calls = [];
  Object? reportFailure;
  DeliveryTracking? nextReport;
  DeliveryTracking? nextComplete;
  DeliveryTracking? nextDelivery;
  Object? deliveryFailure;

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
  Future<List<DeliveryTracking>> deliveries() async => list;

  @override
  Future<DeliveryTracking> accept(String orderId) async {
    calls.add('accept:$orderId');
    return _tracking(orderId: orderId, state: 'assigned');
  }

  @override
  Future<DeliveryTracking> pickup(String orderId, {String? idempotencyKey}) async {
    calls.add('pickup:$orderId');
    return _tracking(
      orderId: orderId,
      state: 'picked_up',
      orderStatus: 'out_for_delivery',
    );
  }

  @override
  Future<DeliveryTracking> failDelivery(
    String orderId, {
    required DeliveryFailureReason reason,
    String? note,
    String? idempotencyKey,
    String? locationExceptionId,
  }) async {
    calls.add('fail:$orderId');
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
  Future<DeliveryTracking> complete(
    String orderId, {
    String? reason,
    String? idempotencyKey,
    String? locationExceptionId,
    String proofType = 'none',
    String? proofReference,
  }) async {
    calls.add('complete:$orderId');
    return nextComplete ??
        _tracking(orderId: orderId, state: 'delivered', orderStatus: 'delivered');
  }

  @override
  Future<DeliveryTracking> delivery(String orderId) async {
    calls.add('delivery:$orderId');
    final failure = deliveryFailure;
    if (failure != null) throw failure;
    return nextDelivery ??
        _tracking(
          orderId: orderId,
          state: 'picked_up',
          orderStatus: 'out_for_delivery',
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
    calls.add('report:$orderId:$latitude:$longitude');
    reports.add({
      'orderId': orderId,
      'latitude': latitude,
      'longitude': longitude,
      'accuracyM': accuracyM,
      'recordedAt': recordedAt,
    });
    final failure = reportFailure;
    if (failure != null) throw failure;
    return nextReport ??
        _tracking(
          orderId: orderId,
          state: 'picked_up',
          orderStatus: 'out_for_delivery',
          latestRecordedAt: recordedAt?.toIso8601String(),
          pingCount: reports.length,
        );
  }
}

class _ManualStream implements CourierLocationStream {
  _ManualStream() {
    _controller.onCancel = () => cancelled = true;
  }

  final _controller = StreamController<GeoFix>();
  int listeners = 0;
  bool cancelled = false;

  @override
  Stream<GeoFix> positions() {
    listeners += 1;
    return _controller.stream;
  }

  void emit(GeoFix fix) => _controller.add(fix);
  Future<void> close() => _controller.close();
}

class _FakeLocation implements LocationSource {
  _FakeLocation({this.fix, this.failure});

  GeoFix? fix;
  Object? failure;
  int reads = 0;

  @override
  bool get isDeviceLocation => true;

  @override
  Future<GeoFix> current() async {
    reads += 1;
    final failed = failure;
    if (failed != null) throw failed;
    return fix ?? const GeoFix(latitude: 32.07, longitude: 36.08, accuracyM: 6);
  }
}

GeoFix _fix(double latitude, {double longitude = 36.08, DateTime? at}) => GeoFix(
  latitude: latitude,
  longitude: longitude,
  accuracyM: 5,
  capturedAt: at ?? DateTime.utc(2026, 11, 25, 10),
);

Future<void> _flush() => Future<void>.delayed(Duration.zero);

void main() {
  late DateTime now;
  DateTime clock() => now;

  setUp(() {
    now = DateTime.utc(2026, 11, 25, 10);
  });

  test('starting a trip posts the first fix immediately with its metadata', () async {
    final api = _FakeApi();
    final stream = _ManualStream();
    final location = _FakeLocation(
      fix: GeoFix(
        latitude: 32.0728,
        longitude: 36.088,
        accuracyM: 7.5,
        capturedAt: DateTime.utc(2026, 11, 25, 9, 59, 50),
      ),
    );
    final model = CourierViewModel(
      api: api,
      stream: stream,
      locationSource: location,
      clock: clock,
    );

    await model.startTracking('o1');

    expect(model.isTracking, isTrue);
    expect(model.trackingOrderId, 'o1');
    expect(api.reports, hasLength(1));
    expect(api.reports.single['latitude'], 32.0728);
    expect(api.reports.single['accuracyM'], 7.5);
    expect(
      api.reports.single['recordedAt'],
      DateTime.utc(2026, 11, 25, 9, 59, 50),
      reason: 'the device capture time is what the server validates',
    );
    expect(model.reportedFixes, 1);
    expect(model.lastReportAt, now);

    await stream.close();
    model.dispose();
  });

  test('fixes inside the reporting window are kept, not sent', () async {
    final api = _FakeApi();
    final stream = _ManualStream();
    final model = CourierViewModel(
      api: api,
      stream: stream,
      locationSource: _FakeLocation(),
      clock: clock,
      minReportInterval: const Duration(seconds: 10),
    );
    await model.startTracking('o1');
    expect(api.reports, hasLength(1));

    now = now.add(const Duration(seconds: 3));
    stream.emit(_fix(32.071));
    await _flush();
    expect(api.reports, hasLength(1), reason: 'throttled by minReportInterval');
    expect(model.lastFix?.latitude, 32.071, reason: 'the newest fix is kept');

    now = now.add(const Duration(seconds: 9));
    stream.emit(_fix(32.070));
    await _flush();
    expect(api.reports, hasLength(2));
    expect(api.reports.last['latitude'], 32.070);

    await stream.close();
    model.dispose();
  });

  test('an offline report is retried with the newest fix once the link is back', () async {
    final api = _FakeApi()
      ..reportFailure = const CourierException(
        'لا يوجد اتصال بالخادم. آخر موقع محفوظ وسيُرسل عند عودة الشبكة.',
        kind: CourierFailureKind.network,
      );
    final stream = _ManualStream();
    final model = CourierViewModel(
      api: api,
      stream: stream,
      locationSource: _FakeLocation(),
      clock: clock,
      minReportInterval: Duration.zero,
    );

    await model.startTracking('o1');
    expect(model.reportError, contains('اتصال'));
    expect(model.hasQueuedFix, isTrue);
    expect(model.isTracking, isTrue, reason: 'a network drop must not end the trip');

    api.reportFailure = null;
    now = now.add(const Duration(seconds: 12));
    stream.emit(_fix(32.069));
    await _flush();

    expect(model.hasQueuedFix, isFalse);
    expect(model.reportError, isNull);
    expect(api.reports, hasLength(2));
    expect(api.reports.last['latitude'], 32.069);
    expect(model.reportedFixes, 1);

    await stream.close();
    model.dispose();
  });

  test('a terminal update from the server stops the reports', () async {
    final api = _FakeApi()
      ..nextReport = _tracking(
        state: 'delivered',
        orderStatus: 'delivered',
        latestRecordedAt: '2026-11-25T10:00:00Z',
      );
    final stream = _ManualStream();
    final model = CourierViewModel(
      api: api,
      stream: stream,
      locationSource: _FakeLocation(),
      clock: clock,
      minReportInterval: Duration.zero,
    );

    await model.startTracking('o1');

    expect(model.isTracking, isFalse);
    expect(model.trackingOrderId, isNull);
    expect(model.deliveries, isEmpty);

    now = now.add(const Duration(seconds: 30));
    stream.emit(_fix(32.06));
    await _flush();
    expect(api.reports, hasLength(1), reason: 'nothing is posted after the trip ends');

    model.dispose();
  });

  test('a 409 asks the server for the state and keeps tracking while active', () async {
    final api = _FakeApi()
      ..reportFailure = const CourierException(
        'تغيّرت حالة هذا الطلب. جارٍ التحقق.',
        kind: CourierFailureKind.conflict,
        statusCode: 409,
      )
      ..nextDelivery = _tracking(
        state: 'picked_up',
        orderStatus: 'out_for_delivery',
      );
    final model = CourierViewModel(
      api: api,
      stream: _ManualStream(),
      locationSource: _FakeLocation(),
      clock: clock,
    );

    await model.startTracking('o1');

    expect(api.calls, contains('delivery:o1'));
    expect(model.isTracking, isTrue, reason: 'the trip is still active');
    expect(model.hasQueuedFix, isFalse, reason: 'the stale fix is discarded');
    expect(model.reportError, isNull);
    expect(model.trackingNotice, contains('متأخرة'));
    model.dispose();
  });

  test('a 409 whose refetch reports a closed delivery stops tracking', () async {
    final api = _FakeApi()
      ..reportFailure = const CourierException(
        'تغيّرت حالة هذا الطلب. جارٍ التحقق.',
        kind: CourierFailureKind.conflict,
        statusCode: 409,
      )
      ..nextDelivery = _tracking(
        state: 'delivered',
        orderStatus: 'delivered',
      );
    final model = CourierViewModel(
      api: api,
      stream: _ManualStream(),
      locationSource: _FakeLocation(),
      clock: clock,
    );

    await model.startTracking('o1');

    expect(model.isTracking, isFalse);
    expect(model.deliveries, isEmpty);
    model.dispose();
  });

  test('a missing permission surfaces the reason and never starts', () async {
    final api = _FakeApi();
    final location = _FakeLocation(
      failure: const LocationUnavailableException(
        'خدمة الموقع مغلقة. افتح GPS ثم أعد المحاولة.',
        kind: LocationFailureKind.serviceDisabled,
      ),
    );
    final stream = _ManualStream();
    final model = CourierViewModel(
      api: api,
      stream: stream,
      locationSource: location,
      clock: clock,
    );

    await model.startTracking('o1');

    expect(model.isTracking, isFalse);
    expect(model.error, contains('GPS'));
    expect(api.reports, isEmpty);
    expect(stream.listeners, 0, reason: 'no stream is opened without a first fix');
    model.dispose();
  });

  test('stopping cancels the stream and ignores later fixes', () async {
    final api = _FakeApi();
    final stream = _ManualStream();
    final model = CourierViewModel(
      api: api,
      stream: stream,
      locationSource: _FakeLocation(),
      clock: clock,
      minReportInterval: Duration.zero,
    );
    await model.startTracking('o1');
    expect(stream.listeners, 1);

    await model.stopTracking();
    await _flush();

    expect(model.isTracking, isFalse);
    expect(model.trackingOrderId, isNull);
    expect(stream.cancelled, isTrue);
    now = now.add(const Duration(seconds: 30));
    stream.emit(_fix(32.05));
    await _flush();
    expect(api.reports, hasLength(1));
    model.dispose();
  });

  test('completing a delivery stops tracking and clears the row', () async {
    final api = _FakeApi();
    final stream = _ManualStream();
    final model = CourierViewModel(
      api: api,
      stream: stream,
      locationSource: _FakeLocation(),
      clock: clock,
    );
    await model.load();
    await model.startTracking('o1');
    // A completion is a delivery action: it needs a confirmed stop.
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

    await model.complete('o1');

    expect(api.calls, contains('complete:o1'));
    expect(model.isTracking, isFalse);
    expect(model.deliveries, isEmpty);
    await stream.close();
    model.dispose();
  });

  test('load reports a listing failure without inventing deliveries', () async {
    final model = CourierViewModel(
      api: _FailingListApi(),
      stream: _ManualStream(),
      locationSource: _FakeLocation(),
      clock: clock,
    );

    await model.load();

    expect(model.loading, isFalse);
    expect(model.error, contains('تعذّر'));
    expect(model.deliveries, isEmpty);
    model.dispose();
  });

  test('the reported fix age is measured against the device clock', () async {
    final model = CourierViewModel(
      api: _FakeApi(),
      stream: _ManualStream(),
      locationSource: _FakeLocation(
        fix: GeoFix(
          latitude: 32.07,
          longitude: 36.08,
          capturedAt: DateTime.utc(2026, 11, 25, 9, 59),
        ),
      ),
      clock: clock,
    );

    await model.startTracking('o1');

    expect(model.lastFixAge, const Duration(minutes: 1));
    model.dispose();
  });
}

class _FailingListApi extends _FakeApi {
  @override
  Future<List<DeliveryTracking>> deliveries() async =>
      throw const CourierException('تعذّر قراءة قائمة التوصيلات.');
}
