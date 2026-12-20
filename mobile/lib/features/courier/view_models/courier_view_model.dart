import 'dart:async';
import 'dart:math';

import 'package:flutter/foundation.dart';

import '../../checkout/data/location_source.dart';
import '../../checkout/models/order_record.dart';
import '../data/courier_location_stream.dart';
import '../data/courier_offer.dart';
import '../data/courier_repository.dart';
import '../domain/safe_stop.dart';

/// Courier actions tracked for in-flight state and idempotency.
///
/// ``pickup`` and ``complete`` are gated on the client's safe-stop evidence.
/// ``fail`` is not: reporting that a delivery could not happen is not a safety
/// confirmation, and a courier may be moving or out of GPS range when it
/// happens. ``gpsException`` and ``locationException`` are administrative
/// records, not transitions.
enum CourierAction {
  accept,
  pickup,
  complete,
  fail,
  gpsException,
  locationException,
}

/// Drives the driver screen: lists the assigned deliveries, reports the
/// courier's position while a trip is open, collects safe-stop evidence, and
/// resolves ambiguous server answers by reading state again.
///
/// The server stays authoritative for every status. This model never computes a
/// fee, a distance or an ETA, and it never treats a 409 as terminal on its own:
/// only a refetched delivery state can close a trip on the client.
class CourierViewModel extends ChangeNotifier {
  CourierViewModel({
    required this.api,
    CourierLocationStream? stream,
    LocationSource? locationSource,
    DateTime Function()? clock,
    this.minReportInterval = const Duration(seconds: 10),
    SafeStopTracker? safeStop,
  }) : _stream = stream ?? const DeviceCourierLocationStream(),
       // A courier inside a car accepts a coarser fix than a customer choosing
       // an address, so the gate is looser here; the server still records the
       // reported accuracy with every fix.
       _locationSource =
           locationSource ?? const DeviceLocationSource(maxAccuracyM: 250),
       _safeStop = safeStop ?? SafeStopTracker(),
       _now = clock ?? DateTime.now;

  final CourierApi api;
  final CourierLocationStream _stream;
  final LocationSource _locationSource;
  final SafeStopTracker _safeStop;
  final DateTime Function() _now;

  /// One report per interval at most. The server allows 30/minute per courier,
  /// but a phone moving at 50 km/h does not need a fix every 3 seconds.
  final Duration minReportInterval;

  List<DeliveryTracking> deliveries = const [];
  bool loading = false;
  String? error;

  /// Online/offline state and its blocking reasons, as the server reports them.
  CourierAvailability? availability;
  bool availabilityLoading = false;
  bool togglingAvailability = false;

  /// Trips offered to this courier and not yet accepted or expired.
  List<CourierOffer> offers = const [];
  bool offersLoading = false;
  String? offersError;

  /// The offer whose acceptance is in flight, if any.
  String? acceptingOfferId;
  String? rejectingOfferId;
  CourierWalletDetail? walletDetail;
  List<CashSettlement> settlementsList = const [];
  List<OrderRecord> historyOrders = const [];
  bool walletLoading = false;
  bool settlementSubmitting = false;
  String? walletError;

  String? trackingOrderId;
  bool starting = false;
  DeliveryTracking? activeDelivery;
  GeoFix? lastFix;
  DateTime? lastReportAt;
  String? reportError;
  int reportedFixes = 0;

  /// Non-error information about the last reconciliation ("stale fix ignored").
  String? trackingNotice;

  /// Set when the server proved a delivery is closed, so the card can say the
  /// action was not repeated.
  String? closedOrderId;
  bool get hasClosedNotice => closedOrderId != null;

  /// One-shot notice shown after a delivery is closed by a refetch.
  String? get closedNotice => closedOrderId == null
      ? null
      : 'أُغلق هذا الطلب مسبقاً. لم يُنفَّذ الإجراء مرة أخرى.';

