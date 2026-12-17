import 'package:flutter/material.dart';

import '../../../core/bidi.dart';
import '../models/order_quote.dart';

/// Arabic, RTL-first summary of a server quote.
///
/// Shows every applied discount, the distance-based delivery breakdown and the
/// loyalty points the customer may redeem. All values come from the quote.
class CheckoutSummaryCard extends StatefulWidget {
  const CheckoutSummaryCard({
    super.key,
    required this.quote,
    required this.onRequote,
    this.busy = false,
    this.error,
  });

  final OrderQuote quote;
  final Future<void> Function(List<String> couponCodes, int points) onRequote;
  final bool busy;
  final String? error;

  @override
  State<CheckoutSummaryCard> createState() => _CheckoutSummaryCardState();
}

class _CheckoutSummaryCardState extends State<CheckoutSummaryCard> {
  final _couponController = TextEditingController();
  int _points = 0;

  @override
  void dispose() {
    _couponController.dispose();
    super.dispose();
  }

  static double _num(String value) => double.tryParse(value) ?? 0;

  String _money(String value) => amountText(value);

  @override
  Widget build(BuildContext context) {
    final quote = widget.quote;
    final breakdown = quote.deliveryBreakdown;
    final maxPoints = quote.maxRedeemablePoints ?? 0;
    final theme = Theme.of(context);

    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(22),
        side: BorderSide(color: theme.colorScheme.outlineVariant),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('ملخّص الطلب', style: theme.textTheme.titleMedium),
            const SizedBox(height: 12),
            for (final line in quote.lines)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 3),
                child: Row(
                  children: [
                    Expanded(child: Text('${line.quantity}× ${line.name}')),
                    if (_num(line.discountAmount) > 0) ...[
                      Text(
                        line.lineTotal,
                        style: theme.textTheme.bodySmall?.copyWith(
                          decoration: TextDecoration.lineThrough,
                        ),
                      ),
                      const SizedBox(width: 6),
                    ],
                    Text(_money(line.payable.toStringAsFixed(3))),
                  ],
                ),
              ),
            const Divider(height: 24),
            _TotalRow(label: 'المجموع الفرعي', value: _money(quote.subtotal)),
            if (_num(quote.promotionDiscount) > 0)
              _TotalRow(
                label: 'خصم العروض',
                value: '-${_money(quote.promotionDiscount)}',
                highlight: true,
              ),
            _TotalRow(
              label: 'رسوم التوصيل',
              value: _money(quote.deliveryFee),
              strikethrough: _num(quote.deliveryDiscount) > 0,
            ),
            if (_num(quote.deliveryDiscount) > 0)
              _TotalRow(
                label: 'خصم التوصيل',
                value: '-${_money(quote.deliveryDiscount)}',
                highlight: true,
              ),
            if (_num(quote.loyaltyDiscount) > 0)
              _TotalRow(
                label: 'نقاط الولاء (${quote.pointsRedeemed})',
                value: '-${_money(quote.loyaltyDiscount)}',
                highlight: true,
              ),
            if (breakdown != null) ...[
              const SizedBox(height: 6),
              Text(
                'مسافة التوصيل ${breakdown.distanceKm} كم'
                '${breakdown.zoneName != null ? ' · منطقة ${breakdown.zoneName}' : ''}',
                style: theme.textTheme.bodySmall,
              ),
              if (breakdown.freeDeliveryApplied)
                Text(
                  'توصيل مجاني مؤهّل لهذا الطلب',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.primary,
                  ),
                ),
              if (breakdown.hasFuelAdjustment)
                Text(
                  'يشمل تعديل وقود ${_money(breakdown.fuelAdjustment)}',
                  style: theme.textTheme.bodySmall,
                ),
              if (breakdown.clamped)
                Text(
                  'طُبّق الحد الأدنى لرسوم التوصيل ${_money(breakdown.minFee)}',
                  style: theme.textTheme.bodySmall,
                ),
            ],
            if (quote.appliedPromotions.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(
                'العروض المطبّقة: '
                '${quote.appliedPromotions.map((promo) => promo.name).join(' · ')}',
                style: theme.textTheme.bodySmall,
              ),
            ],
            const Divider(height: 24),
            _TotalRow(
              label: 'الإجمالي',
              value: _money(quote.total),
              emphasis: true,
            ),
            if (quote.isTestOrder) ...[
              const SizedBox(height: 8),
              Text(
                'طلب تجريبي على بيانات اختبار — بلا دفع حقيقي.',
                style: theme.textTheme.bodySmall,
              ),
            ],
            const SizedBox(height: 16),
            TextField(
              controller: _couponController,
              textCapitalization: TextCapitalization.characters,
              textDirection: TextDirection.ltr,
              decoration: const InputDecoration(
                labelText: 'كود الخصم (اختياري)',
                isDense: true,
              ),
            ),
            if (maxPoints > 0) ...[
              const SizedBox(height: 8),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: _points > 0,
                title: Text(
                  'استبدال نقاط الولاء (حتى $maxPoints نقطة)',
                ),
                subtitle: Text(
                  'رصيدك ${quote.pointsBalance ?? 0} نقطة',
                ),
                onChanged: widget.busy
                    ? null
                    : (value) =>
                          setState(() => _points = value ? maxPoints : 0),
              ),
            ],
            if (widget.error != null) ...[
              const SizedBox(height: 8),
              Text(
                widget.error!,
                style: TextStyle(color: theme.colorScheme.error),
              ),
            ],
            const SizedBox(height: 12),
            FilledButton(
              onPressed: widget.busy
                  ? null
                  : () => widget.onRequote(
                      normalizeCouponCodes([_couponController.text]),
                      _points,
                    ),
              child: widget.busy
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Text('إعادة حساب الإجمالي'),
            ),
          ],
        ),
      ),
    );
  }
}

class _TotalRow extends StatelessWidget {
  const _TotalRow({
    required this.label,
    required this.value,
    this.emphasis = false,
    this.highlight = false,
    this.strikethrough = false,
  });

  final String label;
  final String value;
  final bool emphasis;
  final bool highlight;
  final bool strikethrough;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final style = emphasis
        ? theme.textTheme.titleMedium
        : theme.textTheme.bodyMedium;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        children: [
          Expanded(child: Text(label, style: style)),
          Text(
            value,
            style: style?.copyWith(
              fontWeight: emphasis ? FontWeight.w700 : null,
              color: highlight ? theme.colorScheme.primary : null,
              decoration: strikethrough ? TextDecoration.lineThrough : null,
            ),
          ),
        ],
      ),
    );
  }
}
