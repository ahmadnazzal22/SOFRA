import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../../auth/data/auth_session.dart';
import '../data/courier_repository.dart';
import '../models/courier_models.dart';

/// The driver's home: offered deliveries and the active job.
///
/// Two tabs, matching the two endpoints the backend exposes: `/courier/offers`
/// (unassigned work the courier may claim) and `/courier/deliveries`
/// (work already assigned to them).
class CourierDashboardScreen extends StatefulWidget {
  const CourierDashboardScreen({super.key, this.repository});

  /// Injected in tests; resolved from the provider tree in the app.
  final CourierRepository? repository;

  @override
  State<CourierDashboardScreen> createState() => _CourierDashboardScreenState();
}

class _CourierDashboardScreenState extends State<CourierDashboardScreen> {
  CourierRepository? _repository;
  Future<_DashboardData>? _data;
  String? _actionError;

  CourierRepository get _repo =>
      widget.repository ?? context.read<CourierRepository>();

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_data == null) {
      _repository = _repo;
      _reload();
    }
  }

  void _reload() {
    final repository = _repository!;
    setState(() {
      _data = _load(repository);
    });
  }

  Future<_DashboardData> _load(CourierRepository repository) async {
    final results = await Future.wait([
      repository.offers(),
      repository.deliveries(activeOnly: true),
    ]);
    return _DashboardData(
      offers: results[0],
      active: results[1],
    );
  }

  Future<void> _decide(
    CourierDelivery offer, {
    required bool accept,
  }) async {
    final l10n = AppLocalizations.of(context);
    setState(() => _actionError = null);
    try {
      if (accept) {
        await _repository!.acceptOffer(offer.id);
      } else {
        await _repository!.declineOffer(offer.id);
      }
      if (!mounted) return;
      _reload();
    } on CourierException catch (error) {
      if (!mounted) return;
      setState(() {
        _actionError = switch (error.failure) {
          CourierFailure.conflict => l10n.offerTaken,
          CourierFailure.forbidden => l10n.courierProfileInactive,
          CourierFailure.network || CourierFailure.timeout =>
            l10n.noConnectionRetry,
          _ => error.message ?? l10n.statusUpdateFailed,
        };
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    return DefaultTabController(
      length: 2,
      child: Scaffold(
        appBar: AppBar(
          title: Text(l10n.deliveriesTitle),
          actions: [
            IconButton(
              tooltip: l10n.refresh,
              onPressed: _reload,
              icon: const Icon(Icons.refresh),
            ),
            IconButton(
              tooltip: l10n.logout,
              onPressed: () async {
                await context.read<AuthSession>().signOut();
                if (context.mounted) context.go('/login');
              },
              icon: const Icon(Icons.logout),
            ),
          ],
          bottom: TabBar(
            tabs: [
              Tab(text: l10n.tabOffers),
              Tab(text: l10n.tabActive),
            ],
          ),
        ),
        body: FutureBuilder<_DashboardData>(
          future: _data,
          builder: (context, snapshot) {
            if (snapshot.connectionState == ConnectionState.waiting) {
              return const Center(child: CircularProgressIndicator());
            }
            if (snapshot.hasError) {
              final error = snapshot.error;
              final message = error is CourierException
                  ? switch (error.failure) {
                      CourierFailure.forbidden => l10n.noCourierProfile,
                      CourierFailure.network || CourierFailure.timeout =>
                        l10n.noConnectionRetry,
                      _ => error.message ?? l10n.deliveriesLoadFailed,
                    }
                  : l10n.deliveriesLoadFailed;
              return _Message(
                icon: Icons.cloud_off,
                text: message,
                action: FilledButton(
                  onPressed: _reload,
                  child: Text(l10n.retry),
                ),
              );
            }
            final data = snapshot.data ?? const _DashboardData();
            return Column(
              children: [
                if (_actionError != null)
                  Container(
                    width: double.infinity,
                    color: SofraColors.danger.withValues(alpha: 0.12),
                    padding: const EdgeInsets.all(12),
                    child: Text(
                      _actionError!,
                      style: const TextStyle(color: SofraColors.danger),
                    ),
                  ),
                Expanded(
                  child: TabBarView(
                    children: [
                      _DeliveryList(
                        deliveries: data.offers,
                        emptyText: l10n.noOffers,
                        onTap: null,
                        actions: (delivery) => Row(
                          children: [
                            Expanded(
                              child: OutlinedButton(
                                onPressed: () =>
                                    _decide(delivery, accept: false),
                                child: Text(l10n.declineOffer),
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: FilledButton(
                                onPressed: () =>
                                    _decide(delivery, accept: true),
                                child: Text(l10n.acceptOffer),
                              ),
                            ),
                          ],
                        ),
                      ),
                      _DeliveryList(
                        deliveries: data.active,
                        emptyText: l10n.noActiveDelivery,
                        onTap: (delivery) =>
                            context.go('/courier/delivery', extra: delivery),
                      ),
                    ],
                  ),
                ),
              ],
            );
          },
        ),
      ),
    );
  }
}

class _DashboardData {
  const _DashboardData({this.offers = const [], this.active = const []});

  final List<CourierDelivery> offers;
  final List<CourierDelivery> active;
}

class _DeliveryList extends StatelessWidget {
  const _DeliveryList({
    required this.deliveries,
    required this.emptyText,
    this.onTap,
    this.actions,
  });

  final List<CourierDelivery> deliveries;
  final String emptyText;
  final void Function(CourierDelivery)? onTap;
  final Widget Function(CourierDelivery)? actions;

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    if (deliveries.isEmpty) {
      return _Message(icon: Icons.inbox_outlined, text: emptyText);
    }
    return ListView.separated(
      padding: const EdgeInsets.all(16),
      itemCount: deliveries.length,
      separatorBuilder: (_, _) => const SizedBox(height: 12),
      itemBuilder: (context, index) {
        final delivery = deliveries[index];
        return Card(
          child: InkWell(
            onTap: onTap == null ? null : () => onTap!(delivery),
            borderRadius: BorderRadius.circular(16),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          delivery.deliveryAddress,
                          style: const TextStyle(fontWeight: FontWeight.w600),
                        ),
                      ),
                      const SizedBox(width: 8),
                      _StatusChip(status: delivery.status),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    l10n.cashOnDeliveryAmount(
                      delivery.total,
                      delivery.currency,
                    ),
                    style: const TextStyle(color: SofraColors.muted),
                  ),
                  if (delivery.customerNote != null) ...[
                    const SizedBox(height: 6),
                    Text(
                      l10n.notePrefix(delivery.customerNote!),
                      style: const TextStyle(fontStyle: FontStyle.italic),
                    ),
                  ],
                  if (actions != null) ...[
                    const SizedBox(height: 12),
                    actions!(delivery),
                  ],
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}

class _StatusChip extends StatelessWidget {
  const _StatusChip({required this.status});

  final DeliveryStatus status;

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    final label = switch (status) {
      DeliveryStatus.awaitingCourier => l10n.deliveryOffer,
      DeliveryStatus.assigned => l10n.statusAssigned,
      DeliveryStatus.headingToRestaurant => l10n.startToRestaurant,
      DeliveryStatus.pickedUp => l10n.iPickedUp,
      DeliveryStatus.headingToCustomer => l10n.startToCustomer,
      DeliveryStatus.delivered => l10n.statusDelivered,
      DeliveryStatus.failed => l10n.statusFailed,
      DeliveryStatus.cancelled => l10n.statusCancelled,
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: SofraColors.surfaceAlt,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(label, style: const TextStyle(fontSize: 12)),
    );
  }
}

class _Message extends StatelessWidget {
  const _Message({required this.icon, required this.text, this.action});

  final IconData icon;
  final String text;
  final Widget? action;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 40, color: SofraColors.muted),
            const SizedBox(height: 12),
            Text(text, textAlign: TextAlign.center),
            if (action != null) ...[
              const SizedBox(height: 16),
              action!,
            ],
          ],
        ),
      ),
    );
  }
}