  StreamSubscription<GeoFix>? _subscription;
  GeoFix? _queuedFix;
  DateTime? _reportNotBefore;
  String? _evidenceOrderId;
  SafeStopEvidence _evidence = safeStopUnknown;
  DateTime? _evidenceAt;
  final Set<String> _inFlight = <String>{};
  final Set<String> _verifying = <String>{};
  final Map<String, String> _idempotencyKeys = <String, String>{};
  final Random _random = Random.secure();
  bool _disposed = false;

  /// The delivery currently shown for [orderId], if it is in the list.
  DeliveryTracking? deliveryById(String orderId) {
    for (final delivery in deliveries) {
      if (delivery.orderId == orderId) return delivery;
    }
    return activeDelivery?.orderId == orderId ? activeDelivery : null;
  }

  /// Whether a final action may be attempted for [orderId].
  ///
  /// True only with local safe-stop evidence, or with an *approved* GPS
  /// exception from an authorized administrator. The exception is a permission
  /// and is never presented as evidence that the vehicle stopped.
  bool isFinalActionAllowed(String orderId) {
    if (evidence.allowsFinalAction) return true;
    return deliveryById(orderId)?.hasApprovedGpsException ?? false;
  }

  /// Stable per-attempt key: a retry of the same attempt reuses it, so the
  /// server can answer instead of applying a second transition.
  String _keyFor(String orderId, CourierAction action) =>
      _idempotencyKeys.putIfAbsent(
        '${action.name}:$orderId',
        () =>
            'drv-${action.name}-${DateTime.now().toUtc().microsecondsSinceEpoch}'
                '-${_random.nextInt(1 << 32)}',
      );

  void _clearKey(String orderId, CourierAction action) =>
      _idempotencyKeys.remove('${action.name}:$orderId');

  bool get isTracking => _subscription != null && trackingOrderId != null;

  /// The clock the screen uses for offer expiry, so a test can freeze it.
  DateTime get now => _now();

  bool get isOnline => availability?.isOnline ?? false;

  /// Latest safe-stop evidence, expired as soon as the reading that supported
  /// it is older than the tracker's freshness limit. A confirmed stop is never
  /// carried forward silently.
  SafeStopEvidence get evidence {
    final assessedAt = _evidenceAt;
    final current = _evidence;
    if (current.status == SafeStopStatus.stopped &&
        assessedAt != null &&
        _now().toUtc().difference(assessedAt.toUtc()) > _safeStop.maxReadingAge) {
      return const SafeStopEvidence(
        status: SafeStopStatus.insufficient,
        reason: 'انقضت صلاحية آخر قراءة. أعد التحقق من التوقف.',
      );
    }
    return current;
  }

  bool get isCollectingEvidence =>
      _evidenceOrderId != null && _evidence.status != SafeStopStatus.stopped;

  bool isEvidenceFor(String orderId) => _evidenceOrderId == orderId;

  bool isActionInFlight(String orderId, CourierAction action) =>
      _inFlight.contains('${action.name}:$orderId');

  bool isVerifying(String orderId) => _verifying.contains(orderId);

  Duration? get lastFixAge {
    final fix = lastFix;
    final capturedAt = fix?.capturedAt;
    if (capturedAt == null) return null;
    final age = _now().toUtc().difference(capturedAt.toUtc());
    return age.isNegative ? Duration.zero : age;
  }

  /// True when a failed report is waiting for connectivity.
  bool get hasQueuedFix => _queuedFix != null;

  @override
  void dispose() {
    _disposed = true;
    unawaited(_subscription?.cancel());
    _subscription = null;
    super.dispose();
  }

  void _notify() {
    if (_disposed) return;
    notifyListeners();
  }

  Future<void> load() async {
    loading = true;
    error = null;
    _notify();
    try {
      deliveries = await api.deliveries();
    } on CourierException catch (failure) {
      error = failure.message;
    } finally {
      loading = false;
      _notify();
    }
    // Availability and offers are worth refreshing even when the assigned list
    // failed; each reports its own error without hiding the deliveries.
    await Future.wait([loadAvailability(), loadOffers(), loadWallet(), loadHistory()]);
  }

