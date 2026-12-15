import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../../core/bidi.dart';
import 'courier_dashboard.dart';
import '../../chat/view_models/chat_view_model.dart';
import '../../checkout/data/location_source.dart';
import '../../checkout/models/order_record.dart';
import '../data/courier_location_stream.dart';
import '../data/courier_offer.dart';
import '../data/courier_repository.dart';
import '../domain/safe_stop.dart';
import '../view_models/courier_view_model.dart';

/// The driver's working screen.
///
/// Only facts the backend actually returns are shown. There is no offer
/// countdown, no courier statistics and no "failed delivery" action, because the
/// current contracts provide none of them.
class CourierScreen extends StatefulWidget {
  const CourierScreen({
    super.key,
    required this.repository,
    this.stream,
    this.locationSource,
    this.clock,
    this.viewModel,
  });

  final CourierApi repository;
  final CourierLocationStream? stream;
  final LocationSource? locationSource;
  final DateTime Function()? clock;

  /// Injected for tests; when null the screen owns its model.
  final CourierViewModel? viewModel;

  @override
  State<CourierScreen> createState() => _CourierScreenState();
}

class _CourierScreenState extends State<CourierScreen>
    with WidgetsBindingObserver {
  CourierViewModel? _owned;

  CourierViewModel get _model =>
      widget.viewModel ??
      (_owned ??= CourierViewModel(
        api: widget.repository,
        stream: widget.stream,
        locationSource: widget.locationSource,
        clock: widget.clock,
      ));

  /// Set when the courier left the app while a report stream was running.
  /// Foreground-only tracking stops in the background, so the screen says so
  /// instead of letting the courier believe the customer still sees them.
  bool _pausedWhileTracking = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _model.load();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _owned?.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused) {
      if (_model.isTracking) _pausedWhileTracking = true;
      return;
    }
    if (state == AppLifecycleState.resumed && _pausedWhileTracking) {
      setState(() {});
    }
  }

  String _shortId(String orderId) =>
      orderId.length <= 8 ? orderId : orderId.substring(0, 8);

  String _fixAge(GeoFix? fix) {
    if (fix == null) return 'لا توجد قراءة بعد';
    final age = _model.lastFixAge;
    if (age == null) return 'لا توجد قراءة بعد';
    if (age < const Duration(seconds: 10)) return 'الآن';
    if (age < const Duration(minutes: 1)) return 'قبل ${age.inSeconds} ث';
    return 'قبل ${age.inMinutes} د';
  }

  @override
  Widget build(BuildContext context) {
    return ChangeNotifierProvider<CourierViewModel>.value(
      value: _model,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('وضع المندوب'),
          actions: [
            IconButton(
              tooltip: 'المحفظة والتسويات',
              icon: const Icon(Icons.account_balance_wallet_outlined),
              onPressed: () => showModalBottomSheet<void>(
                context: context,
                isScrollControlled: true,
                builder: (_) => CourierWalletSheet(model: _model),
              ),
            ),
            IconButton(
              tooltip: 'سجل الطلبات',
              icon: const Icon(Icons.history),
              onPressed: () => showModalBottomSheet<void>(
                context: context,
                isScrollControlled: true,
                builder: (_) => CourierHistorySheet(model: _model),
              ),
            ),
            IconButton(
              tooltip: 'تحديث القائمة',
              icon: const Icon(Icons.refresh),
              onPressed: () => _model.load(),
            ),
          ],
        ),
        body: Consumer<CourierViewModel>(
          builder: (context, model, _) {
            if (model.loading && model.deliveries.isEmpty) {
              return const Center(child: CircularProgressIndicator());
            }
            final notices = <Widget>[
              if (model.closedNotice != null)
                _Notice(
                  icon: Icons.info_outline,
                  message: model.closedNotice!,
                  tone: _NoticeTone.info,
                  onDismiss: model.clearNotices,
                ),
              if (model.trackingNotice != null)
                _Notice(
                  icon: Icons.sync,
                  message: model.trackingNotice!,
                  tone: _NoticeTone.info,
                  onDismiss: model.clearNotices,
                ),
              if (model.error != null)
                _Notice(
                  icon: Icons.error_outline,
                  message: model.error!,
                  tone: _NoticeTone.error,
                  onDismiss: model.clearNotices,
                ),
              if (_pausedWhileTracking && model.isTracking)
                _BackgroundTrackingNotice(
                  onDismiss: () => setState(() => _pausedWhileTracking = false),
                ),
            ];

            return Column(
              children: [
                ...notices,
                CourierDashboardStrip(model: model),
                _AvailabilityHeader(model: model),
                Expanded(
                  child: RefreshIndicator(
                    onRefresh: model.load,
                    child: ListView(
                      physics: const AlwaysScrollableScrollPhysics(),
                      padding: const EdgeInsets.all(12),
                      children: [
                        if (model.offersError != null)
                          Padding(
                            padding: const EdgeInsets.only(bottom: 8),
                            child: Text(
                              model.offersError!,
                              style: TextStyle(
                                color: Theme.of(context).colorScheme.error,
                              ),
                            ),
                          ),
                        if (model.offers.isNotEmpty) ...[
                          _SectionHeader(
                            title: 'عروض جديدة',
                            trailing: countText(model.offers.length, 'عرض'),
                          ),
                          for (final offer in model.offers)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 12),
                              child: _OfferCard(
                                offer: offer,
                                model: model,
                                shortId: _shortId(offer.orderId),
                              ),
                            ),
                          if (model.deliveries.isNotEmpty)
                            const _SectionHeader(title: 'مهامي'),
                        ],
                        if (model.deliveries.isEmpty && model.offers.isEmpty)
                          SizedBox(
                            height: 280,
                            child: _EmptyState(
                              message: model.isOnline
                                  ? 'لا توجد توصيلات مسندة إليك حالياً.'
                                  : 'أنت غير متصل. فعّل استلام العروض لتصلك '
                                        'مهام جديدة.',
                            ),
                          )
                        else
                          for (final delivery in model.deliveries)
                            // Keep trip cards (and their native maps) alive
                            // across list recycling: unmounting a MapLibre
                            // platform view mid-creation asserts upstream.
                            _KeepAliveCard(
                              child: Padding(
                                padding: const EdgeInsets.only(bottom: 12),
                                child: _DeliveryCard(
                                  delivery: delivery,
                                  model: model,
                                  isActive:
                                      model.trackingOrderId == delivery.orderId,
                                  shortId: _shortId(delivery.orderId),
                                  fixAge: _fixAge(model.lastFix),
                                ),
                              ),
                            ),
                      ],
                    ),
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

enum _NoticeTone { info, error }

class _Notice extends StatelessWidget {
  const _Notice({
    required this.icon,
    required this.message,
    required this.tone,
    this.onDismiss,
  });

  final IconData icon;
  final String message;
  final _NoticeTone tone;
  final VoidCallback? onDismiss;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final foreground = tone == _NoticeTone.error
        ? scheme.onErrorContainer
        : scheme.onSecondaryContainer;
    return Material(
      color: tone == _NoticeTone.error
          ? scheme.errorContainer
          : scheme.secondaryContainer,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 10, 4, 10),
        child: Row(
          children: [
            Icon(icon, size: 20, color: foreground),
            const SizedBox(width: 8),
            Expanded(
              child: Semantics(
                liveRegion: true,
                child: Text(
                  message,
                  style: TextStyle(fontSize: 13, color: foreground),
                ),
              ),
            ),
            if (onDismiss != null)
              IconButton(
                tooltip: 'إخفاء',
                icon: Icon(Icons.close, size: 18, color: foreground),
                onPressed: onDismiss,
              ),
          ],
        ),
      ),
    );
  }
}

/// The server-confirmed availability switch, the cash it is blocked by and
/// the reasons a courier is not receiving offers.
class _AvailabilityHeader extends StatelessWidget {
  const _AvailabilityHeader({required this.model});

  final CourierViewModel model;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final state = model.availability;
    final online = state?.receivingOffers ?? false;
    // "Offline" is the switch itself; other codes explain a block the courier
    // may not expect (cash ceiling, inactive account).
    final reasons = [
      for (final code in state?.blockedReasons ?? const <String>[])
        if (code != 'courier_offline' && blockedReasonLabel(code) != null)
          blockedReasonLabel(code)!,
    ];

    return Card(
      margin: const EdgeInsets.fromLTRB(12, 12, 12, 0),
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          SwitchListTile(
            value: online,
            onChanged: state == null || model.togglingAvailability
                ? null
                : (value) => model.setOnline(value),
            secondary: Icon(
              online ? Icons.online_prediction : Icons.wifi_off,
              color: online ? scheme.primary : scheme.onSurfaceVariant,
            ),
            title: Text(
              state == null
                  ? 'جارٍ قراءة حالة الاستلام…'
                  : online
                  ? 'متصل — تستقبل عروضاً'
                  : 'غير متصل',
            ),
            subtitle: Text(
              model.togglingAvailability
                  ? 'جارٍ تحديث الحالة…'
                  : online
                  ? 'المهام المقبولة تبقى كما هي عند قطع الاتصال.'
                  : 'لن تصلك عروض جديدة حتى تتصل.',
            ),
          ),
          if (state != null && state.wallet.hasCash)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
              child: Row(
                children: [
                  Icon(
                    Icons.account_balance_wallet_outlined,
                    size: 18,
                    color: scheme.onSurfaceVariant,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'الكاش الذي بحوزتك: '
                      '${amountText(state.wallet.balance, currency: state.wallet.currency)} '
                      'من ${amountText(state.wallet.limit, currency: state.wallet.currency)}',
                      style: theme.textTheme.bodySmall,
                    ),
                  ),
                ],
              ),
            ),
          for (final reason in reasons)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
              child: Row(
                children: [
                  Icon(Icons.block, size: 18, color: scheme.error),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Semantics(
                      liveRegion: true,
                      child: Text(
                        reason,
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: scheme.error,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

class _SectionHeader extends StatelessWidget {
  const _SectionHeader({required this.title, this.trailing});

  final String title;
  final String? trailing;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 8, top: 4),
      child: Row(
        children: [
          Expanded(
            child: Text(
              title,
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
          ),
          if (trailing != null)
            Text(
              trailing!,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
        ],
      ),
    );
  }
}

/// A trip offered by the server. Only offer fields are shown: the backend does
/// not expose customer identity or phone before acceptance.
class _OfferCard extends StatelessWidget {
  const _OfferCard({
    required this.offer,
    required this.model,
    required this.shortId,
  });

  final CourierOffer offer;
  final CourierViewModel model;
  final String shortId;

  bool get _expired => offer.isExpired(now: model.now);

  bool get _busy => model.acceptingOfferId == offer.id;

  bool get _otherBusy =>
      model.acceptingOfferId != null && model.acceptingOfferId != offer.id;

  String get _expiry {
    if (_expired) return 'انتهت مهلة العرض';
    final left = offer.remaining(now: model.now);
    if (left == null) return 'بدون مهلة محددة';
    if (left.inMinutes < 1) return 'ينتهي خلال أقل من دقيقة';
    return 'ينتهي خلال ${minutesText(left.inMinutes)}';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'طلب ${isolateLtr('#$shortId')}',
                    style: theme.textTheme.titleMedium,
                  ),
                ),
                const Chip(label: Text('عرض توصيل')),
              ],
            ),
            if (offer.deliveryAddress.isNotEmpty) ...[
              const SizedBox(height: 4),
              Text(offer.deliveryAddress, style: theme.textTheme.bodyMedium),
            ],
            const SizedBox(height: 12),
            _Fact(
              icon: Icons.receipt_long,
              label: 'إجمالي الطلب',
              value: amountText(offer.total, currency: offer.currency),
            ),
            _Fact(
              icon: Icons.shopping_bag_outlined,
              label: 'الأصناف',
              value: countText(offer.itemCount, 'أصناف'),
            ),
            if (offer.paymentLabel != null)
              _Fact(
                icon: Icons.payments_outlined,
                label: 'طريقة الدفع',
                value: offer.paymentLabel!,
              ),
            _Fact(
              icon: Icons.timer_outlined,
              label: 'الصلاحية',
              value: _expiry,
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(0, 52),
                    ),
                    onPressed: model.rejectingOfferId == offer.id
                        ? null
                        : () async {
                            final ok = await showDialog<bool>(
                              context: context,
                              builder: (ctx) => AlertDialog(
                                title: const Text('رفض العرض؟'),
                                content: const Text(
                                  'سيُرفض هذا العرض الآن وقد يُسند الطلب إلى مندوب آخر.',
                                ),
                                actions: [
                                  TextButton(
                                    onPressed: () => Navigator.pop(ctx, false),
                                    child: const Text('إلغاء'),
                                  ),
                                  FilledButton(
                                    onPressed: () => Navigator.pop(ctx, true),
                                    child: const Text('رفض'),
                                  ),
                                ],
                              ),
                            );
                            if (ok == true) await model.rejectOffer(offer.id);
                          },
                    child: model.rejectingOfferId == offer.id
                        ? const SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Text('رفض'),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: FilledButton(
                    style: FilledButton.styleFrom(minimumSize: const Size(0, 52)),
                    onPressed: _expired || _busy || _otherBusy
                        ? null
                        : () => model.acceptOffer(offer.id),
              child: _busy
                  ? const Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        ),
                        SizedBox(width: 8),
                        Text('جارٍ القبول…'),
                      ],
                    )
                  : const Text('قبول المهمة'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// Keeps a list item mounted when scrolled out of the cache extent, so its
/// platform views (the trip map) are not torn down mid-creation.
class _KeepAliveCard extends StatefulWidget {
  const _KeepAliveCard({required this.child});

  final Widget child;

  @override
  State<_KeepAliveCard> createState() => _KeepAliveCardState();
}

class _KeepAliveCardState extends State<_KeepAliveCard>
    with AutomaticKeepAliveClientMixin {
  @override
  bool get wantKeepAlive => true;

  @override
  Widget build(BuildContext context) {
    super.build(context);
    return widget.child;
  }
}

class _DeliveryCard extends StatelessWidget {
  const _DeliveryCard({
    required this.delivery,
    required this.model,
    required this.isActive,
    required this.shortId,
    required this.fixAge,
  });

  final DeliveryTracking delivery;
  final CourierViewModel model;
  final bool isActive;
  final String shortId;
  final String fixAge;

  String get _distance {
    final remaining = delivery.remainingDistanceM;
    return remaining == null ? 'غير متاحة بعد' : distanceText(remaining);
  }

  String get _eta {
    final minutes = delivery.estimatedMinutesRemaining;
    if (minutes != null) return minutesText(minutes);
    return switch (delivery.etaBasis) {
      'insufficient_movement' => 'غير متاح — لا حركة كافية بعد',
      'no_courier_location' => 'غير متاح — لا يوجد موقع بعد',
      'no_delivery_destination' => 'غير متاح — لا يوجد عنوان',
      'trip_finished' => 'انتهت الرحلة',
      _ => 'غير متاح',
    };
  }

  /// Completes the delivery, recording an out-of-address reason first when the
  /// server reports the position outside the approved tolerance.
  ///
  /// The hand-over is never blocked on GPS alone, but when a reason is required
  /// and the record cannot be written, the action stops instead of pretending
  /// the exception was saved.
  Future<void> _complete(BuildContext context) async {
    final proximity = delivery.proximity;
    if (proximity != null &&
        proximity.isOutside &&
        delivery.locationException == null) {
      final recorded = await _recordLocationException(context);
      if (!recorded) return;
    }
    if (!context.mounted) return;
    final proof = await _promptProofOfDelivery(context);
    if (proof == null) return;
    await model.complete(
      delivery.orderId,
      proofType: proof.type,
      proofReference: proof.reference,
    );
  }

  Future<_ProofDraft?> _promptProofOfDelivery(BuildContext context) async {
    const types = <String>['none', 'otp', 'signature', 'photo'];
    var selected = 'none';
    final controller = TextEditingController();
    final result = await showModalBottomSheet<_ProofDraft>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setState) => Padding(
          padding: EdgeInsets.only(
            left: 16,
            right: 16,
            top: 16,
            bottom: MediaQuery.of(ctx).viewInsets.bottom + 16,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text('إثبات التسليم'),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                initialValue: selected,
                items: types
                    .map((t) => DropdownMenuItem(value: t, child: Text(t)))
                    .toList(),
                onChanged: (v) {
                  if (v != null) setState(() => selected = v);
                },
              ),
              const SizedBox(height: 12),
              TextField(
                controller: controller,
                decoration: const InputDecoration(
                  labelText: 'مرجع الإثبات (اختياري)',
                ),
              ),
              const SizedBox(height: 12),
              FilledButton(
                onPressed: () => Navigator.of(ctx).pop(
                  _ProofDraft(
                    type: selected,
                    reference: controller.text.trim().isEmpty
                        ? null
                        : controller.text.trim(),
                  ),
                ),
                child: const Text('تأكيد'),
              ),
            ],
          ),
        ),
      ),
    );
    controller.dispose();
    return result;
  }

  Future<void> _fail(BuildContext context) async {
    final draft = await showModalBottomSheet<_FailureDraft>(
      context: context,
      isScrollControlled: true,
      builder: (_) => const _FailureSheet(),
    );
    if (draft == null) return;
    await model.failDelivery(
      delivery.orderId,
      reason: draft.reason,
      note: draft.note,
    );
  }

  Future<void> _requestGps(BuildContext context) async {
    final reason = await _askReason(
      context,
      title: 'طلب استثناء إداري (GPS)',
      helper:
          'اشرح لماذا لا يستطيع الجهاز تأكيد توقف المركبة. يوافق على الطلب '
          'مسؤول مخوّل فقط، ولا يُعد الاستثناء دليلاً على موقع المركبة.',
    );
    if (reason == null) return;
    await model.requestGpsException(delivery.orderId, reason: reason);
  }

  Future<bool> _recordLocationException(BuildContext context) async {
    final reason = await _askReason(
      context,
      title: 'تسجيل استثناء الموقع',
      helper:
          'المسافة تُقاس على الخادم من آخر قراءة مقبولة. يُسجَّل الاستثناء '
          'ويظهر للإدارة للمراجعة، ولا يُعتمد على GPS وحده لمنع التسليم.',
    );
    if (reason == null) return false;
    final receipt = await model.recordLocationException(
      delivery.orderId,
      reason: reason,
    );
    return receipt != null;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final status = ChatViewModel.statusLabel(delivery.orderStatus);
    final evidence = model.evidence;
    // True with local stop evidence or with an approved administrative GPS
    // exception. The exception is a permission, not evidence of a stop.
    final canAct = model.isFinalActionAllowed(delivery.orderId);
    final busyPickup = model.isActionInFlight(
      delivery.orderId,
      CourierAction.pickup,
    );
    final busyComplete = model.isActionInFlight(
      delivery.orderId,
      CourierAction.complete,
    );
    final busyFail = model.isActionInFlight(
      delivery.orderId,
      CourierAction.fail,
    );
    final busyGps = model.isActionInFlight(
      delivery.orderId,
      CourierAction.gpsException,
    );
    final canPickup = delivery.state == 'assigned';
    final canComplete = delivery.state == 'picked_up';
    final gps = delivery.gpsException;
    final proximity = delivery.proximity;

    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'طلب ${isolateLtr('#$shortId')}',
                    style: theme.textTheme.titleMedium,
                  ),
                ),
                const SizedBox(width: 8),
                Flexible(child: Chip(label: Text(status))),
              ],
            ),
            if (delivery.deliveryAddress != null &&
                delivery.deliveryAddress!.isNotEmpty) ...[
              const SizedBox(height: 4),
              Text(delivery.deliveryAddress!, style: theme.textTheme.bodyMedium),
            ],
            const SizedBox(height: 12),
            CourierTripMap(delivery: delivery, model: model),
            const SizedBox(height: 12),
            _Fact(icon: Icons.route, label: 'المسافة المتبقية', value: _distance),
            _Fact(icon: Icons.schedule, label: 'الوقت المتبقي', value: _eta),
            if (delivery.total != null)
              _Fact(
                icon: Icons.receipt_long,
                label: 'إجمالي الطلب',
                value: amountText(delivery.total!, currency: delivery.currency),
              ),
            if (delivery.itemCount != null)
              _Fact(
                icon: Icons.shopping_bag_outlined,
                label: 'الأصناف',
                value: countText(delivery.itemCount!, 'أصناف'),
              ),
            if (delivery.failure != null) ...[
              const SizedBox(height: 8),
              _FailurePanel(failure: delivery.failure!),
            ],
            if (proximity != null && !proximity.isWithin) ...[
              const SizedBox(height: 8),
              _ProximityNotice(proximity: proximity),
            ],
            if (gps != null) ...[
              const SizedBox(height: 8),
              _GpsExceptionRow(exception: gps),
            ],
            if (isActive) ...[
              const SizedBox(height: 8),
              Row(
                children: [
                  const Icon(Icons.my_location, size: 18),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      model.reportError ??
                          'يُرسل موقعك ($fixAge) — ${model.reportedFixes} إرسال',
                      style: TextStyle(
                        color: model.reportError == null
                            ? null
                            : theme.colorScheme.error,
                      ),
                    ),
                  ),
                ],
              ),
            ],
            if (canPickup || canComplete) ...[
              const SizedBox(height: 12),
              _SafeStopPanel(
                evidence: evidence,
                collecting:
                    model.isEvidenceFor(delivery.orderId) &&
                    model.isCollectingEvidence,
                onVerify: () => model.startEvidence(delivery.orderId),
              ),
            ],
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (delivery.acceptedAt == null && delivery.state == 'assigned')
                  FilledButton.tonal(
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(0, 52),
                    ),
                    onPressed:
                        model.isActionInFlight(
                          delivery.orderId,
                          CourierAction.accept,
                        )
                        ? null
                        : () => model.accept(delivery.orderId),
                    child: const Text('قبول'),
                  ),
                if (canPickup)
                  _GatedAction(
                    label: 'تأكيد الاستلام',
                    semanticsLabel: 'تأكيد استلام الطلب',
                    enabled: canAct,
                    busy: busyPickup,
                    onPressed: () => model.pickup(delivery.orderId),
                  ),
                if (delivery.state == 'picked_up')
                  OutlinedButton(
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(0, 52),
                    ),
                    onPressed: isActive
                        ? model.stopTracking
                        : () => model.startTracking(delivery.orderId),
                    child: Text(
                      isActive ? 'إيقاف الإرسال' : 'بدء إرسال الموقع',
                    ),
                  ),
                if (canComplete)
                  _GatedAction(
                    label: 'تم التسليم',
                    semanticsLabel: 'تأكيد تسليم الطلب',
                    enabled: canAct,
                    busy: busyComplete,
                    destructive: true,
                    onPressed: () => _complete(context),
                  ),
                if (canComplete)
                  OutlinedButton(
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(0, 52),
                    ),
                    onPressed: busyFail ? null : () => _fail(context),
                    child: const Text('تعذّر التسليم'),
                  ),
                if ((canPickup || canComplete) &&
                    !canAct &&
                    (gps == null || gps.isRejected))
                  OutlinedButton(
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(0, 52),
                    ),
                    onPressed: busyGps ? null : () => _requestGps(context),
                    child: const Text('طلب استثناء إداري (GPS)'),
                  ),
                if (canComplete &&
                    proximity != null &&
                    !proximity.isWithin &&
                    delivery.locationException == null)
                  OutlinedButton(
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(0, 52),
                    ),
                    onPressed: () => _recordLocationException(context),
                    child: const Text('تسجيل استثناء الموقع'),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _Fact extends StatelessWidget {
  const _Fact({required this.icon, required this.label, required this.value});

  final IconData icon;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Row(
        children: [
          Icon(icon, size: 18, color: theme.colorScheme.onSurfaceVariant),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              label,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          ),
          Flexible(
            child: Text(
              value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              textAlign: TextAlign.end,
              style: theme.textTheme.bodyMedium,
            ),
          ),
        ],
      ),
    );
  }
}

