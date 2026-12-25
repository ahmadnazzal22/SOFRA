# Stage 3 (Flutter) and Stage 5 (voice) — execution evidence, 2026-11-17

## Stage 3 — analyzer and tests (worktree `integration/phase-closure`)

| Command | Result | Log |
|---|---|---|
| `flutter pub get` | OK | — |
| `flutter analyze` | **No issues found!** (9.5 s, after the Stage 5 edits) | — |
| `flutter test` (full suite) | **172 passed**, exit 0 (21 s) | `evidence/flutter-test-20261117-voice.log` |
| `flutter test test/speech_locale_test.dart test/widget_test.dart test/chat_states_test.dart test/draft_persistence_test.dart` | **26 passed** (focused re-run of the touched areas) | — |

The full suite was 163 tests before Stage 5 and 172 after (9 new tests).

## Stage 5 — locale-aware Arabic/English voice

### Root cause

- `mobile/lib/features/chat/presentation/chat_screen.dart` passed a literal
  `localeId: 'ar_JO'` to `speech_to_text`, so an English app language still
  dictated Arabic (and a device without that exact tag was at the mercy of the
  engine).
- `PlatformSpeechOutputAdapter.speak(String text)` had no language parameter;
  `_configure()` walked a fixed `ar-JO` → `ar` chain.
- All voice error messages were Arabic-only strings, independent of the app
  language.

### Research (official sources)

- `speech_to_text` (`pub.dev/packages/speech_to_text`): the plugin defaults to
  the device locale; the documented way to switch language is
  `speech.locales()` → pass that `LocaleName.localeId` into `listen`. The
  package explicitly recommends populating choices dynamically instead of
  hardcoding.
- `flutter_tts` (`pub.dev/documentation/flutter_tts/latest`): `setLanguage`
  returns `1` on success and `0` when the engine rejects the language;
  `isLanguageAvailable` answers availability; `getLanguages` lists installed
  voices.
- Community reports (Stack Overflow / halzoblog) show engines are inconsistent
  about `ar_JO` vs `ar-JO`; therefore the implementation matches on normalized
  identifiers and passes back the engine's own spelling.

### Implementation

New `mobile/lib/features/chat/data/speech_locales.dart`:

- `SpeechLanguage { arabic, english }` and `speechLanguageFor(languageCode)`
  (anything that is not `en` is Arabic, matching the app default).
- `speechLocaleCandidates` — `ar_JO`, `ar-JO`, `ar_001`, `ar` / `en_US`,
  `en-US`, `en_GB`, `en-GB`, `en`.
- `selectSpeechLocale(language, installed)` — exact normalized match first
  (returns the *installed* identifier), then any installed locale of the same
  language, else `null`.
- `ttsLanguageCandidates` — BCP-47 tags (`ar-JO`, `ar` / `en-US`, `en-GB`, `en`).
- `preferredSpeechLocale` — fallback used when a platform cannot enumerate
  locales (desktop/web), preserving the previous behaviour instead of failing.

`mobile/lib/features/chat/data/speech_adapters.dart`:

- `SpeechInputAdapter.listen` now takes `required SpeechLanguage language`;
  `PlatformSpeechInputAdapter` resolves the locale against
  `availableLocales()` (i.e. `SpeechToText.locales()`), throws
  `SpeechLanguageUnavailableException` when the device has no locale for the
  app language, and maps plugin failures to `SpeechInputException`.
- `SpeechOutputAdapter.speak(String text, SpeechLanguage language)`; the TTS
  adapter negotiates languages with `isLanguageAvailable` + `setLanguage`
  (treating `0` as rejection), caches the configured language, and throws
  `SpeechLanguageUnavailableOutputException` when nothing matches.

`mobile/lib/features/chat/presentation/chat_screen.dart`:

- Reads `LocaleController.locale.languageCode` through `context.read` (with an
  Arabic fallback when no controller is in scope) and passes the result to both
  adapters — the app language now drives dictation and playback.
- `_VoiceMessages` carries the Arabic and English variants of every voice
  message (start failure, unavailable input, missing language, microphone
  permission, missing plugin, stop failures, missing voice, playback failure).

Tests: new `mobile/test/speech_locale_test.dart` (9 tests) covers language
mapping, exact/separator-insensitive/fallback resolution, `null` when the
language is absent, TTS candidate ordering, an Arabic→English app-language
switch reaching the adapter, and the English "cannot recognise" message.
Existing fakes in `test/widget_test.dart`, `test/chat_states_test.dart` and
`test/draft_persistence_test.dart` were updated to the new signatures; no
assertion was weakened or removed.

### Not verified (limitation)

No Android/iOS device is attached to this host. The emulator AVD
`Medium_Phone_API_37.0` was not booted, and an emulator provides no reliable
microphone/speaker or Arabic speech engine anyway, so **no on-device recognition
or playback was observed**. `integration_test/` still requires a booted
emulator and a seeded backend. The voice work is therefore verified at code,
analyzer and widget-test level only.

## Backend test truth for this stage

| Run | Command | Result |
|---|---|---|
| Full suite | `pytest -q -rs` on `sofra_test` | 862 passed, 21 failed, 4 skipped, 1 teardown error (`evidence/backend-suite-20261117-recovery-run2.log`) |
| 12 assistant test files | same DSN | **175 passed, 4 skipped** |

The 21 failures are the shared-database isolation defect (D-BE-01) analysed in
`STAGE1_CLAIM_AUDIT_20261117.md`; isolated re-runs of representative failures
pass.