  /// Reads the server's availability. A 403 only means this account is not a
  /// courier, which is not an error worth showing on the driver screen.
  Future<void> loadAvailability() async {
    availabilityLoading = true;
    _notify();
    try {
      availability = await api.availability();
    } on CourierException catch (failure) {
      if (failure.kind != CourierFailureKind.forbidden) {
        error ??= failure.message;
      }
    } finally {
      availabilityLoading = false;
      _notify();
    }
  }

  Future<void> loadOffers() async {
    offersLoading = true;
    offersError = null;
    _notify();
    try {
      offers = await api.offers();
    } on CourierException catch (failure) {
      if (failure.kind != CourierFailureKind.forbidden) {
        offersError = failure.message;
      }
    } finally {
      offersLoading = false;
      _notify();
    }
  }

  /// Switches the courier online or offline through the idempotent endpoint.
  ///
  /// The server stays authoritative: the switch reflects the answer, never the
  /// tap. Going offline keeps every accepted task.
  Future<void> setOnline(bool online) async {
    if (togglingAvailability) return;
    togglingAvailability = true;
    error = null;
    _notify();
    try {
      final updated = await api.setAvailability(online: online);
      availability = updated;
      if (updated.receivingOffers) {
        await loadOffers();
      } else {
        offers = const [];
      }
      trackingNotice = online
          ? 'أنت متصل الآن وستصلك عروض جديدة.'
          : 'أنت غير متصل؛ لن تصلك عروض جديدة. المهام المقبولة تبقى كما هي.';
    } on CourierException catch (failure) {
      error = failure.message;
      // The switch must not claim a state the server never confirmed.
      await loadAvailability();
    } finally {
      togglingAvailability = false;
      _notify();
    }
  }

  /// Accepts an offer by its own id and adds the resulting trip to the list.
  Future<void> acceptOffer(String offerId) async {
    if (acceptingOfferId != null) return;
    acceptingOfferId = offerId;
    error = null;
    _notify();
    try {
      final updated = await api.acceptOffer(offerId);
      offers = [for (final offer in offers) if (offer.id != offerId) offer];
      _replace(updated);
      trackingNotice = 'قُبل العرض وأصبحت المهمة في قائمتك.';
    } on CourierException catch (failure) {
      error = failure.message;
      // A conflict, a 404 or a 403 means this offer is no longer ours; take the
      // server's list instead of keeping a card that cannot be accepted.
      if (failure.kind == CourierFailureKind.conflict ||
          failure.kind == CourierFailureKind.notFound ||
          failure.kind == CourierFailureKind.forbidden) {
        offers = [for (final offer in offers) if (offer.id != offerId) offer];
        await loadOffers();
      }
    } finally {
      acceptingOfferId = null;
      _notify();
    }
  }

  /// Declines an offer; the server may redistribute the task.
  Future<void> rejectOffer(String offerId) async {
    if (rejectingOfferId != null) return;
    rejectingOfferId = offerId;
    error = null;
    _notify();
    try {
      final result = await api.rejectOffer(offerId);
      offers = [for (final offer in offers) if (offer.id != offerId) offer];
      trackingNotice = result == null || result.redistributed
          ? 'رُفض العرض. قد يُسند الطلب إلى مندوب آخر.'
          : 'رُفض العرض. سيبقى الطلب بانتظار إسناد جديد.';
    } on CourierException catch (failure) {
      error = failure.message;
      if (failure.kind == CourierFailureKind.conflict ||
          failure.kind == CourierFailureKind.notFound ||
          failure.kind == CourierFailureKind.forbidden) {
        offers = [for (final offer in offers) if (offer.id != offerId) offer];
        await loadOffers();
      }
    } finally {
      rejectingOfferId = null;
      _notify();
    }
  }

