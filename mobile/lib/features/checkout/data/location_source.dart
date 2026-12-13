import 'dart:async';

import 'package:geolocator/geolocator.dart';

/// Source of the customer's delivery coordinates.
///
/// Production checkout uses [DeviceLocationSource], which reads a real fix from
/// the platform through `geolocator` (permission + service handling included).
/// The deterministic sources are kept for tests and for an explicitly
/// configured simulation build: nothing falls back to fixed coordinates
/// silently, and the UI discloses it whenever the source is not the device.
abstract interface class LocationSource {
  Future<GeoFix> current();

  /// Whether [current] reads the device's own position. The configured source
  /// returns a fixed test point (Zarqa), so the UI discloses that instead of
  /// presenting it as the customer's real location.
  bool get isDeviceLocation;
}

class GeoFix {
  const GeoFix({
    required this.latitude,
    required this.longitude,
    this.accuracyM,
    this.capturedAt,
    this.speedMps,
    this.speedAccuracyMps,
  });

  final double latitude;
  final double longitude;

  /// Reported horizontal accuracy in metres, when the platform provides it.
  final double? accuracyM;

  /// Time of the fix according to the platform (not the moment it was read).
  final DateTime? capturedAt;

  /// Ground speed in metres per second, when the platform reports one. A
  /// parking lot reading can legitimately be 0; null means the platform did not
  /// supply a speed at all, which is different from "not moving".
  final double? speedMps;

  /// Reported accuracy of [speedMps] in metres per second. A large value means
  /// the speed reading itself is unreliable and must not be used as evidence.
  final double? speedAccuracyMps;

  bool get isUsable =>
      latitude >= -90 &&
      latitude <= 90 &&
      longitude >= -180 &&
      longitude <= 180 &&
      !(latitude == 0 && longitude == 0);

  Map<String, String> describe() => {
    'latitude': latitude.toStringAsFixed(6),
    'longitude': longitude.toStringAsFixed(6),
    if (accuracyM != null) 'accuracy_m': accuracyM!.toStringAsFixed(1),
    if (capturedAt != null) 'captured_at': capturedAt!.toUtc().toIso8601String(),
  };
}

/// Why a fix could not be produced. The picker uses it to offer the right
/// recovery (open system settings, retry, or fall back to the map).
enum LocationFailureKind {
  serviceDisabled,
  permissionDenied,
  permissionBlocked,
  timeout,
  staleFix,
  invalidFix,
  weakAccuracy,
  unknown,
}

class LocationUnavailableException implements Exception {
  const LocationUnavailableException(
    this.message, {
    this.kind = LocationFailureKind.unknown,
  });

  final String message;
  final LocationFailureKind kind;

  @override
  String toString() => message;
}

/// Platform seam over `geolocator`, so permission/service/fix handling is
/// unit-testable without a device.
abstract interface class LocationPlatform {
  Future<bool> isServiceEnabled();

  Future<LocationPermission> checkPermission();

  Future<LocationPermission> requestPermission();

  /// Current fix. Throws [TimeoutException] when the platform does not answer
  /// within `timeout`, and `LocationServiceDisabledException` when the service
  /// was switched off after the initial check.
  Future<GeoFix> currentFix({required Duration timeout});

  /// Opens the OS location-service screen (the user turned GPS off).
  Future<bool> openLocationSettings();

  /// Opens this app's permission screen (the user blocked the permission for
  /// good, so the OS dialog can no longer be shown).
  Future<bool> openAppSettings();
}

class GeolocatorLocationPlatform implements LocationPlatform {
  const GeolocatorLocationPlatform();

  @override
  Future<bool> isServiceEnabled() => Geolocator.isLocationServiceEnabled();

  @override
  Future<LocationPermission> checkPermission() => Geolocator.checkPermission();

  @override
  Future<LocationPermission> requestPermission() =>
      Geolocator.requestPermission();

  @override
  Future<bool> openLocationSettings() => Geolocator.openLocationSettings();

  @override
  Future<bool> openAppSettings() => Geolocator.openAppSettings();

  @override
  Future<GeoFix> currentFix({required Duration timeout}) async {
    final position = await Geolocator.getCurrentPosition(
      locationSettings: LocationSettings(
        accuracy: LocationAccuracy.high,
        timeLimit: timeout,
      ),
    );
    return GeoFix(
      latitude: position.latitude,
      longitude: position.longitude,
      accuracyM: position.accuracy,
      capturedAt: position.timestamp,
      speedMps: position.speed,
      speedAccuracyMps: position.speedAccuracy,
    );
  }
}

/// Real device location for production checkout.
///
/// Deliberately one-shot: the customer's position is requested only when an
/// order is confirmed, never streamed and never in the background, so the app
/// does not need background-location permission or a tracking service.
class DeviceLocationSource implements LocationSource {
  const DeviceLocationSource({
    LocationPlatform? platform,
    this.timeout = const Duration(seconds: 15),
    this.maxFixAge = const Duration(minutes: 2),
    this.maxAccuracyM = 100,
  }) : _platform = platform ?? const GeolocatorLocationPlatform();

  final LocationPlatform _platform;
  final Duration timeout;

