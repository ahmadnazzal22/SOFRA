import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

/// Failure classes shared by every SOFRA client repository.
enum ApiFailure { connection, timeout, unauthorized, http, malformedResponse }

class ApiException implements Exception {
  const ApiException(
    this.failure, {
    this.statusCode,
    this.detail,
    this.retryAfter,
    this.reasonCode,
  });

  final ApiFailure failure;
  final int? statusCode;
  final String? detail;

  /// The server's `Retry-After` delay, when it sent one (429 responses).
  final Duration? retryAfter;

  /// A stable machine-readable reason from the `X-Sofra-Reason` header, when
  /// the backend sent one (for example `idempotency_key_reused`). It is a
  /// contract value, never Arabic copy, and it is never rendered directly.
  final String? reasonCode;

  @override
  String toString() => 'ApiException($failure, status: $statusCode, $detail)';
}

/// Supplies the current access token and optionally forces a refresh.
typedef TokenProvider = Future<String?> Function({bool forceRefresh});

/// Thin HTTP layer for the SOFRA backend.
///
/// Responsibilities kept here (and tested once) instead of in every repository:
/// * base URL joining that tolerates a trailing slash,
/// * bearer token injection from a [TokenProvider],
/// * a single refresh-and-retry on HTTP 401,
/// * socket/timeout/`http.ClientException` mapping to [ApiFailure],
/// * server `detail` extraction for user-facing errors.
class ApiClient {
  ApiClient({
    required String baseUrl,
    http.Client? client,
    this.tokenProvider,
  }) : _baseUrl = baseUrl.replaceAll(RegExp(r'/+$'), ''),
       _client = client ?? http.Client();

  final String _baseUrl;
  final http.Client _client;
  final TokenProvider? tokenProvider;

  Uri _uri(String path, Map<String, String>? query) {
    final uri = Uri.parse('$_baseUrl$path');
    return query == null || query.isEmpty
        ? uri
        : uri.replace(queryParameters: {...uri.queryParameters, ...query});
  }

  Future<Map<String, dynamic>> getJson(
    String path, {
    Map<String, String>? query,
    bool auth = true,
    Duration timeout = const Duration(seconds: 12),
  }) async {
    final decoded = await _send(
      method: 'GET',
      path: path,
      query: query,
      auth: auth,
      timeout: timeout,
    );
    if (decoded is! Map<String, dynamic>) {
      throw const ApiException(ApiFailure.malformedResponse);
    }
    return decoded;
  }

  /// Some SOFRA routes return a bare JSON array (for example `GET /orders`).
  Future<List<dynamic>> getJsonList(
    String path, {
    Map<String, String>? query,
    bool auth = true,
    Duration timeout = const Duration(seconds: 12),
  }) async {
    final decoded = await _send(
      method: 'GET',
      path: path,
      query: query,
      auth: auth,
      timeout: timeout,
    );
    if (decoded is! List) {
      throw const ApiException(ApiFailure.malformedResponse);
    }
    return decoded;
  }

  Future<Map<String, dynamic>> postJson(
    String path, {
    Object? body,
    Map<String, String> headers = const {},
    bool auth = true,
    Duration timeout = const Duration(seconds: 20),
    bool retryOnConnectionFailure = false,
  }) async {
    final decoded = await _post(
      path,
      body: body,
      headers: headers,
      auth: auth,
      timeout: timeout,
      retryOnConnectionFailure: retryOnConnectionFailure,
    );
    if (decoded is! Map<String, dynamic>) {
      throw const ApiException(ApiFailure.malformedResponse);
    }
    return decoded;
  }

  /// `PUT` with a JSON body. Used by idempotent switches such as the courier
  /// availability state, where applying the same value twice is the same state.
  Future<Map<String, dynamic>> putJson(
    String path, {
    Object? body,
    Map<String, String> headers = const {},
    bool auth = true,
    Duration timeout = const Duration(seconds: 20),
  }) async {
    final decoded = await _send(
      method: 'PUT',
      path: path,
      body: body,
      headers: headers,
      auth: auth,
      timeout: timeout,
    );
    if (decoded is! Map<String, dynamic>) {
      throw const ApiException(ApiFailure.malformedResponse);
    }
    return decoded;
  }