  Future<void> loadWallet() async {
    walletLoading = true;
    _notify();
    try {
      final detail = await api.wallet();
      if (detail != null) walletDetail = detail;
      final rows = await api.settlements();
      settlementsList = rows;
    } on CourierException catch (failure) {
      if (failure.kind != CourierFailureKind.forbidden) walletError = failure.message;
    } catch (_) {
      // An older client-side fake without wallet support must not crash load.
    } finally {
      walletLoading = false;
      _notify();
    }
  }

  Future<void> loadHistory() async {
    try {
      historyOrders = await api.history();
    } on CourierException catch (failure) {
      if (failure.kind != CourierFailureKind.forbidden) walletError ??= failure.message;
    } catch (_) {
      // See loadWallet: missing optional support is not fatal.
    }
    _notify();
  }

  /// Declares a cash transfer. This never clears the wallet block by itself.
  Future<void> declareSettlement({required String amount, String? transferReference}) async {
    if (settlementSubmitting) return;
    settlementSubmitting = true;
    walletError = null;
    _notify();
    try {
      final key = _keyFor('settlement', CourierAction.gpsException);
      final created = await api.declareSettlement(
        amount: amount,
        transferReference: transferReference,
        idempotencyKey: key,
      );
      if (created != null) {
        settlementsList = [created, ...settlementsList];
        trackingNotice = 'سُجّل إعلان التسوية. لا يُرفع الحظر إلا بعد التأكيد.';
      }
      await loadWallet();
    } on CourierException catch (failure) {
      walletError = failure.message;
    } finally {
      settlementSubmitting = false;
      _notify();
    }
  }

  int get todayDeliveredCount {
    final nowUtc = _now().toUtc();
    var count = 0;
    for (final row in historyOrders) {
      final at = DateTime.tryParse(row.createdAt);
      if (at != null && at.toUtc().year == nowUtc.year && at.toUtc().month == nowUtc.month && at.toUtc().day == nowUtc.day && (row.status == 'delivered')) {
        count++;
      }
    }
    return count;
  }

  /// Server-reported total of delivered orders in [historyOrders]. Calculated
  /// from the server amounts only; no rate or rule is invented here.
  String? get historyDeliveredTotal {
    if (historyOrders.isEmpty) return null;
    var millis = 0;
    var seen = false;
    for (final row in historyOrders.where((r) => r.status == 'delivered')) {
      final value = double.tryParse(row.total);
      if (value == null) continue;
      seen = true;
      millis += (value * 1000).round();
    }
    if (!seen) return null;
    final sign = millis < 0 ? '-' : '';
    final absValue = millis.abs();
    final wholePart = absValue ~/ 1000;
    final frac = (absValue % 1000).toString().padLeft(3, '0');
    final trimmed = frac.replaceFirst(RegExp(r'0+\$'), '');
    if (trimmed.isEmpty) return '$sign$wholePart';
    return '$sign$wholePart.$trimmed';
  }

  void clearNotices() {
    closedOrderId = null;
    trackingNotice = null;
    error = null;
    _notify();
  }

  Future<void> accept(String orderId) => _runAction(orderId, CourierAction.accept);

  Future<void> pickup(String orderId) => _runAction(orderId, CourierAction.pickup);

  Future<void> complete(
    String orderId, {
    String? reason,
    String proofType = 'none',
    String? proofReference,
  }) =>
      _runAction(
        orderId,
        CourierAction.complete,
        reason: reason,
        proofType: proofType,
        proofReference: proofReference,
      );

