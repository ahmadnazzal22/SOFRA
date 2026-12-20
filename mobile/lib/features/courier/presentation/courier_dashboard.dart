import 'package:flutter/material.dart';

import '../../../core/sofra_map.dart';
import '../../chat/view_models/chat_view_model.dart';
import '../../checkout/models/order_record.dart';
import '../view_models/courier_view_model.dart';

String walletAmountText(String value, {String? currency}) {
  final cur = (currency ?? '').trim().toUpperCase();
  final code = cur.isEmpty ? 'JOD' : cur;
  // Backend money serializes at 3dp; the product rule is 2dp display for JOD.
  final parsed = double.tryParse(value);
  final amount =
      code == 'JOD' && parsed != null ? parsed.toStringAsFixed(2) : value;
  return '$amount $code';
}

class CourierDashboardStrip extends StatelessWidget {
  const CourierDashboardStrip({super.key, required this.model});
  final CourierViewModel model;
  @override
  Widget build(BuildContext context) {
    final wallet = model.walletDetail;
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 0),
      child: Row(
        children: [
          Expanded(
            child: _MetricCard(
              icon: Icons.inventory_2_outlined,
              label: 'عروض',
              value: '${model.offers.length}',
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: _MetricCard(
              icon: Icons.local_shipping_outlined,
              label: 'مهام نشطة',
              value: '${model.deliveries.length}',
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: _MetricCard(
              icon: Icons.today_outlined,
              label: 'مسلّم اليوم',
              value: '${model.todayDeliveredCount}',
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: _MetricCard(
              icon: Icons.account_balance_wallet_outlined,
              label: 'الكاش',
              value: wallet != null
                  ? walletAmountText(wallet.balance, currency: wallet.currency)
                  : model.availability?.wallet.balance != null
                      ? walletAmountText(
                          model.availability!.wallet.balance,
                          currency: model.availability!.wallet.currency,
                        )
                      : '—',
            ),
          ),
        ],
      ),
    );
  }
}

class _MetricCard extends StatelessWidget {
  const _MetricCard({
    required this.icon,
    required this.label,
    required this.value,
  });
  final IconData icon;
  final String label;
  final String value;
  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: scheme.surfaceContainerLow,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: scheme.outlineVariant),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 18, color: scheme.primary),
          const SizedBox(height: 6),
          Text(
            value,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(
              fontWeight: FontWeight.w800,
              color: scheme.onSurface,
            ),
          ),
          Text(
            label,
            style: TextStyle(fontSize: 10, color: scheme.onSurfaceVariant),
          ),
        ],
      ),
    );
  }
}

/// Live 3D trip map (tilted perspective). Shows only real GPS points.
class CourierTripMap extends StatefulWidget {
  const CourierTripMap({
    super.key,
    required this.delivery,
    required this.model,
  });
  final DeliveryTracking delivery;
  final CourierViewModel model;
  @override
  State<CourierTripMap> createState() => _CourierTripMapState();
}

class _CourierTripMapState extends State<CourierTripMap> {
  bool _perspective = true;
  final _mapKey = GlobalKey<SofraMapState>();

