import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../../auth/data/auth_session.dart';
import '../../chat/models/chat_entry.dart';
import '../../chat/data/assistant_repository.dart';
import '../../location/data/location_service.dart';
import '../data/ordering_repository.dart';
import '../models/order_models.dart';
import 'ordering_error_text.dart';

class PaymentArgs {
  const PaymentArgs({required this.order, required this.attempt});

  final CustomerOrder order;
  final PaymentAttempt attempt;
}

class CheckoutArgs {
  const CheckoutArgs({
    required this.lines,
    this.useAssistantConfirmation = false,
    this.conversationId,
  });

  final List<DraftOrderLine> lines;
  final bool useAssistantConfirmation;
  final String? conversationId;
}

class CheckoutScreen extends StatefulWidget {
  const CheckoutScreen({
    super.key,
    required this.lines,
    this.locationService,
    this.useAssistantConfirmation = false,
    this.conversationId,
  });

  final List<DraftOrderLine> lines;
  final LocationService? locationService;
  final bool useAssistantConfirmation;
  final String? conversationId;

  @override
  State<CheckoutScreen> createState() => _CheckoutScreenState();
}

class _CheckoutScreenState extends State<CheckoutScreen> {
  final _address = TextEditingController();
  final _note = TextEditingController();
  final _phone = TextEditingController();
  late final LocationService _locationService;
  late final String _idempotencyKey;
  String _paymentMethod = 'cash_on_delivery';
  DevicePosition? _position;
  OrderQuote? _quote;
  AssistantOrderQuote? _assistantQuote;
  bool _locating = true;
  bool _quoting = false;
  bool _submitting = false;
  String? _locationError;
  String? _quoteError;
  String? _submitError;

  List<CheckoutLine> get _checkoutLines => [
        for (final line in widget.lines)
          CheckoutLine(
            itemId: line.item.itemId,
            name: line.item.displayName,
            unitPrice: line.item.price.toStringAsFixed(3),
            currency: line.item.currency,
            quantity: line.quantity,
          ),
      ];

  String get _branchId => widget.lines.first.item.branchId;

  @override
  void initState() {
    super.initState();
    _locationService = widget.locationService ?? const GeolocatorLocationService();
    _idempotencyKey = newIdempotencyKey('checkout');
    final user = context.read<AuthSession>().user;
    _phone.text = user?.phoneE164 ?? '';
    WidgetsBinding.instance.addPostFrameCallback((_) => _locate());
  }

  @override
  void dispose() {
    _address.dispose();
    _note.dispose();
    _phone.dispose();
    super.dispose();
  }

  Future<void> _locate() async {
    setState(() {
      _locating = true;
      _locationError = null;
      _quoteError = null;
    });
    try {
      final permission = await _locationService.ensurePermission();
      if (permission != LocationPermissionState.granted) {
        throw const LocationServiceException(
          LocationServiceFailure.unavailable,
        );
      }
      final position = await _locationService.currentPosition();
      if (!mounted) return;
      setState(() {
        _position = position;
        _locating = false;
      });
      await _loadQuote();
    } on LocationServiceException {
      if (!mounted) return;
      setState(() {
        _locating = false;
        _locationError = AppLocalizations.of(context).locationRequired;
      });
    }
  }

  Future<void> _loadQuote() async {
    final position = _position;
    if (position == null) return;
    setState(() {
      _quoting = true;
      _quoteError = null;
    });
    try {
      final request = _request(position);
      final orderingRepository = context.read<OrderingRepository>();
      final AssistantOrderQuote? assistantQuote = widget.useAssistantConfirmation
          ? await context.read<AssistantRepository>().quote(
                request,
                conversationId: widget.conversationId,
              )
          : null;
      final quote = assistantQuote?.quote ??
          await orderingRepository.quote(request);
      if (!mounted) return;
      setState(() {
        _quote = quote;
        _assistantQuote = assistantQuote;
        _quoting = false;
      });
    } on Object catch (error) {
      if (!mounted) return;
      setState(() {
        _quoting = false;
        _quoteError = orderingErrorText(AppLocalizations.of(context), error);
      });
    }
  }

