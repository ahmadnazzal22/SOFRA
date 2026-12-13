import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/chat/models/catalog_search_result.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';
import 'package:sofra_client/features/checkout/data/checkout_repository.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';
import 'package:sofra_client/features/checkout/data/orders_repository.dart';

import 'support/fakes.dart';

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
      isOrderable: true,
      distanceMeters: 1200,
    );

Map<String, dynamic> _quote({required String expiresAt}) => {
      'branch_id': 'b1',
      'currency': 'JOD',
      'subtotal': '5.000',
      'delivery_fee': '1.000',
      'total': '6.000',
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
      'expires_at': expiresAt,
    };

Map<String, dynamic> _order() => {
      'id': 'o1',
      'branch_id': 'b1',
      'status': 'pending',
      'payment_status': 'unpaid',
      'currency': 'JOD',
      'subtotal': '5.000',
      'delivery_fee': '1.000',
      'total': '6.000',
      'delivery_address': 'عمان - الجبيهة',
      'created_at': '2026-11-25T12:00:00Z',
      'items': <dynamic>[],
      'events': <dynamic>[],
    };

http.Response _json(Object body, int status) => http.Response(
      jsonEncode(body),
      status,
      headers: const {'content-type': 'application/json; charset=utf-8'},
    );

class _Harness {
  _Harness({
    required this.model,
    required this.catalog,
    required this.calls,
    required this.quoteBodies,
    required this.keys,
    required this.now,
  });

  final ChatViewModel model;
  final FakeCatalogRepository catalog;
  final List<String> calls;
  final List<Map<String, dynamic>> quoteBodies;
  final List<String> keys;
  final DateTime now;
}

_Harness _build({
  required bool signedIn,
  String quoteExpiry = '2026-11-25T12:10:00Z',
  int failOrders = 0,
}) {
  final now = DateTime.utc(2026, 11, 25, 12, 0);
  final calls = <String>[];
  final quoteBodies = <Map<String, dynamic>>[];
  final keys = <String>[];
  final client = MockClient((request) async {
    calls.add('${request.method} ${request.url.path}');
    if (request.url.path.endsWith('/orders/quote')) {
      quoteBodies.add(jsonDecode(request.body) as Map<String, dynamic>);
      return _json(_quote(expiresAt: quoteExpiry), 200);
    }
    if (request.url.path.endsWith('/orders') && request.method == 'POST') {
      keys.add(request.headers['idempotency-key'] ?? '');
      if (failOrders > 0) {
        failOrders--;
        return _json({'detail': 'temporary'}, 500);
      }
      return _json(_order(), 201);
    }
    if (request.url.path.endsWith('/delivery')) {
      return _json({
        'order_id': 'o1',
        'order_status': 'pending',
        'state': 'assigned',
        'courier': {'id': 'k1', 'phone_e164': '+962790000001'},
        'assigned_at': '2026-11-25T12:00:00Z',
        'pings': <dynamic>[],
      }, 200);
    }
    return _json({'detail': 'not found'}, 404);
  });
  final session = SessionController(
    storage: MemoryTokenStorage(),
    autoRefresh: false,
  );
  if (signedIn) session.setSession(testSession('access'));
  final catalog = FakeCatalogRepository();
  final model = ChatViewModel(
    catalog,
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
    deliveryLocationStore: MemoryDeliveryLocationStore(),
    clock: () => now,
    pollingEnabled: false,
  )..addToDraft(_item());
  return _Harness(
    model: model,
    catalog: catalog,
    calls: calls,
    quoteBodies: quoteBodies,
    keys: keys,
    now: now,
  );
}

