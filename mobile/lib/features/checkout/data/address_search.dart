import '../../../core/api_client.dart';

/// One address result from the server geocoding proxy (`/geocode/*`).
///
/// Coordinates and names come from the provider response only. This client
/// never computes a distance or a delivery fee; both stay server-side
/// (`/delivery/quote`, `/orders/quote`).
class AddressSuggestion {
  const AddressSuggestion({
    required this.displayName,
    required this.latitude,
    required this.longitude,
    this.placeType,
  });

  final String displayName;
  final double latitude;
  final double longitude;
  final String? placeType;

  factory AddressSuggestion.fromJson(Map<String, dynamic> json) {
    final lat = (json['latitude'] as num?)?.toDouble();
    final lon = (json['longitude'] as num?)?.toDouble();
    final name = (json['display_name'] as String?)?.trim();
    if (lat == null || lon == null || name == null || name.isEmpty) {
      throw const FormatException('Invalid address suggestion.');
    }
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180) {
      throw const FormatException('Address suggestion out of range.');
    }
    return AddressSuggestion(
      displayName: name,
      latitude: lat,
      longitude: lon,
      placeType: json['place_type'] as String?,
    );
  }
}

/// Backend geocoding client. The app never calls a public geocoding service
/// directly: SOFRA's server owns the provider key, the rate limit and the
/// Jordan filter, so the policy can change without an app update.
class AddressSearchRepository {
  AddressSearchRepository({
    required String baseUrl,
    TokenProvider? token,
  }) : _api = ApiClient(baseUrl: baseUrl, tokenProvider: token);

  final ApiClient _api;

  Future<List<AddressSuggestion>> search(
    String query, {
    int limit = 5,
  }) async {
    final q = query.trim();
    if (q.length < 3) return const [];
    final json = await _api.getJson(
      '/geocode/search',
      query: {'q': q, 'limit': '$limit'},
    );
    final raw = json['results'];
    if (raw is! List) {
      throw const ApiException(ApiFailure.malformedResponse);
    }
    return [
      for (final item in raw)
        if (item is Map<String, dynamic>) AddressSuggestion.fromJson(item),
    ];
  }

  Future<AddressSuggestion?> reverse(double latitude, double longitude) async {
    final json = await _api.getJson(
      '/geocode/reverse',
      query: {
        'latitude': latitude.toStringAsFixed(6),
        'longitude': longitude.toStringAsFixed(6),
      },
    );
    final raw = json['result'];
    if (raw == null) return null;
    if (raw is! Map<String, dynamic>) {
      throw const ApiException(ApiFailure.malformedResponse);
    }
    return AddressSuggestion.fromJson(raw);
  }

  void close() => _api.close();
}
