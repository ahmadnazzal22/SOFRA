/// Customer-facing order and courier tracking records.
///
/// Amounts are parsed exactly as returned by the server and never recomputed.
library;

String _text(Object? value) {
  if (value == null) return '0';
  if (value is String) return value;
  if (value is num) return value.toString();
  throw FormatException('Unsupported decimal value: $value');
}

class OrderLine {
  const OrderLine({
    required this.itemId,
    required this.name,
    required this.quantity,
    required this.unitPrice,
    required this.lineTotal,
    required this.currency,
  });

  factory OrderLine.fromJson(Map<String, dynamic> json) => OrderLine(
    itemId: json['item_id'] as String,
    name: json['item_name'] as String,
    quantity: (json['quantity'] as num).toInt(),
    unitPrice: _text(json['unit_price']),
    lineTotal: _text(json['line_total']),
    currency: json['currency'] as String? ?? 'JOD',
  );

  final String itemId;
  final String name;
  final int quantity;
  final String unitPrice;
  final String lineTotal;
  final String currency;
}

class OrderEventRecord {
  const OrderEventRecord({
    required this.eventType,
    required this.newStatus,
    required this.createdAt,
    this.id,
    this.previousStatus,
    this.actorType,
    this.actorUserId,
    this.reason,
  });

  factory OrderEventRecord.fromJson(Map<String, dynamic> json) =>
      OrderEventRecord(
        id: json['id'] as String?,
        eventType: json['event_type'] as String,
        newStatus: json['new_status'] as String,
        createdAt: json['created_at'] as String,
        previousStatus: json['previous_status'] as String?,
        actorType: json['actor_type'] as String?,
        actorUserId: json['actor_user_id'] as String?,
        reason: json['reason'] as String?,
      );

  final String? id;
  final String eventType;
  final String newStatus;
  final String createdAt;
  final String? previousStatus;
  final String? actorType;
  final String? actorUserId;
  final String? reason;

  String get actorLabel => switch (actorType) {
    'customer' => 'العميل',
    'store' => 'المطعم',
    'courier' => 'المندوب',
    'system' => 'النظام',
    _ => actorType ?? 'النظام',
  };
}

class OrderRecord {
  const OrderRecord({
    required this.id,
    required this.branchId,
    required this.status,
    required this.paymentStatus,
    required this.currency,
    required this.subtotal,
    required this.deliveryFee,
    required this.total,
    required this.deliveryAddress,
    required this.createdAt,
    this.discountTotal = '0',
    this.items = const [],
    this.events = const [],
    this.cancelRequestStatus,
    this.cancelRequestReason,
    this.cancelRequestBy,
    this.isTestOrder = false,
  });

  factory OrderRecord.fromJson(Map<String, dynamic> json) {
    final id = json['id'];
    if (id is! String) {
      throw const FormatException('Invalid order response.');
    }
    return OrderRecord(
      id: id,
      branchId: json['branch_id'] as String,
      status: json['status'] as String,
      paymentStatus: json['payment_status'] as String? ?? 'unpaid',
      currency: json['currency'] as String? ?? 'JOD',
      subtotal: _text(json['subtotal']),
      deliveryFee: _text(json['delivery_fee']),
      total: _text(json['total']),
      deliveryAddress: json['delivery_address'] as String? ?? '',
      createdAt: json['created_at'] as String? ?? '',
      discountTotal: _text(json['discount_total']),
      items: (json['items'] as List<dynamic>? ?? const [])
          .map((value) => OrderLine.fromJson(value as Map<String, dynamic>))
          .toList(growable: false),
      events: (json['events'] as List<dynamic>? ?? const [])
          .map(
            (value) => OrderEventRecord.fromJson(value as Map<String, dynamic>),
          )
          .toList(growable: false),
      // OrderResponse has no quote_fingerprint field: only the quote response
      // carries it. Reading it here produced a permanently null value.
      cancelRequestStatus: json['cancel_request_status'] as String?,
      cancelRequestReason: json['cancel_request_reason'] as String?,
      cancelRequestBy: json['cancel_request_by'] as String?,
      isTestOrder: json['is_test_order'] as bool? ?? false,
    );
  }