class _SafeStopPanel extends StatelessWidget {
  const _SafeStopPanel({
    required this.evidence,
    required this.collecting,
    required this.onVerify,
  });

  final SafeStopEvidence evidence;
  final bool collecting;
  final VoidCallback onVerify;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final color = switch (evidence.status) {
      SafeStopStatus.stopped => scheme.primary,
      SafeStopStatus.moving => scheme.error,
      _ => scheme.tertiary,
    };
    final icon = switch (evidence.status) {
      SafeStopStatus.stopped => Icons.pause_circle_outline,
      SafeStopStatus.moving => Icons.directions_car,
      _ => Icons.help_outline,
    };

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: scheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: color, width: 1),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(icon, size: 20, color: color),
              const SizedBox(width: 8),
              Expanded(
                child: Semantics(
                  liveRegion: true,
                  child: Text(
                    evidence.label,
                    style: theme.textTheme.titleSmall?.copyWith(color: color),
                  ),
                ),
              ),
            ],
          ),
          if (evidence.status == SafeStopStatus.stopped)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                'قرينة من الجهاز: ${countText(evidence.stableReadings, 'قراءات')} '
                'عبر ${evidence.window?.inSeconds ?? 0} ث. الخادم لا يتحقق من السرعة.',
                style: theme.textTheme.bodySmall?.copyWith(
                  color: scheme.onSurfaceVariant,
                ),
              ),
            )
          else ...[
            if (evidence.reason != null)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  evidence.reason!,
                  style: theme.textTheme.bodySmall,
                ),
              ),
            const SizedBox(height: 4),
            if (collecting)
              Row(
                children: [
                  const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  ),
                  const SizedBox(width: 8),
                  Text('جارٍ التحقق من الثبات…', style: theme.textTheme.bodySmall),
                ],
              )
            else
              TextButton(
                style: TextButton.styleFrom(
                  minimumSize: const Size(0, 48),
                ),
                onPressed: onVerify,
                child: const Text('تحقّق من التوقف'),
              ),
          ],
        ],
      ),
    );
  }
}

