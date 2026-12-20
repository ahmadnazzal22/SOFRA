/// Server-quoted order totals, delivery breakdown, promotions and loyalty.
///
/// The server is the only authority for money: every amount below is parsed from
/// the quote response and never recalculated on the client.
library;

String _decimalText(Object? value) {
  if (value == null) return '0';
  if (value is String) return value;
  if (value is num) return value.toString();
  throw FormatException('Unsupported decimal value: $value');
}

double _asDouble(Object? value) => double.tryParse(_decimalText(value)) ?? 0;

class QuoteLine {
  const QuoteLine({
    required this.itemId,
    required this.name,
    required this.quantity,
    required this.lineTotal,
    required this.discountAmount,
    required this.currency,
  });

  factory QuoteLine.fromJson(Map<String, dynamic> json) {
    return QuoteLine(
      itemId: json['item_id'] as String,
      name: json['item_name'] as String,
      quantity: (json['quantity'] as num).toInt(),
      lineTotal: _decimalText(json['line_total']),
      discountAmount: _decimalText(json['discount_amount']),
      currency: json['currency'] as String? ?? 'JOD',
    );
  }

  final String itemId;
  final String name;
  final int quantity;
  final String lineTotal;
  final String discountAmount;
  final String currency;

  double get payable => _asDouble(lineTotal) - _asDouble(discountAmount);
}

class AppliedPromotion {
  const AppliedPromotion({
    required this.promotionId,
    required this.name,
    this.code,
    required this.discountAmount,
    required this.deliveryDiscount,
  });

  factory AppliedPromotion.fromJson(Map<String, dynamic> json) {
    return AppliedPromotion(
      promotionId: json['promotion_id'] as String,
      name: json['name'] as String,
      code: json['code'] as String?,
      discountAmount: _decimalText(json['discount_amount']),
      deliveryDiscount: _decimalText(json['delivery_discount']),
    );
  }

  final String promotionId;
  final String name;
  final String? code;
  final String discountAmount;
  final String deliveryDiscount;
}

class DeliveryBreakdown {
  const DeliveryBreakdown({
    required this.distanceKm,
    required this.baseFee,
    required this.distanceCharge,
    required this.fuelAdjustment,
    required this.zoneAdjustment,
    this.zoneName,
    required this.totalFee,
    required this.freeDeliveryApplied,
    required this.clamped,
    required this.minFee,
    this.notes = const [],
  });

  factory DeliveryBreakdown.fromJson(Map<String, dynamic> json) {
    return DeliveryBreakdown(
      distanceKm: _decimalText(json['distance_km']),
      baseFee: _decimalText(json['base_fee']),
      distanceCharge: _decimalText(json['distance_charge']),
      fuelAdjustment: _decimalText(json['fuel_adjustment']),
      zoneAdjustment: _decimalText(json['zone_adjustment']),
      zoneName: json['zone_name'] as String?,
      totalFee: _decimalText(json['total_fee']),
      freeDeliveryApplied: json['free_delivery_applied'] as bool? ?? false,
      clamped: json['clamped'] as bool? ?? false,
      minFee: _decimalText(json['min_fee']),
      notes: (json['notes'] as List<dynamic>? ?? const [])
          .map((note) => note.toString())
          .toList(growable: false),
    );
  }

  final String distanceKm;
  final String baseFee;
  final String distanceCharge;
  final String fuelAdjustment;
  final String zoneAdjustment;
  final String? zoneName;
  final String totalFee;
  final bool freeDeliveryApplied;
  final bool clamped;
  final String minFee;
  final List<String> notes;

  bool get hasFuelAdjustment => _asDouble(fuelAdjustment) > 0;
  bool get hasZoneAdjustment => _asDouble(zoneAdjustment) != 0;
}

class OrderQuote {
  const OrderQuote({
    required this.branchId,
    required this.currency,
    required this.subtotal,
    required this.deliveryFee,
    required this.total,
    required this.lines,
    this.promotionDiscount = '0',
    this.deliveryDiscount = '0',
    this.loyaltyDiscount = '0',
    this.discountTotal = '0',
    this.pointsRedeemed = 0,
    this.pointsBalance,
    this.maxRedeemablePoints,
    this.deliveryBreakdown,
    this.appliedPromotions = const [],
    this.quoteFingerprint,
    this.expiresAt,
    this.isTestOrder = false,
  });

  factory OrderQuote.fromJson(Map<String, dynamic> json) {
    return OrderQuote(
      branchId: json['branch_id'] as String,
      currency: json['currency'] as String? ?? 'JOD',
      subtotal: _decimalText(json['subtotal']),
      deliveryFee: _decimalText(json['delivery_fee']),
      total: _decimalText(json['total']),
      lines: (json['items'] as List<dynamic>? ?? const [])
          .map((item) => QuoteLine.fromJson(item as Map<String, dynamic>))
          .toList(growable: false),
      promotionDiscount: _decimalText(json['promotion_discount']),
      deliveryDiscount: _decimalText(json['delivery_discount']),
      loyaltyDiscount: _decimalText(json['loyalty_discount']),
      discountTotal: _decimalText(json['discount_total']),
      pointsRedeemed: (json['loyalty_points_redeemed'] as num?)?.toInt() ?? 0,
      pointsBalance: (json['loyalty_points_balance'] as num?)?.toInt(),
      maxRedeemablePoints: (json['max_redeemable_points'] as num?)?.toInt(),
      deliveryBreakdown: json['delivery_breakdown'] == null
          ? null
          : DeliveryBreakdown.fromJson(
              json['delivery_breakdown'] as Map<String, dynamic>,
            ),
      appliedPromotions: (json['applied_promotions'] as List<dynamic>? ?? const [])
          .map((promo) => AppliedPromotion.fromJson(promo as Map<String, dynamic>))
          .toList(growable: false),
      quoteFingerprint: json['quote_fingerprint'] as String?,
      expiresAt: json['expires_at'] as String?,
      isTestOrder: json['is_test_order'] as bool? ?? false,
    );
  }

  final String branchId;
  final String currency;
  final String subtotal;
  final String deliveryFee;
  final String total;
  final List<QuoteLine> lines;
  final String promotionDiscount;
  final String deliveryDiscount;
  final String loyaltyDiscount;
  final String discountTotal;
  final int pointsRedeemed;
  final int? pointsBalance;
  final int? maxRedeemablePoints;
  final DeliveryBreakdown? deliveryBreakdown;
  final List<AppliedPromotion> appliedPromotions;
  final String? quoteFingerprint;
  final String? expiresAt;
  final bool isTestOrder;

  bool get hasDiscount => _asDouble(discountTotal) > 0;
  bool get freeDelivery => deliveryBreakdown?.freeDeliveryApplied ?? false;
}

/// A quote without an `expires_at` cannot be proven stale by the client; the
/// backend still validates the fingerprint and expected total on create.
bool isQuoteExpired(OrderQuote quote, {DateTime? now}) {
  final raw = quote.expiresAt;
  if (raw == null || raw.isEmpty) return false;
  final expires = DateTime.tryParse(raw);
  if (expires == null) return false;
  final current = (now ?? DateTime.now()).toUtc();
  return !current.isBefore(expires.toUtc());
}

/// Coupon codes are normalised the same way the API normalises them.
List<String> normalizeCouponCodes(Iterable<String> codes) {
  final normalized = <String>[];
  for (final code in codes) {
    final cleaned = code.trim().toUpperCase();
    if (cleaned.isEmpty || normalized.contains(cleaned)) continue;
    normalized.add(cleaned);
  }
  return normalized;
}
