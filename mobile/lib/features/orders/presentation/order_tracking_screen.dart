import 'dart:async';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../data/ordering_repository.dart';
import '../models/order_models.dart';
import 'ordering_error_text.dart';

class OrderTrackingScreen extends StatefulWidget {
  const OrderTrackingScreen({
    super.key,
    required this.orderId,
    this.initialOrder,
    this.pollInterval = const Duration(seconds: 5),
  });

  final String orderId;
  final CustomerOrder? initialOrder;
  final Duration pollInterval;

  @override
  State<OrderTrackingScreen> createState() => _OrderTrackingScreenState();
}

class _OrderTrackingScreenState extends State<OrderTrackingScreen> {
  CustomerOrder? _order;
  OrderTracking? _tracking;
  Timer? _timer;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _order = widget.initialOrder;
    _loading = widget.initialOrder == null;
    _refresh();
    _timer = Timer.periodic(widget.pollInterval, (_) => _refresh(silent: true));
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _refresh({bool silent = false}) async {
    if (!silent) setState(() => _loading = true);
    final repository = context.read<OrderingRepository>();
    try {
      final order = await repository.getOrder(widget.orderId);
      OrderTracking? tracking;
      try {
        tracking = await repository.tracking(widget.orderId);
      } on OrderingException catch (error) {
        if (error.failure != OrderingFailure.notFound) rethrow;
      }
      if (!mounted) return;
      setState(() {
        _order = order;
        _tracking = tracking;
        _loading = false;
        _error = null;
      });
    } on Object catch (error) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        if (_order == null) {
          _error = orderingErrorText(AppLocalizations.of(context), error);
        }
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    final order = _order;
    return Scaffold(
      appBar: AppBar(
        title: Text(l10n.trackOrder),
        actions: [
          IconButton(
            tooltip: l10n.retry,
            onPressed: _loading ? null : _refresh,
            icon: const Icon(Icons.refresh_rounded),
          ),
        ],
      ),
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
              constraints: const BoxConstraints(maxWidth: 760),
              child: _loading && order == null
                  ? const Center(child: CircularProgressIndicator())
                  : _error != null
                      ? Center(
                          child: Padding(
                            padding: const EdgeInsets.all(30),
                            child: Text(_error!, textAlign: TextAlign.center),
                          ),
                        )
                      : order == null
                          ? const SizedBox.shrink()
                          : RefreshIndicator(
                              onRefresh: _refresh,
                              child: ListView(
                                padding: const EdgeInsets.fromLTRB(
                                  18,
                                  18,
                                  18,
                                  30,
                                ),
                                children: [
                                  _StatusHero(
                                    order: order,
                                    tracking: _tracking,
                                  ),
                                  const SizedBox(height: 14),
                                  if (_tracking != null)
                                    _DeliveryCard(tracking: _tracking!),
                                  const SizedBox(height: 14),
                                  _OrderCard(order: order),
                                  const SizedBox(height: 14),
                                  _Timeline(order: order),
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

class _StatusHero extends StatelessWidget {
  const _StatusHero({required this.order, required this.tracking});

  final CustomerOrder order;
  final OrderTracking? tracking;

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    final active = order.status == 'out_for_delivery' ||
        order.status == 'delivered';
    return Container(
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(24),
        gradient: const LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [SofraColors.forest, SofraColors.forestLight],
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                active
                    ? Icons.local_shipping_rounded
                    : Icons.restaurant_rounded,
                color: SofraColors.ochre,
                size: 28,
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  orderStatusText(l10n, order.status),
                  style: const TextStyle(
                    color: Colors.white,
                    fontWeight: FontWeight.w900,
                    fontSize: 22,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            '#${order.id.substring(0, 8).toUpperCase()}',
            style: const TextStyle(color: Colors.white70),
          ),
          if (tracking?.updatedAt != null) ...[
            const SizedBox(height: 10),
            Text(
              '${l10n.lastUpdated}: ${_time(tracking!.updatedAt!)}',
              style: const TextStyle(color: Colors.white70, fontSize: 12),
            ),
          ],
        ],
      ),
    );
  }

  String _time(DateTime value) {
    final local = value.toLocal();
    return '${local.hour.toString().padLeft(2, '0')}:'
        '${local.minute.toString().padLeft(2, '0')}';
  }
}

class _DeliveryCard extends StatelessWidget {
  const _DeliveryCard({required this.tracking});

  final OrderTracking tracking;

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: SofraDecorations.warmCard,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.delivery_dining_rounded),
              const SizedBox(width: 8),
              Text(
                l10n.deliveryStatusLabel,
                style: const TextStyle(fontWeight: FontWeight.w800),
              ),
              const Spacer(),
              Text(
                tracking.deliveryStatus == null
                    ? l10n.noCourierYet
                    : deliveryStatusText(l10n, tracking.deliveryStatus!),
                style: const TextStyle(color: SofraColors.muted),
              ),
            ],
          ),
          const Divider(height: 24),
          Row(
            children: [
              const Icon(Icons.person_outline_rounded),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  tracking.courierName ?? l10n.noCourierYet,
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ),
              if (tracking.courierPhone != null)
                Text(
                  tracking.courierPhone!,
                  style: const TextStyle(color: SofraColors.muted),
                ),
            ],
          ),
          if (tracking.location != null) ...[
            const SizedBox(height: 10),
            Row(
              children: [
                const Icon(Icons.near_me_outlined),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    '${tracking.location!.latitude.toStringAsFixed(5)}, '
                    '${tracking.location!.longitude.toStringAsFixed(5)}',
                  ),
                ),
                if (tracking.locationIsStale)
                  Text(
                    l10n.lastUpdated,
                    style: const TextStyle(
                      fontSize: 11,
                      color: SofraColors.ochre,
                    ),
                  ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}

class _OrderCard extends StatelessWidget {
  const _OrderCard({required this.order});

  final CustomerOrder order;

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: SofraDecorations.warmCard,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final item in order.items)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(
                children: [
                  Text('${item.quantity} × '),
                  Expanded(child: Text(item.name)),
                  Text(formatMoney(item.lineTotal, order.currency)),
                ],
              ),
            ),
          const Divider(height: 24),
          _Row(
            label: l10n.subtotalLabel,
            value: formatMoney(order.subtotal, order.currency),
          ),
          _Row(
            label: l10n.deliveryFeeLabel,
            value: formatMoney(order.deliveryFee, order.currency),
          ),
          const SizedBox(height: 4),
          _Row(
            label: l10n.totalLabel,
            value: formatMoney(order.total, order.currency),
            strong: true,
          ),
          const Divider(height: 24),
          _Row(
            label: l10n.deliveryAddress,
            value: order.deliveryAddress,
          ),
          _Row(
            label: l10n.paymentStatusLabel,
            value: paymentStatusText(l10n, order.paymentStatus),
          ),
          if (order.customerNote != null)
            _Row(label: l10n.orderNote, value: order.customerNote!),
        ],
      ),
    );
  }
}

