import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:http/http.dart' as http;

import '../../auth/data/auth_models.dart';
import '../../auth/data/auth_session.dart';
import '../models/order_models.dart';

enum OrderingFailure {
  network,
  timeout,
  unauthorized,
  forbidden,
  notFound,
  conflict,
  validation,
  paymentUnavailable,
  server,
  malformedResponse,
}

class OrderingException implements Exception {
  const OrderingException(this.failure, {this.statusCode, this.message});

  final OrderingFailure failure;
  final int? statusCode;
  final String? message;

  @override
  String toString() =>
      'OrderingException(${failure.name}, status: $statusCode, '
      'message: $message)';
}

abstract interface class OrderingRepository {
  Future<OrderQuote> quote(CheckoutRequest request);

  /// Creates the order. The caller must reuse [idempotencyKey] when retrying
  /// the same checkout so a lost response cannot create a second order.
  Future<CustomerOrder> createOrder(
    CheckoutRequest request, {
    required String idempotencyKey,
    String? expectedTotal,
  });

  Future<List<CustomerOrder>> listOrders({int offset = 0, int limit = 20});

  Future<CustomerOrder> getOrder(String orderId);

  Future<OrderTracking> tracking(String orderId);

  Future<PaymentAttempt> startPayment(
    String orderId, {
    required String idempotencyKey,
  });

  /// Returns the provider-refreshed attempt, or `null` when no attempt exists.
  Future<PaymentAttempt?> refreshPayment(String orderId);

  void dispose();
}

class HttpOrderingRepository implements OrderingRepository {
  HttpOrderingRepository({
    required String baseUrl,
    required AuthSession authSession,
    http.Client? client,
    this.timeout = const Duration(seconds: 20),
  })  : _base = Uri.parse(baseUrl),
        _session = authSession,
        _client = client ?? http.Client(),
        _ownsClient = client == null;

  final Uri _base;
  final AuthSession _session;
  final http.Client _client;
  final bool _ownsClient;
  final Duration timeout;

  @override
  Future<OrderQuote> quote(CheckoutRequest request) async {
    final body = await _sendJson(
      'POST',
      '/orders/quote',
      body: request.toJson(),
    );
    return _parse(body, OrderQuote.fromJson);
  }

  @override
  Future<CustomerOrder> createOrder(
    CheckoutRequest request, {
    required String idempotencyKey,
    String? expectedTotal,
  }) async {
    final body = await _sendJson(
      'POST',
      '/orders',
      body: request.toJson(),
      headers: {
        'Idempotency-Key': idempotencyKey,
        ...?(expectedTotal == null
            ? null
            : {'X-Expected-Order-Total': expectedTotal}),
      },
    );
    return _parse(body, CustomerOrder.fromJson);
  }

  @override
  Future<List<CustomerOrder>> listOrders({
    int offset = 0,
    int limit = 20,
  }) async {
    final body = await _sendJson(
      'GET',
      '/orders',
      query: {'offset': '$offset', 'limit': '$limit'},
    );
    if (body is! List) {
      throw const OrderingException(OrderingFailure.malformedResponse);
    }
    return [
      for (final entry in body)
        _parse(entry, CustomerOrder.fromJson),
    ];
  }

  @override
  Future<CustomerOrder> getOrder(String orderId) async {
    final body = await _sendJson('GET', '/orders/$orderId');
    return _parse(body, CustomerOrder.fromJson);
  }

  @override
  Future<OrderTracking> tracking(String orderId) async {
    final body = await _sendJson('GET', '/orders/$orderId/tracking');
    return _parse(body, OrderTracking.fromJson);
  }

  @override
  Future<PaymentAttempt> startPayment(
    String orderId, {
    required String idempotencyKey,
  }) async {
    final body = await _sendJson(
      'POST',
      '/orders/$orderId/payments',
      headers: {'Idempotency-Key': idempotencyKey},
    );
    return _parse(body, PaymentAttempt.fromJson);
  }

  @override
  Future<PaymentAttempt?> refreshPayment(String orderId) async {
    final body = await _sendJson('GET', '/orders/$orderId/payment');
    if (body == null) return null;
    return _parse(body, PaymentAttempt.fromJson);
  }

  T _parse<T>(Object? body, T Function(Map<String, dynamic>) parser) {
    if (body is! Map<String, dynamic>) {
      throw const OrderingException(OrderingFailure.malformedResponse);
    }
    try {
      return parser(body);
    } on FormatException {
      throw const OrderingException(OrderingFailure.malformedResponse);
    } on TypeError {
      throw const OrderingException(OrderingFailure.malformedResponse);
    }
  }

  Future<Object?> _sendJson(
    String method,
    String path, {
    Object? body,
    Map<String, String>? headers,
    Map<String, String>? query,
  }) async {
    final basePath = _base.path.replaceFirst(RegExp(r'/+$'), '');
    final uri = _base.replace(path: '$basePath$path', queryParameters: query);

    final String token;
    try {
      token = await _session.requireAccessToken();
    } on AuthException {
      throw const OrderingException(OrderingFailure.unauthorized);
    }

    final request = http.Request(method, uri)
      ..headers.addAll({
        'Accept': 'application/json',
        'Authorization': 'Bearer $token',
        ...?headers,
      });
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }

    late final http.Response response;
    try {
      response = await _client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(timeout);
    } on TimeoutException {
      throw const OrderingException(OrderingFailure.timeout);
    } on http.ClientException {
      throw const OrderingException(OrderingFailure.network);
    } on Exception {
      throw const OrderingException(OrderingFailure.network);
    }

    if (response.statusCode >= 200 && response.statusCode < 300) {
      if (response.body.trim().isEmpty) return null;
      try {
        return jsonDecode(response.body);
      } on FormatException {
        throw const OrderingException(OrderingFailure.malformedResponse);
      }
    }

    throw OrderingException(
      _failureFor(response.statusCode),
      statusCode: response.statusCode,
      message: _detail(response.body),
    );
  }

  OrderingFailure _failureFor(int status) => switch (status) {
        401 => OrderingFailure.unauthorized,
        403 => OrderingFailure.forbidden,
        404 => OrderingFailure.notFound,
        409 => OrderingFailure.conflict,
        422 => OrderingFailure.validation,
        503 => OrderingFailure.paymentUnavailable,
        >= 500 => OrderingFailure.server,
        _ => OrderingFailure.validation,
      };

  String? _detail(String body) {
    if (body.trim().isEmpty) return null;
    try {
      final decoded = jsonDecode(body);
      if (decoded is Map<String, dynamic>) {
        final detail = decoded['detail'];
        if (detail is String) return detail;
        if (detail is List && detail.isNotEmpty) {
          final first = detail.first;
          if (first is Map<String, dynamic> && first['msg'] is String) {
            return first['msg'] as String;
          }
        }
      }
    } on FormatException {
      // A non-JSON error body still carries its status code.
    }
    return null;
  }

  @override
  void dispose() {
    if (_ownsClient) _client.close();
  }
}

/// A client-side idempotency key. It stays stable for one checkout attempt and
/// is long enough for the backend's 128-character header limit.
String newIdempotencyKey(String scope) {
  final random = Random.secure();
  final suffix = List.generate(
    4,
    (_) => random.nextInt(1 << 32).toRadixString(16).padLeft(8, '0'),
  ).join();
  return '$scope:${DateTime.now().microsecondsSinceEpoch}:$suffix';
}
