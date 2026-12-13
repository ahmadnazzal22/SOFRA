import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:maplibre/maplibre.dart';

/// SOFRA premium dark 3D map identity (owner-approved spec 2026-12-10).
/// Tiles: OpenFreeMap planet vector tiles (no key). The bundled style file
/// recolors that source to the night identity and includes the real
/// `building-3d` fill-extrusion layer, so pitch shows true 3D buildings.
/// A commercial Stadia/MapTiler style URL can replace the asset later via
/// --dart-define=SOFRA_MAP_STYLE_URL=... (key stays out of the repo).
class SofraMapTheme {
  static const background = Color(0xFF111318);
  static const routeGold = Color(0xFFD6A85F);
  static const brandGreen = Color(0xFF174C3C);
  static const cardDark = Color(0xE61A1E26);
  static const textWarm = Color(0xFFF3EDE0);
  static const textMuted = Color(0xFFB9BDC7);
  static const attribution = '© OpenStreetMap contributors · OpenFreeMap';

  static MapStyle style() {
    const override = String.fromEnvironment('SOFRA_MAP_STYLE_URL');
    if (override.trim().isNotEmpty) return MapStyle.url(override.trim());
    return const MapStyle.asset('assets/map/sofra_dark.json');
  }
}

Geographic geo(double lat, double lon) => Geographic(lon: lon, lat: lat);

/// One MapLibre map with real pitch/bearing support.
class SofraMap extends StatefulWidget {
  const SofraMap({
    super.key,
    required this.centerLat,
    required this.centerLon,
    this.zoom = 15,
    this.pitch = 45,
    this.bearing = 0,
    this.route,
    this.markers = const [],
    this.onTapPoint,
    this.onController,
    this.enabled = true,
  });

  final double centerLat;
  final double centerLon;
  final double zoom;
  final double pitch;
  final double bearing;

  /// Gold route points as (lat, lon). Drawn only when >= 2 real points exist.
  final List<(double, double)>? route;

  /// (lat, lon, icon, color, label)
  final List<(double, double, IconData, Color, String)> markers;
  final void Function(double lat, double lon)? onTapPoint;
  final void Function(MapController controller)? onController;
  final bool enabled;

  @override
  State<SofraMap> createState() => SofraMapState();
}

class SofraMapState extends State<SofraMap> {
  MapController? _controller;
  bool _ready = false;

  /// Workaround for maplibre/flutter-maplibre#726 (fixed on main in PR #729,
  /// not yet in a published release as of 2026-12-10): the first map created
  /// in the first frame renders only at logical size. The maintainer's
  /// documented workaround is to create the map one frame later. We show the
  /// dark identity placeholder for one frame plus a short delay, then mount
  /// the real map. Verified on the API 37 emulator 2026-12-10: without the
  /// delay the map drew in the bottom-left corner; with it, full size.
  bool _mountedMap = false;

  @override
  void initState() {
    super.initState();
    // Tests use the stub below and must not wait for a real timer; the
    // delay only matters on a device with a native MapLibre view.
    final isTestEnv = Platform.environment.containsKey('FLUTTER_TEST');
    if (kDebugMode && isTestEnv) {
      _mountedMap = true;
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      await Future<void>.delayed(const Duration(milliseconds: 300));
      if (mounted) setState(() => _mountedMap = true);
    });
  }

  @override
  Widget build(BuildContext context) {
    final layers = <Layer>[];
    final route = widget.route;
    if (route != null && route.length >= 2) {
      final pts = [for (final p in route) geo(p.$1, p.$2)];
      layers.add(
        PolylineLayer(
          polylines: [Feature(geometry: LineString(PositionSeries.from(pts)))],
          color: const .literal(SofraMapTheme.routeGold),
          width: const .literal(5),
          opacity: const .literal(0.95),
        ),
      );
    }
    for (final m in widget.markers) {
      layers.add(
        MarkerLayer(
          points: [Feature(geometry: Point(geo(m.$1, m.$2)))],
          icon: .iconData(m.$3, color: m.$4),
          iconSize: const .literal(1.1),
          iconAllowOverlap: const .literal(true),
          iconAnchor: const .literal(IconAnchor.bottom),
          textField: .literal(m.$5),
          textAllowOverlap: const .literal(true),
          textIgnorePlacement: const .literal(true),
          textSize: const .literal(12),
          textColor: const .literal(SofraMapTheme.textWarm),
          textHaloColor: const .literal(SofraMapTheme.background),
          textHaloWidth: const .literal(2),
          textOffset: const .literal(Offset(0, -1.6)),
          iconPadding: const .literal([2]),
        ),
      );
    }
    // Widget tests run on a platform without a native MapLibre view.
    // Draw the same dark identity + real points without any tile request.
    // flutter_test reports android but has no native MapLibre view.
    final isTestEnv = Platform.environment.containsKey('FLUTTER_TEST');
    if (kDebugMode && isTestEnv) {
      return _TestMapStub(
        centerLat: widget.centerLat,
        centerLon: widget.centerLon,
        markers: widget.markers,
        route: widget.route,
        onTapPoint: widget.onTapPoint,
      );
    }
    return Stack(
      fit: StackFit.expand,
      children: [
        const ColoredBox(color: SofraMapTheme.background),
        if (_mountedMap)
          Positioned.fill(
            child: MapLibreMap(
            options: MapOptions(
              style: SofraMapTheme.style(),
              initCamera: CameraUpdate.position(
                center: geo(widget.centerLat, widget.centerLon),
                zoom: widget.zoom,
                pitch: widget.pitch,
                bearing: widget.bearing,
              ),
              minZoom: 3,
              maxZoom: 19,
              maxPitch: 60,
              gestures: widget.enabled
                  ? const MapGestures()
                  : const MapGestures.none(),
            ),
            layers: layers,
            onMapCreated: (c) {
              _controller = c;
              widget.onController?.call(c);
            },
            onStyleLoaded: (_) {
              if (mounted && !_ready) setState(() => _ready = true);
            },
            onClick: widget.onTapPoint == null
                ? null
                  : (e) => widget.onTapPoint!(e.point.lat, e.point.lon),
            ),
          ),
        if (!_ready)
          const PositionedDirectional(
            start: 10,
            top: 10,
            child: _LoadingPill(),
          ),
        const PositionedDirectional(
          end: 8,
          bottom: 6,
          child: _AttributionPill(),
        ),
      ],
    );
  }

  /// Smooth recenter animation (no jumps). Called by parents via a
  /// [GlobalKey<SofraMapState>]: the State is reachable from the tree.
  Future<void> flyTo(double lat, double lon, {double? zoom, double? pitch}) {
    final c = _controller;
    if (c == null) return Future.value();
    return c.animateCamera(
      CameraUpdate.position(center: geo(lat, lon), zoom: zoom, pitch: pitch),
    );
  }

  /// Animate the pitch (3D <-> top view) around the current centre.
  /// `CameraUpdate` has no pitch-only factory in 0.4.x, so recenter on the
  /// current point with the new pitch via `animateCamera`.
  Future<void> animatePitch(double pitch) async {
    final c = _controller;
    if (c == null) return;
    final camera = c.getCamera();
    await c.animateCamera(
      CameraUpdate.position(
        center: camera.center,
        zoom: camera.zoom,
        pitch: pitch,
        bearing: camera.bearing,
      ),
    );
  }
}

