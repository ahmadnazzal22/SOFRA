import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/features/checkout/models/order_quote.dart';
import 'package:sofra_client/features/checkout/presentation/checkout_summary_card.dart';

Map<String, dynamic> sampleQuote() => {
  'branch_id': 'b1',
  'currency': 'JOD',
  'subtotal': '12.500',
  'delivery_fee': '1.250',
  'total': '10.500',
  'delivery_fee_source': 'policy',
  'is_test_order': true,
  'items': [
    {
      'item_id': 'i1',
      'item_name': 'مندي لحم',
      'quantity': 2,
      'unit_price': '7.500',
      'currency': 'JOD',
      'line_total': '15.000',
      'discount_amount': '2.500',
    },
  ],
  'promotion_discount': '2.500',
  'delivery_discount': '0.500',
  'loyalty_discount': '0.750',
  'discount_total': '3.750',
  'loyalty_points_redeemed': 75,
  'loyalty_points_balance': 900,
  'max_redeemable_points': 500,
  'delivery_breakdown': {
    'currency': 'JOD',
    'distance_m': 5200,
    'distance_km': '5.2',
    'distance_basis': 'straight_line',
    'base_fee': '0.750',
    'included_distance_m': 2000,
    'chargeable_distance_m': 3200,
    'per_km_fee': '0.250',
    'distance_charge': '0.800',
    'fuel_adjustment': '0.100',
    'zone_name': 'الزرقاء',
    'zone_multiplier': '1',
    'zone_adjustment': '0',
    'subtotal_before_clamp': '1.650',
    'min_fee': '1',
    'max_fee': null,
    'total_fee': '1.250',
    'free_delivery_applied': false,
    'clamped': true,
    'notes': ['minimum fee applied'],
  },
  'applied_promotions': [
    {
      'promotion_id': 'p1',
      'name': 'خصم الافتتاح',
      'code': 'OPEN10',
      'discount_amount': '2.500',
      'delivery_discount': '0.500',
    },
  ],
  'quote_fingerprint': 'fp',
};

void main() {
  test('parses server strings without recomputing money', () {
    final quote = OrderQuote.fromJson(sampleQuote());

    expect(quote.subtotal, '12.500');
    expect(quote.deliveryFee, '1.250');
    expect(quote.total, '10.500');
    expect(quote.hasDiscount, isTrue);
    expect(quote.deliveryBreakdown?.distanceKm, '5.2');
    expect(quote.deliveryBreakdown?.clamped, isTrue);
    expect(quote.deliveryBreakdown?.hasFuelAdjustment, isTrue);
    expect(quote.appliedPromotions.single.name, 'خصم الافتتاح');
    expect(quote.pointsBalance, 900);
    expect(quote.pointsRedeemed, 75);
  });

  test('accepts numeric decimals as well as strings', () {
    final json = sampleQuote()
      ..['delivery_fee'] = 1.25
      ..['total'] = 10.5;
    final quote = OrderQuote.fromJson(json);
    expect(quote.deliveryFee, '1.25');
    expect(quote.total, '10.5');
  });

  test('normalises coupon codes like the API', () {
    expect(
      normalizeCouponCodes([' open10 ', 'OPEN10', '', 'eid-25']),
      ['OPEN10', 'EID-25'],
    );
  });

  testWidgets('renders the Arabic summary with discounts and distance', (
    tester,
  ) async {
    final quote = OrderQuote.fromJson(sampleQuote());
    await tester.pumpWidget(
      MaterialApp(
        home: Directionality(
          textDirection: TextDirection.rtl,
          child: Scaffold(
            body: SingleChildScrollView(
              child: CheckoutSummaryCard(
                quote: quote,
                busy: false,
                onRequote: (_, _) async {},
              ),
            ),
          ),
        ),
      ),
    );

    expect(find.textContaining('خصم العروض'), findsOneWidget);
    expect(find.textContaining('مسافة التوصيل 5.2 كم'), findsOneWidget);
    expect(find.textContaining('\u206610.50\u2069 د.أ'), findsOneWidget);
    expect(find.textContaining('تعديل وقود'), findsOneWidget);
    expect(find.textContaining('استبدال نقاط الولاء'), findsOneWidget);
  });
}
