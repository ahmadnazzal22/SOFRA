import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/chat/models/catalog_search_result.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';

import 'support/fakes.dart';
import 'package:sofra_client/features/checkout/data/checkout_repository.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';
import 'package:sofra_client/features/checkout/data/orders_repository.dart';

CatalogSearchResult _item() => const CatalogSearchResult(
  brandId: 'br1',
  brandName: 'مطعم الاختبار',
  branchId: 'b1',
  branchName: 'فرع الاختبار',
  address: 'الزرقاء',
  timezoneName: 'Asia/Amman',
  menuName: 'الرئيسية',
  categoryName: 'وجبات',
  itemId: 'i1',
  itemName: 'مندي',
  description: null,
  imageUrl: null,
  price: 5,
  currency: 'JOD',
  isAvailable: true,
  distanceMeters: 1200,
);

Map<String, dynamic> _quote() => {
  'branch_id': 'b1',
  'currency': 'JOD',
  'subtotal': '5.000',
  'delivery_fee': '1.000',
  'total': '6.000',
  'delivery_fee_source': 'policy',
  'is_test_order': true,
  'items': [
    {
      'item_id': 'i1',
      'item_name': 'مندي',
      'quantity': 1,
      'unit_price': '5.000',
      'currency': 'JOD',
      'line_total': '5.000',
      'discount_amount': '0.000',
    },
  ],
  'quote_fingerprint': 'f' * 24,
  'expires_at': '2026-11-23T12:10:00Z',
};

Map<String, dynamic> _order() => {
  'id': 'o1',
  'customer_id': 'c1',
  'branch_id': 'b1',
  'store_id': 's1',
  'status': 'pending',
  'payment_status': 'unpaid',
  'currency': 'JOD',
  'subtotal': '5.000',
  'delivery_fee': '1.000',
  'delivery_fee_source': 'policy',
  'total': '6.000',
  'delivery_address': 'عمان',
  'latitude': '32.07',
  'longitude': '36.08',
  'is_test_order': true,
  'created_at': '2026-11-23T12:00:00Z',
  'updated_at': '2026-11-23T12:00:00Z',
  'items': <dynamic>[],
  'events': <dynamic>[],
};

http.Response _json(Object body, int status) => http.Response(
  jsonEncode(body),
  status,
  headers: const {'content-type': 'application/json; charset=utf-8'},
);

(ChatViewModel, List<String>) _model({required bool signedIn}) {
  final calls = <String>[];
  final client = MockClient((request) async {
    calls.add('${request.method} ${request.url.path}');
    if (request.url.path.endsWith('/orders/quote')) {
      return _json(_quote(), 200);
    }
    if (request.url.path.endsWith('/orders') && request.method == 'POST') {
      return _json(_order(), 201);
    }
    if (request.url.path.endsWith('/delivery')) {
      return _json({
        'order_id': 'o1',
        'order_status': 'ready',
        'state': 'assigned',
        'courier': {'id': 'k1', 'phone_e164': '+962790000001'},
        'assigned_at': '2026-11-23T12:00:00Z',
        'picked_up_at': null,
        'delivered_at': null,
        'latest_location': null,
        'cumulative_distance_m': 0,
        'ping_count': 0,
      }, 200);
    }
    return _json({'detail': 'not found'}, 404);
  });
  final session = SessionController(repository: StubAuthRepository());
  if (signedIn) {
    session.setSession(
      const AuthSession(
        accessToken: 'access',
        refreshToken: 'refresh',
        expiresIn: 120,
        sessionId: '11111111-1111-1111-1111-111111111111',
      ),
    );
  }
  final model = ChatViewModel(
    FakeCatalogRepository(),
    checkout: CheckoutRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
      token: ({bool forceRefresh = false}) =>
          session.token(forceRefresh: forceRefresh),
    ),
    orders: OrdersRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
      token: ({bool forceRefresh = false}) =>
          session.token(forceRefresh: forceRefresh),
    ),
    auth: StubAuthRepository(),
    session: session,
    location: const FixedLocationSource(
      GeoFix(latitude: 32.07, longitude: 36.08),
    ),
  );
  model.addToDraft(_item());
  return (model, calls);
}

