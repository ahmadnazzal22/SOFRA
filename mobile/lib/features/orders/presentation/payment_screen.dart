import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../data/ordering_repository.dart';
import '../models/order_models.dart';
import 'checkout_screen.dart';
import 'ordering_error_text.dart';

class PaymentScreen extends StatefulWidget {
  const PaymentScreen({super.key, required this.args});

  final PaymentArgs args;

  @override
  State<PaymentScreen> createState() => _PaymentScreenState();
}

class _PaymentScreenState extends State<PaymentScreen> {
  late PaymentAttempt _attempt = widget.args.attempt;
  bool _checking = false;
  String? _error;

  Future<void> _copyLink() async {
    final url = _attempt.checkoutUrl;
    if (url == null) return;
    await Clipboard.setData(ClipboardData(text: url));
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(AppLocalizations.of(context).paymentLinkCopied)),
    );
  }

  Future<void> _check() async {
    if (_checking) return;
    setState(() {
      _checking = true;
      _error = null;
    });
    try {
      final repository = context.read<OrderingRepository>();
      final latest = await repository.refreshPayment(widget.args.order.id);
      if (!mounted) return;
      if (latest != null) {
        setState(() {
          _attempt = latest;
          _checking = false;
        });
      } else {
        setState(() => _checking = false);
      }
      if (latest?.isPaid ?? false) {
        final order = await repository.getOrder(widget.args.order.id);
        if (!mounted) return;
        context.pushReplacement('/order-result', extra: order);
      }
    } on Object catch (error) {
      if (!mounted) return;
      setState(() {
        _checking = false;
        _error = error is OrderingException
            ? _paymentError(error)
            : AppLocalizations.of(context).paymentCheckFailed;
      });
    }
  }

  String _paymentError(OrderingException error) {
    final l10n = AppLocalizations.of(context);
    return error.failure == OrderingFailure.paymentUnavailable
        ? l10n.orderErrorGeneric
        : orderingErrorText(l10n, error);
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    final paid = _attempt.isPaid;
    return Scaffold(
      appBar: AppBar(title: Text(l10n.paymentTitle)),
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
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 640),
              child: ListView(
                padding: const EdgeInsets.fromLTRB(22, 26, 22, 30),
                children: [
                  Icon(
                    paid ? Icons.check_circle_rounded : Icons.lock_person_outlined,
                    size: 62,
                    color: paid ? SofraColors.success : SofraColors.ochre,
                  ),
                  const SizedBox(height: 14),
                  Text(
                    paid ? l10n.paymentPaid : l10n.paymentPending,
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.headlineSmall,
                  ),
                  const SizedBox(height: 8),
                  Text(
                    l10n.paymentSubtitle,
                    textAlign: TextAlign.center,
                    style: const TextStyle(color: SofraColors.muted, height: 1.5),
                  ),
                  const SizedBox(height: 22),
                  Container(
                    padding: const EdgeInsets.all(18),
                    decoration: SofraDecorations.warmCard,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        _Row(
                          label: l10n.totalLabel,
                          value: formatMoney(
                            _attempt.amount,
                            _attempt.currency,
                          ),
                        ),
                        const SizedBox(height: 8),
                        _Row(
                          label: l10n.paymentMethod,
                          value: paymentStatusText(l10n, _attempt.status),
                        ),
                        if (_attempt.failureReason != null) ...[
                          const SizedBox(height: 8),
                          Text(
                            _attempt.failureReason!,
                            style: const TextStyle(color: SofraColors.danger),
                          ),
                        ],
                      ],
                    ),
                  ),
                  if (_attempt.checkoutUrl != null && !paid) ...[
                    const SizedBox(height: 18),
                    const Text(
                      'PayTabs',
                      style: TextStyle(fontWeight: FontWeight.w800),
                    ),
                    const SizedBox(height: 6),
                    SelectableText(
                      _attempt.checkoutUrl!,
                      style: const TextStyle(fontSize: 12),
                    ),
                    const SizedBox(height: 8),
                    OutlinedButton.icon(
                      onPressed: _copyLink,
                      icon: const Icon(Icons.copy_rounded),
                      label: Text(l10n.openPaymentPage),
                    ),
                  ],
                  if (_error != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 14),
                      child: Text(
                        _error!,
                        textAlign: TextAlign.center,
                        style: const TextStyle(color: SofraColors.danger),
                      ),
                    ),
                  const SizedBox(height: 22),
                  FilledButton(
                    onPressed: _checking || paid ? null : _check,
                    style: FilledButton.styleFrom(
                      minimumSize: const Size.fromHeight(52),
                    ),
                    child: _checking
                        ? const SizedBox(
                            width: 20,
                            height: 20,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: Colors.white,
                            ),
                          )
                        : Text(l10n.checkPayment),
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
      children: [
        Expanded(child: Text(label)),
        Text(value, style: const TextStyle(fontWeight: FontWeight.w700)),
      ],
    );
  }
}