class _GatedAction extends StatelessWidget {
  const _GatedAction({
    required this.label,
    required this.semanticsLabel,
    required this.enabled,
    required this.busy,
    required this.onPressed,
    this.destructive = false,
  });

  final String label;
  final String semanticsLabel;
  final bool enabled;
  final bool busy;
  final VoidCallback onPressed;
  final bool destructive;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final button = FilledButton(
      style: FilledButton.styleFrom(
        minimumSize: const Size(0, 52),
        backgroundColor: destructive ? scheme.error : null,
        foregroundColor: destructive ? scheme.onError : null,
      ),
      onPressed: enabled && !busy ? onPressed : null,
      child: busy
          ? const Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                ),
                SizedBox(width: 8),
                Text('جارٍ الإرسال…'),
              ],
            )
          : Text(label),
    );
    final active = enabled && !busy;
    return Semantics(
      button: true,
      enabled: active,
      label: busy ? '$semanticsLabel — جارٍ الإرسال' : semanticsLabel,
      onTap: active ? onPressed : null,
      child: ExcludeSemantics(child: button),
    );
  }
}

class _BackgroundTrackingNotice extends StatelessWidget {
  const _BackgroundTrackingNotice({required this.onDismiss});

  static const String message =
      'توقف إرسال الموقع أثناء خروجك من التطبيق. أبقِ شاشة المندوب مفتوحة '
      'حتى نهاية التوصيل.';