  /// Reports "could not deliver" with an approved reason.
  ///
  /// Deliberately not gated on stop evidence: the courier may be moving or the
  /// device may have no GPS at the moment the delivery fails. The order is not
  /// marked delivered, is not cancelled and no money moves; the server opens an
  /// administrative review.
  Future<void> failDelivery(
    String orderId, {
    required DeliveryFailureReason reason,
    String? note,
  }) async {
    final key = '${CourierAction.fail.name}:$orderId';
    if (_inFlight.contains(key)) return;
    _inFlight.add(key);
    error = null;
    _notify();
    try {
      final updated = await api.failDelivery(
        orderId,
        reason: reason,
        note: note,
        idempotencyKey: _keyFor(orderId, CourierAction.fail),
        locationExceptionId: deliveryById(orderId)?.locationException?.id,
      );
      _clearKey(orderId, CourierAction.fail);
      _replace(updated);
      // The card stays visible with the recorded reason and its review state;
      // a refresh drops it, because the server no longer lists a closed trip.
      await stopTracking();
      trackingNotice =
          'سُجّل تعذّر التسليم وأُحيل إلى المراجعة الإدارية. الطلب ليس '
          'مسلَّماً ولم يُلغَ.';
    } on CourierException catch (failure) {
      await _handleActionFailure(orderId, CourierAction.fail, failure);
    } finally {
      _inFlight.remove(key);
      _notify();
    }
  }

  /// Requests an administrative GPS exception. Never self-approved.
  Future<void> requestGpsException(String orderId, {required String reason}) async {
    final key = '${CourierAction.gpsException.name}:$orderId';
    if (_inFlight.contains(key)) return;
    _inFlight.add(key);
    error = null;
    _notify();
    try {
      final updated = await api.requestGpsException(
        orderId,
        reason: reason,
        idempotencyKey: _keyFor(orderId, CourierAction.gpsException),
      );
      _clearKey(orderId, CourierAction.gpsException);
      _replace(updated);
      trackingNotice =
          'أُرسل طلب الاستثناء الإداري. لن يُتاح الإجراء حتى يوافق مسؤول '
          'مخوّل، ولا يُعد الاستثناء دليلاً على موقع المركبة.';
    } on CourierException catch (failure) {
      error = failure.message;
    } finally {
      _inFlight.remove(key);
      _notify();
    }
  }

  /// Records an out-of-address hand-over. The server measures the distance.
  Future<LocationExceptionReceipt?> recordLocationException(
    String orderId, {
    required String reason,
    String? note,
  }) async {
    final key = '${CourierAction.locationException.name}:$orderId';
    if (_inFlight.contains(key)) return null;
    _inFlight.add(key);
    error = null;
    _notify();
    try {
      final receipt = await api.recordLocationException(
        orderId,
        reason: reason,
        note: note,
        idempotencyKey: _keyFor(orderId, CourierAction.locationException),
      );
      _clearKey(orderId, CourierAction.locationException);
      trackingNotice =
          'سُجّل استثناء الموقع وأصبح مرئياً للإدارة. لم يُحسب أي مسافة على '
          'الجهاز.';
      await _reconcile(orderId);
      return receipt;
    } on CourierException catch (failure) {
      error = failure.message;
      return null;
    } finally {
      _inFlight.remove(key);
      _notify();
    }
  }

  /// Reads the delivery again and applies the result.
  ///
  /// This is the only path allowed to declare a delivery closed, and the only
  /// way to resolve a timed-out mutation. Returns null when the refetch itself
  /// failed (in which case the caller must not resend).
  Future<DeliveryTracking?> refreshDelivery(String orderId) =>
      _reconcile(orderId);

