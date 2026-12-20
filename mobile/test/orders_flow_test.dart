import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';
import 'package:sofra_client/features/checkout/data/orders_repository.dart';

import 'support/fakes.dart';

Map<String, dynamic> _order({
  String id = 'o1',
  String status = 'pending',
  String? cancelReason,
}) =>
    {
      'id': id,
      'branch_id': 'b1',
      'status': status,
      'payment_status': 'unpaid',
      'currency': 'JOD',
      'subtotal': '5.000',
      'delivery_fee': '1.000',
      'total': '6.000',
      'delivery_address': 'عمان - الجبيهة',
      'created_at': '2026-11-25T12:00:00Z',
      'items': <dynamic>[],
      'events': status == 'cancelled'
          ? [
              {
                'id': 'e1',
                'event_type': 'cancelled',
                'new_status': 'cancelled',
                'previous_status': status,
                'actor_type': 'customer',
                'reason': cancelReason,
                'created_at': '2026-11-25T12:05:00Z',
              },
            ]
          : <dynamic>[],
      'cancel_request_reason': ?cancelReason,
    };

Map<String, dynamic> _delivery({
  String orderStatus = 'pending',
  String state = 'assigned',
  bool withPings = false,
}) =>
    {
      'order_id': 'o1',
      'order_status': orderStatus,
      'state': state,
      'courier': {'id': 'k1', 'phone_e164': '+962790000001'},
      'assigned_at': '2026-11-25T12:00:00Z',
      'picked_up_at': null,
      'delivered_at': null,
      'latest_location': withPings
          ? {
              'latitude': '32.0700',
              'longitude': '36.0800',
              'recorded_at': '2026-11-25T12:04:00Z',
              'accuracy_m': '8.0',
            }
          : null,
      'cumulative_distance_m': withPings ? 420 : 0,
      'ping_count': withPings ? 2 : 0,
      'pings': withPings
          ? [
              {
                'latitude': '32.0600',
                'longitude': '36.0700',
                'recorded_at': '2026-11-25T12:03:00Z',
                'segment_distance_m': 200,
                'cumulative_distance_m': 200,
              },
              {
                'latitude': '32.0700',
                'longitude': '36.0800',
                'recorded_at': '2026-11-25T12:04:00Z',
                'segment_distance_m': 220,
                'cumulative_distance_m': 420,
              },
            ]
          : <dynamic>[],
    };

http.Response _json(Object body, int status) => http.Response(
      jsonEncode(body),
      status,
      headers: const {'content-type': 'application/json; charset=utf-8'},
    );

ChatViewModel _model(http.Client client) {
  final session = SessionController(
    storage: MemoryTokenStorage(),
    autoRefresh: false,
  )..setSession(testSession('access'));
  return ChatViewModel(
    FakeCatalogRepository(),
    orders: OrdersRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
      token: ({bool forceRefresh = false}) => session.token(),
    ),
    auth: StubAuthRepository(),
    session: session,
    location: const FixedLocationSource(
      GeoFix(latitude: 32.07, longitude: 36.08),
    ),
    deliveryLocationStore: MemoryDeliveryLocationStore(),
    pollingEnabled: false,
  );
}