void main() {
  const address = 'عمان - الجبيهة';

  test('an expired quote is refreshed before an order is created', () async {
    final harness = _build(
      signedIn: true,
      quoteExpiry: '2026-11-25T11:00:00Z',
    );

    expect(
      await harness.model.requote(deliveryAddress: address),
      isTrue,
      reason: 'establish a stale quote first',
    );
    final placed = await harness.model.placeOrder(deliveryAddress: address);

    expect(placed, isTrue);
    expect(
      harness.calls.where((call) => call == 'POST /orders/quote'),
      hasLength(2),
      reason: 'stale quotes must not be sent to createOrder',
    );
    expect(harness.keys, hasLength(1));
    expect(harness.model.lastOrder?.id, 'o1');
    expect(harness.calls.last, 'GET /orders/o1/delivery');
  });

  test('a new quote rotates the idempotency key', () async {
    final harness = _build(signedIn: true, failOrders: 1);

    expect(await harness.model.placeOrder(deliveryAddress: address), isFalse);
    final firstKey = harness.keys.single;
    expect(
      await harness.model.requote(
        deliveryAddress: address,
        couponCodes: const ['FRESH'],
      ),
      isTrue,
    );
    expect(await harness.model.placeOrder(deliveryAddress: address), isTrue);

    expect(harness.keys, hasLength(2));
    expect(harness.keys.last, isNot(firstKey));
    expect(harness.quoteBodies.last['coupon_codes'], ['FRESH']);
  });

  test('a changed address produces a new quote and a new key', () async {
    final harness = _build(signedIn: true, failOrders: 1);

    expect(await harness.model.placeOrder(deliveryAddress: address), isFalse);
    final firstKey = harness.keys.single;
    expect(
      await harness.model.placeOrder(deliveryAddress: 'عمان - Abdoun'),
      isTrue,
    );

    expect(harness.quoteBodies.last['delivery_address'], 'عمان - Abdoun');
    expect(harness.keys.last, isNot(firstKey));
  });

  test('invalid address, coupon count and points never reach the server', () async {
    final harness = _build(signedIn: true);

    expect(
      await harness.model.requote(
        deliveryAddress: 'عمان',
        couponCodes: const ['A'],
      ),
      isFalse,
    );
    expect(harness.model.checkoutError, contains('5 إلى 512'));

    expect(
      await harness.model.requote(
        deliveryAddress: address,
        couponCodes: const ['A', 'B', 'C', 'D', 'E', 'F'],
      ),
      isFalse,
    );
    expect(harness.model.checkoutError, contains('5 أكواد'));

    expect(
      await harness.model.placeOrder(
        deliveryAddress: address,
        loyaltyPoints: -1,
      ),
      isFalse,
    );
    expect(harness.model.checkoutError, contains('سالب'));

    expect(harness.calls, isEmpty);
    expect(harness.model.hasDraft, isTrue);
  });

  test('removing a draft line invalidates the quote and blocks checkout', () async {
    final harness = _build(signedIn: true);

    expect(
      await harness.model.requote(deliveryAddress: address),
      isTrue,
    );
    expect(harness.model.lastQuote, isNotNull);

    harness.model.removeDraftLine('i1');

    expect(harness.model.lastQuote, isNull);
    expect(harness.model.hasDraft, isFalse);
    expect(
      await harness.model.placeOrder(deliveryAddress: address),
      isFalse,
    );
    expect(harness.model.checkoutError, contains('أضف صنفاً'));
    expect(harness.calls, ['POST /orders/quote']);
  });

  test('a closed branch blocks checkout until the server reopens it', () async {
    final harness = _build(signedIn: true);
    harness.catalog.statusResponse = const BranchServiceStatus(
      branchId: 'b1',
      isOpen: true,
      isTemporarilyClosed: true,
      acceptsOrders: false,
      source: 'schedule',
      checkedAt: '2026-11-25T12:00:00Z',
      reason: 'الفرع مغلق مؤقتاً',
    );

    expect(await harness.model.checkBranchOrderability(null), isFalse);
    expect(harness.catalog.branchIds, ['b1']);
    expect(harness.model.branchStatus?.canAcceptOrders, isFalse);
    expect(
      await harness.model.placeOrder(deliveryAddress: address),
      isFalse,
    );
    expect(harness.model.checkoutError, 'الفرع مغلق مؤقتاً');
    expect(harness.calls, isEmpty);

    harness.catalog.statusResponse = const BranchServiceStatus(
      branchId: 'b1',
      isOpen: true,
      isTemporarilyClosed: false,
      acceptsOrders: true,
      source: 'schedule',
      checkedAt: '2026-11-25T12:01:00Z',
    );
    expect(await harness.model.checkBranchOrderability(null), isTrue);
    expect(await harness.model.placeOrder(deliveryAddress: address), isTrue);
    expect(harness.keys, hasLength(1));
  });
}