class _LoadingPill extends StatelessWidget {
  const _LoadingPill();
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
    decoration: BoxDecoration(
      color: SofraMapTheme.cardDark,
      borderRadius: BorderRadius.circular(999),
    ),
    child: const Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        SizedBox(
          width: 14,
          height: 14,
          child: CircularProgressIndicator(
            strokeWidth: 2,
            color: SofraMapTheme.routeGold,
          ),
        ),
        SizedBox(width: 8),
        Text(
          'جارٍ تحميل الخريطة…',
          style: TextStyle(color: SofraMapTheme.textWarm, fontSize: 11),
        ),
      ],
    ),
  );
}

class _AttributionPill extends StatelessWidget {
  const _AttributionPill();
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
    decoration: BoxDecoration(
      color: const Color(0xB3111318),
      borderRadius: BorderRadius.circular(8),
    ),
    child: const Text(
      SofraMapTheme.attribution,
      style: TextStyle(color: SofraMapTheme.textMuted, fontSize: 9),
    ),
  );
}

/// Expandable dark glass bottom card for delivery info (spec section 6).
class DeliveryInfoCard extends StatelessWidget {
  const DeliveryInfoCard({
    super.key,
    required this.children,
    this.collapsedHeight,
  });
  final List<Widget> children;
  final double? collapsedHeight;
  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: SofraMapTheme.cardDark,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0x33D6A85F)),
        boxShadow: const [
          BoxShadow(
            color: Color(0x66000000),
            blurRadius: 18,
            offset: Offset(0, 6),
          ),
        ],
      ),
      child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: collapsedHeight ?? 150),
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(16, 10, 16, 14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: children,
          ),
        ),
      ),
    );
  }
}

class _TestMapStub extends StatelessWidget {
  const _TestMapStub({
    required this.centerLat,
    required this.centerLon,
    required this.markers,
    this.route,
    this.onTapPoint,
  });
  final double centerLat;
  final double centerLon;
  final List<(double, double, IconData, Color, String)> markers;
  final List<(double, double)>? route;
  final void Function(double lat, double lon)? onTapPoint;
  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTapDown: onTapPoint == null
          ? null
          : (_) => onTapPoint!(centerLat, centerLon),
      child: Container(
        color: SofraMapTheme.background,
        child: Stack(
          children: [
            const Positioned.fill(
              child: IgnorePointer(child: CustomPaint(painter: _GridPainter())),
            ),
            PositionedDirectional(
              start: 12,
              top: 12,
              child: Text(
                '3D map preview',
                style: TextStyle(color: SofraMapTheme.routeGold, fontSize: 11),
              ),
            ),
            for (final m in markers)
              PositionedDirectional(
                start: 12 + (markers.indexOf(m) * 10).toDouble(),
                top: 36 + (markers.indexOf(m) * 26).toDouble(),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(m.$3, color: m.$4, size: 20),
                    const SizedBox(width: 4),
                    Text(
                      m.$5,
                      style: const TextStyle(
                        color: SofraMapTheme.textWarm,
                        fontSize: 11,
                      ),
                    ),
                  ],
                ),
              ),
            if (route != null && route!.length >= 2)
              const PositionedDirectional(
                end: 12,
                bottom: 28,
                child: Icon(Icons.route, color: SofraMapTheme.routeGold),
              ),
          ],
        ),
      ),
    );
  }
}

class _GridPainter extends CustomPainter {
  const _GridPainter();
  @override
  void paint(Canvas canvas, Size size) {
    final p = Paint()
      ..color = const Color(0x22D6A85F)
      ..strokeWidth = 0.5;
    for (double x = 0; x < size.width; x += 28) {
      canvas.drawLine(Offset(x, 0), Offset(x + 30, size.height), p);
    }
    for (double y = 0; y < size.height; y += 28) {
      canvas.drawLine(Offset(0, y), Offset(size.width, y), p);
    }
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