  final VoidCallback onDismiss;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: const Color(0xFFFFF4E5),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 10, 4, 10),
        child: Row(
          children: [
            const Icon(
              Icons.location_off_outlined,
              size: 20,
              color: Color(0xFF9A4B1F),
            ),
            const SizedBox(width: 8),
            const Expanded(
              child: Text(
                message,
                style: TextStyle(fontSize: 12, color: Color(0xFF9A4B1F)),
              ),
            ),
            IconButton(
              tooltip: 'إخفاء',
              icon: const Icon(Icons.close, size: 18),
              onPressed: onDismiss,
            ),
          ],
        ),
      ),
    );
  }
}

class _EmptyState extends StatelessWidget {
  const _EmptyState({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              Icons.local_shipping_outlined,
              size: 40,
              color: theme.colorScheme.onSurfaceVariant,
            ),
            const SizedBox(height: 12),
            Text(message, textAlign: TextAlign.center),
            const SizedBox(height: 8),
            Text(
              'سيظهر الطلب هنا عندما يسنده المتجر إليك.',
              textAlign: TextAlign.center,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// The server-recorded failure, shown verbatim from the API.
class _FailurePanel extends StatelessWidget {
  const _FailurePanel({required this.failure});

  final DeliveryFailureInfo failure;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: scheme.errorContainer,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(Icons.report_outlined, size: 20, color: scheme.onErrorContainer),
              const SizedBox(width: 8),
              Expanded(
                child: Semantics(
                  liveRegion: true,
                  child: Text(
                    'تعذّر التسليم: ${failure.reasonLabel}',
                    style: theme.textTheme.titleSmall?.copyWith(
                      color: scheme.onErrorContainer,
                    ),
                  ),
                ),
              ),
            ],
          ),
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text(
              failure.statusLabel,
              style: theme.textTheme.bodySmall?.copyWith(
                color: scheme.onErrorContainer,
              ),
            ),
          ),
          if (failure.note != null && failure.note!.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                failure.note!,
                style: theme.textTheme.bodySmall?.copyWith(
                  color: scheme.onErrorContainer,
                ),
              ),
            ),
          const Padding(
            padding: EdgeInsets.only(top: 4),
            child: Text(
              'لم يُسجَّل الطلب كمسلَّم ولم يُلغَ. لا تغيير على الدفع أو الكاش.',
              style: TextStyle(fontSize: 11),
            ),
          ),
        ],
      ),
    );
  }
}