  final String id;
  final String branchId;
  final String status;
  final String paymentStatus;
  final String currency;
  final String subtotal;
  final String deliveryFee;
  final String total;
  final String deliveryAddress;
  final String createdAt;
  final String discountTotal;
  final List<OrderLine> items;
  final List<OrderEventRecord> events;
  final String? cancelRequestStatus;
  final String? cancelRequestReason;
  final String? cancelRequestBy;
  final bool isTestOrder;

  /// A failed delivery is closed for the customer too: it never becomes
  /// ``delivered`` and it is not cancelled, it waits for administrative review.
  bool get isClosed =>
      status == 'delivered' ||
      status == 'cancelled' ||
      status == 'delivery_failed';
  bool get isDeliveryFailed => status == 'delivery_failed';
  bool get canCancel => const {
    'pending',
    'accepted',
    'preparing',
    'ready',
    'out_for_delivery',
  }.contains(status);

  /// Pending orders are cancelled directly; later statuses create a request
  /// that waits for the store's decision (backend cancellation policy).
  bool get cancellationIsRequest => status != 'pending' && canCancel;
  bool get hasPendingCancellationRequest => cancelRequestStatus == 'pending';
}

class CourierInfo {
  const CourierInfo({required this.id, required this.phone});

  factory CourierInfo.fromJson(Map<String, dynamic> json) => CourierInfo(
    id: json['id'] as String,
    phone: json['phone_e164'] as String,
  );

  final String id;
  final String phone;
}

class DeliveryLocation {
  const DeliveryLocation({
    required this.latitude,
    required this.longitude,
    required this.recordedAt,
    this.accuracyM,
  });

  factory DeliveryLocation.fromJson(Map<String, dynamic> json) =>
      DeliveryLocation(
        latitude: double.parse(_text(json['latitude'])),
        longitude: double.parse(_text(json['longitude'])),
        recordedAt: json['recorded_at'] as String,
        accuracyM: json['accuracy_m'] == null
            ? null
            : double.parse(_text(json['accuracy_m'])),
      );

  final double latitude;
  final double longitude;
  final String recordedAt;
  final double? accuracyM;
}

class DeliveryPing {
  const DeliveryPing({
    required this.latitude,
    required this.longitude,
    required this.recordedAt,
    this.accuracyM,
    this.segmentDistanceM = 0,
    this.cumulativeDistanceM = 0,
  });

  factory DeliveryPing.fromJson(Map<String, dynamic> json) => DeliveryPing(
    latitude: double.parse(_text(json['latitude'])),
    longitude: double.parse(_text(json['longitude'])),
    accuracyM: json['accuracy_m'] == null
        ? null
        : double.parse(_text(json['accuracy_m'])),
    recordedAt: json['recorded_at'] as String? ?? '',
    segmentDistanceM: (json['segment_distance_m'] as num?)?.toInt() ?? 0,
    cumulativeDistanceM: (json['cumulative_distance_m'] as num?)?.toInt() ?? 0,
  );

  final double latitude;
  final double longitude;
  final String recordedAt;
  final double? accuracyM;
  final int segmentDistanceM;
  final int cumulativeDistanceM;
}

/// The server-recorded "could not deliver" outcome, when there is one.
class DeliveryFailureInfo {
  const DeliveryFailureInfo({
    required this.reason,
    required this.status,
    required this.reportedAt,
    this.note,
    this.reviewedAt,
    this.reviewNote,
  });

  factory DeliveryFailureInfo.fromJson(Map<String, dynamic> json) =>
      DeliveryFailureInfo(
        reason: json['reason'] as String? ?? '',
        status: json['status'] as String? ?? 'pending_review',
        reportedAt: json['reported_at'] as String? ?? '',
        note: json['note'] as String?,
        reviewedAt: json['reviewed_at'] as String?,
        reviewNote: json['review_note'] as String?,
      );

