// This is a basic Flutter widget test.
//
// To perform an interaction with a widget in your test, use the WidgetTester
// utility in the flutter_test package. For example, you can send tap and scroll
// gestures. You can also use WidgetTester to find child widgets in the widget
// tree, read text, and verify that the values of widget properties are correct.

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/chat/data/speech_adapters.dart';

import 'support/fakes.dart';

void main() {
  testWidgets('renders the Arabic chat and searches submitted text', (
    WidgetTester tester,
  ) async {
    final repository = FakeCatalogRepository();
    final speechInput = _FakeSpeechInput(emitFinal: false);
    final speechOutput = _FakeSpeechOutput();
    final assistant = FakeAssistantRepository();
    final auth = StubAuthRepository();
    final session = SessionController(
      repository: auth,
      storage: MemoryTokenStorage(),
      autoRefresh: false,
    );
    await tester.pumpWidget(
      SofraApp(
        repository: repository,
        speechInput: speechInput,
        speechOutput: speechOutput,
        assistantRepository: assistant,
        auth: auth,
        session: session,
        deliveryLocationStore: MemoryDeliveryLocationStore(),
        pollingEnabled: false,
      ),
    );
    await tester.pumpAndSettle();

    expect(
      find.text(
        'أهلاً بك في سفرة. يمكنك البحث في القوائم المنشورة، وإذا كان المساعد مفعلاً سأحاول مساعدتك بالحوار أيضاً.',
      ),
      findsOneWidget,
    );
    expect(find.text('وجبة مشبعة'), findsOneWidget);

    await tester.tap(find.byTooltip('تحدث إلى سفرة'));
    await tester.pumpAndSettle();
    expect(speechInput.listenCount, 1);
    expect(
      tester.widget<TextField>(find.byType(TextField)).controller!.text,
      'قهوة',
    );

    await tester.enterText(find.byType(TextField), 'قهوة');
    await tester.tap(find.byTooltip('إرسال الطلب'));
    await tester.pumpAndSettle();

    expect(speechInput.stopCount, 1);
    expect(repository.queries, ['قهوة']);
    expect(
      find.text('لم أجد نتيجة مطابقة في القوائم المنشورة.'),
      findsOneWidget,
    );

    await tester.tap(find.byTooltip('تشغيل الرد صوتياً').last);
    await tester.pump();
    expect(speechOutput.spokenTexts, [
      'لم أجد نتيجة مطابقة في القوائم المنشورة.',
    ]);
    expect(find.byTooltip('إيقاف القراءة'), findsOneWidget);

    await tester.tap(find.byTooltip('إيقاف القراءة'));
    await tester.pumpAndSettle();
    expect(speechOutput.stopCount, 1);
  });
}

class _FakeSpeechInput implements SpeechInputAdapter {
  _FakeSpeechInput({this.emitFinal = true});

  final bool emitFinal;
  int listenCount = 0;
  int stopCount = 0;

  @override
  Future<bool> initialize({
    required SpeechStatusHandler onStatus,
    required SpeechErrorHandler onError,
  }) async => true;

  @override
  Future<void> listen({
    required String localeId,
    required SpeechResultHandler onResult,
    required Duration listenFor,
    required Duration pauseFor,
  }) async {
    listenCount++;
    onResult('قهوة', emitFinal);
  }

  @override
  Future<void> stop() async {
    stopCount++;
  }
}

class _FakeSpeechOutput implements SpeechOutputAdapter {
  final List<String> spokenTexts = [];
  final Completer<void> _completion = Completer<void>();
  int stopCount = 0;

  @override
  Future<void> speak(String text) {
    spokenTexts.add(text);
    return _completion.future;
  }

  @override
  Future<void> stop() async {
    stopCount++;
    if (!_completion.isCompleted) _completion.complete();
  }
}
