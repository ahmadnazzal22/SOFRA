import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/core/locale/locale_controller.dart';
import 'package:sofra_client/features/chat/data/catalog_repository.dart';
import 'package:sofra_client/features/chat/data/speech_adapters.dart';
import 'package:sofra_client/features/chat/data/speech_locales.dart';
import 'package:sofra_client/features/chat/models/catalog_search_result.dart';

/// Voice behaviour that no locale unit test can cover: what the microphone
/// button, the recognised transcript, the lifecycle, and the speaker button
/// actually do to the chat screen.
void main() {
  testWidgets('dictation fills the composer and never submits on its own', (
    tester,
  ) async {
    final input = _FakeSpeechInput();
    final repository = _CountingRepository();
    await _pumpChat(tester, input: input, repository: repository);

    await tester.tap(find.byTooltip('تحدث إلى سفرة'));
    await tester.pump();
    expect(input.listening, isTrue);

    // A partial result arrives while the customer is still speaking.
    input.emit('بدي شاورما', isFinal: false);
    await tester.pump();
    expect(_composerText(tester), 'بدي شاورما');

    // The engine reports a final transcript: the text stays in the composer,
    // listening stops, and nothing is sent to the backend.
    input.emit('بدي شاورما دجاج', isFinal: true);
    await tester.pump();
    expect(_composerText(tester), 'بدي شاورما دجاج');
    expect(find.byTooltip('تحدث إلى سفرة'), findsOneWidget);
    expect(repository.queries, isEmpty);
    expect(find.text('بدي شاورما دجاج'), findsOneWidget);

    // The customer, not the microphone, decides to send.
    await tester.tap(find.byTooltip('إرسال الطلب'));
    await tester.pumpAndSettle();
    expect(repository.queries, ['بدي شاورما دجاج']);
    expect(_composerText(tester), isEmpty);
  });

  testWidgets('permission denial explains the microphone problem in Arabic', (
    tester,
  ) async {
    final input = _FakeSpeechInput(
      startError: PlatformException(
        code: 'error_permission',
        message: 'permission denied',
      ),
    );
    await _pumpChat(tester, input: input);

    await tester.tap(find.byTooltip('تحدث إلى سفرة'));
    await tester.pumpAndSettle();

    expect(
      find.text('تعذر استخدام الميكروفون. تحقق من الإذن وحاول مجدداً.'),
      findsOneWidget,
    );
    // The button returns to its idle state so the customer can retry or type.
    expect(find.byTooltip('تحدث إلى سفرة'), findsOneWidget);
  });

  testWidgets('a recognition engine failure is reported instead of silently '
      'doing nothing', (tester) async {
    final input = _FakeSpeechInput(startError: const SpeechInputException());
    await _pumpChat(tester, input: input);

    await tester.tap(find.byTooltip('تحدث إلى سفرة'));
    await tester.pumpAndSettle();

    expect(
      find.text('تعذر بدء الاستماع. يمكنك كتابة طلبك بدلاً من ذلك.'),
      findsOneWidget,
    );
    expect(find.byTooltip('تحدث إلى سفرة'), findsOneWidget);
  });

  testWidgets('an unavailable microphone permission stops the feature with a '
      'clear message', (tester) async {
    final input = _FakeSpeechInput(initializeResult: false);
    await _pumpChat(tester, input: input);

    await tester.tap(find.byTooltip('تحدث إلى سفرة'));
    await tester.pumpAndSettle();

    expect(
      find.text('الإدخال الصوتي غير متاح على هذا الجهاز حالياً.'),
      findsOneWidget,
    );
    expect(input.listening, isFalse);
  });

  testWidgets('backgrounding the app stops listening and playback', (
    tester,
  ) async {
    final input = _FakeSpeechInput();
    final output = _StoppableSpeechOutput();
    await _pumpChat(tester, input: input, output: output);

    await tester.tap(find.byTooltip('تحدث إلى سفرة'));
    await tester.pump();
    expect(input.listening, isTrue);

    await _background(tester);
    expect(input.listening, isFalse);
    expect(find.byTooltip('تحدث إلى سفرة'), findsOneWidget);

    // Reading a reply keeps working after the app comes back, and a second
    // backgrounding stops the audio without an error message.
    await _foreground(tester);
    await tester.tap(find.text('وجبة مشبعة'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('تشغيل الرد صوتياً').last);
    await tester.pump();
    expect(output.spoken, 1);

    await _background(tester);
    expect(output.stopped, isTrue);
  });

  testWidgets('the speaker button stops the reply it started', (tester) async {
    final output = _StoppableSpeechOutput();
    await _pumpChat(tester, output: output);

    await tester.tap(find.text('وجبة مشبعة'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('تشغيل الرد صوتياً').last);
    await tester.pump();
    expect(find.byTooltip('إيقاف القراءة'), findsOneWidget);

    await tester.tap(find.byTooltip('إيقاف القراءة'));
    await tester.pump();
    expect(output.stopped, isTrue);
    expect(find.byTooltip('تشغيل الرد صوتياً'), findsWidgets);
  });

  testWidgets('a device without the app language voice explains the fallback', (
    tester,
  ) async {
    final output = _StoppableSpeechOutput(unavailable: true);
    await _pumpChat(tester, output: output);

    await tester.tap(find.text('وجبة مشبعة'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('تشغيل الرد صوتياً').last);
    await tester.pumpAndSettle();

    expect(
      find.text('الصوت العربي غير متاح على هذا الجهاز حالياً.'),
      findsOneWidget,
    );
  });

  testWidgets('dictation cannot create or confirm an order by itself', (
    tester,
  ) async {
    final input = _FakeSpeechInput();
    await _pumpChat(tester, input: input);

    await tester.tap(find.byTooltip('تحدث إلى سفرة'));
    await tester.pump();
    input.emit('أكد الطلب وادفع', isFinal: true);
    await tester.pumpAndSettle();

    // No checkout screen, no order sheet, no confirmation: only composer text.
    expect(find.text('راجع السعر وأكّد الطلب'), findsNothing);
    expect(find.text('مسودة طلبك'), findsNothing);
    expect(find.byType(TextField), findsOneWidget);
    expect(_composerText(tester), 'أكد الطلب وادفع');
  });
}

/// Walks the legal lifecycle transitions the platform reports when the app
/// leaves the foreground, and the reverse when it returns.
Future<void> _background(WidgetTester tester) async {
  for (final state in const [
    AppLifecycleState.inactive,
    AppLifecycleState.hidden,
    AppLifecycleState.paused,
  ]) {
    tester.binding.handleAppLifecycleStateChanged(state);
    await tester.pump();
  }
}

Future<void> _foreground(WidgetTester tester) async {
  for (final state in const [
    AppLifecycleState.hidden,
    AppLifecycleState.inactive,
    AppLifecycleState.resumed,
  ]) {
    tester.binding.handleAppLifecycleStateChanged(state);
    await tester.pump();
  }
}

Future<void> _pumpChat(
  WidgetTester tester, {
  _FakeSpeechInput? input,
  SpeechOutputAdapter? output,
  CatalogRepository? repository,
}) async {
  await tester.pumpWidget(
    SofraApp(
      repository: repository ?? _CountingRepository(),
      speechInput: input ?? _FakeSpeechInput(),
      speechOutput: output ?? _StoppableSpeechOutput(),
      localeController: LocaleController(),
    ),
  );
  await tester.pumpAndSettle();
}

String _composerText(WidgetTester tester) {
  final field = tester.widget<TextField>(find.byType(TextField));
  return field.controller!.text;
}

class _CountingRepository implements CatalogRepository {
  final List<String> queries = [];

  @override
  Future<List<CatalogSearchResult>> search(String query) async {
    queries.add(query);
    return const [];
  }

  @override
  void dispose() {}
}

class _FakeSpeechInput implements SpeechInputAdapter {
  _FakeSpeechInput({
    this.initializeResult = true,
    this.startError,
  });

  final bool initializeResult;
  final Object? startError;

  bool listening = false;
  SpeechResultHandler? _onResult;

  @override
  Future<bool> initialize({
    required SpeechStatusHandler onStatus,
    required SpeechErrorHandler onError,
  }) async => initializeResult;

  @override
  Future<List<String>> availableLocales() async => const ['ar_JO', 'en_US'];

  @override
  Future<void> listen({
    required SpeechLanguage language,
    required SpeechResultHandler onResult,
    required Duration listenFor,
    required Duration pauseFor,
  }) async {
    if (startError != null) throw startError!;
    listening = true;
    _onResult = onResult;
  }

  @override
  Future<void> stop() async {
    listening = false;
  }

  void emit(String text, {required bool isFinal}) {
    _onResult?.call(text, isFinal);
    if (isFinal) listening = false;
  }
}

class _StoppableSpeechOutput implements SpeechOutputAdapter {
  _StoppableSpeechOutput({this.unavailable = false});

  final bool unavailable;
  int spoken = 0;
  bool stopped = false;
  Completer<void>? _pending;

  @override
  Future<void> speak(String text, SpeechLanguage language) {
    if (unavailable) throw SpeechLanguageUnavailableOutputException(language);
    spoken += 1;
    stopped = false;
    _pending = Completer<void>();
    return _pending!.future;
  }

  @override
  Future<void> stop() async {
    stopped = true;
    if (_pending != null && !_pending!.isCompleted) _pending!.complete();
  }
}