  /// The wire value the server approved (`customer_unreachable`, ...).
  final String reason;
  final String status;
  final String reportedAt;
  final String? note;
  final String? reviewedAt;
  final String? reviewNote;

  bool get isPendingReview => status == 'pending_review';
  bool get wasReopened => status == 'reopened';

  /// Arabic label for the recorded reason. An unknown wire value is shown
  /// verbatim rather than replaced by invented copy.
  String get reasonLabel => switch (reason) {
    'customer_unreachable' => 'تعذّر الوصول إلى العميل',
    'customer_refused' => 'رفض العميل الاستلام',
    'wrong_address' => 'العنوان غير صحيح',
    'access_issue' => 'تعذّر الوصول إلى الموقع',
    'other' => 'سبب آخر',
    _ => reason,
  };

  String get statusLabel => switch (status) {
    'pending_review' => 'بانتظار المراجعة الإدارية',
    'upheld' => 'اعتمدت الإدارة تعذّر التسليم',
    'reopened' => 'أعادت الإدارة فتح التوصيل',
    _ => status,
  };
}

/// Server-measured hand-over distance and the verdict it supports.
class DeliveryProximity {
  const DeliveryProximity({
    required this.state,
    this.distanceM,
    this.toleranceM,
  });

  factory DeliveryProximity.fromJson(Map<String, dynamic> json) =>
      DeliveryProximity(
        state: json['state'] as String? ?? 'unknown',
        distanceM: (json['distance_m'] as num?)?.toInt(),
        toleranceM: (json['tolerance_m'] as num?)?.toInt(),
      );

  /// `within`, `outside` or `unknown`. `unknown` is a real answer: no approved
  /// tolerance is configured, or one of the two points is missing.
  final String state;
  final int? distanceM;
  final int? toleranceM;

  bool get isWithin => state == 'within';
  bool get isOutside => state == 'outside';
  bool get isUnknown => state == 'unknown';
}

class DeliveryLocationExceptionInfo {
  const DeliveryLocationExceptionInfo({
    required this.id,
    required this.reason,
    required this.proximityState,
    required this.createdAt,
    this.note,
    this.distanceM,
  });

  factory DeliveryLocationExceptionInfo.fromJson(Map<String, dynamic> json) =>
      DeliveryLocationExceptionInfo(
        id: json['id'] as String,
        reason: json['reason'] as String? ?? '',
        proximityState: json['proximity_state'] as String? ?? 'unknown',
        createdAt: json['created_at'] as String? ?? '',
        note: json['note'] as String?,
        distanceM: (json['distance_m'] as num?)?.toInt(),
      );

  final String id;
  final String reason;
  final String proximityState;
  final String createdAt;
  final String? note;
  final int? distanceM;
}

/// The administrative bypass for a device that cannot prove a stop.
///
/// It is a permission, never location evidence: an approved exception does not
/// claim the vehicle is anywhere.
class DeliveryGpsExceptionInfo {
  const DeliveryGpsExceptionInfo({
    required this.id,
    required this.status,
    required this.reason,
    required this.requestedAt,
    this.decidedAt,
  });

  factory DeliveryGpsExceptionInfo.fromJson(Map<String, dynamic> json) =>
      DeliveryGpsExceptionInfo(
        id: json['id'] as String,
        status: json['status'] as String? ?? 'pending',
        reason: json['reason'] as String? ?? '',
        requestedAt: json['requested_at'] as String? ?? '',
        decidedAt: json['decided_at'] as String?,
      );

  final String id;
  final String status;
  final String reason;
  final String requestedAt;
  final String? decidedAt;

  bool get isApproved => status == 'approved';
  bool get isPending => status == 'pending';
  bool get isRejected => status == 'rejected';
}