  CheckoutRequest _request(DevicePosition position) => CheckoutRequest(
        branchId: _branchId,
        lines: _checkoutLines,
        address: _address.text.trim().isEmpty
            ? 'عنوان التوصيل الحالي'
            : _address.text.trim(),
        latitude: position.latitude,
        longitude: position.longitude,
        paymentMethod: _paymentMethod,
        phone: _phone.text.trim(),
        note: _note.text.trim(),
      );

  void _selectPayment(String value) {
    if (_paymentMethod == value) return;
    setState(() => _paymentMethod = value);
    _loadQuote();
  }

  Future<void> _submit() async {
    final position = _position;
    if (position == null || _quote == null || _submitting) return;
    if (_address.text.trim().isEmpty) {
      setState(() => _submitError = AppLocalizations.of(context).deliveryAddress);
      return;
    }
    setState(() {
      _submitting = true;
      _submitError = null;
    });
    final repository = context.read<OrderingRepository>();
    try {
      final request = _request(position);
      final assistantQuote = _assistantQuote;
      final order = widget.useAssistantConfirmation
          ? await context.read<AssistantRepository>().confirm(
                request,
                confirmationToken: assistantQuote!.confirmationToken,
                idempotencyKey: _idempotencyKey,
              )
          : await repository.createOrder(
                request,
                idempotencyKey: _idempotencyKey,
                expectedTotal: _quote!.total,
              );
      if (_paymentMethod == 'card') {
        final attempt = await repository.startPayment(
          order.id,
          idempotencyKey: newIdempotencyKey('payment'),
        );
        if (!mounted) return;
        context.pushReplacement(
          '/payment',
          extra: PaymentArgs(order: order, attempt: attempt),
        );
        return;
      }
      if (!mounted) return;
      context.pushReplacement('/order-result', extra: order);
    } on Object catch (error) {
      if (!mounted) return;
      setState(() {
        _submitting = false;
        _submitError = orderingErrorText(AppLocalizations.of(context), error);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    final lines = _checkoutLines;
    final localTotal = lines.fold<double>(
      0,
      (sum, line) => sum + double.parse(line.unitPrice) * line.quantity,
    );

    return Scaffold(
      appBar: AppBar(title: Text(l10n.checkoutTitle)),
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
              constraints: const BoxConstraints(maxWidth: 720),
              child: ListView(
                padding: const EdgeInsets.fromLTRB(20, 18, 20, 28),
                children: [
                  Text(
                    widget.lines.first.item.branchName,
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                  const SizedBox(height: 4),
                  Text(
                    l10n.checkoutSubtitle,
                    style: const TextStyle(color: SofraColors.muted),
                  ),
                  const SizedBox(height: 18),
                  Container(
                    padding: const EdgeInsets.all(16),
                    decoration: SofraDecorations.warmCard,
                    child: Column(
                      children: [
                        for (final line in lines)
                          Padding(
                            padding: const EdgeInsets.symmetric(vertical: 5),
                            child: Row(
                              children: [
                                Text('${line.quantity} × '),
                                Expanded(child: Text(line.name)),
                                Text(
                                  formatMoney(line.lineTotal, line.currency),
                                ),
                              ],
                            ),
                          ),
                        const Divider(height: 22),
                        _AmountRow(
                          label: l10n.subtotalLabel,
                          value: formatMoney(
                            localTotal.toStringAsFixed(3),
                            lines.first.currency,
                          ),
                        ),
                        if (_quoting)
                          const Padding(
                            padding: EdgeInsets.symmetric(vertical: 8),
                            child: LinearProgressIndicator(),
                          )
                        else if (_quote != null) ...[
                          _AmountRow(
                            label: l10n.deliveryFeeLabel,
                            value: formatMoney(
                              _quote!.deliveryFee,
                              _quote!.currency,
                            ),
                          ),
                          _AmountRow(
                            label: l10n.estimatedDistance,
                            value:
                                '${(_quote!.deliveryDistanceM / 1000).toStringAsFixed(1)} km',
                          ),
                          const Divider(height: 22),
                          _AmountRow(
                            label: l10n.totalLabel,
                            value: formatMoney(_quote!.total, _quote!.currency),
                            strong: true,
                          ),
                        ],
                      ],
                    ),
                  ),
                  if (_locating)
                    Padding(
                      padding: const EdgeInsets.only(top: 14),
                      child: Row(
                        children: [
                          const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          ),
                          const SizedBox(width: 10),
                          Text(l10n.locationFetching),
                        ],
                      ),
                    ),
                  if (_locationError != null)
                    _InlineError(
                      text: _locationError!,
                      actionLabel: l10n.locationRetry,
                      onAction: _locate,
                    ),
                  if (_quoteError != null)
                    _InlineError(
                      text: _quoteError!,
                      actionLabel: l10n.retry,
                      onAction: _loadQuote,
                    ),
                  const SizedBox(height: 18),
                  TextField(
                    controller: _address,
                    textInputAction: TextInputAction.next,
                    decoration: InputDecoration(
                      labelText: l10n.deliveryAddress,
                      hintText: l10n.deliveryAddressHint,
                      prefixIcon: const Icon(Icons.location_on_outlined),
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: _phone,
                    keyboardType: TextInputType.phone,
                    textInputAction: TextInputAction.next,
                    decoration: InputDecoration(
                      labelText: l10n.contactPhone,
                      prefixIcon: const Icon(Icons.phone_outlined),
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: _note,
                    maxLines: 2,
                    maxLength: 500,
                    decoration: InputDecoration(
                      labelText: l10n.orderNote,
                      prefixIcon: const Icon(Icons.sticky_note_2_outlined),
                    ),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    l10n.paymentMethod,
                    style: const TextStyle(fontWeight: FontWeight.w800),
                  ),
                  const SizedBox(height: 6),
                  Container(
                    decoration: SofraDecorations.warmCard,
                    child: Column(
                      children: [
                        _PaymentOption(
                          selected: _paymentMethod == 'cash_on_delivery',
                          icon: Icons.payments_outlined,
                          label: l10n.cashOnDelivery,
                          onTap: () => _selectPayment('cash_on_delivery'),
                        ),
                        const Divider(height: 1),
                        _PaymentOption(
                          selected: _paymentMethod == 'card',
                          icon: Icons.credit_card_outlined,
                          label: l10n.cardPayment,
                          onTap: () => _selectPayment('card'),
                        ),
                      ],
                    ),
                  ),

                  if (_submitError != null)
                    _InlineError(text: _submitError!),
                  const SizedBox(height: 18),
                  FilledButton(
                    onPressed:
                        _position != null && _quote != null && !_submitting
                            ? _submit
                            : null,
                    style: FilledButton.styleFrom(
                      minimumSize: const Size.fromHeight(54),
                    ),
                    child: _submitting
                        ? Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              const SizedBox(
                                width: 18,
                                height: 18,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                  color: Colors.white,
                                ),
                              ),
                              const SizedBox(width: 10),
                              Text(l10n.placingOrder),
                            ],
                          )
                        : Text(l10n.placeOrder),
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

class _AmountRow extends StatelessWidget {
  const _AmountRow({
    required this.label,
    required this.value,
    this.strong = false,
  });

  final String label;
  final String value;
  final bool strong;

  @override
  Widget build(BuildContext context) {
    final style = TextStyle(
      fontWeight: strong ? FontWeight.w900 : FontWeight.w500,
      color: strong ? SofraColors.forest : SofraColors.ink,
      fontSize: strong ? 18 : 14,
    );
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        children: [
          Expanded(child: Text(label, style: style)),
          Text(value, style: style),
        ],
      ),
    );
  }
}

class _InlineError extends StatelessWidget {
  const _InlineError({required this.text, this.actionLabel, this.onAction});

  final String text;
  final String? actionLabel;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(top: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: SofraColors.danger.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Row(
        children: [
          const Icon(Icons.error_outline, color: SofraColors.danger),
          const SizedBox(width: 10),
          Expanded(child: Text(text)),
          if (actionLabel != null)
            TextButton(onPressed: onAction, child: Text(actionLabel!)),
        ],
      ),
    );
  }
}


class _PaymentOption extends StatelessWidget {
  const _PaymentOption({
    required this.selected,
    required this.icon,
    required this.label,
    required this.onTap,
  });

  final bool selected;
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 15),
        child: Row(
          children: [
            Icon(
              selected ? Icons.radio_button_checked : Icons.radio_button_off,
              color: selected ? SofraColors.forest : SofraColors.muted,
            ),
            const SizedBox(width: 12),
            Icon(icon),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                label,
                style: TextStyle(
                  fontWeight: selected ? FontWeight.w800 : FontWeight.w500,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
