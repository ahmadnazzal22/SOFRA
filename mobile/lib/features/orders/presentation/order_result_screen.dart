import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../../chat/data/draft_store.dart';
import '../models/order_models.dart';
import 'ordering_error_text.dart';

class OrderResultScreen extends StatefulWidget {
  const OrderResultScreen({super.key, required this.order});

  final CustomerOrder order;

  @override
  State<OrderResultScreen> createState() => _OrderResultScreenState();
}

class _OrderResultScreenState extends State<OrderResultScreen> {
  @override
  void initState() {
    super.initState();
    // The cart is now an order; clear the durable draft so it cannot be
    // submitted twice or reappear on the next launch.
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      try {
        await context.read<DraftStore>().clear();
      } catch (_) {
        // The order already exists; a failed local cleanup is not fatal.
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    final order = widget.order;
    return Scaffold(
      body: Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [SofraColors.cream, SofraColors.surface],
          ),
        ),
        child: SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 560),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Icon(
                      Icons.check_circle_rounded,
                      size: 78,
                      color: SofraColors.success,
                    ),
                    const SizedBox(height: 18),
                    Text(
                      l10n.orderPlacedTitle,
                      textAlign: TextAlign.center,
                      style: Theme.of(context).textTheme.displaySmall,
                    ),
                    const SizedBox(height: 8),
                    Text(
                      l10n.orderPlacedBody,
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                        color: SofraColors.muted,
                        height: 1.5,
                      ),
                    ),
                    const SizedBox(height: 24),
                    Container(
                      padding: const EdgeInsets.all(18),
                      decoration: SofraDecorations.warmCard,
                      child: Column(
                        children: [
                          _Row(
                            label: l10n.orderStatusLabel,
                            value: orderStatusText(l10n, order.status),
                          ),
                          const SizedBox(height: 9),
                          _Row(
                            label: l10n.paymentMethod,
                            value: order.paymentMethod == 'cash_on_delivery'
                                ? l10n.cashOnDelivery
                                : l10n.cardPayment,
                          ),
                          const SizedBox(height: 9),
                          _Row(
                            label: l10n.paymentStatusUnpaid,
                            value: paymentStatusText(
                              l10n,
                              order.paymentStatus,
                            ),
                          ),
                          const SizedBox(height: 9),
                          _Row(
                            label: l10n.totalLabel,
                            value: formatMoney(order.total, order.currency),
                          ),
                          const SizedBox(height: 9),
                          _Row(
                            label: l10n.deliveryAddress,
                            value: order.deliveryAddress,
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 24),
                    FilledButton.icon(
                      onPressed: () => context.pushReplacement(
                        '/orders/track',
                        extra: order,
                      ),
                      style: FilledButton.styleFrom(
                        minimumSize: const Size.fromHeight(52),
                      ),
                      icon: const Icon(Icons.local_shipping_outlined),
                      label: Text(l10n.trackOrder),
                    ),
                    const SizedBox(height: 8),
                    TextButton(
                      onPressed: () => context.go('/orders'),
                      child: Text(l10n.backToOrders),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _Row extends StatelessWidget {
  const _Row({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 118,
          child: Text(
            label,
            style: const TextStyle(color: SofraColors.muted),
          ),
        ),
        Expanded(
          child: Text(
            value,
            textAlign: TextAlign.end,
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
        ),
      ],
    );
  }
}