class DeliveryTracking {
  const DeliveryTracking({
    required this.orderId,
    required this.orderStatus,
    required this.state,
    required this.courier,
    required this.assignedAt,
    this.acceptedAt,
    this.pickedUpAt,
    this.deliveredAt,
    this.latestLocation,
    this.cumulativeDistanceM = 0,
    this.pingCount = 0,
    this.pings = const [],
    this.deliveryAddress,
    this.deliveryLatitude,
    this.deliveryLongitude,
    this.branchLatitude,
    this.branchLongitude,
    this.branchName,
    this.total,
    this.currency,
    this.itemCount,
    this.remainingDistanceM,
    this.estimatedMinutesRemaining,
    this.etaBasis,
    this.failure,
    this.proximity,
    this.locationException,
    this.gpsException,
    this.idempotentReplay = false,
  });

  factory DeliveryTracking.fromJson(Map<String, dynamic> json) =>
      DeliveryTracking(
        orderId: json['order_id'] as String,
        orderStatus: json['order_status'] as String,
        state: json['state'] as String,
        courier: CourierInfo.fromJson(json['courier'] as Map<String, dynamic>),
        assignedAt: json['assigned_at'] as String,
        acceptedAt: json['accepted_at'] as String?,
        pickedUpAt: json['picked_up_at'] as String?,
        deliveredAt: json['delivered_at'] as String?,
        latestLocation: json['latest_location'] == null
            ? null
            : DeliveryLocation.fromJson(
                json['latest_location'] as Map<String, dynamic>,
              ),
        cumulativeDistanceM: (json['cumulative_distance_m'] as num?)?.toInt() ?? 0,
        pingCount: (json['ping_count'] as num?)?.toInt() ?? 0,
        pings: (json['pings'] as List<dynamic>? ?? const [])
            .whereType<Map<String, dynamic>>()
            .map(DeliveryPing.fromJson)
            .toList(growable: false),
        deliveryAddress: json['delivery_address'] as String?,
        deliveryLatitude: _optionalLatLng(json['delivery_latitude'], 90),
        deliveryLongitude: _optionalLatLng(json['delivery_longitude'], 180),
        branchLatitude: _optionalLatLng(json['branch_latitude'], 90),
        branchLongitude: _optionalLatLng(json['branch_longitude'], 180),
        branchName: json['branch_name'] as String?,
        total: json['total'] == null ? null : _text(json['total']),
        currency: json['currency'] as String?,
        itemCount: (json['item_count'] as num?)?.toInt(),
        remainingDistanceM: (json['remaining_distance_m'] as num?)?.toInt(),
        estimatedMinutesRemaining: (json['estimated_minutes_remaining'] as num?)
            ?.toInt(),
        etaBasis: json['eta_basis'] as String?,
        failure: json['failure'] is Map<String, dynamic>
            ? DeliveryFailureInfo.fromJson(json['failure'] as Map<String, dynamic>)
            : null,
        proximity: json['proximity'] is Map<String, dynamic>
            ? DeliveryProximity.fromJson(
                json['proximity'] as Map<String, dynamic>,
              )
            : null,
        locationException: json['location_exception'] is Map<String, dynamic>
            ? DeliveryLocationExceptionInfo.fromJson(
                json['location_exception'] as Map<String, dynamic>,
              )
            : null,
        gpsException: json['gps_exception'] is Map<String, dynamic>
            ? DeliveryGpsExceptionInfo.fromJson(
                json['gps_exception'] as Map<String, dynamic>,
              )
            : null,
        idempotentReplay: json['idempotent_replay'] as bool? ?? false,
      );

  final String orderId;
  final String orderStatus;
  final String state;
  final CourierInfo courier;
  final String assignedAt;
  final String? acceptedAt;
  final String? pickedUpAt;
  final String? deliveredAt;
  final DeliveryLocation? latestLocation;
  final int cumulativeDistanceM;
  final int pingCount;
  final List<DeliveryPing> pings;
  final String? deliveryAddress;
  final double? deliveryLatitude;
  final double? deliveryLongitude;
  final double? branchLatitude;
  final double? branchLongitude;
  final String? branchName;