void main() {
  test('places the order server-side and loads tracking', () async {
    final (model, calls) = _model(signedIn: true);

    final placed = await model.placeOrder(deliveryAddress: 'عمان - الجبيهة');

    expect(placed, isTrue);
    expect(model.lastOrder?.id, 'o1');
    expect(model.lastOrder?.total, '6.000');
    expect(model.lastTracking?.courier.phone, '+962790000001');
    expect(model.hasDraft, isFalse);
    expect(calls, [
      'POST /orders/quote',
      'POST /orders',
      'GET /orders/o1/delivery',
    ]);
  });

  test('refuses checkout without a session and keeps the draft', () async {
    final (model, calls) = _model(signedIn: false);

    final placed = await model.placeOrder(deliveryAddress: 'عمان - الجبيهة');

    expect(placed, isFalse);
    expect(model.checkoutError, contains('سجّل الدخول'));
    expect(model.hasDraft, isTrue);
    expect(calls, isEmpty);
  });

  test('surfaces a server quote rejection without creating an order', () async {
    final client = MockClient(
      (request) async => _json({'detail': 'Item is not available.'}, 409),
    );
    final session = SessionController(repository: StubAuthRepository())
      ..setSession(
        const AuthSession(
          accessToken: 'a',
          refreshToken: 'r',
          expiresIn: 120,
          sessionId: '11111111-1111-1111-1111-111111111111',
        ),
      );
    final model = ChatViewModel(
      FakeCatalogRepository(),
      checkout: CheckoutRepository(
        baseUrl: 'http://localhost:8000',
        client: client,
        token: ({bool forceRefresh = false}) => session.token(),
      ),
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
    )..addToDraft(_item());

    final placed = await model.placeOrder(deliveryAddress: 'عمان - الجبيهة');

    expect(placed, isFalse);
    expect(model.checkoutError, 'Item is not available.');
    expect(model.lastOrder, isNull);
    expect(model.hasDraft, isTrue);
  });

  test('a changed draft never reuses the previous idempotency key', () async {
    final keys = <String>[];
    var attempts = 0;
    final client = MockClient((request) async {
      if (request.url.path.endsWith('/orders/quote')) {
        return _json(_quote(), 200);
      }
      if (request.url.path.endsWith('/orders') && request.method == 'POST') {
        keys.add(request.headers['idempotency-key'] ?? '');
        attempts += 1;
        if (attempts == 1) return _json({'detail': 'temporary'}, 500);
        return _json(_order(), 201);
      }
      return _json({'detail': 'not found'}, 404);
    });
    final session = SessionController(repository: StubAuthRepository())
      ..setSession(
        const AuthSession(
          accessToken: 'a',
          refreshToken: 'r',
          expiresIn: 120,
          sessionId: '11111111-1111-1111-1111-111111111111',
        ),
      );
    final model = ChatViewModel(
      FakeCatalogRepository(),
      checkout: CheckoutRepository(
        baseUrl: 'http://localhost:8000',
        client: client,
        token: ({bool forceRefresh = false}) => session.token(),
      ),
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
    )..addToDraft(_item());

    expect(await model.placeOrder(deliveryAddress: 'عمان - الجبيهة'), isFalse);
    model.changeDraftQuantity('i1', 1);
    expect(await model.placeOrder(deliveryAddress: 'عمان - الجبيهة'), isTrue);

    expect(keys, hasLength(2));
    expect(keys.first, isNotEmpty);
    expect(keys.first, isNot(keys.last));
  });

  test(
    'discloses that the configured fix is not the device location',
    () async {
      expect(const ConfiguredLocationSource().isDeviceLocation, isFalse);
      expect(
        const FixedLocationSource(GeoFix(latitude: 32.07, longitude: 36.08))
            .isDeviceLocation,
        isFalse,
      );
      final (model, _) = _model(signedIn: true);
      expect(model.locationIsDevice, isFalse);
    },
  );
}
