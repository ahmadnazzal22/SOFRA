import 'package:flutter/foundation.dart';

/// Tile endpoint configured at build time with
/// `--dart-define=SOFRA_TILE_URL=https://…/{z}/{x}/{y}.png`.
///
/// The OpenStreetMap tile service is used for local development only: its
/// official tile usage policy (https://operations.osmfoundation.org/policies/tiles/)
/// forbids apps from embedding `tile.openstreetmap.org` without permission and
/// expects a low request volume. Production builds must point this define at a
/// licensed provider (for example MapTiler or Mapbox), and the attribution
/// below must name that provider.
const String configuredTileUrl = String.fromEnvironment(
  'SOFRA_TILE_URL',
  defaultValue: '',
);

const String configuredTileAttribution = String.fromEnvironment(
  'SOFRA_TILE_ATTRIBUTION',
  defaultValue: '',
);

const String osmTileUrl = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const String osmAttribution = '© OpenStreetMap contributors';

@immutable
class TileConfig {
  const TileConfig({
    required this.urlTemplate,
    required this.attribution,
    required this.usesCommunityServer,
  });

  final String urlTemplate;
  final String attribution;

  /// True when the build is pointed at OSM's shared community servers, which
  /// is acceptable for development but not for a published app.
  final bool usesCommunityServer;
}

/// Resolves the tile configuration for this build.
///
/// A configured URL without an attribution is a configuration error: the
/// provider's licence requires visible attribution, so the build fails closed
/// instead of rendering unattributed tiles.
TileConfig resolveTileConfig({
  String url = configuredTileUrl,
  String attribution = configuredTileAttribution,
  bool isRelease = kReleaseMode,
}) {
  final trimmedUrl = url.trim();
  if (trimmedUrl.isEmpty) {
    // OSM's tile policy forbids shipping an app against its community
    // servers, so a release build without a licensed provider is a
    // configuration error rather than a silent policy breach.
    if (isRelease) {
      throw StateError(
        'SOFRA_TILE_URL is required for release builds: OSM community tiles '
        'are for development only and may not be embedded in a published app.',
      );
    }
    return const TileConfig(
      urlTemplate: osmTileUrl,
      attribution: osmAttribution,
      usesCommunityServer: true,
    );
  }
  final trimmedAttribution = attribution.trim();
  if (trimmedAttribution.isEmpty) {
    throw StateError(
      'SOFRA_TILE_ATTRIBUTION is required when SOFRA_TILE_URL is set; '
      'the tile provider licence requires visible attribution.',
    );
  }
  return TileConfig(
    urlTemplate: trimmedUrl,
    attribution: trimmedAttribution,
    usesCommunityServer: false,
  );
}
