import 'package:flutter/foundation.dart';

/// Base URL of the SOFRA backend, provided at build time with
/// `--dart-define=SOFRA_API_BASE_URL=https://…`.
const String configuredApiBaseUrl = String.fromEnvironment(
  'SOFRA_API_BASE_URL',
  defaultValue: '',
);

/// Loopback address of the host machine as seen from the Android emulator.
const String debugApiBaseUrl = 'http://10.0.2.2:8000';

/// Resolves the backend base URL for this build.
///
/// Debug and profile builds may talk plain HTTP to the emulator; release
/// builds must be pointed at an absolute `https://` URL and fail closed
/// instead of silently sending catalog and auth traffic over cleartext.
String resolveApiBaseUrl({
  String configured = configuredApiBaseUrl,
  bool isRelease = kReleaseMode,
}) {
  final String trimmed = configured.trim();
  if (!isRelease) {
    return trimmed.isEmpty ? debugApiBaseUrl : trimmed;
  }
  if (trimmed.isEmpty) {
    throw StateError(
      'SOFRA_API_BASE_URL is required for release builds and must be an '
      'https:// URL.',
    );
  }
  final Uri? uri = Uri.tryParse(trimmed);
  if (uri == null || uri.scheme != 'https' || uri.host.isEmpty) {
    throw StateError(
      'SOFRA_API_BASE_URL must be an absolute https:// URL in release builds; '
      'refusing to use "$trimmed".',
    );
  }
  return trimmed;
}