  Future<void> _runAction(
    String orderId,
    CourierAction action, {
    String? reason,
    String proofType = 'none',
    String? proofReference,
  }) async {
    final key = '${action.name}:$orderId';
    if (_inFlight.contains(key)) return;

    // A pickup or a completion is a delivery action: it waits for three valid
    // stationary readings, or for an approved administrative exception. There
    // is deliberately no "confirm anyway" path while the vehicle is moving.
    if (action != CourierAction.accept && !isFinalActionAllowed(orderId)) {
      error =
          evidence.reason ??
          'تحقّق التوقف غير متاح بعد. بانتظار قراءات الموقع أو استثناء إداري.';
      _notify();
      return;
    }
    final waived = !evidence.allowsFinalAction;

    _inFlight.add(key);
    error = null;
    _notify();
    try {
      final updated = switch (action) {
        CourierAction.accept => await api.accept(orderId),
        CourierAction.pickup => await api.pickup(
          orderId,
          idempotencyKey: _keyFor(orderId, CourierAction.pickup),
        ),
        CourierAction.complete => await api.complete(
          orderId,
          reason: reason,
          idempotencyKey: _keyFor(orderId, CourierAction.complete),
          locationExceptionId: deliveryById(orderId)?.locationException?.id,
          proofType: proofType,
          proofReference: proofReference,
        ),
        CourierAction.fail ||
        CourierAction.gpsException ||
        CourierAction.locationException => throw StateError(
          'These actions have their own entry points.',
        ),
      };
      _clearKey(orderId, action);
      _replace(updated);
      if (waived) {
        trackingNotice =
            'أُذن لك بإتمام الإجراء دون قرينة توقف (استثناء إداري). لا يُعد '
            'الاستثناء دليلاً على موقع المركبة.';
      }
      if (updated.isTerminal) {
        // Our own successful action closed the trip; there is nothing to warn
        // about a repeat, so no "already closed" notice is raised here. That
        // notice belongs to a refetch that discovered the state instead.
        await _closeLocally(orderId, closed: false);
      }
    } on CourierException catch (failure) {
      await _handleActionFailure(orderId, action, failure);
    } finally {
      _inFlight.remove(key);
      _notify();
    }
  }

  Future<void> _handleActionFailure(
    String orderId,
    CourierAction action,
    CourierException failure,
  ) async {
    switch (failure.kind) {
      case CourierFailureKind.timeout:
      case CourierFailureKind.network:
        // The outcome of a mutation is unknown: read state before deciding,
        // never resend blindly.
        final fresh = await _reconcile(orderId);
        if (fresh == null) {
          error = failure.kind == CourierFailureKind.network
              ? 'لا يوجد اتصال. لم نتحقق من وصول الإجراء بعد. حدّث القائمة قبل إعادة المحاولة.'
              : 'لم نتحقق من نتيجة الإجراء. حدّث القائمة قبل إعادة المحاولة.';
          return;
        }
        if (_actionReached(action, fresh)) {
          error = null;
          trackingNotice = action == CourierAction.complete
              ? 'وصل الإجراء متأخراً وسُجّل على الخادم.'
              : 'سُجّل الإجراء على الخادم.';
        } else {
          error = 'لم يصل الإجراء إلى الخادم. يمكنك إعادة المحاولة.';
        }
      case CourierFailureKind.conflict:
        final fresh = await _reconcile(orderId);
        if (fresh == null) {
          error = failure.message;
          return;
        }
        if (fresh.isTerminal) {
          error = fresh.isDelivered
              ? 'أُغلق هذا الطلب مسبقاً. لم يُنفَّذ الإجراء مرة أخرى.'
              : fresh.isFailed
              ? 'سُجّل تعذّر تسليم هذا الطلب مسبقاً. راجع الإدارة.'
              : 'أُلغي هذا الطلب. لم يُنفَّذ الإجراء.';
          return;
        }
        if (_actionReached(action, fresh)) {
          error = null;
        } else {
          error = failure.message;
        }
      case CourierFailureKind.notFound:
        error = failure.message;
        await _closeLocally(orderId, closed: false);
      case CourierFailureKind.unauthorized:
        error = failure.message;
        await stopTracking();
      case CourierFailureKind.throttled:
        error = failure.retryAfter == null
            ? failure.message
            : 'عدد كبير من المحاولات. أعد المحاولة بعد '
                  '${failure.retryAfter!.inSeconds} ثانية.';
      default:
        error = failure.message;
    }
  }