  Future<dynamic> _post(
    String path, {
    Object? body,
    Map<String, String> headers = const {},
    bool auth = true,
    Duration timeout = const Duration(seconds: 20),
    bool retryOnConnectionFailure = false,
  }) async {
    try {
      return await _send(
        method: 'POST',
        path: path,
        body: body,
        headers: headers,
        auth: auth,
        timeout: timeout,
      );
    } on ApiException catch (error) {
      if (!retryOnConnectionFailure ||
          error.failure != ApiFailure.connection) {
        rethrow;
      }
      // Safe only for endpoints protected by an Idempotency-Key.
      return _send(
        method: 'POST',
        path: path,
        body: body,
        headers: headers,
        auth: auth,
        timeout: timeout,
      );
    }
  }

  Future<dynamic> _send({
    required String method,
    required String path,
    Map<String, String>? query,
    Object? body,
    Map<String, String> headers = const {},
    required bool auth,
    required Duration timeout,
  }) async {
    var token = auth ? await _readToken(forceRefresh: false) : null;
    var response = await _perform(
      method: method,
      uri: _uri(path, query),
      body: body,
      headers: headers,
      token: token,
      timeout: timeout,
    );

    if (response.statusCode == 401 && auth && tokenProvider != null) {
      token = await _readToken(forceRefresh: true);
      response = await _perform(
        method: method,
        uri: _uri(path, query),
        body: body,
        headers: headers,
        token: token,
        timeout: timeout,
      );
    }

    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw ApiException(
        response.statusCode == 401
            ? ApiFailure.unauthorized
            : ApiFailure.http,
        statusCode: response.statusCode,
        detail: _detail(response.body),
        retryAfter: _retryAfter(response),
        reasonCode: response.headers['x-sofra-reason'],
      );
    }
    if (response.body.isEmpty) return const <String, dynamic>{};
    try {
      return jsonDecode(response.body);
    } on FormatException {
      throw const ApiException(ApiFailure.malformedResponse);
    }
  }

  Future<String?> _readToken({required bool forceRefresh}) async {
    final provider = tokenProvider;
    if (provider == null) return null;
    try {
      return await provider(forceRefresh: forceRefresh);
    } on ApiException {
      rethrow;
    } catch (_) {
      throw const ApiException(ApiFailure.unauthorized);
    }
  }

  Future<http.Response> _perform({
    required String method,
    required Uri uri,
    Object? body,
    Map<String, String> headers = const {},
    String? token,
    required Duration timeout,
  }) async {
    final request = http.Request(method, uri)
      ..headers.addAll({
        'accept': 'application/json',
        if (body != null) 'content-type': 'application/json',
        if (token != null && token.isNotEmpty) 'authorization': 'Bearer $token',
        ...headers,
      });
    if (body != null) request.body = jsonEncode(body);
    try {
      final streamed = await _client.send(request).timeout(timeout);
      return await http.Response.fromStream(streamed);
    } on SocketException {
      throw const ApiException(ApiFailure.connection);
    } on TimeoutException {
      throw const ApiException(ApiFailure.timeout);
    } on http.ClientException {
      throw const ApiException(ApiFailure.connection);
    } on HandshakeException {
      throw const ApiException(ApiFailure.connection);
    }
  }

  /// Reads `Retry-After` in either accepted form: delay-seconds or an
  /// HTTP-date. A malformed or absent header yields null (the caller then picks
  /// its own conservative delay).
  Duration? _retryAfter(http.Response response) {
    final raw = response.headers['retry-after']?.trim();
    if (raw == null || raw.isEmpty) return null;
    final seconds = int.tryParse(raw);
    if (seconds != null) {
      if (seconds < 0) return Duration.zero;
      return Duration(seconds: seconds > 3600 ? 3600 : seconds);
    }
    try {
      final at = HttpDate.parse(raw).toUtc();
      final delay = at.difference(DateTime.now().toUtc());
      return delay.isNegative ? Duration.zero : delay;
    } on Object {
      return null;
    }
  }

  String? _detail(String body) {
    try {
      final decoded = jsonDecode(body);
      if (decoded is Map<String, dynamic>) {
        final detail = decoded['detail'];
        if (detail is String) return detail;
        if (detail is List && detail.isNotEmpty) {
          final first = detail.first;
          if (first is Map && first['msg'] is String) {
            return first['msg'] as String;
          }
        }
      }
    } on FormatException {
      // Non-JSON error body: no detail available.
    }
    return null;
  }

  void close() => _client.close();
}
