import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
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

Map<String, dynamic> _offerJson({
  String id = 'offer-1',
  String orderId = '11111111-2222-3333-4444-555555555555',
  Object? total = '2.750',
  String? payment = 'cod',
  String? expiresAt = '2026-11-25T10:10:00Z',
}) => {
  'id': id,
  'order_id': orderId,
  'order_status': 'ready',
  'status': 'pending',
  'total': total,
  'currency': 'JOD',
  'item_count': 3,
  'delivery_address': 'الزرقاء - الجديدة',
  'delivery_latitude': '32.072800',
  'delivery_longitude': '36.088000',
  'payment_method': payment,
  'created_at': '2026-11-25T09:58:00Z',
  'expires_at': expiresAt,
};

Map<String, dynamic> _availabilityJson({
  String status = 'online',
  bool receivingOffers = true,
  List<String> blockedReasons = const [],
  String balance = '0.000',
  bool walletBlocked = false,
}) => {
  'status': status,
  'receiving_offers': receivingOffers,
  'wallet': {
    'balance': balance,
    'currency': 'JOD',
    'limit': '50.00',
    'release_threshold': '1.00',
  },
  'wallet_blocked': walletBlocked,
  'blocked_reasons': blockedReasons,
};

Map<String, dynamic> _trackingJson({
  String orderId = '11111111-2222-3333-4444-555555555555',
  String state = 'assigned',
  String orderStatus = 'ready',
}) => {
  'order_id': orderId,
  'order_status': orderStatus,
  'state': state,
  'courier': {'id': 'c1', 'phone_e164': '+962790000009'},
  'assigned_at': '2026-11-25T10:00:00Z',
  'accepted_at': null,
  'picked_up_at': null,
  'delivered_at': null,
  'latest_location': null,
  'cumulative_distance_m': 0,
  'ping_count': 0,
  'pings': <dynamic>[],
  'delivery_address': 'الزرقاء - الجديدة',
  'delivery_latitude': '32.072800',
  'delivery_longitude': '36.088000',
  'total': '2.750',
  'currency': 'JOD',
  'item_count': 3,
  'remaining_distance_m': 1200,
  'estimated_minutes_remaining': null,
  'eta_basis': 'insufficient_movement',
};

