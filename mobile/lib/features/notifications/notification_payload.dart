/// Push-notification payload contract for order updates.
///
/// SOFRA does not ship a push provider yet. This module defines the payload the
/// server will send (an FCM data message plus a display notification) and
/// validates it before the app acts on it, so the contract can be tested
/// without a Firebase project, a device or production credentials.
///
/// Expected FCM message:
///
/// ```json
/// {
///   "notification": {"title": "...", "body": "..."},
///   "data": {
///     "type": "order_status",
///     "order_id": "7f5c...uuid",
///     "status": "out_for_delivery",
///     "deep_link": "sofra://orders/7f5c...uuid"
///   }
/// }
/// ```
library;

enum OrderNotificationType { orderStatus, unknown }

class NotificationPayloadException implements Exception {
  const NotificationPayloadException(this.message);

  final String message;

  @override
  String toString() => message;
}

class OrderNotification {
  const OrderNotification({
    required this.type,
    required this.orderId,
    required this.status,
    required this.deepLink,
    this.title,
    this.body,
  });

  final OrderNotificationType type;
  final String orderId;
  final String status;
  final String deepLink;
  final String? title;
  final String? body;

  /// In-app path this notification resolves to.
  String get route => '/orders/$orderId';

  static const _knownStatuses = {
    'pending',
    'accepted',
    'preparing',
    'ready',
    'out_for_delivery',
    'delivered',
    'rejected',
    'cancelled',
  };

  /// Parses an FCM message. Throws [NotificationPayloadException] when the
  /// message cannot be trusted (unknown order, invalid deep link, unknown
  /// status): the app must not navigate on an invalid payload.
  factory OrderNotification.fromFcm(Map<String, dynamic> message) {
    final data = message['data'];
    if (data is! Map) {
      throw const NotificationPayloadException('Notification has no data.');
    }
    final fields = <String, String>{};
    for (final entry in data.entries) {
      final value = entry.value;
      if (value is! String) {
        // FCM data values must be strings; a non-string means a broken sender.
        throw NotificationPayloadException(
          'Notification field ${entry.key} is not a string.',
        );
      }
      fields['${entry.key}'] = value;
    }

    final orderId = fields['order_id']?.trim() ?? '';
    if (!_isUuid(orderId)) {
      throw const NotificationPayloadException('Invalid or missing order_id.');
    }

    final status = fields['status']?.trim() ?? '';
    if (!_knownStatuses.contains(status)) {
      throw NotificationPayloadException('Unknown order status: $status');
    }

    final deepLink = fields['deep_link']?.trim() ?? 'sofra://orders/$orderId';
    if (!_validDeepLink(deepLink, orderId)) {
      throw NotificationPayloadException('Invalid deep link: $deepLink');
    }

    final notification = message['notification'];
    String? title;
    String? body;
    if (notification is Map) {
      title = notification['title'] as String?;
      body = notification['body'] as String?;
    }

    return OrderNotification(
      type: fields['type'] == 'order_status'
          ? OrderNotificationType.orderStatus
          : OrderNotificationType.unknown,
      orderId: orderId,
      status: status,
      deepLink: deepLink,
      title: title,
      body: body,
    );
  }

  static bool _isUuid(String value) => RegExp(
    r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-'
    r'[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
  ).hasMatch(value);

  static bool _validDeepLink(String link, String orderId) {
    final uri = Uri.tryParse(link);
    if (uri == null) return false;
    if (uri.scheme == 'sofra') {
      return uri.host == 'orders' && uri.pathSegments.length == 1 &&
          uri.pathSegments.single == orderId;
    }
    if (uri.scheme.isEmpty) {
      return link == '/orders/$orderId';
    }
    return false;
  }
}
