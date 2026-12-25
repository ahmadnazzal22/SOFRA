import 'package:flutter_test/flutter_test.dart';

import 'package:sofra_client/features/location/data/tile_config.dart';

void main() {
  test('falls back to the OSM community server for development', () {
    final config = resolveTileConfig(url: '  ', attribution: '');

    expect(config.urlTemplate, osmTileUrl);
    expect(config.attribution, osmAttribution);
    expect(config.usesCommunityServer, isTrue);
  });

  test('a configured provider keeps its URL and attribution', () {
    final config = resolveTileConfig(
      url: 'https://tiles.example.test/{z}/{x}/{y}.png?key=abc',
      attribution: '© Example Maps',
    );

    expect(config.urlTemplate, contains('tiles.example.test'));
    expect(config.attribution, '© Example Maps');
    expect(config.usesCommunityServer, isFalse);
  });

  test('a release build without a licensed provider fails closed', () {
    expect(
      () => resolveTileConfig(url: '', attribution: '', isRelease: true),
      throwsA(isA<StateError>()),
    );
  });

  test('a release build with a configured provider is accepted', () {
    final config = resolveTileConfig(
      url: 'https://tiles.example.test/{z}/{x}/{y}.png',
      attribution: '© Example Maps',
      isRelease: true,
    );

    expect(config.usesCommunityServer, isFalse);
  });

  test('a configured provider without attribution fails closed', () {
    expect(
      () =>
          resolveTileConfig(url: 'https://tiles.example.test/{z}/{x}/{y}.png'),
      throwsA(isA<StateError>()),
    );
  });
}
