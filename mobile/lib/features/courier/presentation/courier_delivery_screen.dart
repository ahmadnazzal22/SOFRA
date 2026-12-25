import 'dart:async';

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../../location/data/location_service.dart';
import '../data/courier_repository.dart';
import '../models/courier_models.dart';

/// One assigned delivery: the courier's lifecycle buttons, GPS pings and
/// proof-of-delivery capture.
///
/// Every state change goes through
/// `PATCH /courier/deliveries/{id}/status` with the delivery `version`, so a
/// second device that already advanced the job produces a 409 instead of
/// corrupting the state machine.
class CourierDeliveryScreen extends StatefulWidget {
  const CourierDeliveryScreen({
    super.key,
    required this.delivery,
    this.repository,
    this.locationService = const GeolocatorLocationService(),
    this.autoPingInterval = const Duration(seconds: 20),
  });

  final CourierDelivery delivery;
  final CourierRepository? repository;
  final LocationService locationService;

  /// Backend throttles pings faster than two seconds apart; 20 s keeps a live
  /// trail without draining the battery.
  final Duration autoPingInterval;

  @override
  State<CourierDeliveryScreen> createState() => _CourierDeliveryScreenState();
}

class _CourierDeliveryScreenState extends State<CourierDeliveryScreen> {
  late CourierDelivery _delivery = widget.delivery;
  CourierRepository? _repository;
  Timer? _pingTimer;
  bool _busy = false;
  String? _error;
  String? _status;