  bool _actionReached(CourierAction action, DeliveryTracking fresh) =>
      switch (action) {
        CourierAction.accept => fresh.acceptedAt != null,
        CourierAction.pickup =>
          fresh.state == 'picked_up' || fresh.isTerminal,
        CourierAction.complete => fresh.isTerminal && fresh.isDelivered,
        CourierAction.fail => fresh.isFailed,
        CourierAction.gpsException => fresh.gpsException != null,
        CourierAction.locationException => fresh.locationException != null,
      };

  Future<void> _closeLocally(String orderId, {bool closed = true}) async {
    await stopTracking();
    deliveries = [
      for (final delivery in deliveries)
        if (delivery.orderId != orderId) delivery,
    ];
    if (activeDelivery?.orderId == orderId) activeDelivery = null;
    if (closed) closedOrderId = orderId;
    _notify();
  }

  Future<DeliveryTracking?> _reconcile(String orderId) async {
    _verifying.add(orderId);
    _notify();
    try {
      final fresh = await api.delivery(orderId);
      _replace(fresh);
      if (fresh.isTerminal) {
        await _closeLocally(orderId);
      }
      return fresh;
    } on CourierException {
      return null;
    } finally {
      _verifying.remove(orderId);
      _notify();
    }
  }

  /// Starts reporting [orderId]'s position, or stops if it is already active.
  Future<void> startTracking(String orderId) async {
    if (trackingOrderId == orderId) {
      await stopTracking();
      return;
    }
    if (trackingOrderId != null) {
      await stopTracking();
    }
    starting = true;
    error = null;
    reportError = null;
    trackingNotice = null;
    _notify();
    GeoFix firstFix;
    try {
      firstFix = await _locationSource.current();
    } on LocationUnavailableException catch (failure) {
      error = failure.message;
      starting = false;
      _notify();
      return;
    }
    trackingOrderId = orderId;
    // Tracking owns the stream from here on; a separate evidence session for
    // the same order would duplicate readings.
    _evidenceOrderId = null;
    _queuedFix = null;
    _reportNotBefore = null;
    reportedFixes = 0;
    lastFix = firstFix;
    lastReportAt = null;
    _safeStop.reset();
    _attachStream();
    starting = false;
    _notify();
    await _report(firstFix);
  }

  /// Collects safe-stop evidence without reporting the position.
  ///
  /// Used before pickup, when the courier is at the store but the trip has not
  /// started and the server is not yet receiving fixes.
  Future<void> startEvidence(String orderId) async {
    if (_evidenceOrderId == orderId && _subscription != null) return;
    _evidenceOrderId = orderId;
    _safeStop.reset();
    _evidence = safeStopUnknown;
    _attachStream();
    _notify();
    try {
      final first = await _locationSource.current();
      recordReading(first);
    } on LocationUnavailableException catch (failure) {
      _evidence = SafeStopEvidence(
        status: SafeStopStatus.insufficient,
        reason: failure.message,
      );
      _notify();
    }
  }

  Future<void> stopEvidence() async {
    _evidenceOrderId = null;
    if (trackingOrderId == null) {
      _safeStop.reset();
      _evidence = safeStopUnknown;
    }
    _notify();
    await _detachIfIdle();
  }

  Future<void> stopTracking() async {
    // The state is cleared before the stream is cancelled: cancelling a
    // platform location stream can take a moment, and the screen must not
    // keep claiming it is reporting while that teardown is in flight.
    trackingOrderId = null;
    _queuedFix = null;
    _reportNotBefore = null;
    _safeStop.reset();
    _evidence = safeStopUnknown;
    _notify();
    await _detachIfIdle();
  }

  /// Feeds one fix into the safe-stop estimator. Public so tests (and the
  /// screen's "check stop" action) can drive evidence without a real device.
  void recordReading(GeoFix fix) {
    lastFix = fix;
    final now = _now();
    _evidenceAt = now;
    _evidence = _safeStop.add(fix, now: now);
    _notify();
  }

