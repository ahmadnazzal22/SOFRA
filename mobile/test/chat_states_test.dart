import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/chat/data/catalog_repository.dart';
import 'package:sofra_client/features/chat/data/speech_adapters.dart';
import 'package:sofra_client/features/chat/data/speech_locales.dart';
import 'package:sofra_client/features/chat/models/catalog_search_result.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';

void main() {
  testWidgets('shows the search indicator while a request is in flight', (
    WidgetTester tester,
  ) async {
    final repository = _ControlledRepository();
    await tester.pumpWidget(
      SofraApp(
        repository: repository,
        speechInput: _SilentSpeechInput(),
        speechOutput: _SilentSpeechOutput(),
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('وجبة مشبعة'));
    await tester.pump();

    expect(find.text('سُفرة تبحث في القوائم المنشورة…'), findsOneWidget);

    repository.complete(<CatalogSearchResult>[]);
    await tester.pumpAndSettle();

    expect(find.text('سُفرة تبحث في القوائم المنشورة…'), findsNothing);
    expect(
      find.text('لم أجد نتيجة مطابقة في القوائم المنشورة.'),
      findsOneWidget,
    );
  });

  test('maps a connection failure to an Arabic, non-silent error', () async {
    final viewModel = ChatViewModel(
      _ThrowingRepository(
        const CatalogApiException(CatalogApiFailure.connection),
      ),
    );

    await viewModel.send('وجبة');

    final last = viewModel.entries.last;
    expect(last.isError, isTrue);
    expect(last.text, 'تعذر الاتصال بالخدمة. تحقق من اتصالك وحاول مجدداً.');
    expect(viewModel.isSending, isFalse);
  });

  test('surfaces the service code when the backend answers with an error', () async {
    final viewModel = ChatViewModel(
      _ThrowingRepository(
        const CatalogApiException(CatalogApiFailure.http, statusCode: 503),
      ),
    );

    await viewModel.send('وجبة');

    expect(viewModel.entries.last.isError, isTrue);
    expect(viewModel.entries.last.text, contains('503'));
  });

  test('reports an unreachable backend as a connection failure', () async {
    final repository = HttpCatalogRepository(
      baseUrl: 'http://127.0.0.1:1',
      client: MockClient((_) async {
        throw http.ClientException('Connection refused');
      }),
    );
    addTearDown(repository.dispose);

    await expectLater(
      repository.search('وجبة'),
      throwsA(
        isA<CatalogApiException>().having(
          (error) => error.failure,
          'failure',
          CatalogApiFailure.connection,
        ),
      ),
    );
  });

  test('rejects a malformed catalog payload instead of rendering it', () async {
    final repository = HttpCatalogRepository(
      baseUrl: 'http://127.0.0.1:8000',
      client: MockClient(
        (_) async => http.Response(jsonEncode({'unexpected': []}), 200),
      ),
    );
    addTearDown(repository.dispose);

    await expectLater(
      repository.search('وجبة'),
      throwsA(
        isA<CatalogApiException>().having(
          (error) => error.failure,
          'failure',
          CatalogApiFailure.malformedResponse,
        ),
      ),
    );
  });
}

class _ControlledRepository implements CatalogRepository {
  final Completer<List<CatalogSearchResult>> _completer =
      Completer<List<CatalogSearchResult>>();

  void complete(List<CatalogSearchResult> results) =>
      _completer.complete(results);

  @override
  Future<List<CatalogSearchResult>> search(String query) => _completer.future;

  @override
  void dispose() {}
}

class _ThrowingRepository implements CatalogRepository {
  _ThrowingRepository(this.error);

  final CatalogApiException error;

  @override
  Future<List<CatalogSearchResult>> search(String query) async => throw error;

  @override
  void dispose() {}
}

class _SilentSpeechInput implements SpeechInputAdapter {
  @override
  Future<bool> initialize({
    required SpeechStatusHandler onStatus,
    required SpeechErrorHandler onError,
  }) async => false;

  @override
  Future<List<String>> availableLocales() async => const [];

  @override
  Future<void> listen({
    required SpeechLanguage language,
    required SpeechResultHandler onResult,
    required Duration listenFor,
    required Duration pauseFor,
  }) async {}

  @override
  Future<void> stop() async {}
}

class _SilentSpeechOutput implements SpeechOutputAdapter {
  @override
  Future<void> speak(String text, SpeechLanguage language) async {}

  @override
  Future<void> stop() async {}
}