  @override
  Widget build(BuildContext context) {
    final delivery = widget.delivery;
    final model = widget.model;
    (double, double)? courier;
    (double, double)? customer;
    (double, double)? branch;
    if (delivery.hasCourierLocation) {
      courier = (
        delivery.latestLocation!.latitude,
        delivery.latestLocation!.longitude,
      );
    }
    if (delivery.deliveryLatitude != null &&
        delivery.deliveryLongitude != null) {
      customer = (delivery.deliveryLatitude!, delivery.deliveryLongitude!);
    }
    if (delivery.branchLatitude != null && delivery.branchLongitude != null) {
      branch = (delivery.branchLatitude!, delivery.branchLongitude!);
    }
    if (courier == null && customer == null && branch == null) {
      return Container(
        height: 180,
        decoration: BoxDecoration(
          color: SofraMapTheme.background,
          borderRadius: BorderRadius.circular(16),
        ),
        alignment: Alignment.center,
        child: const Text(
          'لا تتوفر إحداثيات كافية لعرض الخريطة الآن.',
          style: TextStyle(color: SofraMapTheme.textWarm),
        ),
      );
    }
    final center = customer ?? courier ?? branch!;
    final route = <(double, double)>[?branch, ?courier, ?customer];
    final markers = <(double, double, IconData, Color, String)>[
      if (branch != null)
        (
          branch.$1,
          branch.$2,
          Icons.storefront,
          const Color(0xFFD6A85F),
          'المطعم',
        ),
      if (customer != null)
        (
          customer.$1,
          customer.$2,
          Icons.home,
          const Color(0xFF7ED9B5),
          'العميل',
        ),
      if (courier != null)
        (
          courier.$1,
          courier.$2,
          Icons.delivery_dining,
          const Color(0xFFF3EDE0),
          'المندوب',
        ),
    ];
    return ClipRRect(
      borderRadius: BorderRadius.circular(16),
      child: SizedBox(
        height: 260,
        child: Stack(
          children: [
            SofraMap(
              key: _mapKey,
              centerLat: center.$1,
              centerLon: center.$2,
              zoom: 14.5,
              pitch: _perspective ? 50 : 0,
              route: route.length >= 2 ? route : null,
              markers: markers,
            ),
            PositionedDirectional(
              start: 10,
              top: 10,
              child: _StatusPill(
                model.isTracking
                    ? 'بث الموقع مباشر (أثناء فتح الشاشة)'
                    : 'آخر موقع معروف',
              ),
            ),
            PositionedDirectional(
              end: 10,
              top: 10,
              child: Column(
                children: [
                  _MapAction(
                    icon: _perspective ? Icons.map_outlined : Icons.view_in_ar_outlined,
                    label: _perspective ? 'علوي' : '3D',
                    onTap: () {
                      final next = !_perspective;
                      setState(() => _perspective = next);
                      _mapKey.currentState?.animatePitch(next ? 50 : 0);
                    },
                  ),
                  const SizedBox(height: 8),
                  _MapAction(
                    icon: Icons.my_location,
                    label: 'تمركز',
                    onTap: () {
                      _mapKey.currentState?.flyTo(
                        center.$1,
                        center.$2,
                        zoom: 15,
                        pitch: _perspective ? 50 : 0,
                      );
                    },
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _StatusPill extends StatelessWidget {
  const _StatusPill(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
    decoration: BoxDecoration(
      color: SofraMapTheme.cardDark,
      borderRadius: BorderRadius.circular(999),
      border: Border.all(color: const Color(0x55D6A85F)),
    ),
    child: Text(
      text,
      style: const TextStyle(
        color: SofraMapTheme.textWarm,
        fontSize: 11,
        fontWeight: FontWeight.w700,
      ),
    ),
  );
}

class _MapAction extends StatelessWidget {
  const _MapAction({
    required this.icon,
    required this.label,
    required this.onTap,
  });
  final IconData icon;
  final String label;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => Material(
    color: SofraMapTheme.cardDark,
    borderRadius: BorderRadius.circular(12),
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 16, color: SofraMapTheme.routeGold),
            const SizedBox(width: 6),
            Text(
              label,
              style: const TextStyle(
                color: SofraMapTheme.textWarm,
                fontSize: 11,
              ),
            ),
          ],
        ),
      ),
    ),
  );
}

class CourierWalletSheet extends StatefulWidget {
  const CourierWalletSheet({super.key, required this.model});
  final CourierViewModel model;
  @override
  State<CourierWalletSheet> createState() => _CourierWalletSheetState();
}

class _CourierWalletSheetState extends State<CourierWalletSheet> {
  final _amount = TextEditingController();
  final _ref = TextEditingController();
  @override
  void dispose() {
    _amount.dispose();
    _ref.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final model = widget.model;
    final w = model.walletDetail;
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.only(
          left: 16,
          right: 16,
          top: 16,
          bottom: MediaQuery.viewInsetsOf(context).bottom + 16,
        ),
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'المحفظة والتسويات',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 8),
              if (model.walletError != null)
                Text(
                  model.walletError!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              if (w != null) ...[
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.account_balance_wallet),
                  title: const Text('الرصيد (كاش بحوزتك)'),
                  trailing: Text(
                    walletAmountText(w.balance, currency: w.currency),
                  ),
                ),
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.shield_outlined),
                  title: const Text('الحد الأعلى'),
                  trailing: Text(
                    walletAmountText(w.limit, currency: w.currency),
                  ),
                ),
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.lock_open_outlined),
                  title: const Text('حد الإفراج'),
                  trailing: Text(
                    walletAmountText(w.releaseThreshold, currency: w.currency),
                  ),
                ),
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.info_outline),
                  title: Text(w.blocked ? 'مقيّد حتى تأكيد التسوية' : 'نشط'),
                ),
                const Divider(),
                Text(
                  'إعلان تسوية (لا يرفع الحظر تلقائياً)',
                  style: Theme.of(context).textTheme.titleSmall,
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: _amount,
                  keyboardType: const TextInputType.numberWithOptions(
                    decimal: true,
                  ),
                  decoration: const InputDecoration(
                    labelText: 'المبلغ',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: _ref,
                  decoration: const InputDecoration(
                    labelText: 'مرجع التحويل (اختياري)',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 8),
                FilledButton(
                  onPressed:
                      model.settlementSubmitting || _amount.text.trim().isEmpty
                      ? null
                      : () async {
                          await model.declareSettlement(
                            amount: _amount.text.trim(),
                            transferReference: _ref.text.trim().isEmpty
                                ? null
                                : _ref.text.trim(),
                          );
                          if (context.mounted) Navigator.pop(context);
                        },
                  child: model.settlementSubmitting
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Text('تسجيل إعلان التسوية'),
                ),
                const SizedBox(height: 12),
                Text(
                  'آخر الحركات',
                  style: Theme.of(context).textTheme.titleSmall,
                ),
                if (w.transactions.isEmpty)
                  const Padding(
                    padding: EdgeInsets.all(8),
                    child: Text('لا توجد حركات بعد.'),
                  ),
                for (final t in w.transactions.take(10))
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(
                      t.direction == 'collected'
                          ? Icons.south_west
                          : Icons.north_east,
                    ),
                    title: Text(
                      walletAmountText(t.amount, currency: t.currency),
                    ),
                    subtitle: Text('${t.kind} • ${t.status}'),
                  ),
              ] else
                const Text(
                  'لم تُحمّل بيانات المحفظة بعد. اسحب للتحديث أو أعد المحاولة.',
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class CourierHistorySheet extends StatelessWidget {
  const CourierHistorySheet({super.key, required this.model});
  final CourierViewModel model;
  @override
  Widget build(BuildContext context) {
    final rows = model.historyOrders;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('سجل الطلبات', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 8),
            Text(
              'معروض من بيانات الخادم فقط. لا يعرض هذا السجل أرباحاً محسوبة محلياً.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: 8),
            Expanded(
              child: rows.isEmpty
                  ? const Center(child: Text('لا يوجد سجل بعد.'))
                  : ListView.separated(
                      itemCount: rows.length,
                      separatorBuilder: (_, _) => const Divider(height: 1),
                      itemBuilder: (context, i) {
                        final r = rows[i];
                        final short = r.id.length > 8
                            ? r.id.substring(0, 8)
                            : r.id;
                        return ListTile(
                          contentPadding: EdgeInsets.zero,
                          title: Text(
                            'طلب #$short • ${ChatViewModel.statusLabel(r.status)}',
                          ),
                          subtitle: Text(
                            r.deliveryAddress.isEmpty
                                ? r.createdAt
                                : r.deliveryAddress,
                          ),
                          trailing: Text(
                            walletAmountText(r.total, currency: r.currency),
                          ),
                        );
                      },
                    ),
            ),
          ],
        ),
      ),
    );
  }
}