  /// The server's order total, displayed verbatim (never recomputed).
  final String? total;
  final String? currency;

  /// Sum of item quantities, as counted by the server.
  final int? itemCount;

  /// Server-computed great-circle distance from the last courier fix to the
  /// delivery address, in metres. Not a road distance: the server reports its
  /// basis in [etaBasis] and the UI labels it as an estimate.
  final int? remainingDistanceM;

  /// Extrapolated from the courier's observed speed; null until the server has
  /// enough recorded movement to justify a figure.
  final int? estimatedMinutesRemaining;
  final String? etaBasis;

  /// The recorded "could not deliver" outcome, if the server has one.
  final DeliveryFailureInfo? failure;

  /// Server-measured proximity to the customer's address.
  final DeliveryProximity? proximity;

  /// The last out-of-address hand-over recorded for this order.
  final DeliveryLocationExceptionInfo? locationException;

  /// The live GPS exception (pending or approved), if any.
  final DeliveryGpsExceptionInfo? gpsException;

  /// True when the server answered a replayed Idempotency-Key.
  final bool idempotentReplay;

  bool get isDelivered => state == 'delivered' || orderStatus == 'delivered';
  bool get isFailed =>
      state == 'delivery_failed' || orderStatus == 'delivery_failed';
  bool get isTerminal => isDelivered || isFailed || orderStatus == 'cancelled';

  /// An approved administrative GPS exception is a permission to proceed
  /// without local stop evidence. It is never treated as evidence of a stop.
  bool get hasApprovedGpsException => gpsException?.isApproved ?? false;

  /// A rejection or an outstanding request is shown, but grants nothing.
  bool get hasPendingGpsException => gpsException?.isPending ?? false;
  double get trackedDistanceKm => cumulativeDistanceM / 1000;

  /// A courier fix exists and the coordinate pair is usable.
  bool get hasCourierLocation {
    final fix = latestLocation;
    return fix != null &&
        fix.latitude >= -90 &&
        fix.latitude <= 90 &&
        fix.longitude >= -180 &&
        fix.longitude <= 180 &&
        !(fix.latitude == 0 && fix.longitude == 0);
  }

  /// The destination the customer chose at checkout, when the server returned it.
  bool get hasDestination {
    final latitude = deliveryLatitude;
    final longitude = deliveryLongitude;
    return latitude != null &&
        longitude != null &&
        latitude >= -90 &&
        latitude <= 90 &&
        longitude >= -180 &&
        longitude <= 180 &&
        !(latitude == 0 && longitude == 0);
  }

  double? get remainingDistanceKm => remainingDistanceM == null
      ? null
      : remainingDistanceM! / 1000;

  /// How old the newest accepted fix is. Null when there is no parsed fix time.
  Duration? locationAge({DateTime? now}) {
    final recorded = DateTime.tryParse(latestLocation?.recordedAt ?? '');
    if (recorded == null) return null;
    final reference = (now ?? DateTime.now()).toUtc();
    final age = reference.difference(recorded.toUtc());
    return age.isNegative ? Duration.zero : age;
  }

  /// A live position that stopped updating must be shown as stale instead of
  /// being presented as "the courier is here".
  bool isLocationStale({
    DateTime? now,
    Duration threshold = const Duration(minutes: 3),
  }) {
    if (!hasCourierLocation) return false;
    final age = locationAge(now: now);
    return age == null || age > threshold;
  }
}

/// The server serialises decimals as strings; accept that and plain numbers,
/// and reject anything that is not a usable finite coordinate.
double? _optionalLatLng(Object? value, double limit) {
  if (value == null) return null;
  final parsed = value is num ? value.toDouble() : double.tryParse('$value');
  if (parsed == null || !parsed.isFinite || parsed.abs() > limit) return null;
  return parsed;
}
