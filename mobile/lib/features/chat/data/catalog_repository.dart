import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../models/catalog_search_result.dart';

enum CatalogApiFailure { connection, timeout, http, malformedResponse }

class CatalogApiException implements Exception {
  const CatalogApiException(this.failure, {this.statusCode, this.detail});

  final CatalogApiFailure failure;
  final int? statusCode;
  final String? detail;
}

/// Optional filters matching the backend's `/catalog/search` query parameters.
class CatalogSearchFilters {
  const CatalogSearchFilters({
    this.latitude,
    this.longitude,
    this.radiusM,
    this.city,
    this.district,
    this.browse,
    this.maxPrice,
    this.priceCurrency = 'JOD',
    this.limit,
  });

  final double? latitude;
  final double? longitude;
  final int? radiusM;
  final String? city;
  final String? district;
  final bool? browse;
  final double? maxPrice;
  final String priceCurrency;
  final int? limit;

  Map<String, String> toQuery() => {
    if (latitude != null) 'latitude': latitude!.toString(),
    if (longitude != null) 'longitude': longitude!.toString(),
    if (radiusM != null) 'radius_m': '$radiusM',
    if (city != null && city!.trim().isNotEmpty) 'city': city!.trim(),
    if (district != null && district!.trim().isNotEmpty)
      'district': district!.trim(),
    if (browse == true) 'browse': 'true',
    if (maxPrice != null && maxPrice! > 0)
      'max_price': maxPrice!.toStringAsFixed(2),
    'price_currency': priceCurrency,
    if (limit != null) 'limit': '$limit',
  };
}

abstract interface class CatalogRepository {
  Future<List<CatalogSearchResult>> search(
    String query, {
    CatalogSearchFilters filters = const CatalogSearchFilters(),
  });

  /// True when the branch currently accepts customer orders.
  Future<BranchServiceStatus> branchStatus(String branchId);

  void dispose();
}

class HttpCatalogRepository implements CatalogRepository {
  HttpCatalogRepository({
    required String baseUrl,
    http.Client? client,
  })  : _baseUri = Uri.parse(baseUrl),
        _client = client ?? http.Client();

  final Uri _baseUri;
  final http.Client _client;

  Uri _uri(String path, [Map<String, String>? query]) {
    final basePath = _baseUri.path.replaceFirst(RegExp(r'/+$'), '');
    final uri = _baseUri.replace(path: '$basePath$path');
    return query == null || query.isEmpty
        ? uri
        : uri.replace(queryParameters: {...uri.queryParameters, ...query});
  }

  @override
  Future<List<CatalogSearchResult>> search(
    String query, {
    CatalogSearchFilters filters = const CatalogSearchFilters(),
  }) async {
    final queryParams = <String, String>{
      'q': query.trim(),
      ...filters.toQuery(),
    };
    late final http.Response response;
    try {
      response = await _client
          .get(
            _uri('/catalog/search', queryParams),
            headers: const {'Accept': 'application/json'},
          )
          .timeout(const Duration(seconds: 12));
    } on SocketException {
      throw const CatalogApiException(CatalogApiFailure.connection);
    } on TimeoutException {
      throw const CatalogApiException(CatalogApiFailure.timeout);
    } on http.ClientException {
      throw const CatalogApiException(CatalogApiFailure.connection);
    }

    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw CatalogApiException(
        CatalogApiFailure.http,
        statusCode: response.statusCode,
        detail: _detail(response.body),
      );
    }

    try {
      final decoded = jsonDecode(response.body);
      if (decoded is! Map<String, dynamic> || decoded['results'] is! List) {
        throw const FormatException('Invalid catalog response.');
      }
      final results = decoded['results'] as List<dynamic>;
      // One malformed row must not discard every valid result: skip it so a
      // single bad price/flag cannot blank out the whole search.
      return results
          .whereType<Map<String, dynamic>>()
          .map(_parseResult)
          .whereType<CatalogSearchResult>()
          .toList(growable: false);
    } on FormatException {
      throw const CatalogApiException(CatalogApiFailure.malformedResponse);
    }
  }

  CatalogSearchResult? _parseResult(Map<String, dynamic> json) {
    try {
      return CatalogSearchResult.fromJson(json);
    } on FormatException {
      return null;
    }
  }

  @override
  Future<BranchServiceStatus> branchStatus(String branchId) async {
    late final http.Response response;
    try {
      response = await _client
          .get(
            _uri('/branches/$branchId/status'),
            headers: const {'Accept': 'application/json'},
          )
          .timeout(const Duration(seconds: 12));
    } on SocketException {
      throw const CatalogApiException(CatalogApiFailure.connection);
    } on TimeoutException {
      throw const CatalogApiException(CatalogApiFailure.timeout);
    } on http.ClientException {
      throw const CatalogApiException(CatalogApiFailure.connection);
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw CatalogApiException(
        CatalogApiFailure.http,
        statusCode: response.statusCode,
        detail: _detail(response.body),
      );
    }
    try {
      return BranchServiceStatus.fromJson(
        jsonDecode(response.body) as Map<String, dynamic>,
      );
    } on FormatException {
      throw const CatalogApiException(CatalogApiFailure.malformedResponse);
    }
  }

  String? _detail(String body) {
    try {
      final decoded = jsonDecode(body);
      if (decoded is Map<String, dynamic>) return decoded['detail'] as String?;
    } on FormatException {
      // No server detail available.
    }
    return null;
  }

  @override
  void dispose() {
    _client.close();
  }
}
