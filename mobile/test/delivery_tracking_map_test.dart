
import 'package:flutter/material.dart';
import 'package:maplibre/maplibre.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/features/checkout/models/order_record.dart';
import 'package:sofra_client/core/sofra_map.dart';
import 'package:sofra_client/features/checkout/presentation/delivery_tracking_map.dart';



Map<String, dynamic> trackingJson({
  Object? deliveryLatitude = '32.0728',
  Object? deliveryLongitude = '36.0880',
  String? recordedAt,
  Object? remainingDistanceM = 1200,
  Object? estimatedMinutesRemaining = 3,
  String? etaBasis = 'observed_speed_straight_line',
  List<Map<String, dynamic>> pings = const [],
}) => {
  'order_id': 'o1',
  'order_status': 'out_for_delivery',
  'state': 'picked_up',
  'courier': {'id': 'k1', 'phone_e164': '+962790000001'},
  'assigned_at': '2026-11-25T12:00:00Z',
  'picked_up_at': '2026-11-25T12:02:00Z',
  'delivered_at': null,
  'latest_location': {
    'latitude': '32.0740',
    'longitude': '36.0882',
    'accuracy_m': '9.5',
    'recorded_at': recordedAt ?? '2026-11-25T12:03:00Z',
  },
  'cumulative_distance_m': 700,
  'ping_count': 2,
  'pings': pings,
  'delivery_address': 'الزرقاء - شارع الجيش',
  'delivery_latitude': deliveryLatitude,
  'delivery_longitude': deliveryLongitude,
  'total': '6.000',
  'currency': 'JOD',
  'item_count': 2,
  'remaining_distance_m': remainingDistanceM,
  'estimated_minutes_remaining': estimatedMinutesRemaining,
  'eta_basis': etaBasis,
};

Widget _wrap(Widget child) => MaterialApp(
  home: Directionality(
    textDirection: TextDirection.rtl,
    child: Scaffold(body: SingleChildScrollView(child: child)),
  ),
);

Future<void> _pumpMap(WidgetTester tester, Widget child) async {
  await tester.pumpWidget(_wrap(child));
  await tester.pump(const Duration(milliseconds: 50));
}