class _Timeline extends StatelessWidget {
  const _Timeline({required this.order});

  final CustomerOrder order;

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    if (order.events.isEmpty) return const SizedBox.shrink();
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: SofraDecorations.warmCard,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            l10n.orderStatusLabel,
            style: const TextStyle(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 10),
          for (var index = 0; index < order.events.length; index++)
            _TimelineRow(
              event: order.events[index],
              last: index == order.events.length - 1,
            ),
        ],
      ),
    );
  }
}

class _TimelineRow extends StatelessWidget {
  const _TimelineRow({required this.event, required this.last});

  final OrderEvent event;
  final bool last;

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Column(
            children: [
              Container(
                width: 10,
                height: 10,
                decoration: const BoxDecoration(
                  color: SofraColors.forest,
                  shape: BoxShape.circle,
                ),
              ),
              if (!last)
                Expanded(
                  child: Container(width: 2, color: SofraColors.border),
                ),
            ],
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    orderStatusText(l10n, event.newStatus),
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                  Text(
                    event.reason ?? event.eventType,
                    style: const TextStyle(
                      color: SofraColors.muted,
                      fontSize: 12,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _Row extends StatelessWidget {
  const _Row({required this.label, required this.value, this.strong = false});

  final String label;
  final String value;
  final bool strong;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 110,
            child: Text(label, style: const TextStyle(color: SofraColors.muted)),
          ),
          Expanded(
            child: Text(
              value,
              textAlign: TextAlign.end,
              style: TextStyle(
                fontWeight: strong ? FontWeight.w900 : FontWeight.w600,
                color: strong ? SofraColors.forest : SofraColors.ink,
                fontSize: strong ? 17 : 14,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