http.Response _json(Object body, [int statusCode = 200]) => http.Response(
  jsonEncode(body),
  statusCode,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

CourierRepository _repo(
  Future<http.Response> Function(http.Request request) handler,
) => CourierRepository(baseUrl: 'http://api.test', client: MockClient(handler));

DeliveryTracking _trackingModel({String orderId = '98765432-aaaa-bbbb-cccc-111111111111'}) =>
    DeliveryTracking(
      orderId: orderId,
      orderStatus: 'ready',
      state: 'assigned',
      courier: const CourierInfo(id: 'c1', phone: '+962790000009'),
      assignedAt: '2026-11-25T10:00:00Z',
      deliveryAddress: 'الزرقاء - الجديدة',
      deliveryLatitude: 32.0728,
      deliveryLongitude: 36.088,
      total: '2.750',
      currency: 'JOD',
      itemCount: 3,
    );

CourierOffer _offer({
  String id = 'offer-1',
  String orderId = '11111111-2222-3333-4444-555555555555',
  String? expiresAt = '2026-11-25T10:10:00Z',
}) => CourierOffer(
  id: id,
  orderId: orderId,
  orderStatus: 'ready',
  status: 'pending',
  total: '2.750',
  currency: 'JOD',
  itemCount: 3,
  deliveryAddress: 'الزرقاء - الجديدة',
  deliveryLatitude: 32.0728,
  deliveryLongitude: 36.088,
  paymentMethod: 'cod',
  createdAt: DateTime.utc(2026, 11, 25, 9, 58),
  expiresAt: expiresAt == null ? null : DateTime.parse(expiresAt),
);

class _FakeApi implements CourierApi {
  @override
  dynamic noSuchMethod(Invocation invocation) => null;

  _FakeApi({
    this.rows = const [],
    this.offerRows = const [],
    this.availabilityRow,
  });

  List<DeliveryTracking> rows;
  List<CourierOffer> offerRows;
  CourierAvailability? availabilityRow;
  final List<String> calls = [];
  CourierException? acceptOfferFailure;
  CourierException? setAvailabilityFailure;

  @override
  Future<List<DeliveryTracking>> deliveries() async {
    calls.add('deliveries');
    return rows;
  }

  @override
  Future<DeliveryTracking> delivery(String orderId) async {
    calls.add('delivery:$orderId');
    return rows.isEmpty ? _trackingModel(orderId: orderId) : rows.first;
  }

  @override
  Future<CourierAvailability> availability() async {
    calls.add('availability');
    return availabilityRow ?? const CourierAvailability();
  }

  @override
  Future<CourierAvailability> setAvailability({required bool online}) async {
    calls.add('setAvailability:$online');
    final failure = setAvailabilityFailure;
    if (failure != null) throw failure;
    availabilityRow = CourierAvailability(
      status: online ? 'online' : 'offline',
      receivingOffers: online,
    );
    if (!online) offerRows = const [];
    return availabilityRow!;
  }

  @override
  Future<List<CourierOffer>> offers() async {
    calls.add('offers');
    return offerRows;
  }

  @override
  Future<DeliveryTracking> acceptOffer(String offerId) async {
    calls.add('acceptOffer:$offerId');
    final failure = acceptOfferFailure;
    if (failure != null) throw failure;
    offerRows = [for (final offer in offerRows) if (offer.id != offerId) offer];
    return _trackingModel();
  }

  @override
  Future<DeliveryTracking> accept(String orderId) async =>
      throw UnimplementedError('not used in this test');

  @override
  Future<DeliveryTracking> pickup(String orderId, {String? idempotencyKey}) async =>
      throw UnimplementedError('not used in this test');

  @override
  Future<DeliveryTracking> reportLocation({
    required String orderId,
    required double latitude,
    required double longitude,
    double? accuracyM,
    DateTime? recordedAt,
  }) async => throw UnimplementedError('not used in this test');

  @override
  Future<DeliveryTracking> complete(
    String orderId, {
    String? reason,
    String? idempotencyKey,
    String? locationExceptionId,
    String proofType = 'none',
    String? proofReference,
  }) async => throw UnimplementedError('not used in this test');

  @override
  Future<DeliveryTracking> failDelivery(
    String orderId, {
    required DeliveryFailureReason reason,
    String? note,
    String? idempotencyKey,
    String? locationExceptionId,
  }) async => throw UnimplementedError('not used in this test');

  @override
  Future<DeliveryTracking> requestGpsException(
    String orderId, {
    required String reason,
    String? idempotencyKey,
  }) async => throw UnimplementedError('not used in this test');

  @override
  Future<LocationExceptionReceipt> recordLocationException(
    String orderId, {
    required String reason,
    String? note,
    String? idempotencyKey,
  }) async => throw UnimplementedError('not used in this test');
}

class _SilentStream implements CourierLocationStream {
  @override
  Stream<GeoFix> positions() => const Stream.empty();
}

class _FakeLocation implements LocationSource {
  @override
  bool get isDeviceLocation => true;

  @override
  Future<GeoFix> current() async =>
      const GeoFix(latitude: 32.071, longitude: 36.087, accuracyM: 6);
}

CourierViewModel _model(CourierApi api) => CourierViewModel(
  api: api,
  stream: _SilentStream(),
  locationSource: _FakeLocation(),
  clock: _clock,
);

Future<void> _pump(WidgetTester tester, CourierViewModel model) async {
  await tester.pumpWidget(
    MaterialApp(home: CourierScreen(repository: model.api, viewModel: model)),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    now = DateTime.utc(2026, 11, 25, 10);
  });

  group('offers and availability over HTTP', () {
    test('offers() reads the server list and the expiry it sent', () async {
      final repository = _repo((request) async {
        expect(request.method, 'GET');
        expect(request.url.path, '/courier/offers');
        return _json([_offerJson()]);
      });

      final offers = await repository.offers();

      expect(offers, hasLength(1));
      final offer = offers.single;
      expect(offer.id, 'offer-1');
      expect(offer.total, '2.750');
      expect(offer.itemCount, 3);
      expect(offer.collectsCash, isTrue);
      expect(offer.deliveryLatitude, closeTo(32.0728, 1e-6));
      expect(offer.isExpired(now: now), isFalse);
      expect(offer.remaining(now: now), const Duration(minutes: 10));
      expect(offer.isExpired(now: now.add(const Duration(minutes: 11))), isTrue);
    });

    test('offers() rejects a malformed row instead of inventing one', () async {
      final repository = _repo((_) async => _json([
        {'id': 'offer-1'},
      ]));

      expect(
        repository.offers(),
        throwsA(
          isA<CourierException>().having(
            (error) => error.kind,
            'kind',
            CourierFailureKind.malformed,
          ),
        ),
      );
    });

    test('availability() reads the wallet and the blocking reasons', () async {
      final repository = _repo(
        (_) async => _json(
          _availabilityJson(
            status: 'offline',
            receivingOffers: false,
            blockedReasons: const ['courier_offline', 'cod_wallet_limit'],
            balance: '12.500',
            walletBlocked: true,
          ),
        ),
      );

      final state = await repository.availability();

      expect(state.isOnline, isFalse);
      expect(state.receivingOffers, isFalse);
      expect(state.walletBlocked, isTrue);
      expect(state.wallet.balance, '12.500');
      expect(state.wallet.hasCash, isTrue);
      expect(state.blockedLabels, hasLength(2));
    });

    test('setAvailability() PUTs the exact server status value', () async {
      late http.Request captured;
      final repository = _repo((request) async {
        captured = request;
        return _json(
          _availabilityJson(
            status: 'offline',
            receivingOffers: false,
            blockedReasons: const ['courier_offline'],
          ),
        );
      });

      final state = await repository.setAvailability(online: false);

      expect(captured.method, 'PUT');
      expect(captured.url.path, '/courier/availability');
      expect(jsonDecode(captured.body), {'status': 'offline'});
      expect(state.receivingOffers, isFalse);
    });

    test('acceptOffer() posts to the offer id, not the order id', () async {
      late http.Request captured;
      final repository = _repo((request) async {
        captured = request;
        return _json(_trackingJson());
      });

      final tracking = await repository.acceptOffer('offer-1');

      expect(captured.method, 'POST');
      expect(captured.url.path, '/courier/offers/offer-1/accept');
      expect(tracking.state, 'assigned');
    });

    test('acceptOffer() maps a taken offer to a conflict', () async {
      final repository = _repo((_) async => _json({'detail': 'taken'}, 409));

      await expectLater(
        repository.acceptOffer('offer-1'),
        throwsA(
          isA<CourierException>().having(
            (error) => error.kind,
            'kind',
            CourierFailureKind.conflict,
          ),
        ),
      );
    });
  });

  group('courier view model', () {
    test('load() fills offers and the availability state', () async {
      final api = _FakeApi(
        offerRows: [_offer()],
        availabilityRow: const CourierAvailability(
          status: 'online',
          receivingOffers: true,
          wallet: CourierWallet(balance: '4.000'),
        ),
      );
      final model = _model(api);

      await model.load();

      expect(model.offers, hasLength(1));
      expect(model.availability?.isOnline, isTrue);
      expect(model.availability?.wallet.hasCash, isTrue);
      expect(model.isOnline, isTrue);
    });

    test('acceptOffer() drops the offer and adds the accepted trip', () async {
      final api = _FakeApi(offerRows: [_offer()]);
      final model = _model(api);
      await model.load();

      await model.acceptOffer('offer-1');

      expect(model.offers, isEmpty);
      expect(api.calls, contains('acceptOffer:offer-1'));
      expect(model.deliveries.map((row) => row.state), contains('assigned'));
      expect(model.trackingNotice, 'قُبل العرض وأصبحت المهمة في قائمتك.');
    });

    test('a conflicted offer is dropped and the list is re-read', () async {
      final api = _FakeApi(offerRows: [_offer()])
        ..acceptOfferFailure = const CourierException(
          'لم يعد العرض متاحاً.',
          kind: CourierFailureKind.conflict,
          statusCode: 409,
        );
      final model = _model(api);
      await model.load();
      // The offer was taken by another courier: the server no longer lists it.
      api.offerRows = const [];

      await model.acceptOffer('offer-1');

      expect(model.offers, isEmpty);
      // The stale card is gone and the server's own list was fetched again.
      expect(api.calls.where((call) => call == 'offers').length, 2);
      expect(model.error, 'لم يعد العرض متاحاً.');
    });

    test('setOnline(false) stops offers and keeps accepted tasks', () async {
      final api = _FakeApi(
        rows: [_trackingModel(orderId: '99999999-1111-2222-3333-444444444444')],
        offerRows: [_offer()],
      );
      final model = _model(api);
      await model.load();

      await model.setOnline(false);

      expect(model.isOnline, isFalse);
      expect(model.offers, isEmpty);
      expect(model.deliveries, hasLength(1));
      expect(api.calls, contains('setAvailability:false'));
    });

    test('a failed switch reports the server answer, not the tap', () async {
      final api = _FakeApi()
        ..setAvailabilityFailure = const CourierException(
          'خدمة تتبّع التوصيل غير مفعّلة على هذا الخادم.',
          kind: CourierFailureKind.unavailable,
          statusCode: 503,
        );
      final model = _model(api);
      await model.load();

      await model.setOnline(false);

      expect(model.isOnline, isTrue);
      expect(model.error, contains('غير مفعّلة'));
    });
  });

  group('driver screen offers', () {
    testWidgets('the switch shows the server state and toggles it', (
      tester,
    ) async {
      final api = _FakeApi(
        rows: [_trackingModel()],
        availabilityRow: const CourierAvailability(
          status: 'online',
          receivingOffers: true,
        ),
      );
      final model = _model(api);
      await _pump(tester, model);

      expect(find.text('متصل — تستقبل عروضاً'), findsOneWidget);
      expect(tester.widget<Switch>(find.byType(Switch)).value, isTrue);

      await tester.tap(find.byType(Switch));
      await tester.pumpAndSettle();

      expect(api.calls, contains('setAvailability:false'));
      expect(find.text('غير متصل'), findsOneWidget);
      expect(
        find.text('أنت غير متصل؛ لن تصلك عروض جديدة. المهام المقبولة تبقى كما هي.'),
        findsOneWidget,
      );
    });

    testWidgets('an offered trip is shown and accepted from the list', (
      tester,
    ) async {
      final api = _FakeApi(offerRows: [_offer()]);
      final model = _model(api);
      await _pump(tester, model);

      expect(find.text('عروض جديدة'), findsOneWidget);
      expect(find.text('الدفع عند الاستلام (كاش)'), findsOneWidget);
      expect(find.text('ينتهي خلال ${minutesText(10)}'), findsOneWidget);

      await tester.tap(find.widgetWithText(FilledButton, 'قبول المهمة'));
      await tester.pumpAndSettle();

      expect(api.calls, contains('acceptOffer:offer-1'));
      expect(find.text('عروض جديدة'), findsNothing);
      expect(
        find.text('قُبل العرض وأصبحت المهمة في قائمتك.'),
        findsOneWidget,
      );
    });

    testWidgets('an offline courier with no tasks is told what to do', (
      tester,
    ) async {
      final api = _FakeApi(
        availabilityRow: const CourierAvailability(
          status: 'offline',
          receivingOffers: false,
          blockedReasons: ['courier_offline', 'cod_wallet_limit'],
          wallet: CourierWallet(balance: '50.000'),
          walletBlocked: true,
        ),
      );
      final model = _model(api);
      await _pump(tester, model);

      expect(
        find.text('أنت غير متصل. فعّل استلام العروض لتصلك مهام جديدة.'),
        findsOneWidget,
      );
      expect(
        find.textContaining('بلغ الكاش الذي بحوزتك الحد المسموح'),
        findsOneWidget,
      );
      expect(find.textContaining(amountText('50.000', currency: 'JOD')),
          findsWidgets);
    });
  });
}
