/// Customer-facing ordering contracts, kept close to the backend payloads in
/// `backend/app/schemas/orders.py` and `backend/app/schemas/ordering.py`.
///
/// Money is carried as the backend's decimal string so no client rounding can
/// change a total. Formatting happens only when a value is displayed.
library;

class OrderItem {
  const OrderItem({
    required this.itemId,
    required this.name,
    required this.quantity,
    required this.unitPrice,
    required this.lineTotal,
  });

  final String itemId;
  final String name;
  final int quantity;
  final String unitPrice;
  final String lineTotal;

  factory OrderItem.fromJson(Map<String, dynamic> json) => OrderItem(
        itemId: _string(json['item_id']),
        name: _string(json['item_name']),
        quantity: _int(json['quantity']),
        unitPrice: _decimal(json['unit_price']),
        lineTotal: _decimal(json['line_total']),
      );
}

class OrderEvent {
  const OrderEvent({
    required this.eventType,
    required this.newStatus,
    required this.createdAt,
    this.reason,
  });

  final String eventType;
  final String newStatus;
  final String? reason;
  final DateTime createdAt;

  factory OrderEvent.fromJson(Map<String, dynamic> json) => OrderEvent(
        eventType: _string(json['event_type']),
        newStatus: _string(json['new_status']),
        reason: json['reason'] as String?,
        createdAt: _date(json['created_at']),
      );
}

class CustomerOrder {
  const CustomerOrder({
    required this.id,
    required this.status,
    required this.paymentStatus,
    required this.paymentMethod,
    required this.currency,
    required this.subtotal,
    required this.deliveryFee,
    required this.total,
    required this.deliveryAddress,
    required this.createdAt,
    required this.items,
    this.deliveryStatus,
    this.customerNote,
    this.events = const [],
  });

  final String id;
  final String status;
  final String paymentStatus;
  final String paymentMethod;
  final String currency;
  final String subtotal;
  final String deliveryFee;
  final String total;
  final String deliveryAddress;
  final String? deliveryStatus;
  final String? customerNote;
  final DateTime createdAt;
  final List<OrderItem> items;
  final List<OrderEvent> events;

  bool get isPaid => paymentStatus == 'paid';

  factory CustomerOrder.fromJson(Map<String, dynamic> json) => CustomerOrder(
        id: _string(json['id']),
        status: _string(json['status']),
        paymentStatus: _string(json['payment_status']),
        paymentMethod: _string(json['payment_method']),
        currency: _string(json['currency']),
        subtotal: _decimal(json['subtotal']),
        deliveryFee: _decimal(json['delivery_fee']),
        total: _decimal(json['total']),
        deliveryAddress: _string(json['delivery_address']),
        deliveryStatus: json['delivery_status'] as String?,
        customerNote: json['customer_note'] as String?,
        createdAt: _date(json['created_at']),
        items: _list(json['items'], OrderItem.fromJson),
        events: _list(json['events'], OrderEvent.fromJson),
      );
}

class OrderQuote {
  const OrderQuote({
    required this.subtotal,
    required this.deliveryFee,
    required this.total,
    required this.currency,
    required this.deliveryDistanceM,
    required this.paymentMethod,
  });

  final String subtotal;
  final String deliveryFee;
  final String total;
  final String currency;
  final double deliveryDistanceM;
  final String paymentMethod;

  factory OrderQuote.fromJson(Map<String, dynamic> json) => OrderQuote(
        subtotal: _decimal(json['subtotal']),
        deliveryFee: _decimal(json['delivery_fee']),
        total: _decimal(json['total']),
        currency: _string(json['currency']),
        deliveryDistanceM: _double(json['delivery_distance_m']),
        paymentMethod: _string(json['payment_method']),
      );
}

class CheckoutLine {
  const CheckoutLine({
    required this.itemId,
    required this.name,
    required this.unitPrice,
    required this.currency,
    required this.quantity,
  });

  final String itemId;
  final String name;
  final String unitPrice;
  final String currency;
  final int quantity;

  String get lineTotal =>
      (double.parse(unitPrice) * quantity).toStringAsFixed(3);
}

class CheckoutRequest {
  const CheckoutRequest({
    required this.branchId,
    required this.lines,
    required this.address,
    required this.latitude,
    required this.longitude,
    required this.paymentMethod,
    this.phone,
    this.note,
  });

