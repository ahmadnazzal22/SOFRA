import 'package:http/http.dart' as http;

import '../../../core/api_client.dart';
import '../models/order_quote.dart';
import '../models/order_record.dart';

/// Customer order lifecycle client.
///
/// Prices are never computed here: the quote total is sent back as
/// ``X-Expected-Order-Total`` and the backend rejects a stale quote.
class OrdersRepository {
  OrdersRepository({
    required String baseUrl,
    http.Client? client,
    TokenProvider? token,
  })
    : _api = ApiClient(baseUrl: baseUrl, client: client, tokenProvider: token);

  final ApiClient _api;

  /// The backend rejects non-customer roles (e.g. a courier session opening
  /// the customer orders tab) with reason `customer_account_required` and
  /// an English `detail`. Screens render `detail` verbatim, so localize
  /// here — the repository layer — instead of leaking the server sentence.
  static const String _customerAccountRequiredReason =
      'customer_account_required';
  static const String _customerAccountRequiredDetail =
      'الطلبات متاحة لحسابات العملاء فقط. سجّل الدخول بحساب عميل لعرض طلباتك.';

  ApiException _localize(ApiException error) {
    final legacyDetail = error.detail == 'An authenticated customer account is required.';
    if (error.reasonCode == _customerAccountRequiredReason || legacyDetail) {
      return ApiException(
        error.failure,
        statusCode: error.statusCode,
        detail: _customerAccountRequiredDetail,
        retryAfter: error.retryAfter,
        reasonCode: error.reasonCode,
      );
    }
    return error;
  }

  Future<T> _guard<T>(Future<T> Function() action) async {
    try {
      return await action();
    } on ApiException catch (error) {
      throw _localize(error);
    }
  }

  Future<OrderRecord> createOrder({
    required OrderQuote quote,
    required String idempotencyKey,
    required List<({String itemId, int quantity})> items,
    required String deliveryAddress,
    required double latitude,
    required double longitude,
    Iterable<String> couponCodes = const [],
    int loyaltyPoints = 0,
  }) => _guard(() async {
    final headers = <String, String>{
      'idempotency-key': idempotencyKey,
      'x-expected-order-total': quote.total,
      if (quote.quoteFingerprint != null)
        'x-quote-fingerprint': quote.quoteFingerprint!,
      if (quote.expiresAt != null) 'x-quote-expires-at': quote.expiresAt!,
    };
    final json = await _api.postJson(
      '/orders',
      headers: headers,
      // Safe because the request carries a client-generated idempotency key.
      retryOnConnectionFailure: true,
      body: {
        'branch_id': quote.branchId,
        'items': [
          for (final item in items)
            {'item_id': item.itemId, 'quantity': item.quantity},
        ],
        'delivery_address': deliveryAddress,
        'latitude': latitude,
        'longitude': longitude,
        'coupon_codes': normalizeCouponCodes(couponCodes),
        'loyalty_points': loyaltyPoints,
      },
    );
    return OrderRecord.fromJson(json);
  });

  Future<OrderRecord> fetchOrder(String orderId) => _guard(
        () async => OrderRecord.fromJson(await _api.getJson('/orders/$orderId')),
      );

  Future<List<OrderRecord>> listOrders({int limit = 20}) => _guard(() async {
    final results = await _api.getJsonList(
      '/orders',
      query: {'limit': '$limit'},
    );
    return results
        .map((value) => OrderRecord.fromJson(value as Map<String, dynamic>))
        .toList(growable: false);
  });

  /// `history` is the maximum number of courier pings to include. The
  /// backend validates it as an integer between 1 and 100.
  Future<DeliveryTracking> fetchDelivery(
    String orderId, {
    int history = 20,
  }) => _guard(() async => DeliveryTracking.fromJson(
        await _api.getJson(
          '/orders/$orderId/delivery',
          query: {'history': '$history'},
        ),
      ));

  /// Pending orders are cancelled immediately; later cancellable statuses
  /// become a cancellation request. The server applies the policy, the client
  /// only sends the customer's reason.
  Future<OrderRecord> cancelOrder(String orderId, String reason) {
    if (reason.trim().isEmpty) {
      throw ArgumentError.value(reason, 'reason', 'A reason is required.');
    }
    return _guard(() async {
      final json = await _api.postJson(
        '/orders/$orderId/cancel',
        body: {'reason': reason.trim()},
      );
      return OrderRecord.fromJson(json);
    });
  }

  void close() => _api.close();
}
