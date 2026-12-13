/// Contracts for the courier's availability and the offers the backend issues
/// before a trip is assigned.
///
/// Every field here is returned by `GET /courier/availability`,
/// `PUT /courier/availability` or `GET /courier/offers`. Nothing is derived
/// locally except the remaining time, which is computed from the server's own
/// `expires_at`.
library;

/// A delivery the operator offered to the courier.
///
/// The backend deliberately omits customer identity, phone and order history
/// from an offer: a courier only needs enough to decide whether to take it.
class CourierOffer {
  const CourierOffer({
    required this.id,
    required this.orderId,
    required this.orderStatus,
    required this.status,
    required this.total,
    required this.currency,
    required this.itemCount,
    required this.deliveryAddress,
    this.deliveryLatitude,
    this.deliveryLongitude,
    this.paymentMethod,
    this.createdAt,
    this.expiresAt,
  });

  factory CourierOffer.fromJson(Map<String, dynamic> json) {
    final id = json['id'];
    final orderId = json['order_id'];
    if (id is! String || orderId is! String) {
      throw const FormatException('Invalid courier offer.');
    }
    final total = json['total'];
    if (total == null) {
      throw const FormatException('Courier offer has no total.');
    }
    return CourierOffer(
      id: id,
      orderId: orderId,
      orderStatus: json['order_status'] as String? ?? '',
      status: json['status'] as String? ?? '',
      total: '$total',
      currency: json['currency'] as String? ?? 'JOD',
      itemCount: (json['item_count'] as num?)?.toInt() ?? 0,
      deliveryAddress: json['delivery_address'] as String? ?? '',
      deliveryLatitude: _coordinate(json['delivery_latitude'], 90),
      deliveryLongitude: _coordinate(json['delivery_longitude'], 180),
      paymentMethod: json['payment_method'] as String?,
      createdAt: _time(json['created_at']),
      expiresAt: _time(json['expires_at']),
    );
  }

  final String id;
  final String orderId;
  final String orderStatus;

  /// The offer's own status (`pending`, ...), as sent by the server.
  final String status;

  /// The order total, displayed verbatim.
  final String total;
  final String currency;
  final int itemCount;
  final String deliveryAddress;
  final double? deliveryLatitude;
  final double? deliveryLongitude;

  /// `cod` when the trip collects cash, otherwise null.
  final String? paymentMethod;
  final DateTime? createdAt;

  /// The server's expiry for this offer. Null means the server set no deadline.
  final DateTime? expiresAt;

  /// Whether the trip collects cash on delivery.
  bool get collectsCash => paymentMethod == 'cod';

  /// Arabic label for the payment method, or null when the server sent none.
  String? get paymentLabel => collectsCash ? 'الدفع عند الاستلام (كاش)' : null;

  /// True only when the server's own deadline has passed.
  bool isExpired({DateTime? now}) {
    final deadline = expiresAt;
    if (deadline == null) return false;
    return !(now ?? DateTime.now()).toUtc().isBefore(deadline.toUtc());
  }

  /// Time left before [expiresAt], or null when there is no deadline.
  Duration? remaining({DateTime? now}) {
    final deadline = expiresAt;
    if (deadline == null) return null;
    final left = deadline.toUtc().difference((now ?? DateTime.now()).toUtc());
    return left.isNegative ? Duration.zero : left;
  }
}

/// The cash the courier is carrying, exactly as the server reports it.
class CourierWallet {
  const CourierWallet({
    this.balance = '0.00',
    this.currency = 'JOD',
    this.limit = '50.00',
    this.releaseThreshold = '1.00',
  });

  factory CourierWallet.fromJson(Map<String, dynamic> json) => CourierWallet(
    balance: '${json['balance'] ?? '0.00'}',
    currency: json['currency'] as String? ?? 'JOD',
    limit: '${json['limit'] ?? ''}',
    releaseThreshold: '${json['release_threshold'] ?? ''}',
  );

  final String balance;
  final String currency;
  final String limit;
  final String releaseThreshold;

  /// Whether the courier is carrying any cash at all.
  bool get hasCash => (double.tryParse(balance) ?? 0) > 0;
}

/// Whether the courier is online and why offers may be withheld.
class CourierAvailability {
  const CourierAvailability({
    this.status = 'online',
    this.receivingOffers = true,
    this.wallet = const CourierWallet(),
    this.walletBlocked = false,
    this.blockedReasons = const [],
  });

  factory CourierAvailability.fromJson(Map<String, dynamic> json) {
    final wallet = json['wallet'];
    return CourierAvailability(
      status: json['status'] as String? ?? 'offline',
      receivingOffers: json['receiving_offers'] as bool? ?? false,
      wallet: wallet is Map<String, dynamic>
          ? CourierWallet.fromJson(wallet)
          : const CourierWallet(),
      walletBlocked: json['wallet_blocked'] as bool? ?? false,
      blockedReasons: [
        for (final reason in json['blocked_reasons'] as List<dynamic>? ?? const [])
          if (reason is String) reason,
      ],
    );
  }

