/// Domain models for the courier (driver) surface.
///
/// The shapes mirror `backend/app/schemas/ordering.py` exactly
/// (`CourierDeliveryResponse`, `DeliveryLocationResponse`) so a backend change
/// is caught by parsing instead of silently degrading the driver UI.
library;

/// Delivery states the backend accepts, in lifecycle order.
///
/// Mirrors `DeliveryStatus` in `backend/app/schemas/ordering.py`.
enum DeliveryStatus {
  awaitingCourier('awaiting_courier'),
  assigned('assigned'),
  headingToRestaurant('heading_to_restaurant'),
  pickedUp('picked_up'),
  headingToCustomer('heading_to_customer'),
  delivered('delivered'),
  failed('failed'),
  cancelled('cancelled');

  const DeliveryStatus(this.wire);

  /// The exact string the backend sends and accepts.
  final String wire;

  static DeliveryStatus? tryParse(String? value) {
    for (final status in DeliveryStatus.values) {
      if (status.wire == value) return status;
    }
    return null;
  }

  /// The single forward transition the courier may request from this state.
  ///
  /// Mirrors `_TRANSITIONS` in `backend/app/services/deliveries.py`; the server
  /// remains authoritative, this only drives which button is offered.
  DeliveryStatus? get next {
    return switch (this) {
      DeliveryStatus.assigned => DeliveryStatus.headingToRestaurant,
      DeliveryStatus.headingToRestaurant => DeliveryStatus.pickedUp,
      DeliveryStatus.pickedUp => DeliveryStatus.headingToCustomer,
      DeliveryStatus.headingToCustomer => DeliveryStatus.delivered,
      _ => null,
    };
  }

  /// Whether this delivery is still in the courier's active queue.
  bool get isActive => switch (this) {
        DeliveryStatus.assigned ||
        DeliveryStatus.headingToRestaurant ||
        DeliveryStatus.pickedUp ||
        DeliveryStatus.headingToCustomer =>
          true,
        _ => false,
      };

  bool get isTerminal => switch (this) {
        DeliveryStatus.delivered ||
        DeliveryStatus.failed ||
        DeliveryStatus.cancelled =>
          true,
        _ => false,
      };
}

class DeliveryLocation {
  const DeliveryLocation({
    required this.latitude,
    required this.longitude,
    required this.recordedAt,
    this.accuracyM,
  });

  final double latitude;
  final double longitude;
  final DateTime recordedAt;
  final double? accuracyM;

  factory DeliveryLocation.fromJson(Map<String, dynamic> json) {
    return DeliveryLocation(
      latitude: _requireNum(json, 'latitude'),
      longitude: _requireNum(json, 'longitude'),
      recordedAt: _requireDate(json, 'recorded_at'),
      accuracyM: _optionalNum(json['accuracy_m']),
    );
  }
}

/// One delivery as the assigned courier sees it.
///
/// This carries the customer-facing fields the courier needs to complete the
/// job (address, note, cash amount) and nothing else: no customer identity.
class CourierDelivery {
  const CourierDelivery({
    required this.id,
    required this.orderId,
    required this.storeId,
    required this.branchId,
    required this.status,
    required this.version,
    required this.orderStatus,
    required this.total,
    required this.currency,
    required this.deliveryAddress,
    this.customerNote,
    this.courierName,
    this.courierPhone,
    this.location,
    this.locationIsStale = false,
    this.assignedAt,
    this.pickedUpAt,
    this.deliveredAt,
    this.failedAt,
    this.failureReason,
  });

  final String id;
  final String orderId;
  final String storeId;
  final String branchId;
  final DeliveryStatus status;

  /// Optimistic-concurrency token. Every accepted status change increments it;
  /// sending a stale value is rejected with 409.
  final int version;

  final String orderStatus;
  final String total;
  final String currency;
  final String deliveryAddress;
  final String? customerNote;
  final String? courierName;
  final String? courierPhone;
  final DeliveryLocation? location;
  final bool locationIsStale;
  final DateTime? assignedAt;
  final DateTime? pickedUpAt;
  final DateTime? deliveredAt;
  final DateTime? failedAt;
  final String? failureReason;

  bool get isCashOnDelivery => orderStatus != 'cancelled';

  factory CourierDelivery.fromJson(Map<String, dynamic> json) {
    final status = DeliveryStatus.tryParse(json['status'] as String?);
    if (status == null) {
      throw const FormatException('Unknown delivery status.');
    }
    final courier = json['courier'];
    return CourierDelivery(
      id: _requireString(json, 'id'),
      orderId: _requireString(json, 'order_id'),
      storeId: _requireString(json, 'store_id'),
      branchId: _requireString(json, 'branch_id'),
      status: status,
      version: _requireInt(json, 'version'),
      orderStatus: _requireString(json, 'order_status'),
      total: _requireDecimalString(json, 'total'),
      currency: _requireString(json, 'currency'),
      deliveryAddress: _requireString(json, 'delivery_address'),
      customerNote: json['customer_note'] as String?,
      courierName: courier is Map<String, dynamic>
          ? courier['display_name'] as String?
          : null,
      courierPhone: courier is Map<String, dynamic>
          ? courier['phone_e164'] as String?
          : null,
      location: json['location'] is Map<String, dynamic>
          ? DeliveryLocation.fromJson(json['location'] as Map<String, dynamic>)
          : null,
      locationIsStale: json['location_is_stale'] == true,
      assignedAt: _optionalDate(json['assigned_at']),
      pickedUpAt: _optionalDate(json['picked_up_at']),
      deliveredAt: _optionalDate(json['delivered_at']),
      failedAt: _optionalDate(json['failed_at']),
      failureReason: json['failure_reason'] as String?,
    );
  }
}

String _requireString(Map<String, dynamic> json, String key) {
  final value = json[key];
  if (value is! String || value.isEmpty) {
    throw FormatException('Missing "$key".');
  }
  return value;
}

int _requireInt(Map<String, dynamic> json, String key) {
  final value = json[key];
  if (value is! int) throw FormatException('Missing "$key".');
  return value;
}

/// Decimal money arrives as a JSON string or number; normalise to a string so
/// no precision is lost.
String _requireDecimalString(Map<String, dynamic> json, String key) {
  final value = json[key];
  if (value is String && value.isNotEmpty) return value;
  if (value is num) return value.toString();
  throw FormatException('Missing "$key".');
}

double _requireNum(Map<String, dynamic> json, String key) {
  final value = _optionalNum(json[key]);
  if (value == null) throw FormatException('Missing "$key".');
  return value;
}

double? _optionalNum(Object? value) {
  if (value is num) return value.toDouble();
  if (value is String) return double.tryParse(value);
  return null;
}

DateTime _requireDate(Map<String, dynamic> json, String key) {
  final value = _optionalDate(json[key]);
  if (value == null) throw FormatException('Missing "$key".');
  return value;
}

DateTime? _optionalDate(Object? value) {
  if (value is! String || value.isEmpty) return null;
  return DateTime.tryParse(value)?.toUtc();
}