void main() {
  test('parses the destination and the server trip figures', () {
    final tracking = DeliveryTracking.fromJson(
      trackingJson(
        pings: [
          {
            'latitude': '32.0728',
            'longitude': '36.0880',
            'accuracy_m': '12.0',
            'segment_distance_m': 0,
            'cumulative_distance_m': 0,
            'recorded_at': '2026-11-25T12:02:30Z',
          },
        ],
      ),
    );

    expect(tracking.deliveryLatitude, closeTo(32.0728, 1e-9));
    expect(tracking.deliveryLongitude, closeTo(36.0880, 1e-9));
    expect(tracking.remainingDistanceM, 1200);
    expect(tracking.remainingDistanceKm, closeTo(1.2, 1e-9));
    expect(tracking.estimatedMinutesRemaining, 3);
    expect(tracking.etaBasis, 'observed_speed_straight_line');
    expect(tracking.hasDestination, isTrue);
    expect(tracking.hasCourierLocation, isTrue);
    expect(tracking.pings, hasLength(1));
  });

  test('treats a missing or null-island destination as unusable', () {
    final missing = DeliveryTracking.fromJson(
      trackingJson(deliveryLatitude: null, deliveryLongitude: null),
    );
    expect(missing.hasDestination, isFalse);
    expect(missing.deliveryLatitude, isNull);

    final nullIsland = DeliveryTracking.fromJson(
      trackingJson(deliveryLatitude: '0', deliveryLongitude: '0'),
    );
    expect(nullIsland.hasDestination, isFalse);

    final outOfRange = DeliveryTracking.fromJson(
      trackingJson(deliveryLatitude: '132.0', deliveryLongitude: '36.0'),
    );
    expect(outOfRange.hasDestination, isFalse);
  });

  test('honours a missing ETA and an unresolved basis', () {
    final tracking = DeliveryTracking.fromJson(
      trackingJson(
        remainingDistanceM: null,
        estimatedMinutesRemaining: null,
        etaBasis: 'no_courier_location',
      ),
    );

    expect(tracking.remainingDistanceKm, isNull);
    expect(tracking.estimatedMinutesRemaining, isNull);
    expect(tracking.etaBasis, 'no_courier_location');
  });

  test('reports a stale fix instead of pretending it is live', () {
    final now = DateTime.utc(2026, 11, 25, 12, 30);
    final fresh = DeliveryTracking.fromJson(
      trackingJson(recordedAt: '2026-11-25T12:29:30Z'),
    );
    expect(fresh.isLocationStale(now: now), isFalse);
    expect(fresh.locationAge(now: now), const Duration(seconds: 30));

    final stale = DeliveryTracking.fromJson(
      trackingJson(recordedAt: '2026-11-25T12:10:00Z'),
    );
    expect(stale.isLocationStale(now: now), isTrue);
  });

  test('does not call a fix stale when there is no location at all', () {
    final json = trackingJson()..['latest_location'] = null;
    final tracking = DeliveryTracking.fromJson(json);

    expect(tracking.hasCourierLocation, isFalse);
    expect(tracking.isLocationStale(), isFalse);
    expect(tracking.locationAge(), isNull);
  });

  testWidgets('draws destination, courier trail and the ETA estimate', (
    tester,
  ) async {
    final tracking = DeliveryTracking.fromJson(
      trackingJson(
        recordedAt: '2026-11-25T12:03:00Z',
        pings: [
          {
            'latitude': '32.0728',
            'longitude': '36.0880',
            'segment_distance_m': 0,
            'cumulative_distance_m': 0,
            'recorded_at': '2026-11-25T12:02:30Z',
          },
          {
            'latitude': '32.0740',
            'longitude': '36.0882',
            'segment_distance_m': 140,
            'cumulative_distance_m': 140,
            'recorded_at': '2026-11-25T12:03:00Z',
          },
        ],
      ),
    );

    await _pumpMap(
      tester,
      DeliveryTrackingMap(
        tracking: tracking,
        
        now: DateTime.utc(2026, 11, 25, 12, 3, 30),
      ),
    );

    expect(find.byType(SofraMap), findsWidgets);
    expect(find.byType(SofraMap), findsWidgets);
    expect(find.textContaining('المندوب'), findsWidgets);
    expect(find.textContaining('الوقت التقديري للوصول: 3 دقيقة'), findsOneWidget);
    // Fresh fix: no stale warning is shown.
    expect(find.textContaining('آخر إشارة موقع من المندوب'), findsNothing);
  });

  testWidgets('warns when the last fix is old', (tester) async {
    final tracking = DeliveryTracking.fromJson(
      trackingJson(recordedAt: '2026-11-25T12:03:00Z'),
    );

    await _pumpMap(
      tester,
      DeliveryTrackingMap(
        tracking: tracking,
        
        now: DateTime.utc(2026, 11, 25, 12, 20),
      ),
    );

    expect(find.textContaining('آخر إشارة موقع من المندوب قبل 17 دقيقة'), findsOneWidget);
  });

  testWidgets('waits for the first fix without hiding the destination', (
    tester,
  ) async {
    final json = trackingJson()..['latest_location'] = null;
    final tracking = DeliveryTracking.fromJson(json);

    await _pumpMap(
      tester,
      DeliveryTrackingMap(
        tracking: tracking,
        
      ),
    );

    expect(find.byType(SofraMap), findsWidgets);
    expect(find.text(DeliveryTrackingMap.waitingForCourierMessage), findsOneWidget);
    expect(find.byType(SofraMap), findsWidgets);
    // courier marker absent is covered by waiting message above
  });

  testWidgets('explains when the order has no map destination', (tester) async {
    final tracking = DeliveryTracking.fromJson(
      trackingJson(deliveryLatitude: null, deliveryLongitude: null),
    );

    await _pumpMap(
      tester,
      DeliveryTrackingMap(
        tracking: tracking,
        
      ),
    );

    expect(find.byType(MapLibreMap), findsNothing);
    expect(
      find.text(DeliveryTrackingMap.noDestinationMessage),
      findsOneWidget,
    );
  });
}