  void _attachStream() {
    if (_subscription != null) return;
    _subscription = _stream.positions().listen(
      _onFix,
      onError: (Object _) {
        reportError = 'انقطع بث الموقع من الجهاز. تحقّق من GPS ثم أعد المحاولة.';
        _notify();
      },
      cancelOnError: false,
    );
  }

  Future<void> _detachIfIdle() async {
    if (trackingOrderId != null || _evidenceOrderId != null) return;
    final subscription = _subscription;
    _subscription = null;
    await subscription?.cancel();
  }

  Future<void> _onFix(GeoFix fix) async {
    if (!fix.isUsable) return;
    recordReading(fix);
    final orderId = trackingOrderId;
    if (orderId == null) return;
    final last = lastReportAt;
    if (last != null && _now().difference(last) < minReportInterval) {
      // The intermediate points are not worth a request; the server accumulates
      // distance between the fixes it does accept.
      return;
    }
    await _report(fix);
  }

  Future<void> _report(GeoFix fix) async {
    final orderId = trackingOrderId;
    if (orderId == null || !fix.isUsable) return;
    lastFix = fix;
    recordReading(fix);
    final notBefore = _reportNotBefore;
    if (notBefore != null && _now().isBefore(notBefore)) {
      _queuedFix = fix;
      _notify();
      return;
    }
    try {
      final updated = await api.reportLocation(
        orderId: orderId,
        latitude: fix.latitude,
        longitude: fix.longitude,
        accuracyM: fix.accuracyM,
        recordedAt: fix.capturedAt,
      );
      lastReportAt = _now();
      reportedFixes += 1;
      _queuedFix = null;
      reportError = null;
      trackingNotice = null;
      _reportNotBefore = null;
      _replace(updated);
      if (updated.isTerminal) {
        // Delivered or cancelled elsewhere: stop instead of failing on every
        // fix, but only because the server said so in the payload.
        await _closeLocally(orderId, closed: false);
      }
    } on CourierException catch (failure) {
      await _handleReportFailure(orderId, fix, failure);
    }
    _notify();
  }

  Future<void> _handleReportFailure(
    String orderId,
    GeoFix fix,
    CourierException failure,
  ) async {
    switch (failure.kind) {
      case CourierFailureKind.network:
      case CourierFailureKind.timeout:
        // Positions are idempotent state: keep only the newest one and let the
        // next fix retry. Transient network trouble never ends the trip.
        reportError = failure.message;
        _queuedFix = fix;
      case CourierFailureKind.throttled:
        _reportNotBefore = _now().add(
          failure.retryAfter ?? const Duration(seconds: 30),
        );
        reportError = failure.message;
        _queuedFix = fix;
      case CourierFailureKind.invalid:
        // A stale or malformed reading (HTTP 422). The trip is untouched.
        _queuedFix = null;
        reportError = null;
        trackingNotice = 'تجاهلنا قراءة موقع رفضها الخادم. التتبّع مستمر.';
      case CourierFailureKind.conflict:
        // A 409 alone proves nothing: ask the server what the state is.
        final fresh = await _reconcile(orderId);
        if (fresh == null) {
          reportError = failure.message;
          return;
        }
        if (fresh.isTerminal) return; // reconcile already stopped tracking
        _queuedFix = null;
        reportError = null;
        trackingNotice = 'تجاهلنا قراءة موقع متأخرة. التتبّع مستمر.';
      case CourierFailureKind.unauthorized:
      case CourierFailureKind.notFound:
        reportError = failure.message;
        await _closeLocally(orderId, closed: false);
      default:
        reportError = failure.message;
    }
  }

  void _replace(DeliveryTracking updated) {
    activeDelivery = updated;
    final replaced = [
      for (final delivery in deliveries)
        delivery.orderId == updated.orderId ? updated : delivery,
    ];
    // A courier listed before the first report keeps the delivery in view.
    if (!replaced.any((delivery) => delivery.orderId == updated.orderId)) {
      replaced.insert(0, updated);
    }
    deliveries = List.unmodifiable(replaced);
  }
}
