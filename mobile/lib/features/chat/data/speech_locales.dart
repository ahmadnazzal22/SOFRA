/// Speech locale selection for the assistant chat.
///
/// The app supports Arabic (default) and English. Voice input and output must
/// follow the *app* language, not a hardcoded locale:
///
/// * Arabic prefers a Jordanian locale (`ar_JO`) because SOFRA is a Jordanian
///   product, then falls back to any installed Arabic locale.
/// * English prefers `en_US`, then any installed English locale.
///
/// `speech_to_text` exposes the locales installed on the device through
/// `SpeechToText.locales()`; the documentation recommends choosing a
/// `localeId` from that list instead of hardcoding one. Device engines are
/// inconsistent about `-` versus `_` separators, so comparisons are normalized
/// and the original installed identifier is returned unchanged.
library;

enum SpeechLanguage { arabic, english }

/// Maps an app locale language code (`ar`, `en`, …) to a speech language.
///
/// Anything that is not English is treated as Arabic, matching the app's
/// default locale.
SpeechLanguage speechLanguageFor(String languageCode) {
  final normalized = languageCode.trim().toLowerCase();
  return normalized == 'en' ? SpeechLanguage.english : SpeechLanguage.arabic;
}

/// Recognition locale candidates, most specific first.
List<String> speechLocaleCandidates(SpeechLanguage language) {
  return switch (language) {
    SpeechLanguage.arabic => const ['ar_JO', 'ar-JO', 'ar_001', 'ar'],
    SpeechLanguage.english => const ['en_US', 'en-US', 'en_GB', 'en-GB', 'en'],
  };
}

/// Speech-synthesis language tags, most specific first.
///
/// `flutter_tts` takes BCP-47 style tags (`ar-JO`) rather than the `ar_JO`
/// form used by `speech_to_text`.
List<String> ttsLanguageCandidates(SpeechLanguage language) {
  return switch (language) {
    SpeechLanguage.arabic => const ['ar-JO', 'ar'],
    SpeechLanguage.english => const ['en-US', 'en-GB', 'en'],
  };
}

/// The fallback recognition locale used when the platform cannot enumerate the
/// installed locales. It preserves the behaviour that existed before locale
/// selection was introduced instead of failing outright.
String preferredSpeechLocale(SpeechLanguage language) =>
    speechLocaleCandidates(language).first;

String _normalize(String localeId) =>
    localeId.trim().toLowerCase().replaceAll('-', '_');

/// Picks the identifier to pass to `speech_to_text`'s `localeId`.
///
/// Returns the *installed* identifier (so the engine receives exactly the form
/// it advertised), an exact candidate match when available, or `null` when the
/// device has no locale for the requested language. A `null` result means the
/// customer's language cannot be recognised on this device; callers must
/// explain that instead of silently dictating in the wrong language.
String? selectSpeechLocale(
  SpeechLanguage language,
  Iterable<String> installedLocales,
) {
  final installed = [
    for (final locale in installedLocales)
      if (locale.trim().isNotEmpty) locale,
  ];
  if (installed.isEmpty) return null;

  final wantedLanguage = switch (language) {
    SpeechLanguage.arabic => 'ar',
    SpeechLanguage.english => 'en',
  };

  for (final candidate in speechLocaleCandidates(language)) {
    final normalizedCandidate = _normalize(candidate);
    for (final locale in installed) {
      if (_normalize(locale) == normalizedCandidate) return locale;
    }
  }

  // No exact candidate: accept any installed locale of the same language.
  for (final locale in installed) {
    final normalized = _normalize(locale);
    if (normalized == wantedLanguage ||
        normalized.startsWith('${wantedLanguage}_')) {
      return locale;
    }
  }

  return null;
}