  /// `online` or `offline`.
  final String status;
  final bool receivingOffers;
  final CourierWallet wallet;
  final bool walletBlocked;

  /// Stable server codes (`courier_offline`, `cod_wallet_limit`,
  /// `courier_not_active`). Never rendered directly.
  final List<String> blockedReasons;

  bool get isOnline => status == 'online';

  /// The blocking reasons that carry an Arabic explanation. An unknown code is
  /// left out instead of being shown raw.
  List<String> get blockedLabels => [
    for (final reason in blockedReasons)
      if (blockedReasonLabel(reason) != null) blockedReasonLabel(reason)!,
  ];
}

/// Arabic explanation for a documented blocking reason, or null when unknown.
String? blockedReasonLabel(String code) => switch (code) {
  'courier_offline' => 'أنت غير متصل، والعروض تُصدر للمتصلين فقط.',
  'cod_wallet_limit' =>
    'بلغ الكاش الذي بحوزتك الحد المسموح. سلّم المبلغ للمكتب لاستئناف العروض.',
  'courier_not_active' => 'حساب المندوب غير مفعّل حالياً.',
  _ => null,
};

DateTime? _time(Object? value) =>
    value is String ? DateTime.tryParse(value) : null;

double? _coordinate(Object? value, double limit) {
  if (value == null) return null;
  final parsed = value is num ? value.toDouble() : double.tryParse('$value');
  if (parsed == null || !parsed.isFinite || parsed.abs() > limit) return null;
  return parsed;
}


/// Server answer to a declined offer. The task may be redistributed.
class CourierOfferRejection {
  const CourierOfferRejection({
    required this.id,
    required this.orderId,
    required this.status,
    this.redistributed = false,
  });

  factory CourierOfferRejection.fromJson(Map<String, dynamic> json) =>
      CourierOfferRejection(
        id: '${json['id'] ?? ''}',
        orderId: '${json['order_id'] ?? ''}',
        status: json['status'] as String? ?? '',
        redistributed: json['redistributed'] as bool? ?? false,
      );

  final String id;
  final String orderId;
  final String status;
  final bool redistributed;
}

/// One wallet movement as reported by the server.
class WalletTransactionRecord {
  const WalletTransactionRecord({
    required this.id,
    required this.kind,
    required this.direction,
    required this.amount,
    required this.currency,
    required this.status,
    required this.occurredAt,
    this.orderId,
    this.reference,
  });

  factory WalletTransactionRecord.fromJson(Map<String, dynamic> json) =>
      WalletTransactionRecord(
        id: '${json['id'] ?? ''}',
        orderId: json['order_id'] as String?,
        kind: json['kind'] as String? ?? '',
        direction: json['direction'] as String? ?? '',
        amount: '${json['amount'] ?? '0'}',
        currency: json['currency'] as String? ?? 'JOD',
        status: json['status'] as String? ?? '',
        occurredAt: json['occurred_at'] as String? ?? '',
        reference: json['reference'] as String?,
      );

  final String id;
  final String? orderId;
  final String kind;
  final String direction;
  final String amount;
  final String currency;
  final String status;
  final String occurredAt;
  final String? reference;
}

/// Full wallet snapshot: balance, ceiling and movements.
class CourierWalletDetail {
  const CourierWalletDetail({
    required this.balance,
    required this.currency,
    required this.limit,
    required this.releaseThreshold,
    required this.blocked,
    this.transactions = const [],
  });

  factory CourierWalletDetail.fromJson(Map<String, dynamic> json) =>
      CourierWalletDetail(
        balance: '${json['balance'] ?? '0'}',
        currency: json['currency'] as String? ?? 'JOD',
        limit: '${json['limit'] ?? ''}',
        releaseThreshold: '${json['release_threshold'] ?? ''}',
        blocked: json['blocked'] as bool? ?? false,
        transactions: [
          for (final row in json['transactions'] as List<dynamic>? ?? const [])
            if (row is Map<String, dynamic>) WalletTransactionRecord.fromJson(row),
        ],
      );

  final String balance;
  final String currency;
  final String limit;
  final String releaseThreshold;
  final bool blocked;
  final List<WalletTransactionRecord> transactions;
}

/// A declared cash settlement. Declaring does not clear the wallet block.
class CashSettlement {
  const CashSettlement({
    required this.id,
    required this.amount,
    required this.currency,
    required this.status,
    required this.createdAt,
    this.transferReference,
    this.note,
    this.idempotentReplay = false,
  });

  factory CashSettlement.fromJson(Map<String, dynamic> json) => CashSettlement(
    id: '${json['id'] ?? ''}',
    amount: '${json['amount'] ?? '0'}',
    currency: json['currency'] as String? ?? 'JOD',
    status: json['status'] as String? ?? '',
    createdAt: json['created_at'] as String? ?? '',
    transferReference: json['transfer_reference'] as String?,
    note: json['note'] as String?,
    idempotentReplay: json['idempotent_replay'] as bool? ?? false,
  );

  final String id;
  final String amount;
  final String currency;
  final String status;
  final String createdAt;
  final String? transferReference;
  final String? note;
  final bool idempotentReplay;
}
