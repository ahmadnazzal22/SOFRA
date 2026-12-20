import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:sofra_client/core/api_client.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/checkout/data/checkout_repository.dart';
import 'package:sofra_client/features/checkout/data/orders_repository.dart';
import 'package:sofra_client/features/checkout/models/order_quote.dart';
import 'package:sofra_client/features/checkout/models/order_record.dart';

Map<String, dynamic> quoteJson() => {
  'branch_id': 'b1',
  'currency': 'JOD',
  'subtotal': '9.000',
  'delivery_fee': '1.000',
  'total': '10.000',
  'delivery_fee_source': 'policy',
  'is_test_order': true,
  'items': <dynamic>[],
  'quote_fingerprint': 'f' * 24,
  'expires_at': '2026-11-23T12:10:00Z',
};

Map<String, dynamic> orderJson({String status = 'pending'}) => {
  'id': 'o1',
  'customer_id': 'c1',
  'branch_id': 'b1',
  'store_id': 's1',
  'status': status,
  'payment_status': 'unpaid',
  'currency': 'JOD',
  'subtotal': '9.000',
  'delivery_fee': '1.000',
  'delivery_fee_source': 'policy',
  'total': '10.000',
  'delivery_address': 'عمان',
  'latitude': '31.95',
  'longitude': '35.91',
  'is_test_order': true,
  'cancel_request_by': null,
  'cancel_request_status': null,
  'cancel_request_reason': null,
  'created_at': '2026-11-23T12:00:00Z',
  'updated_at': '2026-11-23T12:00:00Z',
  'items': <dynamic>[],
  'events': <dynamic>[],
};

Map<String, dynamic> trackingJson({String state = 'assigned'}) => {
  'order_id': 'o1',
  'order_status': 'ready',
  'state': state,
  'courier': {'id': 'k1', 'phone_e164': '+962790000001'},
  'assigned_at': '2026-11-23T12:00:00Z',
  'picked_up_at': null,
  'delivered_at': null,
  'latest_location': {
    'latitude': '31.95',
    'longitude': '35.91',
    'accuracy_m': '5.00',
    'recorded_at': '2026-11-23T12:01:00Z',
  },
  'cumulative_distance_m': 1200,
  'ping_count': 3,
  'pings': <dynamic>[],
};

http.Response _json(Object body, int status) => http.Response(
  body is String ? body : jsonEncode(body),
  status,
  headers: const {'content-type': 'application/json; charset=utf-8'},
);

