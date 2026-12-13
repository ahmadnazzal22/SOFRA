import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/core/map_tiles.dart';
import 'package:sofra_client/features/checkout/models/order_record.dart';
import 'package:sofra_client/core/sofra_map.dart';
import 'package:sofra_client/features/checkout/presentation/delivery_tracking_map.dart';

/// The tile source is a licensing decision, so the rules that keep a release
/// build from shipping against the public OSM server are pinned here.
void main() {
  group('build configuration', () {
    test('debug without a provider stays on the OSM development server', () {
      final config = MapTileConfig.fromEnvironment(releaseMode: false);

      expect(config.provider, MapTileProvider.osm);
      expect(config.isConfigured, isTrue);
      expect(config.resolvedUrlTemplate, contains('tile.openstreetmap.org'));
      expect(config.attribution, MapTileConfig.osmAttribution);
      expect(config.apiKey, isEmpty);
    });

    test('a release build without a provider is not configured', () {
      final config = MapTileConfig.fromEnvironment(releaseMode: true);

      expect(config.isConfigured, isFalse);
      // The template still exists for diagnostics, but nothing draws it.
      expect(config.resolvedUrlTemplate, contains('tile.openstreetmap.org'));
    });

    test('a release build with a keyed provider is configured', () {
      final config = MapTileConfig.fromEnvironment(
        providerId: 'stadia',
        apiKey: 'test-key',
        releaseMode: true,
      );

      expect(config.provider, MapTileProvider.stadia);
      expect(config.isConfigured, isTrue);
      expect(config.resolvedUrlTemplate, contains('stadiamaps.com'));
      expect(config.resolvedUrlTemplate, contains('api_key=test-key'));
      expect(config.attribution, contains('Stadia Maps'));
      expect(config.attribution, contains('OpenStreetMap'));
    });

    test('a keyed provider without a key is not configured', () {
      final config = MapTileConfig.fromEnvironment(
        providerId: 'maptiler',
        releaseMode: true,
      );

      expect(config.isConfigured, isFalse);
    });

    test(
      'the provider name is case-insensitive and unknown names fail closed',
      () {
        expect(
          MapTileConfig.fromEnvironment(
            providerId: 'GeoApify',
            apiKey: 'k',
            releaseMode: true,
          ).provider,
          MapTileProvider.geoapify,
        );
        final unknown = MapTileConfig.fromEnvironment(
          providerId: 'not-a-provider',
          apiKey: 'k',
          releaseMode: true,
        );
        expect(unknown.provider, MapTileProvider.osm);
        expect(unknown.isConfigured, isFalse);
      },
    );

    test('a self-hosted server needs no key and is allowed in release', () {
      final config = MapTileConfig.fromEnvironment(
        urlOverride: 'https://tiles.example.org/{z}/{x}/{y}.png',
        releaseMode: true,
      );

      expect(config.provider, MapTileProvider.custom);
      expect(config.isConfigured, isTrue);
      expect(config.resolvedUrlTemplate, isNot(contains('{key}')));
    });

    test('pointing a release build at the public OSM server fails closed', () {
      final config = MapTileConfig.fromEnvironment(
        urlOverride: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
        releaseMode: true,
      );

      expect(config.provider, MapTileProvider.osm);
      expect(config.isConfigured, isFalse);
    });

    test('the user agent matches the installed Android applicationId', () {
      expect(MapTileConfig.userAgent, 'com.sofra.sofra_client');
    });

    test('a cleartext custom server is refused in release', () {
      expect(
        MapTileConfig.fromEnvironment(
          urlOverride: 'http://tiles.example.org/{z}/{x}/{y}.png',
          releaseMode: true,
        ).isConfigured,
        isFalse,
      );
      // Local development against an HTTP server stays possible.
      expect(
        MapTileConfig.fromEnvironment(
          urlOverride: 'http://10.0.2.2:8080/{z}/{x}/{y}.png',
          releaseMode: false,
        ).isConfigured,
        isTrue,
      );
    });

    test('printing a configuration never reveals the provider key', () {
      final config = MapTileConfig.fromEnvironment(
        providerId: 'stadia',
        apiKey: 'super-secret-key',
        releaseMode: true,
      );

      expect(config.resolvedUrlTemplate, contains('super-secret-key'));
      expect(config.toString(), isNot(contains('super-secret-key')));
      expect(config.toString(), contains('key: set'));
    });
  });

  group('customer tracking map (MapLibre 3D)', () {
    testWidgets('shows SOFRA attribution on the dark map', (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: DeliveryTrackingMap(tracking: _tracking()),
          ),
        ),
      );
      await tester.pump();
      expect(find.byType(SofraMap), findsWidgets);
    });
  });
}

DeliveryTracking _tracking() => DeliveryTracking(
  orderId: 'o1',
  orderStatus: 'out_for_delivery',
  state: 'picked_up',
  courier: const CourierInfo(id: 'k1', phone: '+962790000001'),
  assignedAt: '2026-11-25T12:00:00Z',
  deliveryAddress: 'x',
  deliveryLatitude: 32.0728,
  deliveryLongitude: 36.0880,
  estimatedMinutesRemaining: 4,
  etaBasis: 'observed_speed_straight_line',
);
