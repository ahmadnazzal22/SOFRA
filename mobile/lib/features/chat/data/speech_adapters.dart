import 'package:flutter_tts/flutter_tts.dart';
import 'package:speech_to_text/speech_recognition_result.dart';
import 'package:speech_to_text/speech_to_text.dart';

typedef SpeechStatusHandler = void Function(String status);
typedef SpeechErrorHandler = void Function();
typedef SpeechResultHandler = void Function(String text, bool isFinal);

abstract interface class SpeechInputAdapter {
  Future<bool> initialize({
    required SpeechStatusHandler onStatus,
    required SpeechErrorHandler onError,
  });

  Future<void> listen({
    required String localeId,
    required SpeechResultHandler onResult,
    required Duration listenFor,
    required Duration pauseFor,
  });

  Future<void> stop();
}

abstract interface class SpeechOutputAdapter {
  Future<void> speak(String text);

  Future<void> stop();
}

class SpeechInputException implements Exception {
  const SpeechInputException();
}

class PlatformSpeechInputAdapter implements SpeechInputAdapter {
  PlatformSpeechInputAdapter({SpeechToText? speech})
    : _speech = speech ?? SpeechToText();

  final SpeechToText _speech;

  @override
  Future<bool> initialize({
    required SpeechStatusHandler onStatus,
    required SpeechErrorHandler onError,
  }) {
    return _speech.initialize(onStatus: onStatus, onError: (_) => onError());
  }

  @override
  Future<void> listen({
    required String localeId,
    required SpeechResultHandler onResult,
    required Duration listenFor,
    required Duration pauseFor,
  }) async {
    try {
      await _speech.listen(
        listenOptions: SpeechListenOptions(
          localeId: localeId,
          listenFor: listenFor,
          pauseFor: pauseFor,
          partialResults: true,
          cancelOnError: true,
          listenMode: ListenMode.dictation,
        ),
        onResult: (SpeechRecognitionResult result) =>
            onResult(result.recognizedWords, result.finalResult),
      );
    } on ListenFailedException {
      throw const SpeechInputException();
    } on SpeechToTextNotInitializedException {
      throw const SpeechInputException();
    }
  }

  @override
  Future<void> stop() async {
    await _speech.stop();
  }
}

class SpeechOutputException implements Exception {
  const SpeechOutputException();
}

class PlatformSpeechOutputAdapter implements SpeechOutputAdapter {
  PlatformSpeechOutputAdapter({FlutterTts? textToSpeech})
    : _textToSpeech = textToSpeech ?? FlutterTts();

  final FlutterTts _textToSpeech;
  bool _configured = false;

  Future<void> _configure() async {
    if (_configured) return;

    final jordanianArabic = await _textToSpeech.setLanguage('ar-JO');
    if (jordanianArabic == 0) {
      final arabic = await _textToSpeech.setLanguage('ar');
      if (arabic == 0) throw const SpeechOutputException();
    }

    await _textToSpeech.awaitSpeakCompletion(true);
    _configured = true;
  }

  @override
  Future<void> speak(String text) async {
    final phrase = text.trim();
    if (phrase.isEmpty) return;

    await _configure();
    final result = await _textToSpeech.speak(phrase);
    if (result == 0) throw const SpeechOutputException();
  }

  @override
  Future<void> stop() async {
    await _textToSpeech.stop();
  }
}