  CourierRepository get _repo =>
      widget.repository ?? context.read<CourierRepository>();

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_repository == null) {
      _repository = _repo;
      _startPinging();
    }
  }

  @override
  void dispose() {
    _pingTimer?.cancel();
    super.dispose();
  }

  void _startPinging() {
    _pingTimer?.cancel();
    if (!_delivery.status.isActive) return;
    _pingTimer = Timer.periodic(widget.autoPingInterval, (_) => _pingOnce());
  }

  Future<void> _pingOnce({bool reportErrors = false}) async {
    final l10n = AppLocalizations.of(context);
    final permission = await widget.locationService.ensurePermission();
    if (permission != LocationPermissionState.granted) {
      if (reportErrors && mounted) {
        setState(() {
          _error = switch (permission) {
            LocationPermissionState.serviceDisabled => l10n.turnOnLocation,
            LocationPermissionState.deniedForever => l10n.locationBlocked,
            _ => l10n.locationPermissionRequired,
          };
        });
      }
      return;
    }
    try {
      final position = await widget.locationService.currentPosition();
      await _repository!.sendLocation(
        _delivery.id,
        latitude: position.latitude,
        longitude: position.longitude,
        accuracyM: position.accuracyM,
      );
      if (mounted) {
        setState(() {
          _error = null;
          _status = position.isApproximate
              ? l10n.locationSharedApprox
              : l10n.locationShared;
        });
      }
    } on LocationServiceException catch (error) {
      if (!mounted || !reportErrors) return;
      setState(() {
        _error = error.failure == LocationServiceFailure.timeout
            ? l10n.gpsTimeout
            : (error.message ?? l10n.locationUnavailable);
      });
    } on CourierException catch (error) {
      if (!mounted || !reportErrors) return;
      setState(() {
        _error = error.message ?? l10n.locationSendFailed;
      });
    }
  }

  Future<void> _advance(DeliveryStatus next) async {
    String? reason;
    if (next == DeliveryStatus.delivered) {
      final proof = await _askProofOfDelivery();
      if (proof == null) return;
      reason = proof.reason;
      await _sendProof(proof);
    }
    final changed = await _transition(next, reason: reason);
    // A failed change must keep its error visible, so only a successful one
    // triggers a fresh GPS ping (which rewrites the status line).
    if (changed) await _pingOnce();
  }

  /// Sends structured proof-of-delivery before the status change.
  ///
  /// A failure here must not trap the driver with a finished delivery on their
  /// hands, so the error is surfaced and the transition still proceeds with the
  /// text reason (which the backend also persists).
  Future<void> _sendProof(_ProofCapture proof) async {
    final l10n = AppLocalizations.of(context);
    try {
      double? latitude;
      double? longitude;
      try {
        final permission = await widget.locationService.ensurePermission();
        if (permission == LocationPermissionState.granted) {
          final position = await widget.locationService.currentPosition();
          latitude = position.latitude;
          longitude = position.longitude;
        }
      } on LocationServiceException {
        // Proof without a position is still valid; the address is on the order.
      }
      await _repository!.submitProof(
        _delivery.id,
        recipientName: proof.recipient.isEmpty ? null : proof.recipient,
        note: proof.note.isEmpty ? null : proof.note,
        latitude: latitude,
        longitude: longitude,
      );
      if (mounted) setState(() => _status = l10n.proofRecorded);
    } on CourierException catch (error) {
      if (!mounted) return;
      setState(() {
        _error = error.message ?? l10n.proofFailed;
      });
    }
  }

  Future<bool> _transition(DeliveryStatus next, {String? reason}) async {
    final l10n = AppLocalizations.of(context);
    setState(() {
      _busy = true;
      _error = null;
      _status = null;
    });
    try {
      final updated = await _repository!.updateStatus(
        _delivery.id,
        next,
        version: _delivery.version,
        reason: reason,
      );
      if (!mounted) return true;
      setState(() {
        _delivery = updated;
        _busy = false;
        if (updated.status.isTerminal) _pingTimer?.cancel();
      });
      if (updated.status.isTerminal) {
        if (mounted) context.go('/courier');
      }
      return true;
    } on CourierException catch (error) {
      if (!mounted) return false;
      setState(() {
        _busy = false;
        _error = switch (error.failure) {
          CourierFailure.conflict =>
            error.message ?? l10n.deliveryChangedElsewhere,
          CourierFailure.forbidden => l10n.notAssignedToYou,
          CourierFailure.validation =>
            error.message ?? l10n.statusChangeRejected,
          CourierFailure.network || CourierFailure.timeout =>
            l10n.statusNotChangedOffline,
          _ => error.message ?? l10n.statusUpdateFailed,
        };
      });
      return false;
    }
  }

  /// Proof of delivery: who took the order and any note.
  ///
  /// The capture is stored through
  /// `POST /courier/deliveries/{id}/proof` (`record_proof`), and the same text
  /// also travels as the reason of the `delivered` transition so the event log
  /// stays readable.
  Future<_ProofCapture?> _askProofOfDelivery() async {
    final l10n = AppLocalizations.of(context);
    // Plain fields with onChanged: a controller would be disposed while the
    // dialog is still animating out, which throws in debug builds.
    var name = '';
    var extra = '';
    final result = await showDialog<_ProofCapture>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(l10n.confirmDelivery),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              onChanged: (value) => name = value.trim(),
              textCapitalization: TextCapitalization.words,
              decoration: InputDecoration(
                labelText: l10n.receivedBy,
                hintText: l10n.receivedByHint,
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              onChanged: (value) => extra = value.trim(),
              maxLines: 2,
              decoration: InputDecoration(
                labelText: l10n.noteOptional,
                hintText: l10n.deliveredNoteHint,
              ),
            ),
            const SizedBox(height: 16),
            Text(
              l10n.collectedCash(_delivery.total, _delivery.currency),
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(l10n.cancel),
          ),
          FilledButton(
            onPressed: () {
              final proof = [
                if (name.isNotEmpty) '${l10n.receivedBy} $name.',
                if (extra.isNotEmpty) extra,
              ].join(' ');
              Navigator.of(context).pop(
                _ProofCapture(
                  recipient: name,
                  note: extra,
                  reason: proof.isEmpty ? l10n.deliveredSuccess : proof,
                ),
              );
            },
            child: Text(l10n.statusDelivered),
          ),
        ],
      ),
    );
    return result;
  }

  Future<void> _fail() async {
    final l10n = AppLocalizations.of(context);
    var value = '';
    final reason = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(l10n.reportProblem),
        content: TextField(
          onChanged: (text) => value = text.trim(),
          autofocus: true,
          maxLines: 3,
          decoration: InputDecoration(
            labelText: l10n.whatHappened,
            hintText: l10n.problemHint,
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(l10n.cancel),
          ),
          FilledButton(
            onPressed: () {
              if (value.isEmpty) return;
              Navigator.of(context).pop(value);
            },
            child: Text(l10n.report),
          ),
        ],
      ),
    );
    if (reason == null || reason.isEmpty) return;
    await _transition(DeliveryStatus.failed, reason: reason);
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    final next = _delivery.status.next;
    return Scaffold(
      appBar: AppBar(
        title: Text(l10n.deliveryTitle),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back),
          onPressed: () => context.go('/courier'),
        ),
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _delivery.deliveryAddress,
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  Text(l10n.orderLabel(_shortId(_delivery.orderId))),
                  Text(
                    l10n.collectAmount(_delivery.total, _delivery.currency),
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  if (_delivery.customerNote != null) ...[
                    const SizedBox(height: 8),
                    Text(l10n.notePrefix(_delivery.customerNote!)),
                  ],
                  const SizedBox(height: 8),
                  Text(
                    l10n.statusPrefix(
                      _delivery.status.wire.replaceAll('_', ' '),
                    ),
                    style: const TextStyle(color: SofraColors.muted),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
          if (_delivery.location != null)
            Card(
              child: ListTile(
                leading: const Icon(Icons.place_outlined),
                title: Text(
                  l10n.lastPosition(
                    _delivery.location!.latitude.toStringAsFixed(5),
                    _delivery.location!.longitude.toStringAsFixed(5),
                  ),
                ),
                subtitle: Text(
                  _delivery.locationIsStale
                      ? l10n.positionNotUpdated
                      : l10n.liveTrackingOn,
                ),
                trailing: IconButton(
                  tooltip: l10n.sendLocationNow,
                  icon: const Icon(Icons.my_location),
                  onPressed: _busy ? null : () => _pingOnce(reportErrors: true),
                ),
              ),
            ),
          if (_error != null) ...[
            const SizedBox(height: 12),
            Text(_error!, style: const TextStyle(color: SofraColors.danger)),
          ],
          if (_status != null) ...[
            const SizedBox(height: 12),
            Text(_status!, style: const TextStyle(color: SofraColors.success)),
          ],
          const SizedBox(height: 16),
          if (next != null)
            FilledButton.icon(
              onPressed: _busy ? null : () => _advance(next),
              icon: const Icon(Icons.check),
              label: Text(_labelFor(next, l10n)),
            ),
          if (_delivery.status.isActive) ...[
            const SizedBox(height: 8),
            OutlinedButton(
              onPressed: _busy ? null : _fail,
              style: OutlinedButton.styleFrom(
                foregroundColor: SofraColors.danger,
              ),
              child: Text(l10n.reportProblem),
            ),
            const SizedBox(height: 8),
            TextButton.icon(
              onPressed: _busy ? null : () => _pingOnce(reportErrors: true),
              icon: const Icon(Icons.gps_fixed),
              label: Text(l10n.shareLocationNow),
            ),
          ],
        ],
      ),
    );
  }

  String _labelFor(DeliveryStatus next, AppLocalizations l10n) =>
      switch (next) {
        DeliveryStatus.headingToRestaurant => l10n.startToRestaurant,
        DeliveryStatus.pickedUp => l10n.iPickedUp,
        DeliveryStatus.headingToCustomer => l10n.startToCustomer,
        DeliveryStatus.delivered => l10n.deliveredCollectCash,
        _ => l10n.continueLabel,
      };

  String _shortId(String id) =>
      id.length <= 8 ? id : id.substring(0, 8).toUpperCase();
}

class _ProofCapture {
  const _ProofCapture({
    required this.recipient,
    required this.note,
    required this.reason,
  });

  final String recipient;
  final String note;
  final String reason;
}
