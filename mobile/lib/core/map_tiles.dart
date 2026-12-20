import 'package:flutter/foundation.dart';

/// Tile source for every map in the app.
///
/// The OpenStreetMap Foundation's tile policy asks apps not to ship against its
/// public tile server and recommends keeping the tile URL configurable "without
/// needing a software update". Both are enforced here:
///
/// * A release build without a configured provider is **not** configured: the
///   map draws its geometry over a labelled grey panel instead of tiles, so a
///   policy-violating build cannot ship by accident. Debug/profile builds may
///   use the public OSM server for local work.
/// * The provider is chosen at build time, never in the repo:
///   `--dart-define=SOFRA_TILE_PROVIDER=stadia --dart-define=SOFRA_TILE_API_KEY=...`
///   (or `SOFRA_TILE_URL` for a self-hosted server, which needs no key).
///
/// Recommended provider: Stadia Maps (Starter plan, commercial use allowed);
/// Geoapify's free tier is the zero-cost start. The evaluation, licences and
/// prices are in `backend/docs/map_and_routing_providers.md`.
enum MapTileProvider {
  osm('osm'),
  stadia('stadia'),
  maptiler('maptiler'),
  geoapify('geoapify'),
  custom('custom');

  const MapTileProvider(this.id);

  final String id;

  static MapTileProvider? byId(String? value) {
    if (value == null) return null;
    for (final provider in values) {
      if (provider.id == value.toLowerCase()) return provider;
    }
    return null;
  }
}

class MapTileConfig {
  const MapTileConfig({
    required this.provider,
    required this.urlTemplate,
    required this.attribution,
    required this.apiKey,
    required this.isConfigured,
  });

  final MapTileProvider? provider;
  final String urlTemplate;
  final String attribution;
  final String apiKey;
  final bool isConfigured;

  /// The template with `{key}` substituted when a key is configured.
  ///
  /// Never log this value: it carries the provider key.
  String get resolvedUrlTemplate =>
      apiKey.isEmpty ? urlTemplate : urlTemplate.replaceAll('{key}', apiKey);

  /// Never prints the provider key: configurations end up in logs and crash
  /// reports, and a key in a log is a leaked key.
  @override
  String toString() =>
      'MapTileConfig(provider: ${provider?.id}, configured: $isConfigured, '
      'key: ${apiKey.isEmpty ? 'none' : 'set'})';

  static const String osmAttribution = '© OpenStreetMap contributors';

  static const Map<String, String> _templates = {
    'stadia':
        'https://tiles.stadiamaps.com/tiles/alidade_smooth/{z}/{x}/{y}.png'
        '?api_key={key}',
    'maptiler':
        'https://api.maptiler.com/maps/streets-v2/{z}/{x}/{y}.png?key={key}',
    'geoapify':
        'https://maps.geoapify.com/v1/tile/osm-carto/{z}/{x}/{y}.png'
        '?apiKey={key}',
    'osm': 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  };

  static const Map<String, String> _attributions = {
    'stadia': '© Stadia Maps © OpenMapTiles © OpenStreetMap contributors',
    'maptiler': '© MapTiler © OpenStreetMap contributors',
    'geoapify': 'Powered by Geoapify | © OpenStreetMap contributors',
    'osm': osmAttribution,
  };

  /// Providers that need no key at all: a self-hosted server for raster tiles.
  static bool needsKey(MapTileProvider provider) =>
      provider != MapTileProvider.osm && provider != MapTileProvider.custom;

  /// Reads the build configuration.
  ///
  /// [releaseMode] is injectable so tests can check the release rule without a
  /// release build.
  factory MapTileConfig.fromEnvironment({
    String providerId = const String.fromEnvironment('SOFRA_TILE_PROVIDER'),
    String urlOverride = const String.fromEnvironment('SOFRA_TILE_URL'),
    String apiKey = const String.fromEnvironment('SOFRA_TILE_API_KEY'),
    bool releaseMode = kReleaseMode,
  }) {
    final provider = MapTileProvider.byId(providerId);
    final customUrl = urlOverride.trim();

    if (customUrl.isNotEmpty) {
      final isPublicOsm = customUrl.contains('tile.openstreetmap.org');
      // A release build only talks to a custom server over TLS: platform
      // cleartext blocking would leave the map silently empty, so an insecure
      // URL counts as "not configured" and says so.
      final insecure = !customUrl.startsWith('https://');
      return MapTileConfig(
        provider: isPublicOsm ? MapTileProvider.osm : MapTileProvider.custom,
        urlTemplate: customUrl,
        attribution: isPublicOsm
            ? osmAttribution
            : '© OpenStreetMap contributors',
        apiKey: isPublicOsm ? '' : apiKey.trim(),
        isConfigured: !(releaseMode && (isPublicOsm || insecure)),
      );
    }

    final resolved = provider ?? MapTileProvider.osm;
    final template = _templates[resolved.id]!;
    final needsKey = MapTileConfig.needsKey(resolved);
    final key = apiKey.trim();
    // A release build must name its provider and, where the provider requires
    // one, its key. Otherwise it stays unconfigured (fail closed) rather than
    // falling back to a server that forbids production use.
    final configured = releaseMode
        ? resolved != MapTileProvider.osm && (!needsKey || key.isNotEmpty)
        : resolved == MapTileProvider.osm || !needsKey || key.isNotEmpty;
    return MapTileConfig(
      provider: resolved,
      urlTemplate: template,
      attribution: _attributions[resolved.id]!,
      apiKey: key,
      isConfigured: configured,
    );
  }

  /// The configuration this build runs with.
  static final MapTileConfig instance = MapTileConfig.fromEnvironment();

  /// Identifies the app to the tile server, as tile policies require. Must match
  /// the Android applicationId so a provider can reach the app's owner.
  static const String userAgent = 'com.sofra.sofra_client';

  /// Shown instead of a blank map when the build has no approved tile source.
  static const String notConfiguredMessage =
      'الخريطة غير مهيّأة لهذه النسخة. حدّد مزوّد البلاطات عند البناء.';
}
