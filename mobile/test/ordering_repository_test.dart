import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:sofra_client/features/orders/data/ordering_repository.dart';
import 'package:sofra_client/features/orders/models/order_models.dart';

import 'order_test_helpers.dart';

void main() {
  late List<http.Request> requests;
  late HttpOrderingRepository repository;

  Future<void> build(
    Future<http.Response> Function(http.Request) handler,
  ) async {
    requests = [];
    final session = await signedInSession();
    repository = HttpOrderingRepository(
      baseUrl: 'https://api.sofra.test',
      authSession: session,
      client: MockClient((request) {
        requests.add(request);
        return handler(request);
      }),
    );
  }

  final request = CheckoutRequest(
    branchId: 'branch-1',
    lines: const [
      CheckoutLine(
        itemId: 'item-1',
        name: 'Test Dish',
        unitPrice: '2.500',
        currency: 'JOD',
        quantity: 2,
      ),
    ],
    address: 'Amman — Test 12',
    latitude: 31.9539,
    longitude: 35.9106,
    paymentMethod: 'cash_on_delivery',
    phone: '+962790000003',
    note: 'Leave at the door',
  );

  tearDown(() => repository.dispose());

  test('create sends auth, idempotency and expected total headers', () async {
    await build((_) async => http.Response(
      jsonEncode(_orderJson),
      201,
      headers: {'content-type': 'application/json; charset=utf-8'},
    ));

    final order = await repository.createOrder(
      request,
      idempotencyKey: 'checkout-1',
      expectedTotal: '6.500',
    );

    final sent = requests.single;
    expect(sent.method, 'POST');
    expect(sent.url.path, '/orders');
    expect(sent.headers['authorization'], 'Bearer access-token');
    expect(sent.headers['idempotency-key'], 'checkout-1');
    expect(sent.headers['x-expected-order-total'], '6.500');
    expect(jsonDecode(sent.body)['items'], [
      {'item_id': 'item-1', 'quantity': 2},
    ]);
    expect(order.total, '6.500');
    expect(order.paymentMethod, 'cash_on_delivery');
    expect(order.items.single.lineTotal, '5.000');
  });

  test('quote uses the same contract and parses server totals', () async {
    await build(
      (_) async => http.Response(
        jsonEncode({
          'branch_id': 'branch-1',
          'store_id': 'store-1',
          'currency': 'JOD',
          'subtotal': '5.000',
          'delivery_fee': '1.500',
          'total': '6.500',
          'delivery_fee_source': 'branch',
          'delivery_distance_m': 1200,
          'payment_method': 'cash_on_delivery',
          'is_test_order': false,
          'items': [],
        }),
        200,
      ),
    );

    final quote = await repository.quote(request);

    expect(requests.single.url.path, '/orders/quote');
    expect(quote.total, '6.500');
    expect(quote.deliveryDistanceM, 1200);
  });

  test('401 is surfaced as an expired session, not a generic error', () async {
    await build(
      (_) async => http.Response(jsonEncode({'detail': 'Unauthorized'}), 401),
    );

    await expectLater(
      repository.listOrders(),
      throwsA(
        isA<OrderingException>()
            .having((error) => error.failure, 'failure', OrderingFailure.unauthorized)
            .having((error) => error.statusCode, 'status', 401),
      ),
    );
  });

  test('409 keeps the backend conflict detail for the UI', () async {
    await build(
      (_) async => http.Response(
        jsonEncode({'detail': 'Delivery fee changed.'}),
        409,
        headers: {'content-type': 'application/json; charset=utf-8'},
      ),
    );

    await expectLater(
      repository.createOrder(request, idempotencyKey: 'checkout-1'),
      throwsA(
        isA<OrderingException>()
            .having((error) => error.failure, 'failure', OrderingFailure.conflict)
            .having((error) => error.message, 'message', 'Delivery fee changed.'),
      ),
    );
  });

  test('malformed responses are rejected instead of half-parsed', () async {
    await build(
      (_) async => http.Response(jsonEncode({'id': 'only-an-id'}), 200),
    );

    await expectLater(
      repository.getOrder('order-1'),
      throwsA(
        isA<OrderingException>().having(
          (error) => error.failure,
          'failure',
          OrderingFailure.malformedResponse,
        ),
      ),
    );
  });

  test('a payment refresh without an attempt returns null', () async {
    await build((_) async => http.Response('', 200));

    expect(await repository.refreshPayment('order-1'), isNull);
    expect(requests.single.url.path, '/orders/order-1/payment');
  });
}

final _orderJson = {
  'id': '7353d016-6323-466d-b450-d9cee72a769a',
  'customer_id': 'customer-1',
  'branch_id': 'branch-1',
  'store_id': 'store-1',
  'status': 'pending',
  'payment_status': 'unpaid',
  'payment_method': 'cash_on_delivery',
  'customer_phone_e164': '+962790000003',
  'customer_note': 'Leave at the door',
  'currency': 'JOD',
  'subtotal': '5.000',
  'delivery_fee': '1.500',
  'delivery_fee_source': 'branch',
  'total': '6.500',
  'delivery_address': 'Amman — Test 12',
  'latitude': '31.9539',
  'longitude': '35.9106',
  'delivery_status': null,
  'is_test_order': false,
  'cancel_request_by': null,
  'cancel_request_status': null,
  'cancel_request_reason': null,
  'created_at': '2026-11-16T12:00:00Z',
  'updated_at': '2026-11-16T12:00:00Z',
  'items': [
    {
      'id': 'line-1',
      'item_id': 'item-1',
      'item_name': 'Test Dish',
      'item_description': 'Tasty',
      'quantity': 2,
      'unit_price': '2.500',
      'currency': 'JOD',
      'line_total': '5.000',
    },
  ],
  'events': [
    {
      'id': 'event-1',
      'actor_user_id': null,
      'actor_type': 'customer',
      'event_type': 'order_created',
      'previous_status': null,
      'new_status': 'pending',
      'reason': null,
      'event_metadata': null,
      'created_at': '2026-11-16T12:00:00Z',
    },
  ],
};
