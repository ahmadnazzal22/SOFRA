import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/core/locale/locale_controller.dart';
import 'package:sofra_client/features/chat/data/catalog_repository.dart';
import 'package:sofra_client/features/chat/data/speech_adapters.dart';
import 'package:sofra_client/features/chat/data/speech_locales.dart';
import 'package:sofra_client/features/chat/models/catalog_search_result.dart';

void main() {
  group('speechLanguageFor', () {
    test('maps the app language codes to speech languages', () {
      expect(speechLanguageFor('ar'), SpeechLanguage.arabic);
      expect(speechLanguageFor('en'), SpeechLanguage.english);
      expect(speechLanguageFor('EN'), SpeechLanguage.english);
      // Unknown codes fall back to the app default language.
      expect(speechLanguageFor('fr'), SpeechLanguage.arabic);
    });
  });

  group('selectSpeechLocale', () {
    test('prefers Jordanian Arabic when the device has it', () {
      expect(
        selectSpeechLocale(SpeechLanguage.arabic, ['en_US', 'ar_JO']),
        'ar_JO',
      );
    });

    test('matches installed locales regardless of separator style', () {
      expect(
        selectSpeechLocale(SpeechLanguage.arabic, ['en-US', 'ar-JO']),
        'ar-JO',
      );
    });

    test('falls back to another installed Arabic locale', () {
      expect(
        selectSpeechLocale(SpeechLanguage.arabic, ['en_US', 'ar_EG']),
        'ar_EG',
      );
    });

    test('returns null when the device has no locale for the language', () {
      expect(selectSpeechLocale(SpeechLanguage.arabic, ['en_US', 'fr_FR']), isNull);
      expect(selectSpeechLocale(SpeechLanguage.english, ['ar_JO']), isNull);
      expect(selectSpeechLocale(SpeechLanguage.english, const []), isNull);
    });

    test('prefers US English for English', () {
      expect(
        selectSpeechLocale(SpeechLanguage.english, ['en_GB', 'en_US']),
        'en_US',
      );
    });
  });

  test('TTS candidates use BCP-47 tags', () {
    expect(ttsLanguageCandidates(SpeechLanguage.arabic).first, 'ar-JO');
    expect(ttsLanguageCandidates(SpeechLanguage.english).first, 'en-US');
    expect(preferredSpeechLocale(SpeechLanguage.arabic), 'ar_JO');
  });

  testWidgets('speaks replies in the app language', (tester) async {
    final output = _RecordingSpeechOutput();
    final localeController = LocaleController();
    await tester.pumpWidget(
      SofraApp(
        repository: _EmptyCatalogRepository(),
        speechInput: _RecordingSpeechInput(),
        speechOutput: output,
        localeController: localeController,
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('وجبة مشبعة'));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('تشغيل الرد صوتياً').last);
    await tester.pump();
    expect(output.languages, [SpeechLanguage.arabic]);

    await localeController.setLocale(const Locale('en'));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('تشغيل الرد صوتياً').last);
    await tester.pump();
    expect(output.languages, [SpeechLanguage.arabic, SpeechLanguage.english]);
  });

  testWidgets('explains when the app language cannot be recognised', (
    tester,
  ) async {
    final localeController = LocaleController();
    await tester.pumpWidget(
      SofraApp(
        repository: _EmptyCatalogRepository(),
        speechInput: _RecordingSpeechInput(unavailable: true),
        speechOutput: _RecordingSpeechOutput(),
        localeController: localeController,
      ),
    );
    await tester.pumpAndSettle();

    await localeController.setLocale(const Locale('en'));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('تحدث إلى سفرة'));
    await tester.pump();

    expect(
      find.text(
        'Speech recognition for English is not available on this device. '
        'You can type instead.',
      ),
      findsOneWidget,
    );
  });
}

class _EmptyCatalogRepository implements CatalogRepository {
  @override
  Future<List<CatalogSearchResult>> search(String query) async => const [];

  @override
  void dispose() {}
}

class _RecordingSpeechInput implements SpeechInputAdapter {
  _RecordingSpeechInput({this.unavailable = false});

  final bool unavailable;
  final List<SpeechLanguage> languages = [];

  @override
  Future<bool> initialize({
    required SpeechStatusHandler onStatus,
    required SpeechErrorHandler onError,
  }) async => true;

  @override
  Future<List<String>> availableLocales() async => const ['ar_JO', 'en_US'];

  @override
  Future<void> listen({
    required SpeechLanguage language,
    required SpeechResultHandler onResult,
    required Duration listenFor,
    required Duration pauseFor,
  }) async {
    languages.add(language);
    if (unavailable) throw SpeechLanguageUnavailableException(language);
  }

  @override
  Future<void> stop() async {}
}

class _RecordingSpeechOutput implements SpeechOutputAdapter {
  final List<SpeechLanguage> languages = [];
  final Completer<void> _completion = Completer<void>();

  @override
  Future<void> speak(String text, SpeechLanguage language) {
    languages.add(language);
    return _completion.future;
  }

  @override
  Future<void> stop() async {
    if (!_completion.isCompleted) _completion.complete();
  }
}
