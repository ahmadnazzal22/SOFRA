import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../../auth/data/auth_models.dart';
import '../../auth/data/auth_session.dart';

/// A branch that can be drawn on the map.
class MapBranch {
  const MapBranch({
    required this.id,
    required this.name,
    required this.latitude,
    required this.longitude,
    this.city,
    this.district,
    this.address,
  });

  final String id;
  final String name;
  final double latitude;
  final double longitude;
  final String? city;
  final String? district;
  final String? address;
}

/// A branch returned by the proximity search for the submitted coordinates.
class NearbyBranch {
  const NearbyBranch({
    required this.branchId,
    required this.branchName,
    this.distanceM,
    this.deliveryAvailable,
    this.deliveryFee,
    this.currency,
  });

  final String branchId;
  final String branchName;
  final double? distanceM;
  final bool? deliveryAvailable;
  final String? deliveryFee;
  final String? currency;
}

enum LocationFailure {
  network,
  timeout,
  server,
  unauthorized,
  malformedResponse,
}

class LocationApiException implements Exception {
  const LocationApiException(this.failure, {this.statusCode, this.message});

  final LocationFailure failure;
  final int? statusCode;
  final String? message;

  @override
  String toString() =>
      'LocationApiException(${failure.name}, status: $statusCode, '
      'message: $message)';
}

abstract interface class LocationRepository {
  /// Public branch list used for map markers (`GET /branches`).
  Future<List<MapBranch>> fetchBranches({int limit = 100});

  /// Submits the selected coordinates to `GET /catalog/search` so the backend
  /// decides proximity, delivery availability and fees.
  Future<List<NearbyBranch>> submitLocation({
    required double latitude,
    required double longitude,
    int radiusM = 10000,
  });

  void dispose();
}

class HttpLocationRepository implements LocationRepository {
  HttpLocationRepository({
    required String baseUrl,
    http.Client? client,
    this.authSession,
    this.timeout = const Duration(seconds: 15),
  })  : _base = Uri.parse(baseUrl),
        _client = client ?? http.Client(),
        _ownsClient = client == null;

  final Uri _base;
  final http.Client _client;
  final bool _ownsClient;
  final AuthSession? authSession;
  final Duration timeout;

  @override
  Future<List<MapBranch>> fetchBranches({int limit = 100}) async {
    final body = await _getJson('/branches', {'limit': '$limit'});
    if (body is! List) {
      throw const LocationApiException(
        LocationFailure.malformedResponse,
        message: 'Expected a branch list.',
      );
    }
    final branches = <MapBranch>[];
    for (final entry in body) {
      if (entry is! Map<String, dynamic>) continue;
      final latitude = _asDouble(entry['latitude']);
      final longitude = _asDouble(entry['longitude']);
      final id = entry['id'];
      final name = entry['name'];
      if (latitude == null || longitude == null || id is! String || name is! String) {
        continue;
      }
      branches.add(
        MapBranch(
          id: id,
          name: name,
          latitude: latitude,
          longitude: longitude,
          city: entry['city'] as String?,
          district: entry['district'] as String?,
          address: entry['address'] as String?,
        ),
      );
    }
    return branches;
  }

  @override
  Future<List<NearbyBranch>> submitLocation({
    required double latitude,
    required double longitude,
    int radiusM = 10000,
  }) async {
    if (latitude.isNaN ||
        longitude.isNaN ||
        latitude.abs() > 90 ||
        longitude.abs() > 180) {
      throw const LocationApiException(
        LocationFailure.malformedResponse,
        message: 'Coordinates are out of range.',
      );
    }
    final body = await _getJson('/catalog/search', {
      'latitude': '$latitude',
      'longitude': '$longitude',
      'radius_m': '$radiusM',
      'browse': 'true',
      'limit': '50',
    });
    if (body is! Map<String, dynamic> || body['results'] is! List) {
      throw const LocationApiException(
        LocationFailure.malformedResponse,
        message: 'Expected a catalog search response.',
      );
    }
    final byBranch = <String, NearbyBranch>{};
    for (final entry in body['results'] as List) {
      if (entry is! Map<String, dynamic>) continue;
      final branchId = entry['branch_id'];
      final branchName = entry['branch_name'];
      if (branchId is! String || branchName is! String) continue;
      final distance = _asDouble(entry['distance_m']);
      final existing = byBranch[branchId];
      if (existing != null &&
          (existing.distanceM != null &&
              distance != null &&
              existing.distanceM! <= distance)) {
        continue;
      }
      byBranch[branchId] = NearbyBranch(
        branchId: branchId,
        branchName: branchName,
        distanceM: distance,
        deliveryAvailable: entry['delivery_available'] as bool?,
        deliveryFee: entry['delivery_fee']?.toString(),
        currency: entry['delivery_fee_currency'] as String?,
      );
    }
    final nearby = byBranch.values.toList()
      ..sort((a, b) {
        final left = a.distanceM ?? double.infinity;
        final right = b.distanceM ?? double.infinity;
        return left.compareTo(right);
      });
    return nearby;
  }

  Future<dynamic> _getJson(String path, Map<String, String> query) async {
    final headers = <String, String>{'Accept': 'application/json'};
    final session = authSession;
    if (session != null && session.isSignedIn) {
      try {
        headers['Authorization'] = 'Bearer ${await session.requireAccessToken()}';
      } on AuthException {
        // Public endpoints stay usable if the session cannot refresh.
      }
    }
    try {
      final response = await _client
          .get(_base.replace(path: path, queryParameters: query), headers: headers)
          .timeout(timeout);
      return _decode(response);
    } on TimeoutException {
      throw const LocationApiException(LocationFailure.timeout);
    } on http.ClientException catch (error) {
      throw LocationApiException(LocationFailure.network, message: error.message);
    }
  }

  dynamic _decode(http.Response response) {
    final status = response.statusCode;
    if (status == 401 || status == 403) {
      throw LocationApiException(
        LocationFailure.unauthorized,
        statusCode: status,
      );
    }
    if (status >= 400) {
      throw LocationApiException(
        LocationFailure.server,
        statusCode: status,
      );
    }
    try {
      return jsonDecode(utf8.decode(response.bodyBytes));
    } on FormatException {
      throw const LocationApiException(
        LocationFailure.malformedResponse,
        message: 'The response was not valid JSON.',
      );
    }
  }

  @override
  void dispose() {
    if (_ownsClient) _client.close();
  }

  static double? _asDouble(Object? value) {
    if (value is num) return value.toDouble();
    if (value is String) return double.tryParse(value);
    return null;
  }
}
