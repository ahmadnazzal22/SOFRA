// Delivery failure, administrative GPS exception and out-of-address records.
//
// Covers the client half of owner decisions A1, A2, A6 and A7: the reason set,
// the server idempotency key, the approved-exception gate, the required reason
// before an out-of-address completion, and the Arabic copy that never leaks an
// English server detail.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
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
  String orderId = 'o1',
  String state = 'picked_up',
  String orderStatus = 'out_for_delivery',
  DeliveryFailureInfo? failure,
  DeliveryProximity? proximity,
  DeliveryLocationExceptionInfo? locationException,
  DeliveryGpsExceptionInfo? gpsException,
}) => DeliveryTracking(
  orderId: orderId,
  orderStatus: orderStatus,
  state: state,
  courier: const CourierInfo(id: 'c1', phone: '+962790000009'),
  assignedAt: '2026-11-25T10:00:00Z',
  acceptedAt: '2026-11-25T10:01:00Z',
  deliveryAddress: 'الزرقاء - الجديدة',
  deliveryLatitude: 32.0728,
  deliveryLongitude: 36.088,
  remainingDistanceM: 400,
  etaBasis: 'insufficient_movement',
  failure: failure,
  proximity: proximity,
  locationException: locationException,
  gpsException: gpsException,
);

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

class _Api implements CourierApi {
  @override
  dynamic noSuchMethod(Invocation invocation) => null;

  _Api([this.rows = const []]);

  List<DeliveryTracking> rows;
  final List<String> calls = [];
  final List<String?> keys = [];
  DeliveryTracking? nextDelivery;
  DeliveryTracking? nextComplete;
  DeliveryTracking? nextFail;
  DeliveryTracking? nextGps;
  CourierFailureKind? completeFailureKind;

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
    return nextDelivery ?? rows.first;
  }

  @override
  Future<DeliveryTracking> accept(String orderId) async => rows.first;

  @override
  Future<DeliveryTracking> pickup(String orderId, {String? idempotencyKey}) async {
    calls.add('pickup:$orderId');
    keys.add(idempotencyKey);
    return rows.first;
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
    calls.add('complete:$orderId:${locationExceptionId ?? '-'}');
    keys.add(idempotencyKey);
    final failure = completeFailureKind;
    if (failure != null) {
      completeFailureKind = null;
      throw CourierException('تعذّر', kind: failure);
    }
    return nextComplete ??
        _tracking(orderId: orderId, state: 'delivered', orderStatus: 'delivered');
  }

  @override
  Future<DeliveryTracking> failDelivery(
    String orderId, {
    required DeliveryFailureReason reason,
    String? note,
    String? idempotencyKey,
    String? locationExceptionId,
  }) async {
    calls.add('fail:$orderId:${reason.wire}:${note ?? '-'}');
    keys.add(idempotencyKey);
    return nextFail ??
        _tracking(
          orderId: orderId,
          state: 'delivery_failed',
          orderStatus: 'delivery_failed',
          failure: DeliveryFailureInfo(
            reason: reason.wire,
            status: 'pending_review',
            reportedAt: '2026-11-25T10:20:00Z',
            note: note,
          ),
        );
  }

  @override
  Future<DeliveryTracking> requestGpsException(
    String orderId, {
    required String reason,
    String? idempotencyKey,
  }) async {
    calls.add('gps:$orderId:$reason');
    keys.add(idempotencyKey);
    return nextGps ??
        _tracking(
          orderId: orderId,
          gpsException: const DeliveryGpsExceptionInfo(
            id: 'gps-1',
            status: 'pending',
            reason: 'لا سرعة من الجهاز',
            requestedAt: '2026-11-25T10:10:00Z',
          ),
        );
  }

  @override
  Future<LocationExceptionReceipt> recordLocationException(
    String orderId, {
    required String reason,
    String? note,
    String? idempotencyKey,
  }) async {
    calls.add('location-exception:$orderId:$reason');
    keys.add(idempotencyKey);
    return const LocationExceptionReceipt(
      id: 'exc-1',
      proximityState: 'outside',
      distanceM: 420,
    );
  }

  @override
  Future<DeliveryTracking> reportLocation({
    required String orderId,
    required double latitude,
    required double longitude,
    double? accuracyM,
    DateTime? recordedAt,
  }) async => rows.first;
}

CourierViewModel _model(_Api api) => CourierViewModel(
  api: api,
  stream: _Stream(),
  locationSource: _Location(),
  clock: _clock,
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
  tester.view.physicalSize = const Size(430, 1200);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      locale: const Locale('ar', 'JO'),
      supportedLocales: const [Locale('ar', 'JO')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      builder: (context, child) => Directionality(
        textDirection: TextDirection.rtl,
        child: child ?? const SizedBox.shrink(),
      ),
      home: CourierScreen(repository: model.api, viewModel: model),
    ),
  );
  await tester.pumpAndSettle();
}

