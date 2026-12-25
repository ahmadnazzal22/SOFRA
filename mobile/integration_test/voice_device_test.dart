// Device-level proof for the real voice stack.
//
// Unlike the widget tests, this runs on a real Android device/emulator with
// the platform speech engine and the platform text-to-speech engine, so it
// proves what unit tests cannot:
//
//   * the microphone permission is really held and the recognition engine
//     really initialises,
//   * `speech_to_text` really reports the installed recognition locales, and
//     the app's locale negotiation uses them,
//   * a language the device cannot recognise is refused instead of dictated
//     in the wrong language,
//   * `flutter_tts` really finds voices and finishes speaking.
//
// It cannot prove recognition accuracy or audio quality: the emulator has no
// human speaking into the microphone, so a spoken-Arabic transcript is
// impossible here. The test asserts the engine contract instead and says so.
//
// Run against a booted emulator and the local backend:
//   flutter test integration_test/voice_device_test.dart -d emulator-5554 \
//     --dart-define=SOFRA_API_BASE_URL=http://127.0.0.1:8000
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/chat/data/speech_adapters.dart';
import 'package:sofra_client/features/chat/data/speech_locales.dart';
import 'package:speech_to_text/speech_to_text.dart';
import 'package:flutter_tts/flutter_tts.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('the real speech engines honour the app language', (
    tester,
  ) async {
    // --- device speech input engine -------------------------------------
    final speech = SpeechToText();
    final statuses = <String>[];
    final initialized = await speech.initialize(
      onStatus: (status) => statuses.add(status),
      onError: (error) => statuses.add('error:${error.errorMsg}'),
    );
    debugPrint('STT initialized=$initialized');
    expect(
      initialized,
      isTrue,
      reason: 'the device must expose a speech recognition service',
    );

    final locales = [
      for (final locale in await speech.locales()) locale.localeId,
    ];
    debugPrint('STT locales=$locales');

    final arabicLocale = selectSpeechLocale(SpeechLanguage.arabic, locales);
    final englishLocale = selectSpeechLocale(SpeechLanguage.english, locales);
    debugPrint('STT arabic=$arabicLocale english=$englishLocale');
    expect(
      englishLocale,
      isNotNull,
      reason: 'this device must be able to dictate English',
    );

    // English dictation must really start through the production adapter.
    final input = PlatformSpeechInputAdapter(speech: speech);
    final recognised = <String>[];
    await input.listen(
      language: SpeechLanguage.english,
      listenFor: const Duration(seconds: 4),
      pauseFor: const Duration(seconds: 2),
      onResult: (text, isFinal) {
        recognised.add('$text|$isFinal');
      },
    );
    debugPrint('STT english listen started, statuses=$statuses');
    await Future<void>.delayed(const Duration(seconds: 5));
    await input.stop();
    debugPrint('STT english results=$recognised statuses=$statuses');

    // A language with no installed recognition locale must be refused: the
    // app explains it and falls back to typing rather than dictating in a
    // different language. This emulator ships no Arabic model at all.
    if (arabicLocale == null) {
      await expectLater(
        () => input.listen(
          language: SpeechLanguage.arabic,
          listenFor: const Duration(seconds: 4),
          pauseFor: const Duration(seconds: 2),
          onResult: (text, isFinal) {},
        ),
        throwsA(isA<SpeechLanguageUnavailableException>()),
        reason: 'never dictate Arabic through a non-Arabic recogniser',
      );
      debugPrint('STT arabic correctly refused: no ar locale installed');
    } else {
      debugPrint('STT arabic available at $arabicLocale');
    }

    // --- device speech output engine ------------------------------------
    final tts = FlutterTts();
    Future<List<String>> availableCandidates(SpeechLanguage language) async {
      final available = <String>[];
      for (final candidate in ttsLanguageCandidates(language)) {
        if (await tts.isLanguageAvailable(candidate) == true) {
          available.add(candidate);
        }
      }
      return available;
    }

    final arabicVoices = await availableCandidates(SpeechLanguage.arabic);
    final englishVoices = await availableCandidates(SpeechLanguage.english);
    debugPrint('TTS arabic=$arabicVoices english=$englishVoices');
    expect(
      englishVoices,
      isNotEmpty,
      reason: 'the device needs at least one English TTS voice',
    );

    final output = PlatformSpeechOutputAdapter(textToSpeech: tts);
    await output.speak('Welcome to Sofra', SpeechLanguage.english);
    debugPrint('TTS spoke English');

    if (arabicVoices.isEmpty) {
      await expectLater(
        () => output.speak('مرحبا، هذه سفرة', SpeechLanguage.arabic),
        throwsA(isA<SpeechLanguageUnavailableOutputException>()),
        reason: 'never read Arabic with a non-Arabic voice',
      );
      debugPrint('TTS arabic correctly refused: no ar voice installed');
    } else {
      await output.speak('مرحبا، هذه سفرة', SpeechLanguage.arabic);
      debugPrint('TTS spoke Arabic using $arabicVoices');
    }
    await output.stop();

    // --- the app still renders after real engine use ---------------------
    await tester.pumpWidget(SofraApp(initialLocation: '/login'));
    await tester.pumpAndSettle();
    expect(find.byType(TextField), findsNWidgets(2));
  });
}