/// The server's proximity verdict. `unknown` is shown as unknown.
class _ProximityNotice extends StatelessWidget {
  const _ProximityNotice({required this.proximity});

  final DeliveryProximity proximity;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final outside = proximity.isOutside;
    final distance = proximity.distanceM;
    final measured = distance == null ? '' : ' (${distanceText(distance)})';
    final lastMeasured = distance == null
        ? ''
        : ' آخر مسافة مقيسة: ${distanceText(distance)}.';
    final text = outside
        ? 'الموقع خارج النطاق المعتمد$measured. سيُطلب سبب لتسجيل الاستثناء '
              'قبل التسليم.'
        : 'لا يمكن تأكيد أن الموقع ضمن النطاق: لا يوجد نطاق معتمد أو لا تتوفر '
              'قراءة موقع.$lastMeasured';
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: outside ? scheme.tertiaryContainer : scheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        children: [
          Icon(
            outside ? Icons.wrong_location_outlined : Icons.help_outline,
            size: 20,
            color: outside ? scheme.onTertiaryContainer : scheme.onSurfaceVariant,
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Semantics(
              liveRegion: true,
              child: Text(text, style: theme.textTheme.bodySmall),
            ),
          ),
        ],
      ),
    );
  }
}

class _GpsExceptionRow extends StatelessWidget {
  const _GpsExceptionRow({required this.exception});