http.Response _json(Object body, [int statusCode = 200]) => http.Response(
  jsonEncode(body),
  statusCode,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Map<String, dynamic> _payload({
  String state = 'picked_up',
  Map<String, dynamic>? failure,
  Map<String, dynamic>? proximity,
  Map<String, dynamic>? gps,
  bool replay = false,
}) => {
  'order_id': '11111111-2222-3333-4444-555555555555',
  'order_status': state == 'delivery_failed' ? 'delivery_failed' : 'out_for_delivery',
  'state': state,
  'courier': {'id': 'c1', 'phone_e164': '+962790000009'},
  'assigned_at': '2026-11-25T10:00:00Z',
  'failure': failure,
  'proximity': proximity,
  'gps_exception': gps,
  'idempotent_replay': replay,
};

void main() {
  setUp(() {
    now = DateTime.utc(2026, 11, 25, 10);
  });

  group('delivery failure', () {
    test('the five approved reasons keep their wire values', () {
      expect(DeliveryFailureReason.values.length, 5);
      expect(
        DeliveryFailureReason.values.map((reason) => reason.wire).toList(),
        [
          'customer_unreachable',
          'customer_refused',
          'wrong_address',
          'access_issue',
          'other',
        ],
      );
      expect(DeliveryFailureReason.other.requiresNote, isTrue);
      expect(DeliveryFailureReason.wrongAddress.requiresNote, isFalse);
    });

    test('the repository posts the reason, the note and an idempotency key',
        () async {
      final requests = <http.Request>[];
      final repository = CourierRepository(
        baseUrl: 'http://api.test',
        client: MockClient((request) async {
          requests.add(request);
          return _json(_payload(state: 'delivery_failed'));
        }),
      );

      await repository.failDelivery(
        'order-1',
        reason: DeliveryFailureReason.other,
        note: '  لا يوجد مدخل مطابق  ',
        idempotencyKey: 'drv-fail-0001',
      );

      expect(requests.single.method, 'POST');
      expect(requests.single.url.path, '/orders/order-1/delivery/failed');
      expect(requests.single.headers['Idempotency-Key'], 'drv-fail-0001');
      final body = jsonDecode(requests.single.body) as Map<String, dynamic>;
      expect(body['reason'], 'other');
      expect(body['note'], 'لا يوجد مدخل مطابق');
    });

    test('a reused key is explained in Arabic, not with the server detail',
        () async {
      final repository = CourierRepository(
        baseUrl: 'http://api.test',
        client: MockClient(
          (_) async => _json(
            {'detail': 'This Idempotency-Key was already used.'},
            409,
          ),
        ),
      );
      await expectLater(
        repository.failDelivery(
          'order-1',
          reason: DeliveryFailureReason.wrongAddress,
          idempotencyKey: 'drv-fail-0002',
        ),
        throwsA(
          isA<CourierException>()
              .having((e) => e.kind, 'kind', CourierFailureKind.conflict)
              .having((e) => e.reasonCode, 'reasonCode', isNull)
              .having(
                (e) => e.message,
                'message',
                contains('تغيّرت حالة هذا الطلب'),
              )
              .having(
                (e) => e.message,
                'no English',
                isNot(contains('Idempotency-Key')),
              ),
        ),
      );
    });

    test('a refusal carries the stable server reason code', () async {
      final repository = CourierRepository(
        baseUrl: 'http://api.test',
        client: MockClient(
          (_) async => http.Response(
            jsonEncode({'detail': 'Reused.'}),
            409,
            headers: {
              'content-type': 'application/json; charset=utf-8',
              'x-sofra-reason': 'idempotency_key_reused',
            },
          ),
        ),
      );
      await expectLater(
        repository.failDelivery(
          'order-1',
          reason: DeliveryFailureReason.accessIssue,
          idempotencyKey: 'drv-fail-0003',
        ),
        throwsA(
          isA<CourierException>()
              .having((e) => e.reasonCode, 'reasonCode', 'idempotency_key_reused')
              .having(
                (e) => e.message,
                'message',
                contains('بمحتوى مختلف'),
              ),
        ),
      );
    });

    test('the failure is recorded without completing the delivery', () async {
      final api = _Api([_tracking()]);
      final model = _model(api);
      await model.load();

      await model.failDelivery(
        'o1',
        reason: DeliveryFailureReason.customerUnreachable,
      );

      expect(api.calls.where((call) => call.startsWith('complete')), isEmpty);
      expect(api.calls.single, startsWith('fail:o1:customer_unreachable'));
      expect(model.deliveries.single.isFailed, isTrue);
      expect(model.deliveries.single.failure?.isPendingReview, isTrue);
      expect(model.trackingNotice, contains('لم يُلغَ'));
    });

    test('the same attempt keeps its idempotency key across a retry', () async {
      final api = _Api([_tracking()]);
      final model = _model(api);
      await model.load();
      _stopped(model);

      api.completeFailureKind = CourierFailureKind.timeout;
      api.nextDelivery = _tracking();
      await model.complete('o1');
      await model.complete('o1');

      expect(api.keys.length, 2);
      expect(api.keys.first, isNotNull);
      expect(api.keys.first, api.keys.last);
    });
  });

  group('administrative GPS exception', () {
    test('a pending exception grants nothing', () async {
      final api = _Api([
        _tracking(
          gpsException: const DeliveryGpsExceptionInfo(
            id: 'gps-1',
            status: 'pending',
            reason: 'لا سرعة',
            requestedAt: '2026-11-25T10:10:00Z',
          ),
        ),
      ]);
      final model = _model(api);
      await model.load();

      await model.complete('o1');

      expect(api.calls.where((call) => call.startsWith('complete')), isEmpty);
      expect(model.error, contains('تحقّق التوقف'));
    });

    test('an approved exception permits the action and says it is not evidence',
        () async {
      final api = _Api([
        _tracking(
          gpsException: const DeliveryGpsExceptionInfo(
            id: 'gps-1',
            status: 'approved',
            reason: 'لا سرعة',
            requestedAt: '2026-11-25T10:10:00Z',
            decidedAt: '2026-11-25T10:12:00Z',
          ),
        ),
      ]);
      final model = _model(api);
      await model.load();

      await model.complete('o1');

      expect(api.calls.where((call) => call.startsWith('complete')).length, 1);
      expect(model.trackingNotice, contains('دليلاً على موقع المركبة'));
      expect(model.deliveries, isEmpty);
      expect(model.closedOrderId, isNull);
    });

    test('a rejected exception returns to the device gate', () async {
      final api = _Api([
        _tracking(
          gpsException: const DeliveryGpsExceptionInfo(
            id: 'gps-1',
            status: 'rejected',
            reason: 'لا سرعة',
            requestedAt: '2026-11-25T10:10:00Z',
          ),
        ),
      ]);
      final model = _model(api);
      await model.load();
      await model.complete('o1');
      expect(model.error, contains('تحقّق التوقف'));
    });

    test('requesting an exception sends only the reason', () async {
      final api = _Api([_tracking()]);
      final model = _model(api);
      await model.load();
      await model.requestGpsException('o1', reason: 'الجهاز لا يوفّر سرعة');
      expect(api.calls.single, 'gps:o1:الجهاز لا يوفّر سرعة');
      expect(model.trackingNotice, contains('مسؤول مخوّل'));
      expect(model.deliveries.single.gpsException?.isPending, isTrue);
    });
  });

  group('out-of-address hand-over', () {
    test('unknown proximity is never reported as inside', () {
      const situation = DeliveryProximity(state: 'unknown', distanceM: 420);
      expect(situation.isUnknown, isTrue);
      expect(situation.isWithin, isFalse);
      expect(situation.isOutside, isFalse);
    });

    test('the repository parses the server proximity and exception', () async {
      final repository = CourierRepository(
        baseUrl: 'http://api.test',
        client: MockClient(
          (_) async => _json(
            _payload(
              proximity: {
                'state': 'outside',
                'distance_m': 420,
                'tolerance_m': 120,
              },
              failure: {
                'reason': 'wrong_address',
                'status': 'pending_review',
                'reported_at': '2026-11-25T10:20:00Z',
                'review_note': null,
              },
            ),
          ),
        ),
      );
      final tracking = await repository.delivery('o1');
      expect(tracking.proximity?.isOutside, isTrue);
      expect(tracking.proximity?.distanceM, 420);
      expect(tracking.failure?.reasonLabel, 'العنوان غير صحيح');
      expect(tracking.isFailed, isFalse);
    });

    test('a recorded exception is passed to the completion', () async {
      final api = _Api([
        _tracking(
          proximity: const DeliveryProximity(state: 'outside', distanceM: 420),
          locationException: const DeliveryLocationExceptionInfo(
            id: 'exc-1',
            reason: 'التسليم عند البوابة',
            proximityState: 'outside',
            createdAt: '2026-11-25T10:20:00Z',
          ),
        ),
      ]);
      final model = _model(api);
      await model.load();
      _stopped(model);
      await model.complete('o1');
      expect(api.calls.single, 'complete:o1:exc-1');
    });
  });

  group('screen', () {
    testWidgets('the failure sheet requires a note for "other"',
        (tester) async {
      final api = _Api([_tracking()]);
      final model = _model(api);
      await model.load();
      _stopped(model);
      await _pump(tester, model);

      await tester.tap(find.text('تعذّر التسليم'));
      await tester.pumpAndSettle();
      expect(find.text('تعذّر الوصول إلى العميل'), findsOneWidget);

      final submit = find.widgetWithText(FilledButton, 'تسجيل تعذّر التسليم');
      expect(tester.widget<FilledButton>(submit).onPressed, isNull);

      await tester.tap(find.text('سبب آخر'));
      await tester.pumpAndSettle();
      expect(tester.widget<FilledButton>(submit).onPressed, isNull);

      await tester.enterText(find.byType(TextField), 'بوابة مغلقة');
      await tester.pumpAndSettle();
      expect(tester.widget<FilledButton>(submit).onPressed, isNotNull);

      await tester.tap(submit);
      await tester.pumpAndSettle();
      expect(api.calls.single, 'fail:o1:other:بوابة مغلقة');
    });

    testWidgets('an outside position asks for a reason before completing',
        (tester) async {
      final api = _Api([
        _tracking(
          proximity: const DeliveryProximity(state: 'outside', distanceM: 420),
        ),
      ]);
      final model = _model(api);
      await model.load();
      _stopped(model);
      await _pump(tester, model);

      expect(find.textContaining('خارج النطاق المعتمد'), findsOneWidget);

      await tester.tap(find.text('تم التسليم'));
      await tester.pumpAndSettle();
      expect(find.text('تسجيل استثناء الموقع'), findsWidgets);
      expect(api.calls.where((call) => call.startsWith('complete')), isEmpty);

      await tester.enterText(find.byType(TextField).last, 'التسليم عند البوابة');
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'إرسال'));
      await tester.pumpAndSettle();
      // Proof-of-delivery dialog now follows a successful location exception.
      final confirm = find.text('تأكيد');
      if (confirm.evaluate().isNotEmpty) {
        await tester.tap(confirm);
        await tester.pumpAndSettle();
      }

      expect(
        api.calls.any((call) => call.startsWith('location-exception:o1')),
        isTrue,
      );
      expect(api.calls.any((call) => call.startsWith('complete:o1')), isTrue);
    });

    testWidgets('an unknown position never claims the address was reached',
        (tester) async {
      final api = _Api([
        _tracking(
          proximity: const DeliveryProximity(state: 'unknown', distanceM: 420),
        ),
      ]);
      final model = _model(api);
      await model.load();
      _stopped(model);
      await _pump(tester, model);

      expect(find.textContaining('لا يمكن تأكيد'), findsOneWidget);
      expect(find.textContaining('خارج النطاق'), findsNothing);
    });

    testWidgets('the failure panel shows the recorded reason and review state',
        (tester) async {
      final api = _Api([
        _tracking(
          state: 'delivery_failed',
          orderStatus: 'delivery_failed',
          failure: const DeliveryFailureInfo(
            reason: 'customer_refused',
            status: 'pending_review',
            reportedAt: '2026-11-25T10:20:00Z',
          ),
        ),
      ]);
      final model = _model(api);
      await model.load();
      await _pump(tester, model);

      expect(find.textContaining('رفض العميل الاستلام'), findsOneWidget);
      expect(find.text('بانتظار المراجعة الإدارية'), findsOneWidget);
      expect(find.textContaining('لم يُسجَّل الطلب كمسلَّم'), findsOneWidget);
    });

    testWidgets('an approved exception is offered but labelled as a permission',
        (tester) async {
      final api = _Api([
        _tracking(
          gpsException: const DeliveryGpsExceptionInfo(
            id: 'gps-1',
            status: 'approved',
            reason: 'لا سرعة',
            requestedAt: '2026-11-25T10:10:00Z',
          ),
        ),
      ]);
      final model = _model(api);
      await model.load();
      await _pump(tester, model);

      expect(find.textContaining('استثناء إداري معتمد'), findsOneWidget);
      expect(find.textContaining('ليس دليلاً على الموقع'), findsWidgets);
      final complete = tester.widget<FilledButton>(
        find.widgetWithText(FilledButton, 'تم التسليم'),
      );
      expect(complete.onPressed, isNotNull);
    });
  });
}
