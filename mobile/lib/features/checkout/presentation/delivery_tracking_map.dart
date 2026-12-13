import 'dart:async';

import 'package:flutter/material.dart';

import '../../../core/sofra_map.dart';
import '../models/order_record.dart';

/// Customer live tracking on the SOFRA dark 3D map.
/// Shows only server facts: destination pin, courier latest real fix,
/// recorded trail, and server ETA/distance when present. No invented position.
class DeliveryTrackingMap extends StatefulWidget {
  const DeliveryTrackingMap({
    super.key,
    required this.tracking,
    this.height = 300,
    this.now,
    // Back-compat: old flutter_map test hooks (ignored by MapLibre renderer).
    this.tileProvider,
    this.tileConfig,
  });

  final DeliveryTracking tracking;
  final double height;
  final DateTime? now;
  final Object? tileProvider;
  final Object? tileConfig;

  static const String noDestinationMessage =
      'لا يتوفر عنوان على الخريطة لهذا الطلب.';
  static const String waitingForCourierMessage =
      'بانتظار أول إشارة موقع من المندوب.';

  @override
  State<DeliveryTrackingMap> createState() => _DeliveryTrackingMapState();
}

class _DeliveryTrackingMapState extends State<DeliveryTrackingMap> {
  bool _perspective = true;
  final _mapKey = GlobalKey<SofraMapState>();

  List<(double, double)> get _trail => [
    for (final ping in widget.tracking.pings)
      if (ping.latitude.abs() <= 90 &&
          ping.longitude.abs() <= 180 &&
          !(ping.latitude == 0 && ping.longitude == 0))
        (ping.latitude, ping.longitude),
  ];

  (double, double) get _destination =>
      (widget.tracking.deliveryLatitude!, widget.tracking.deliveryLongitude!);

  (double, double)? get _courierFix => widget.tracking.hasCourierLocation
      ? (
          widget.tracking.latestLocation!.latitude,
          widget.tracking.latestLocation!.longitude,
        )
      : null;

    String? get _statusLine {
    if (!widget.tracking.hasDestination) return null;
    if (widget.tracking.estimatedMinutesRemaining != null) {
      return 'الوقت التقديري للوصول: ${widget.tracking.estimatedMinutesRemaining} دقيقة (تقدير خادم)';
    }
    if (widget.tracking.remainingDistanceM != null) {
      final m = widget.tracking.remainingDistanceM!;
      final distance = m < 1000 ? '$m م' : '${(m / 1000).toStringAsFixed(1)} كم';
      return 'المسافة المتبقية: $distance (خط مباشر)';
    }
    return null;
  }

    String? get _staleLine {
    if (!widget.tracking.hasDestination || !widget.tracking.hasCourierLocation) return null;
    if (!widget.tracking.isLocationStale(now: widget.now)) return null;
    final age = widget.tracking.locationAge(now: widget.now);
    if (age == null) return 'تعذّر تحديد وقت آخر إشارة موقع للمندوب.';
    final minutes = age.inMinutes < 1 ? 1 : age.inMinutes;
    return 'آخر إشارة موقع من المندوب قبل $minutes دقيقة؛ قد لا تمثل الموقع الحالي.';
  }

  String get _stageLabel {
    return switch (widget.tracking.state) {
      'preparing' => 'جاري تجهيز الطلب',
      'ready' => 'الطلب جاهز للاستلام',
      'accepted' || 'assigned' => 'المندوب استلم الطلب',
      'picked_up' => 'المندوب في الطريق',
      'arrived' => 'المندوب وصل إلى الوجهة',
      'delivered' => 'تم التسليم',
      _ => widget.tracking.state,
    };
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.tracking.hasDestination) {
      return const Padding(
        padding: EdgeInsets.symmetric(vertical: 6),
        child: Text(
          DeliveryTrackingMap.noDestinationMessage,
          style: TextStyle(fontSize: 12, color: Color(0xFF65756D)),
        ),
      );
    }
    final courier = _courierFix;
    final trail = _trail;
    final dest = _destination;
    final stale = _staleLine != null;
    final routePoints = <(double, double)>[
      ?courier,
      ...trail,
      dest,
    ];
    final route = <(double, double)>[];
    for (final p in routePoints) {
      if (route.isEmpty || route.last != p) route.add(p);
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        ClipRRect(
          borderRadius: BorderRadius.circular(20),
          child: SizedBox(
            height: widget.height,
            child: Stack(
              children: [
                SofraMap(
                  key: _mapKey,
                  centerLat: dest.$1,
                  centerLon: dest.$2,
                  zoom: courier == null ? 15 : 14.5,
                  pitch: _perspective ? 50 : 0,
                  route: route.length >= 2 ? route : null,
                  markers: [
                    (
                      dest.$1,
                      dest.$2,
                      Icons.location_on,
                      SofraMapTheme.routeGold,
                      'العميل',
                    ),
                    if (courier != null)
                      (
                        courier.$1,
                        courier.$2,
                        Icons.delivery_dining,
                        stale
                            ? const Color(0xFFE8B06A)
                            : SofraMapTheme.textWarm,
                        'المندوب',
                      ),
                  ],
                ),
                PositionedDirectional(
                  end: 10,
                  top: 10,
                  child: _ActionPill(
                    icon: _perspective
                        ? Icons.map_outlined
                        : Icons.view_in_ar_outlined,
                    label: _perspective ? 'علوي' : '3D',
                    onTap: () {
                      final next = !_perspective;
                      setState(() => _perspective = next);
                      unawaited(
                        _mapKey.currentState?.animatePitch(next ? 50 : 0),
                      );
                    },
                  ),
                ),
                PositionedDirectional(
                  start: 10,
                  end: 10,
                  bottom: 10,
                  child: DeliveryInfoCard(
                    children: [
                      Row(
                        children: [
                          Container(
                            width: 8,
                            height: 8,
                            decoration: BoxDecoration(
                              color: stale
                                  ? const Color(0xFFE8B06A)
                                  : const Color(0xFF7ED9B5),
                              shape: BoxShape.circle,
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              _stageLabel,
                              style: const TextStyle(
                                color: SofraMapTheme.textWarm,
                                fontWeight: FontWeight.w800,
                                fontSize: 14,
                              ),
                            ),
                          ),
                        ],
                      ),
                      if (_statusLine != null) ...[
                        const SizedBox(height: 6),
                        Text(
                          _statusLine!,
                          style: const TextStyle(
                            color: SofraMapTheme.routeGold,
                            fontSize: 12,
                          ),
                        ),
                      ],
                      if (widget.tracking.courier.phone.isNotEmpty) ...[
                        const SizedBox(height: 4),
                        Text(
                          'المندوب: ${widget.tracking.courier.phone}',
                          style: const TextStyle(
                            color: SofraMapTheme.textMuted,
                            fontSize: 12,
                          ),
                        ),
                      ],
                      if (_staleLine != null) ...[
                        const SizedBox(height: 6),
                        Text(
                          _staleLine!,
                          style: const TextStyle(
                            color: Color(0xFFE8B06A),
                            fontSize: 12,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
        if (courier == null)
          const Padding(
            padding: EdgeInsets.only(top: 8),
            child: Text(
              DeliveryTrackingMap.waitingForCourierMessage,
              style: TextStyle(fontSize: 12, color: Color(0xFF65756D)),
            ),
          ),
      ],
    );
  }
}

class _ActionPill extends StatelessWidget {
  const _ActionPill({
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
                fontWeight: FontWeight.w700,
              ),
            ),
          ],
        ),
      ),
    ),
  );
}
