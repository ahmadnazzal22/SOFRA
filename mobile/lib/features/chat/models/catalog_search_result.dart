/// Public catalog row as returned by `GET /catalog/search`.
///
/// Availability (the item's own flag) and orderability (item availability plus
/// the branch's open/accepting-orders state) are deliberately separate: a good
/// item in a closed branch is visible but must never be added to an order.
class CatalogSearchResult {
  const CatalogSearchResult({
    required this.brandId,
    required this.brandName,
    required this.branchId,
    required this.branchName,
    required this.address,
    required this.timezoneName,
    required this.menuName,
    required this.categoryName,
    required this.itemId,
    required this.itemName,
    required this.description,
    required this.imageUrl,
    required this.price,
    required this.currency,
    required this.isAvailable,
    required this.distanceMeters,
    this.isOrderable,
    this.branchServiceStatus = 'open',
    this.deliveryAvailable,
    this.isTestData = false,
    this.branchCity,
    this.branchDistrict,
  });

  final String brandId;
  final String brandName;
  final String branchId;
  final String branchName;
  final String? address;
  final String timezoneName;
  final String menuName;
  final String categoryName;
  final String itemId;
  final String itemName;
  final String? description;
  final String? imageUrl;
  final double price;
  final String currency;
  final bool isAvailable;
  final double? distanceMeters;

  /// Server-computed eligibility. Older responses without this field fall back
  /// to item availability, so they never block a previously orderable item.
  final bool? isOrderable;
  final String branchServiceStatus;
  final bool? deliveryAvailable;
  final bool isTestData;
  final String? branchCity;
  final String? branchDistrict;

  bool get canAdd => isAvailable && (isOrderable ?? true);

  String get unavailableReason {
    if (!isAvailable) return 'هذا الصنف غير متاح حالياً.';
    if (isOrderable == false) return 'الفرع مغلق أو لا يقبل الطلبات حالياً.';
    return '';
  }

  String get formattedPrice {
    final amount = price.toStringAsFixed(3);
    return currency == 'JOD' ? '$amount د.أ' : '$amount $currency';
  }

  factory CatalogSearchResult.fromJson(Map<String, dynamic> json) {
    String requiredString(String key) {
      final value = json[key];
      if (value is! String || value.isEmpty) {
        throw FormatException('Missing catalog field: $key');
      }
      return value;
    }

    String? optionalString(String key) {
      final value = json[key];
      if (value == null) return null;
      if (value is! String) {
        throw FormatException('Invalid catalog field: $key');
      }
      return value;
    }

    // The backend may send a decimal string or a number. Zero and nonpositive
    // prices are real (test/scraped) rows and must not drop the whole result
    // set: keep them visible and let the server reject an unorderable item.
    final rawPrice = json['price'];
    final price = rawPrice is num
        ? rawPrice.toDouble()
        : rawPrice is String
            ? double.tryParse(rawPrice)
            : null;
    final parsedPrice = price == null || !price.isFinite ? 0.0 : price;

    final availability = json['is_available'];
    if (availability is! bool) {
      throw const FormatException('Invalid catalog availability.');
    }

    final rawDistance = json['distance_m'];
    final distanceMeters = rawDistance == null
        ? null
        : rawDistance is num
            ? rawDistance.toDouble()
            : rawDistance is String
                ? double.tryParse(rawDistance)
                : null;
    if (rawDistance != null && distanceMeters == null) {
      throw const FormatException('Invalid catalog distance.');
    }

    final serviceStatus = optionalString('branch_service_status') ?? 'open';
    final explicitOrderable = json['is_orderable'];
    final bool isOrderable = explicitOrderable is bool
        ? explicitOrderable
        : availability && serviceStatus == 'open';

    return CatalogSearchResult(
      brandId: requiredString('brand_id'),
      brandName: requiredString('brand_name'),
      branchId: requiredString('branch_id'),
      branchName: requiredString('branch_name'),
      address: optionalString('address'),
      timezoneName: requiredString('timezone_name'),
      menuName: requiredString('menu_name'),
      categoryName: requiredString('category_name'),
      itemId: requiredString('item_id'),
      itemName: requiredString('item_name'),
      description: optionalString('description'),
      imageUrl: optionalString('image_url'),
      price: parsedPrice,
      currency: requiredString('currency'),
      isAvailable: availability,
      isOrderable: isOrderable,
      branchServiceStatus: serviceStatus,
      deliveryAvailable: json['delivery_available'] as bool?,
      isTestData: json['is_test_data'] as bool? ?? false,
      branchCity: optionalString('branch_city'),
      branchDistrict: optionalString('branch_district'),
      distanceMeters: distanceMeters,
    );
  }
}

/// Server-authoritative branch state from `GET /branches/{id}/status`.
class BranchServiceStatus {
  const BranchServiceStatus({
    required this.branchId,
    required this.isOpen,
    required this.isTemporarilyClosed,
    required this.acceptsOrders,
    required this.source,
    required this.checkedAt,
    this.reason,
  });

  factory BranchServiceStatus.fromJson(Map<String, dynamic> json) {
    final branchId = json['branch_id'];
    if (branchId is! String) {
      throw const FormatException('Invalid branch status response.');
    }
    return BranchServiceStatus(
      branchId: branchId,
      isOpen: json['is_open'] as bool? ?? false,
      isTemporarilyClosed: json['is_temporarily_closed'] as bool? ?? false,
      acceptsOrders: json['accepts_orders'] as bool? ?? false,
      source: json['source'] as String? ?? 'unknown',
      checkedAt: json['checked_at'] as String? ?? '',
      reason: json['reason'] as String?,
    );
  }

  final String branchId;
  final bool isOpen;
  final bool isTemporarilyClosed;
  final bool acceptsOrders;
  final String source;
  final String checkedAt;
  final String? reason;

  bool get canAcceptOrders => isOpen && acceptsOrders && !isTemporarilyClosed;
}