void main() {
  test('delivery requests send history as a bounded integer', () async {
    Uri? seen;
    final client = MockClient((request) async {
      seen = request.url;
      return _json(_delivery(withPings: true), 200);
    });
    final repository = OrdersRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
    );

    final tracking = await repository.fetchDelivery('o1', history: 7);

    expect(seen!.path, '/orders/o1/delivery');
    expect(seen!.queryParameters['history'], '7');
    expect(tracking.pingCount, 2);
    expect(tracking.pings.last.cumulativeDistanceM, 420);
    expect(tracking.latestLocation?.accuracyM, 8);
  });

  test('history, detail and cancellation update the order state', () async {
    final calls = <String>[];
    Uri? listUri;
    Map<String, dynamic>? cancelBody;
    final client = MockClient((request) async {
      calls.add('${request.method} ${request.url.path}');
      return switch (request.url.path) {
        '/orders' => () {
            listUri = request.url;
            return _json([
              _order(),
              _order(id: 'o2', status: 'delivered'),
            ], 200);
          }(),
        '/orders/o1' when request.method == 'GET' =>
          _json(_order(status: 'pending'), 200),
        '/orders/o1/delivery' => _json(_delivery(), 200),
        '/orders/o1/cancel' => () {
            cancelBody = jsonDecode(request.body) as Map<String, dynamic>;
            return _json(
              _order(status: 'cancelled', cancelReason: 'لم أعد بحاجة للطلب'),
              200,
            );
          }(),
        _ => _json({'detail': 'not found'}, 404),
      };
    });
    final model = _model(client);
    addTearDown(model.dispose);

    await model.loadOrders(limit: 5);
    expect(listUri!.queryParameters['limit'], '5');
    expect(model.orders.map((order) => order.id), ['o1', 'o2']);

    await model.openOrder('o1');
    expect(model.selectedOrder?.id, 'o1');
    expect(model.lastTracking?.courier.phone, '+962790000001');
    expect(model.isPolling, isFalse);

    final cancelled = await model.cancelOrder('o1', 'لم أعد بحاجة للطلب');
    expect(cancelled, isTrue);
    expect(cancelBody, {'reason': 'لم أعد بحاجة للطلب'});
    expect(model.orders.first.status, 'cancelled');
    expect(model.selectedOrder?.status, 'cancelled');
    expect(model.lastOrder?.status, 'cancelled');
    expect(model.orderError, isNull);
    expect(calls, [
      'GET /orders',
      'GET /orders/o1',
      'GET /orders/o1/delivery',
      'POST /orders/o1/cancel',
    ]);
  });

  test('a terminal poll stops tracking without leaving a timer', () async {
    var polls = 0;
    final client = MockClient((request) async {
      if (request.url.path == '/orders/o1/delivery') {
        polls++;
        final terminal = polls > 1;
        return _json(_delivery(
          orderStatus: terminal ? 'delivered' : 'preparing',
          state: terminal ? 'delivered' : 'assigned',
        ), 200);
      }
      if (request.url.path == '/orders/o1') {
        return _json(
          _order(status: polls > 1 ? 'delivered' : 'preparing'),
          200,
        );
      }
      return _json({'detail': 'not found'}, 404);
    });
    final model = _model(client);
    addTearDown(model.dispose);

    await model.openOrder('o1');
    await model.pollOnce();

    expect(polls, 2);
    expect(model.lastTracking?.orderStatus, 'delivered');
    expect(model.lastOrder?.status, 'delivered');
    expect(model.isPolling, isFalse);
    expect(model.orderError, isNull);
  });

  test('offline polls back off quietly and keep the last known tracking', () async {
    var failDelivery = false;
    var deliveryCalls = 0;
    final client = MockClient((request) async {
      if (request.url.path == '/orders/o1/delivery') {
        deliveryCalls++;
        if (failDelivery) throw http.ClientException('offline');
        return _json(_delivery(), 200);
      }
      if (request.url.path == '/orders/o1') {
        return _json(_order(), 200);
      }
      return _json({'detail': 'not found'}, 404);
    });
    final model = _model(client);
    addTearDown(model.dispose);
    await model.openOrder('o1');
    final lastKnown = model.lastTracking;
    failDelivery = true;

    await model.pollOnce();
    expect(model.nextPollDelay, const Duration(seconds: 10));
    expect(model.isPolling, isTrue);

    await model.pollOnce();
    expect(model.nextPollDelay, const Duration(seconds: 20));
    expect(model.lastTracking, same(lastKnown));
    expect(model.orderError, isNull);
    expect(deliveryCalls, 3);

    model.stopPolling();
    expect(model.isPolling, isFalse);
  });

  test('an unassigned order does not slow the poll down', () async {
    var assigned = false;
    final client = MockClient((request) async {
      if (request.url.path == '/orders/o1/delivery') {
        if (!assigned) return _json({'detail': 'Order not found.'}, 404);
        return _json(_delivery(orderStatus: 'preparing'), 200);
      }
      if (request.url.path == '/orders/o1') {
        return _json(_order(status: 'preparing'), 200);
      }
      return _json({'detail': 'not found'}, 404);
    });
    final model = _model(client);
    addTearDown(model.dispose);

    await model.openOrder('o1');
    expect(model.lastTracking, isNull);

    // "No courier yet" is an expected answer, not a failure: the screen must
    // stay on its normal cadence so an assignment is noticed quickly.
    await model.pollOnce();
    expect(model.nextPollDelay, const Duration(seconds: 15));
    expect(model.isPolling, isTrue);

    assigned = true;
    await model.pollOnce();
    expect(model.lastTracking?.orderStatus, 'preparing');
    expect(model.nextPollDelay, const Duration(seconds: 15));
    model.stopPolling();
  });

  test('a failed order read keeps the fresh delivery fix', () async {
    var failOrder = false;
    final client = MockClient((request) async {
      if (request.url.path == '/orders/o1/delivery') {
        return _json(
          _delivery(orderStatus: 'out_for_delivery', state: 'picked_up'),
          200,
        );
      }
      if (request.url.path == '/orders/o1') {
        if (failOrder) throw http.ClientException('order read failed');
        return _json(_order(status: 'out_for_delivery'), 200);
      }
      return _json({'detail': 'not found'}, 404);
    });
    final model = _model(client);
    addTearDown(model.dispose);
    await model.openOrder('o1');
    failOrder = true;

    await model.pollOnce();

    expect(model.lastTracking?.orderStatus, 'out_for_delivery');
    expect(model.lastOrder?.status, 'out_for_delivery');
    expect(model.nextPollDelay, const Duration(seconds: 5));
    expect(model.isPolling, isTrue);
    model.stopPolling();
  });

  test('a customer-account rejection is localized, never the English detail', () async {
    // SOFRA-016: a courier session opening the customer orders tab gets a
    // 403 with reason customer_account_required. The chat view model
    // renders ApiException.detail verbatim, so the repository must
    // localize it before it reaches the screen.
    final client = MockClient((request) async {
      return http.Response(
        jsonEncode({'detail': 'An authenticated customer account is required.'}),
        403,
        headers: const {
          'content-type': 'application/json; charset=utf-8',
          'x-sofra-reason': 'customer_account_required',
        },
      );
    });
    final model = _model(client);
    addTearDown(model.dispose);

    await model.loadOrders();

    expect(model.orderError, isNotNull);
    expect(model.orderError, isNot(contains('customer account')));
    expect(model.orderError, contains('حسابات العملاء'));
    expect(model.orders, isEmpty);
  });
}
