import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:sofra_client/features/courier/data/courier_repository.dart';

Map<String, dynamic> _tracking({
  String orderId = '11111111-2222-3333-4444-555555555555',
  String state = 'assigned',
  String orderStatus = 'ready',
  Map<String, dynamic>? latestLocation,
}) => {
  'order_id': orderId,
  'order_status': orderStatus,
  'state': state,
  'courier': {'id': 'c1', 'phone_e164': '+962790000009'},
  'assigned_at': '2026-11-25T10:00:00Z',
  'accepted_at': null,
  'picked_up_at': null,
  'delivered_at': null,
  'latest_location': latestLocation,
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

CourierRepository _failing(int status, {Map<String, String>? headers}) =>
    _repo(
      (_) async => http.Response(
        jsonEncode({'detail': 'Location reports are accepted only for an active delivery.'}),
        status,
        headers: {'content-type': 'application/json; charset=utf-8', ...?headers},
      ),
    );

Matcher _failsWith(
  CourierFailureKind kind, {
  bool? terminal,
  Duration? retryAfter,
  String? messageContains,
}) {
  var matcher = isA<CourierException>().having((e) => e.kind, 'kind', kind);
  if (terminal != null) {
    matcher = matcher.having((e) => e.terminal, 'terminal', terminal);
  }
  if (retryAfter != null) {
    matcher = matcher.having((e) => e.retryAfter, 'retryAfter', retryAfter);
  }
  if (messageContains != null) {
    matcher = matcher.having((e) => e.message, 'message', contains(messageContains));
  }
  return throwsA(matcher);
}

void main() {
  test('the listing reads /courier/deliveries and parses every row', () async {
    final requests = <http.Request>[];
    final repository = CourierRepository(
      baseUrl: 'http://api.test/',
      client: MockClient((request) async {
        requests.add(request);
        return _json([_tracking(), _tracking(orderId: 'o2')]);
      }),
    );

    final deliveries = await repository.deliveries();

    expect(requests.single.method, 'GET');
    expect(requests.single.url.toString(), 'http://api.test/courier/deliveries');
    expect(deliveries, hasLength(2));
    expect(deliveries.first.deliveryAddress, 'الزرقاء - الجديدة');
    expect(deliveries.first.remainingDistanceM, 1200);
    expect(deliveries.first.acceptedAt, isNull);
    // Facts carried by the real response and needed by the driver card.
    expect(deliveries.first.total, '2.750');
    expect(deliveries.first.currency, 'JOD');
    expect(deliveries.first.itemCount, 3);
  });

  test('delivery() re-reads the single delivery the server exposes', () async {
    final requests = <http.Request>[];
    final repository = _repo((request) async {
      requests.add(request);
      return _json(_tracking(state: 'picked_up', orderStatus: 'out_for_delivery'));
    });

    final fresh = await repository.delivery('o1');

    expect(requests.single.method, 'GET');
    expect(requests.single.url.path, '/orders/o1/delivery');
    expect(fresh.state, 'picked_up');
  });

  test('a location report sends the exact payload the server validates', () async {
    late Map<String, dynamic> body;
    final repository = _repo((request) async {
      body = jsonDecode(request.body) as Map<String, dynamic>;
      return _json(_tracking());
    });

    await repository.reportLocation(
      orderId: 'abc',
      latitude: 32.0728,
      longitude: 36.088,
      accuracyM: 12.5,
      recordedAt: DateTime.utc(2026, 11, 25, 10, 30),
    );

    expect(body['latitude'], 32.0728);
    expect(body['longitude'], 36.088);
    expect(body['accuracy_m'], 12.5);
    // Sent in UTC explicitly: the server refuses future and >10 min old fixes,
    // and compares against its own clock.
    expect(body['recorded_at'], '2026-11-25T10:30:00.000Z');
    // A client speed is never sent: the contract forbids unknown fields.
    expect(body.containsKey('speed'), isFalse);
  });

  test('a local timezone fix is converted to UTC, not shifted', () async {
    late Map<String, dynamic> body;
    final repository = _repo((request) async {
      body = jsonDecode(request.body) as Map<String, dynamic>;
      return _json(_tracking());
    });

    final local = DateTime.utc(2026, 11, 25, 22, 15).toLocal();
    await repository.reportLocation(
      orderId: 'abc',
      latitude: 32.0,
      longitude: 36.0,
      recordedAt: local,
    );

    expect(body['recorded_at'], '2026-11-25T22:15:00.000Z');
    expect(body.containsKey('accuracy_m'), isFalse);
  });

  test('accept, pickup and complete hit the documented courier paths', () async {
    final paths = <String>[];
    final repository = _repo((request) async {
      paths.add('${request.method} ${request.url.path}');
      return _json(_tracking());
    });

    await repository.accept('o1');
    await repository.pickup('o1');
    await repository.complete('o1');
    await repository.complete('o1', reason: 'سلمت للعميل');

    expect(paths, [
      'POST /orders/o1/delivery/accept',
      'POST /orders/o1/delivery/pickup',
      'POST /orders/o1/delivery/complete',
      'POST /orders/o1/delivery/complete',
    ]);
  });

  test('a 409 is a retryable conflict, never terminal on its own', () async {
    final repository = _failing(409);

    await expectLater(
      repository.reportLocation(orderId: 'o1', latitude: 32, longitude: 36),
      _failsWith(
        CourierFailureKind.conflict,
        terminal: false,
        messageContains: 'تغيّرت',
      ),
    );
  });

  test('a 422 stale or invalid reading is its own category', () async {
    final repository = _failing(422);

    await expectLater(
      repository.reportLocation(orderId: 'o1', latitude: 32, longitude: 36),
      _failsWith(CourierFailureKind.invalid, terminal: false),
    );
  });

  test('a 429 carries the server Retry-After delay', () async {
    final repository = _failing(429, headers: {'retry-after': '7'});

    await expectLater(
      repository.reportLocation(orderId: 'o1', latitude: 32, longitude: 36),
      _failsWith(
        CourierFailureKind.throttled,
        retryAfter: const Duration(seconds: 7),
        messageContains: '7',
      ),
    );
  });

  test('503 means tracking is disabled, 500 is a temporary server error', () async {
    await expectLater(
      _failing(503).deliveries(),
      _failsWith(CourierFailureKind.unavailable, messageContains: 'غير مفعّلة'),
    );
    await expectLater(
      _failing(500).deliveries(),
      _failsWith(CourierFailureKind.server),
    );
  });

  test('403 and 404 stay separate from a conflict', () async {
    await expectLater(
      _failing(403).pickup('o1'),
      _failsWith(CourierFailureKind.forbidden),
    );
    await expectLater(
      _failing(404).delivery('o1'),
      _failsWith(CourierFailureKind.notFound),
    );
  });

  test('a transport failure is a network failure with an Arabic message', () async {
    final repository = _repo((_) async => throw http.ClientException('offline'));

    await expectLater(
      repository.reportLocation(orderId: 'o1', latitude: 32, longitude: 36),
      _failsWith(CourierFailureKind.network, messageContains: 'اتصال'),
    );
  });

  test('a timeout is reported as unknown outcome, not as a rejection', () async {
    final repository = _repo((_) async => throw TimeoutException('slow'));

    await expectLater(
      repository.pickup('o1'),
      _failsWith(CourierFailureKind.timeout, messageContains: 'النتيجة'),
    );
  });

  test('the server English detail is kept for logs but never shown', () async {
    final repository = _failing(409);
    try {
      await repository.reportLocation(orderId: 'o1', latitude: 32, longitude: 36);
      fail('expected a CourierException');
    } on CourierException catch (error) {
      expect(error.debugDetail, contains('Location reports'));
      expect(error.message, isNot(contains('Location reports')));
      expect(error.message, isNot(contains('accepted only')));
    }
  });

  test('an unauthenticated courier is told the session expired', () async {
    final repository = _repo((_) async => http.Response('', 401));

    await expectLater(
      repository.deliveries(),
      _failsWith(
        CourierFailureKind.unauthorized,
        messageContains: 'الجلسة',
      ),
    );
  });

  test('the bearer token from the session is attached to every call', () async {
    final authorizations = <String?>[];
    final repository = CourierRepository(
      baseUrl: 'http://api.test',
      token: ({bool forceRefresh = false}) async => 'token-123',
      client: MockClient((request) async {
        authorizations.add(request.headers['authorization']);
        return _json(_tracking());
      }),
    );

    await repository.accept('o1');

    expect(authorizations.single, 'Bearer token-123');
  });
}
