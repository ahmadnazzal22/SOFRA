import 'dart:async';

import 'package:geolocator/geolocator.dart';

enum LocationPermissionState {
  granted,

  /// The user declined this time; asking again is allowed.
  denied,

  /// The user chose "don't ask again"; only system settings can re-enable it.
  deniedForever,

  /// GPS/location is switched off at the OS level.
  serviceDisabled,
}

enum LocationServiceFailure { unavailable, timeout }

class LocationServiceException implements Exception {
  const LocationServiceException(this.failure, {this.message});

  final LocationServiceFailure failure;
  final String? message;
}

class DevicePosition {
  const DevicePosition({
    required this.latitude,
    required this.longitude,
    this.accuracyM,
  });

  final double latitude;
  final double longitude;

  /// Horizontal accuracy in metres. Android may return a coarse (network) fix
  /// which is still usable for a 10 km delivery radius, so callers show it
  /// rather than discarding it.
  final double? accuracyM;

  bool get isApproximate => accuracyM != null && accuracyM! > 500;
}

/// Indirection over `geolocator` so permission branches can be tested without
/// platform channels or a physical device.
abstract interface class LocationService {
  Future<LocationPermissionState> ensurePermission();

  Future<DevicePosition> currentPosition();
}

class GeolocatorLocationService implements LocationService {
  const GeolocatorLocationService();

  @override
  Future<LocationPermissionState> ensurePermission() async {
    if (!await Geolocator.isLocationServiceEnabled()) {
      return LocationPermissionState.serviceDisabled;
    }
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
    }
    switch (permission) {
      case LocationPermission.always:
      case LocationPermission.whileInUse:
        return LocationPermissionState.granted;
      case LocationPermission.deniedForever:
        return LocationPermissionState.deniedForever;
      case LocationPermission.denied:
      case LocationPermission.unableToDetermine:
        return LocationPermissionState.denied;
    }
  }

  @override
  Future<DevicePosition> currentPosition() async {
    try {
      final position = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(
          accuracy: LocationAccuracy.high,
          timeLimit: Duration(seconds: 20),
        ),
      );
      return DevicePosition(
        latitude: position.latitude,
        longitude: position.longitude,
        accuracyM: position.accuracy,
      );
    } on TimeoutException {
      throw const LocationServiceException(LocationServiceFailure.timeout);
    } on LocationServiceDisabledException {
      throw const LocationServiceException(
        LocationServiceFailure.unavailable,
        message: 'Location services are disabled.',
      );
    } on Exception catch (error) {
      throw LocationServiceException(
        LocationServiceFailure.unavailable,
        message: error.toString(),
      );
    }
  }
}
