import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

import 'location_source.dart';

/// The customer's chosen delivery point, persisted across app restarts.
class SavedDeliveryLocation {
  const SavedDeliveryLocation({
    required this.address,
    required this.latitude,
    required this.longitude,
    required this.savedAt,
  });

  final String address;
  final double latitude;
  final double longitude;
  final DateTime savedAt;

  Map<String, dynamic> toJson() => {
    'address': address,
    'latitude': latitude,
    'longitude': longitude,
    'saved_at': savedAt.toUtc().toIso8601String(),
  };

  factory SavedDeliveryLocation.fromJson(Map<String, dynamic> json) {
    final address = json['address'] as String?;
    final latitude = (json['latitude'] as num?)?.toDouble();
    final longitude = (json['longitude'] as num?)?.toDouble();
    final savedAt = DateTime.tryParse(json['saved_at'] as String? ?? '');
    if (address == null ||
        latitude == null ||
        longitude == null ||
        savedAt == null ||
        !isValidPoint(latitude, longitude)) {
      throw const FormatException('Invalid saved delivery location.');
    }
    return SavedDeliveryLocation(
      address: address,
      latitude: latitude,
      longitude: longitude,
      savedAt: savedAt,
    );
  }

  GeoFix toGeoFix() => GeoFix(latitude: latitude, longitude: longitude);

  String get coordinatesLabel => formatCoordinates(latitude, longitude);
}

/// Pure validation helpers shared by the picker, the view model and tests.
bool isValidPoint(double latitude, double longitude) =>
    latitude >= -90 && latitude <= 90 &&
    longitude >= -180 && longitude <= 180 &&
    !(latitude == 0 && longitude == 0);

bool isValidDeliveryAddress(String address) {
  final trimmed = address.trim();
  return trimmed.length >= 5 && trimmed.length <= 512;
}

String formatCoordinates(double latitude, double longitude) =>
    '${latitude.toStringAsFixed(6)}, ${longitude.toStringAsFixed(6)}';

double clampLatitude(double value) =>
    value < -90 ? -90 : value > 90 ? 90 : value;

double clampLongitude(double value) =>
    value < -180 ? -180 : value > 180 ? 180 : value;

abstract interface class DeliveryLocationStore {
  Future<SavedDeliveryLocation?> read();
  Future<void> save(SavedDeliveryLocation location);
  Future<void> clear();
}

class SharedPreferencesDeliveryLocationStore implements DeliveryLocationStore {
  static const String key = 'sofra.delivery_location.v1';

  @override
  Future<SavedDeliveryLocation?> read() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(key);
    if (raw == null || raw.isEmpty) return null;
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! Map<String, dynamic>) return null;
      return SavedDeliveryLocation.fromJson(decoded);
    } on FormatException {
      return null;
    }
  }

  @override
  Future<void> save(SavedDeliveryLocation location) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(key, jsonEncode(location.toJson()));
  }

  @override
  Future<void> clear() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(key);
  }
}
