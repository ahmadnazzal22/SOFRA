import 'package:flutter_test/flutter_test.dart';

import 'package:sofra_client/core/config/api_config.dart';

void main() {
  group('resolveApiBaseUrl (debug/profile)', () {
    test('falls back to the emulator loopback address', () {
      expect(resolveApiBaseUrl(configured: ''), debugApiBaseUrl);
      expect(resolveApiBaseUrl(configured: '   '), debugApiBaseUrl);
    });

    test('accepts plain HTTP and a custom port', () {
      expect(
        resolveApiBaseUrl(configured: 'http://10.0.2.2:8000'),
        'http://10.0.2.2:8000',
      );
      expect(
        resolveApiBaseUrl(configured: 'http://192.168.1.10:8000'),
        'http://192.168.1.10:8000',
      );
    });

    test('trims an accidental trailing newline', () {
      expect(
        resolveApiBaseUrl(configured: 'http://10.0.2.2:8000\n'),
        'http://10.0.2.2:8000',
      );
    });
  });

  group('resolveApiBaseUrl (release)', () {
    test('accepts an absolute HTTPS URL', () {
      expect(
        resolveApiBaseUrl(
          configured: 'https://api.sofra.example',
          isRelease: true,
        ),
        'https://api.sofra.example',
      );
    });

    test('refuses cleartext even when it points at the emulator', () {
      expect(
        () => resolveApiBaseUrl(
          configured: 'http://10.0.2.2:8000',
          isRelease: true,
        ),
        throwsA(
          isA<StateError>().having(
            (StateError error) => error.message,
            'message',
            contains('https://'),
          ),
        ),
      );
    });

    test('refuses an unset base URL instead of using the dev default', () {
      expect(
        () => resolveApiBaseUrl(configured: '', isRelease: true),
        throwsA(isA<StateError>()),
      );
    });

    test('refuses a relative or host-less value', () {
      for (final String value in <String>[
        '/api',
        'api.sofra.example',
        'https://',
        'ftp://api.sofra.example',
      ]) {
        expect(
          () => resolveApiBaseUrl(configured: value, isRelease: true),
          throwsA(isA<StateError>()),
          reason: value,
        );
      }
    });
  });
}