  /// A fix older than this is a cached position (the OS may return one when it
  /// cannot get a new reading); delivering to it would be guesswork.
  final Duration maxFixAge;

  /// Accuracy worse than this is not good enough to choose a delivery point:
  /// a 500 m radius can put the courier on the wrong street. A first reading is
  /// often the coarse network fix that arrives before the GPS has a lock, so
  /// one fresh attempt is made before refusing.
  final double maxAccuracyM;

  /// Exposed so the picker can open the OS screens matching a failure.
  LocationPlatform get platform => _platform;

  static const String serviceDisabledMessage =
      'خدمة الموقع في الجهاز مغلقة. شغّلها ثم أعد المحاولة.';
  static const String permissionDeniedMessage =
      'لم تمنح صلاحية الموقع. نحتاجها لتحديد عنوان التوصيل.';
  static const String permissionBlockedMessage =
      'صلاحية الموقع مرفوضة. فعّلها من إعدادات التطبيق ثم أعد المحاولة.';
  static const String timeoutMessage =
      'استغرق تحديد موقعك وقتاً أطول من المتوقع. جرّب في مكان مكشوف ثم أعد المحاولة.';
  static const String staleFixMessage =
      'آخر قراءة للموقع قديمة. تأكد من تشغيل GPS ثم أعد المحاولة.';
  static const String invalidFixMessage =
      'تعذّر قراءة موقع صالح من الجهاز. أعد المحاولة.';
  static const String weakAccuracyMessage =
      'دقة الموقع الحالية ضعيفة. ثبّت موقعك يدوياً على الخريطة أو جرّب في مكان مكشوف.';

  @override
  bool get isDeviceLocation => true;

  Future<GeoFix> _readFix() async {
    try {
      return await _platform.currentFix(timeout: timeout);
    } on TimeoutException {
      throw const LocationUnavailableException(
        timeoutMessage,
        kind: LocationFailureKind.timeout,
      );
    } on LocationServiceDisabledException {
      throw const LocationUnavailableException(
        serviceDisabledMessage,
        kind: LocationFailureKind.serviceDisabled,
      );
    }
  }

  /// Reads the fix, retrying once when only a coarse reading is available.
  Future<GeoFix> _bestFix() async {
    final first = await _readFix();
    final firstAccuracy = first.accuracyM;
    if (firstAccuracy == null || firstAccuracy <= maxAccuracyM) return first;
    final second = await _readFix();
    final secondAccuracy = second.accuracyM;
    if (secondAccuracy == null) return second;
    return secondAccuracy < firstAccuracy ? second : first;
  }

  @override
  Future<GeoFix> current() async {
    if (!await _platform.isServiceEnabled()) {
      throw const LocationUnavailableException(
        serviceDisabledMessage,
        kind: LocationFailureKind.serviceDisabled,
      );
    }

    var permission = await _platform.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await _platform.requestPermission();
    }
    if (permission == LocationPermission.deniedForever) {
      throw const LocationUnavailableException(
        permissionBlockedMessage,
        kind: LocationFailureKind.permissionBlocked,
      );
    }
    if (permission == LocationPermission.denied) {
      throw const LocationUnavailableException(
        permissionDeniedMessage,
        kind: LocationFailureKind.permissionDenied,
      );
    }

    final fix = await _bestFix();
    if (!fix.isUsable) {
      throw const LocationUnavailableException(
        invalidFixMessage,
        kind: LocationFailureKind.invalidFix,
      );
    }
    final capturedAt = fix.capturedAt;
    if (capturedAt != null &&
        DateTime.now().toUtc().difference(capturedAt.toUtc()) > maxFixAge) {
      throw const LocationUnavailableException(
        staleFixMessage,
        kind: LocationFailureKind.staleFix,
      );
    }
    final accuracy = fix.accuracyM;
    if (accuracy != null && accuracy > maxAccuracyM) {
      throw const LocationUnavailableException(
        weakAccuracyMessage,
        kind: LocationFailureKind.weakAccuracy,
      );
    }
    return fix;
  }
}

class ConfiguredLocationSource implements LocationSource {
  const ConfiguredLocationSource({
    this.latitude = _defaultLatitude,
    this.longitude = _defaultLongitude,
  });

  /// Zarqa test area: the coordinates of the approved synthetic catalog.
  static const double _defaultLatitude = 32.0728;
  static const double _defaultLongitude = 36.0880;

  final double latitude;
  final double longitude;

  @override
  bool get isDeviceLocation => false;

  @override
  Future<GeoFix> current() async {
    if (latitude == 0 && longitude == 0) {
      throw const LocationUnavailableException(
        'لم يتم ضبط موقع التوصيل على هذا الجهاز.',
      );
    }
    return GeoFix(latitude: latitude, longitude: longitude);
  }
}

/// Used by tests and by the sign-in/checkout screens to override the fix.
class FixedLocationSource implements LocationSource {
  const FixedLocationSource(this.fix, {this.isDeviceLocation = false});

  final GeoFix fix;

  @override
  final bool isDeviceLocation;

  @override
  Future<GeoFix> current() async => fix;
}
