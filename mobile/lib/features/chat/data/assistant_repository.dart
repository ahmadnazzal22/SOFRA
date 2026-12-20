import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

enum AssistantApiFailure { connection, timeout, http, malformedResponse, unavailable }

class AssistantApiException implements Exception {
  const AssistantApiException(this.failure, {this.statusCode});

  final AssistantApiFailure failure;
  final int? statusCode;
}

class AssistantCapabilities {
  const AssistantCapabilities({
    required this.tools,
    required this.chat,
    this.streaming = false,
  });

  final bool tools;
  final bool chat;
  final bool streaming;

  factory AssistantCapabilities.fromJson(Map<String, dynamic> json) {
    return AssistantCapabilities(
      tools: json['tools'] == true,
      chat: json['chat'] == true,
      streaming: json['streaming'] == true,
    );
  }
}

class AssistantChatResult {
  const AssistantChatResult({
    required this.answer,
    required this.toolsUsed,
    this.provider,
    this.model,
  });

  final String answer;
  final List<String> toolsUsed;
  final String? provider;
  final String? model;
}

abstract interface class AssistantRepository {
  /// The capabilities endpoint is authenticated: without a token the backend
  /// answers 401, so a signed-in caller must pass the current access token.
  Future<AssistantCapabilities> capabilities({String? accessToken});
  Future<AssistantChatResult> chat({
    required String message,
    required List<Map<String, String>> history,
    String? accessToken,
  });
  Stream<String> chatStream({
    required String message,
    required List<Map<String, String>> history,
    String? accessToken,
  });
  void dispose();
}

class HttpAssistantRepository implements AssistantRepository {
  HttpAssistantRepository({required String baseUrl, http.Client? client})
      : _baseUri = Uri.parse(baseUrl),
        _client = client ?? http.Client();

  final Uri _baseUri;
  final http.Client _client;

  Uri _uri(String path) {
    final basePath = _baseUri.path.replaceFirst(RegExp(r'/+$'), '');
    return _baseUri.replace(path: '$basePath$path');
  }

  Map<String, String> _headers({String? accessToken}) {
    return {
      'Accept': 'application/json',
      'Content-Type': 'application/json',
      if (accessToken != null && accessToken.isNotEmpty)
        'Authorization': 'Bearer $accessToken',
    };
  }

  @override
  Future<AssistantCapabilities> capabilities({String? accessToken}) async {
    try {
      final response = await _client
          .get(
            _uri('/assistant/capabilities'),
            headers: _headers(accessToken: accessToken),
          )
          .timeout(const Duration(seconds: 10));
      if (response.statusCode == 401 || response.statusCode == 403) {
        // Capabilities endpoint requires auth in current API; treat as unknown/unavailable for anonymous use.
        return const AssistantCapabilities(tools: false, chat: false);
      }
      if (response.statusCode < 200 || response.statusCode >= 300) {
        return const AssistantCapabilities(tools: false, chat: false);
      }
      final decoded = jsonDecode(response.body);
      if (decoded is! Map<String, dynamic>) {
        throw const FormatException('Invalid capabilities response');
      }
      return AssistantCapabilities.fromJson(decoded);
    } catch (_) {
      return const AssistantCapabilities(tools: false, chat: false);
    }
  }

  @override
  Future<AssistantChatResult> chat({
    required String message,
    required List<Map<String, String>> history,
    String? accessToken,
  }) async {
    late final http.Response response;
    try {
      response = await _client
          .post(
            _uri('/assistant/chat'),
            headers: _headers(accessToken: accessToken),
            body: jsonEncode({'message': message, 'history': history}),
          )
          .timeout(const Duration(seconds: 45));
    } on SocketException {
      throw const AssistantApiException(AssistantApiFailure.connection);
    } on TimeoutException {
      throw const AssistantApiException(AssistantApiFailure.timeout);
    } on http.ClientException {
      throw const AssistantApiException(AssistantApiFailure.connection);
    }

    if (response.statusCode == 503) {
      throw const AssistantApiException(AssistantApiFailure.unavailable);
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw AssistantApiException(
        AssistantApiFailure.http,
        statusCode: response.statusCode,
      );
    }
    try {
      final decoded = jsonDecode(response.body);
      if (decoded is! Map<String, dynamic>) {
        throw const FormatException('Invalid assistant response');
      }
      final answer = decoded['answer'];
      final tools = decoded['tools_used'];
      if (answer is! String || tools is! List) {
        throw const FormatException('Invalid assistant response shape');
      }
      return AssistantChatResult(
        answer: answer,
        toolsUsed: tools.whereType<String>().toList(growable: false),
        provider: decoded['provider'] is String ? decoded['provider'] as String : null,
        model: decoded['model'] is String ? decoded['model'] as String : null,
      );
    } on FormatException {
      throw const AssistantApiException(AssistantApiFailure.malformedResponse);
    }
  }

  @override
  Stream<String> chatStream({
    required String message,
    required List<Map<String, String>> history,
    String? accessToken,
  }) async* {
    final request = http.Request('POST', _uri('/assistant/chat/stream'))
      ..headers.addAll(_headers(accessToken: accessToken))
      ..body = jsonEncode({'message': message, 'history': history});
    late final http.StreamedResponse response;
    try {
      response = await _client.send(request).timeout(const Duration(seconds: 60));
    } on SocketException {
      throw const AssistantApiException(AssistantApiFailure.connection);
    } on TimeoutException {
      throw const AssistantApiException(AssistantApiFailure.timeout);
    } on http.ClientException {
      throw const AssistantApiException(AssistantApiFailure.connection);
    }
    if (response.statusCode == 503) {
      throw const AssistantApiException(AssistantApiFailure.unavailable);
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw AssistantApiException(
        AssistantApiFailure.http,
        statusCode: response.statusCode,
      );
    }
    final buffer = StringBuffer();
    await for (final chunk in response.stream.transform(utf8.decoder)) {
      buffer.write(chunk);
      final text = buffer.toString();
      // SSE frames are separated by blank lines; emit each 'data:' payload.
      final frames = text.split('\n\n');
      // Keep the trailing incomplete frame in the buffer.
      buffer
        ..clear()
        ..write(frames.last);
      for (var i = 0; i < frames.length - 1; i++) {
        final frame = frames[i];
        for (final line in frame.split('\n')) {
          if (line.startsWith('data:')) {
            final payload = line.substring(5).trim();
            if (payload.isNotEmpty && payload != '[DONE]') {
              yield payload;
            }
          }
        }
      }
    }
    // Flush any remaining frame.
    final remaining = buffer.toString().trim();
    if (remaining.isNotEmpty) {
      for (final line in remaining.split('\n')) {
        if (line.startsWith('data:')) {
          final payload = line.substring(5).trim();
          if (payload.isNotEmpty && payload != '[DONE]') {
            yield payload;
          }
        }
      }
    }
  }

  @override
  void dispose() {
    _client.close();
  }
}