  final DeliveryGpsExceptionInfo exception;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final label = switch (exception.status) {
      'approved' => 'استثناء إداري معتمد: يمكنك إتمام الإجراء دون قرينة توقف. '
          'الاستثناء ليس دليلاً على الموقع.',
      'pending' => 'طلب استثناء GPS بانتظار قرار مسؤول مخوّل.',
      'rejected' => 'رُفض طلب استثناء GPS. يلزم تحقّق توقف من الجهاز.',
      _ => 'استثناء GPS: ${exception.status}',
    };
    return Row(
      children: [
        Icon(
          Icons.verified_user_outlined,
          size: 18,
          color: theme.colorScheme.onSurfaceVariant,
        ),
        const SizedBox(width: 8),
        Expanded(child: Text(label, style: theme.textTheme.bodySmall)),
      ],
    );
  }
}

class _FailureDraft {
  const _FailureDraft(this.reason, this.note);

  final DeliveryFailureReason reason;
  final String? note;
}

/// Bottom sheet with the five approved reasons; `other` needs a note.
class _FailureSheet extends StatefulWidget {
  const _FailureSheet();

  @override
  State<_FailureSheet> createState() => _FailureSheetState();
}

class _FailureSheetState extends State<_FailureSheet> {
  final TextEditingController _note = TextEditingController();
  DeliveryFailureReason? _reason;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  bool get _canSubmit {
    final reason = _reason;
    if (reason == null) return false;
    if (!reason.requiresNote) return true;
    return _note.text.trim().isNotEmpty;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: EdgeInsets.only(
        left: 16,
        right: 16,
        top: 16,
        bottom: 16 + MediaQuery.viewInsetsOf(context).bottom,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('تعذّر التسليم', style: theme.textTheme.titleMedium),
            const SizedBox(height: 4),
            Text(
              'لن يُسجَّل الطلب كمسلَّم ولن يُلغى. سيُحال إلى المراجعة الإدارية.',
              style: theme.textTheme.bodySmall,
            ),
            const SizedBox(height: 8),
            RadioGroup<DeliveryFailureReason>(
              groupValue: _reason,
              onChanged: (value) => setState(() => _reason = value),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  for (final reason in DeliveryFailureReason.values)
                    RadioListTile<DeliveryFailureReason>(
                      value: reason,
                      contentPadding: EdgeInsets.zero,
                      title: Text(reason.label),
                    ),
                ],
              ),
            ),
            TextField(
              controller: _note,
              maxLines: 3,
              maxLength: 1000,
              textInputAction: TextInputAction.newline,
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                labelText: _reason?.requiresNote == true
                    ? 'الملاحظة (مطلوبة لهذا السبب)'
                    : 'ملاحظة (اختيارية)',
                border: const OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 8),
            Row(
              children: [
                TextButton(
                  style: TextButton.styleFrom(
                    minimumSize: const Size(0, 52),
                  ),
                  onPressed: () => Navigator.of(context).pop(),
                  child: const Text('إلغاء'),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: FilledButton(
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(0, 52),
                    ),
                    onPressed: _canSubmit
                        ? () {
                            final note = _note.text.trim();
                            Navigator.of(context).pop(
                              _FailureDraft(
                                _reason!,
                                note.isEmpty ? null : note,
                              ),
                            );
                          }
                        : null,
                    child: const Text('تسجيل تعذّر التسليم'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

Future<String?> _askReason(
  BuildContext context, {
  required String title,
  required String helper,
}) => showDialog<String>(
  context: context,
  builder: (_) => _ReasonDialog(title: title, helper: helper),
);

class _ReasonDialog extends StatefulWidget {
  const _ReasonDialog({required this.title, required this.helper});

  final String title;
  final String helper;

  @override
  State<_ReasonDialog> createState() => _ReasonDialogState();
}

class _ReasonDialogState extends State<_ReasonDialog> {
  final TextEditingController _controller = TextEditingController();

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(widget.title),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(widget.helper, style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(height: 8),
          TextField(
            controller: _controller,
            autofocus: true,
            maxLength: 500,
            maxLines: 2,
            onChanged: (_) => setState(() {}),
            decoration: const InputDecoration(
              labelText: 'السبب',
              border: OutlineInputBorder(),
            ),
          ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('إلغاء'),
        ),
        FilledButton(
          onPressed: _controller.text.trim().isEmpty
              ? null
              : () => Navigator.of(context).pop(_controller.text.trim()),
          child: const Text('إرسال'),
        ),
      ],
    );
  }
}

class _ProofDraft {
  const _ProofDraft({required this.type, this.reference});
  final String type;
  final String? reference;
}