  final String branchId;
  final List<CheckoutLine> lines;
  final String address;
  final double latitude;
  final double longitude;
  final String paymentMethod;
  final String? phone;
  final String? note;

  Map<String, dynamic> toJson() => {
        'branch_id': branchId,
        'items': [
          for (final line in lines)
            {'item_id': line.itemId, 'quantity': line.quantity},
        ],
        'delivery_address': address,
        'latitude': latitude,
        'longitude': longitude,
        'payment_method': paymentMethod,
        if (phone != null && phone!.isNotEmpty) 'customer_phone_e164': phone,
        if (note != null && note!.isNotEmpty) 'customer_note': note,
      };
}

class PaymentAttempt {
  const PaymentAttempt({
    required this.id,
    required this.orderId,
    required this.status,
    required this.amount,
    required this.currency,
    this.checkoutUrl,
    this.failureReason,
  });

  final String id;
  final String orderId;
  final String status;
  final String amount;
  final String currency;
  final String? checkoutUrl;
  final String? failureReason;

  bool get isPaid => status == 'paid';

  factory PaymentAttempt.fromJson(Map<String, dynamic> json) =>
      PaymentAttempt(
        id: _string(json['id']),
        orderId: _string(json['order_id']),
        status: _string(json['status']),
        amount: _decimal(json['amount']),
        currency: _string(json['currency']),
        checkoutUrl: json['checkout_url'] as String?,
        failureReason: json['failure_reason'] as String?,
      );
}

class DeliveryLocation {
  const DeliveryLocation({
    required this.latitude,
    required this.longitude,
    required this.recordedAt,
  });

  final double latitude;
  final double longitude;
  final DateTime recordedAt;

  factory DeliveryLocation.fromJson(Map<String, dynamic> json) =>
      DeliveryLocation(
        latitude: _double(json['latitude']),
        longitude: _double(json['longitude']),
        recordedAt: _date(json['recorded_at']),
      );
}

class OrderTracking {
  const OrderTracking({
    required this.orderId,
    required this.orderStatus,
    this.deliveryStatus,
    this.courierName,
    this.courierPhone,
    this.location,
    this.locationIsStale = false,
    this.updatedAt,
  });

  final String orderId;
  final String orderStatus;
  final String? deliveryStatus;
  final String? courierName;
  final String? courierPhone;
  final DeliveryLocation? location;
  final bool locationIsStale;
  final DateTime? updatedAt;

  factory OrderTracking.fromJson(Map<String, dynamic> json) {
    final courier = json['courier'];
    final location = json['location'];
    return OrderTracking(
      orderId: _string(json['order_id']),
      orderStatus: _string(json['order_status']),
      deliveryStatus: json['delivery_status'] as String?,
      courierName:
          courier is Map<String, dynamic> ? courier['display_name'] as String? : null,
      courierPhone:
          courier is Map<String, dynamic> ? courier['phone_e164'] as String? : null,
      location: location is Map<String, dynamic>
          ? DeliveryLocation.fromJson(location)
          : null,
      locationIsStale: json['location_is_stale'] == true,
      updatedAt: json['updated_at'] == null ? null : _date(json['updated_at']),
    );
  }
}

String formatMoney(String amount, String currency) {
  final parsed = double.tryParse(amount);
  final rendered = parsed == null ? amount : parsed.toStringAsFixed(3);
  return currency == 'JOD' ? '$rendered د.أ' : '$rendered $currency';
}

String _string(Object? value) {
  if (value is! String || value.isEmpty) {
    throw const FormatException('Missing ordering field.');
  }
  return value;
}

String _decimal(Object? value) {
  if (value is String) return value;
  if (value is num) return value.toString();
  throw const FormatException('Invalid decimal field.');
}

int _int(Object? value) {
  if (value is int) return value;
  throw const FormatException('Invalid integer field.');
}

double _double(Object? value) {
  if (value is num) return value.toDouble();
  if (value is String) {
    final parsed = double.tryParse(value);
    if (parsed != null) return parsed;
  }
  throw const FormatException('Invalid number field.');
}

DateTime _date(Object? value) {
  if (value is String) {
    final parsed = DateTime.tryParse(value);
    if (parsed != null) return parsed;
  }
  throw const FormatException('Invalid date field.');
}

List<T> _list<T>(Object? value, T Function(Map<String, dynamic>) parse) {
  if (value is! List) return const [];
  return [
    for (final entry in value)
      if (entry is Map<String, dynamic>) parse(entry),
  ];
}