void main() {
  test('injects the bearer token and maps a JSON array', () async {
    final seen = <String, String?>{};
    final client = MockClient((request) async {
      seen['authorization'] = request.headers['authorization'];
      return _json([orderJson()], 200);
    });
    final repository = OrdersRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
      token: ({bool forceRefresh = false}) async => 'token-1',
    );

    final orders = await repository.listOrders();
    expect(seen['authorization'], 'Bearer token-1');
    expect(orders.single.id, 'o1');
  });

  test('refreshes once on 401 and retries the request', () async {
    var calls = 0;
    var refreshCalls = 0;
    final client = MockClient((request) async {
      calls++;
      if (request.headers['authorization'] != 'Bearer fresh') {
        return _json({'detail': 'Authentication required.'}, 401);
      }
      return _json(trackingJson(), 200);
    });
    final repository = OrdersRepository(
      baseUrl: 'http://localhost:8000/',
      client: client,
      token: ({bool forceRefresh = false}) async {
        if (forceRefresh) {
          refreshCalls++;
          return 'fresh';
        }
        return 'stale';
      },
    );

    final tracking = await repository.fetchDelivery('o1');
    expect(refreshCalls, 1);
    expect(calls, 2);
    expect(tracking.courier.id, 'k1');
    expect(tracking.trackedDistanceKm, closeTo(1.2, 0.001));
    expect(tracking.latestLocation?.accuracyM, 5);
  });

  test('maps connection failures without leaking raw exceptions', () async {
    final client = MockClient((request) async {
      throw const SocketException('connection refused');
    });
    final repository = OrdersRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
    );

    await expectLater(
      repository.fetchOrder('o1'),
      throwsA(
        isA<ApiException>().having(
          (error) => error.failure,
          'failure',
          ApiFailure.connection,
        ),
      ),
    );
  });

  test('quote sends auth, coupons and points; surfaces server detail', () async {
    Map<String, dynamic>? sentBody;
    final client = MockClient((request) async {
      sentBody = jsonDecode(request.body) as Map<String, dynamic>;
      return _json({'detail': 'Branch is closed.'}, 409);
    });
    final repository = CheckoutRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
      token: ({bool forceRefresh = false}) async => 'token-2',
    );

    await expectLater(
      repository.quote(
        branchId: 'b1',
        items: [(itemId: 'i1', quantity: 2)],
        deliveryAddress: 'عمان',
        latitude: 31.95,
        longitude: 35.91,
        couponCodes: const [' open10 ', 'OPEN10'],
        loyaltyPoints: 50,
      ),
      throwsA(
        isA<CheckoutException>().having(
          (error) => error.message,
          'message',
          'Branch is closed.',
        ),
      ),
    );
    expect(sentBody!['coupon_codes'], ['OPEN10']);
    expect(sentBody!['loyalty_points'], 50);
  });

  test('createOrder sends the quote guards and asks for no re-price', () async {
    Map<String, String>? headers;
    Map<String, dynamic>? body;
    final client = MockClient((request) async {
      headers = request.headers;
      body = jsonDecode(request.body) as Map<String, dynamic>;
      return _json(orderJson(), 201);
    });
    final repository = OrdersRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
      token: ({bool forceRefresh = false}) async => 'token-3',
    );
    final quote = OrderQuote.fromJson(quoteJson());

    final order = await repository.createOrder(
      quote: quote,
      idempotencyKey: 'idem-1',
      items: [(itemId: 'i1', quantity: 2)],
      deliveryAddress: 'عمان',
      latitude: 31.95,
      longitude: 35.91,
    );

    expect(order.id, 'o1');
    expect(headers!['idempotency-key'], 'idem-1');
    expect(headers!['x-expected-order-total'], '10.000');
    expect(headers!['x-quote-fingerprint'], quote.quoteFingerprint);
    expect(headers!['x-quote-expires-at'], quote.expiresAt);
    expect(body!.containsKey('total'), isFalse);
    expect(body!.containsKey('delivery_fee'), isFalse);
  });

  test('login returns a session and flags MFA without a token', () async {
    final client = MockClient((request) async {
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      if (body['phone'] == '+962790000009') {
        return _json({'requires_mfa': true, 'challenge_token': 'ch' * 16}, 200);
      }
      return _json({
          'access_token': 'a',
          'token_type': 'bearer',
          'expires_in': 120,
          'refresh_token': 'r',
          'session_id': '11111111-1111-1111-1111-111111111111',
        }, 200);
    });
    final repository = HttpAuthRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
    );

    final session = await repository.login(
      phone: '+962790000001',
      password: 'correct horse battery',
    );
    expect(session.accessToken, 'a');
    expect(session.expiresIn, 120);

    await expectLater(
      repository.login(phone: '+962790000009', password: 'correct horse battery'),
      throwsA(
        isA<AuthException>().having(
          (error) => error.failure,
          'failure',
          AuthFailure.mfaRequired,
        ),
      ),
    );
  });

  test('order status helpers reflect the backend state machine', () {
    final pending = OrderRecord.fromJson(orderJson());
    final delivered = OrderRecord.fromJson(orderJson(status: 'delivered'));
    expect(pending.canCancel, isTrue);
    expect(pending.isClosed, isFalse);
    expect(delivered.canCancel, isFalse);
    expect(delivered.isClosed, isTrue);
  });
}
