import 'package:http/http.dart' as http;

import '../../../core/api_client.dart';
import '../models/order_quote.dart';

/// Read-only checkout client for the server-authoritative pricing endpoints.
///
/// The repository never computes fees, discounts or loyalty values; it only
/// forwards the cart and the customer's coupon/points choices, then parses the
/// server quote. Authentication is provided by [ApiClient] through a token
/// provider (the quote endpoint requires an authenticated customer).
class CheckoutRepository {
  CheckoutRepository({
    required String baseUrl,
    http.Client? client,
    TokenProvider? token,
  }) : _api = ApiClient(baseUrl: baseUrl, client: client, tokenProvider: token);

  final ApiClient _api;

  Future<OrderQuote> quote({
    required String branchId,
    required List<({String itemId, int quantity})> items,
    required String deliveryAddress,
    required double latitude,
    required double longitude,
    Iterable<String> couponCodes = const [],
    int loyaltyPoints = 0,
  }) async {
    try {
      final json = await _api.postJson(
        '/orders/quote',
        body: {
          'branch_id': branchId,
          'items': [
            for (final item in items)
              {'item_id': item.itemId, 'quantity': item.quantity},
          ],
          'delivery_address': deliveryAddress,
          'latitude': latitude,
          'longitude': longitude,
          'coupon_codes': normalizeCouponCodes(couponCodes),
          'loyalty_points': loyaltyPoints,
        },
      );
      return OrderQuote.fromJson(json);
    } on ApiException catch (error) {
      throw CheckoutException(_message(error));
    } on FormatException {
      throw CheckoutException('تعذّر قراءة رد الخادم. حاول مرة أخرى.');
    }
  }

  Future<LoyaltyAccount> loyaltyAccount() async {
    try {
      return LoyaltyAccount.fromJson(await _api.getJson('/loyalty/account'));
    } on ApiException catch (error) {
      throw CheckoutException(_message(error));
    } on FormatException {
      throw CheckoutException('تعذّر قراءة رصيد الولاء. حاول مرة أخرى.');
    }
  }

  void close() => _api.close();

  String _message(ApiException error) {
    if (error.detail != null && error.detail!.isNotEmpty) return error.detail!;
    return switch (error.failure) {
      ApiFailure.connection =>
        'تعذّر الاتصال بالخدمة. تحقق من اتصالك وحاول مجدداً.',
      ApiFailure.timeout => 'استغرق حساب الإجمالي وقتاً أطول من المتوقع.',
      ApiFailure.unauthorized => 'انتهت الجلسة. سجّل الدخول من جديد.',
      ApiFailure.malformedResponse => 'تعذّر قراءة رد الخادم. حاول مرة أخرى.',
      ApiFailure.http =>
        'تعذّر حساب الإجمالي (${error.statusCode ?? 'غير معروف'}).',
    };
  }
}

class CheckoutException implements Exception {
  CheckoutException(this.message);

  final String message;

  @override
  String toString() => message;
}

class LoyaltyAccount {
  const LoyaltyAccount({
    required this.pointsBalance,
    required this.lifetimePoints,
    required this.minRedeemPoints,
    required this.maxRedeemPercent,
    this.tierName,
    this.nextTierName,
    this.pointsToNextTier,
  });

  factory LoyaltyAccount.fromJson(Map<String, dynamic> json) {
    String? tierName(Object? tier) {
      if (tier is Map<String, dynamic>) return tier['name'] as String?;
      return null;
    }

    return LoyaltyAccount(
      pointsBalance: (json['points_balance'] as num?)?.toInt() ?? 0,
      lifetimePoints: (json['lifetime_points'] as num?)?.toInt() ?? 0,
      minRedeemPoints: (json['min_redeem_points'] as num?)?.toInt() ?? 0,
      maxRedeemPercent: json['max_redeem_percent']?.toString() ?? '0',
      tierName: tierName(json['tier']),
      nextTierName: tierName(json['next_tier']),
      pointsToNextTier: (json['points_to_next_tier'] as num?)?.toInt(),
    );
  }

  final int pointsBalance;
  final int lifetimePoints;
  final int minRedeemPoints;
  final String maxRedeemPercent;
  final String? tierName;
  final String? nextTierName;
  final int? pointsToNextTier;
}
