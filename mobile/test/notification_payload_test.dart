import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/features/notifications/notification_payload.dart';

const _orderId = '3f1c2f5e-6b0b-4f5a-9d1e-2b5a7c9e8f10';

Map<String, dynamic> _message({Map<String, dynamic>? data}) => {
  'notification': {'title': 'طلبك في الطريق', 'body': 'المندوب قريب'},
  'data':
      data ??
      {
        'type': 'order_status',
        'order_id': _orderId,
        'status': 'out_for_delivery',
        'deep_link': 'sofra://orders/$_orderId',
      },
};

void main() {
  test('parses an order update with title, body and deep link', () {
    final parsed = OrderNotification.fromFcm(_message());
    expect(parsed.type, OrderNotificationType.orderStatus);
    expect(parsed.orderId, _orderId);
    expect(parsed.status, 'out_for_delivery');
    expect(parsed.title, 'طلبك في الطريق');
    expect(parsed.route, '/orders/$_orderId');
  });

  test('accepts a path deep link and a data-only message', () {
    final parsed = OrderNotification.fromFcm({
      'data': {
        'order_id': _orderId,
        'status': 'delivered',
        'deep_link': '/orders/$_orderId',
      },
    });
    expect(parsed.status, 'delivered');
    expect(parsed.title, isNull);
    expect(parsed.type, OrderNotificationType.unknown);
  });

  test('defaults the deep link when the sender omits it', () {
    final parsed = OrderNotification.fromFcm(
      _message(
        data: {
          'type': 'order_status',
          'order_id': _orderId,
          'status': 'preparing',
        },
      ),
    );
    expect(parsed.deepLink, 'sofra://orders/$_orderId');
  });

  group('rejects untrusted payloads', () {
    test('missing order id', () {
      expect(
        () => OrderNotification.fromFcm(
          _message(data: {'status': 'ready'}),
        ),
        throwsA(isA<NotificationPayloadException>()),
      );
    });

    test('non-string data value', () {
      expect(
        () => OrderNotification.fromFcm(
          _message(
            data: {
              'order_id': _orderId,
              'status': 'ready',
              'quantity': 2,
            },
          ),
        ),
        throwsA(isA<NotificationPayloadException>()),
      );
    });

    test('unknown status', () {
      expect(
        () => OrderNotification.fromFcm(
          _message(
            data: {'order_id': _orderId, 'status': 'teleported'},
          ),
        ),
        throwsA(isA<NotificationPayloadException>()),
      );
    });

    test('deep link pointing at a different order', () {
      expect(
        () => OrderNotification.fromFcm(
          _message(
            data: {
              'order_id': _orderId,
              'status': 'ready',
              'deep_link': 'sofra://orders/other',
            },
          ),
        ),
        throwsA(isA<NotificationPayloadException>()),
      );
    });

    test('foreign scheme', () {
      expect(
        () => OrderNotification.fromFcm(
          _message(
            data: {
              'order_id': _orderId,
              'status': 'ready',
              'deep_link': 'https://evil.example/orders/$_orderId',
            },
          ),
        ),
        throwsA(isA<NotificationPayloadException>()),
      );
    });

    test('no data object', () {
      expect(
        () => OrderNotification.fromFcm({'notification': {'title': 'x'}}),
        throwsA(isA<NotificationPayloadException>()),
      );
    });
  });
}
