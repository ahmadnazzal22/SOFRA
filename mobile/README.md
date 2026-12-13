# SOFRA Flutter client

## Run and validate

From this directory:

```powershell
flutter pub get
flutter analyze
flutter test
flutter run --dart-define=SOFRA_API_BASE_URL=http://10.0.2.2:8000
```

`10.0.2.2` reaches the host from the Android emulator. Supply the backend URL
appropriate for the target device; a physical device must be able to reach that
host on the network.

## Conversation and speech

Text search calls the SOFRA catalog API. Arabic speech input uses the platform
speech-recognition service with locale `ar_JO`; assistant text can be played
through platform text-to-speech, preferring `ar-JO` and falling back to `ar`.
The UI uses `SpeechInputAdapter` and `SpeechOutputAdapter`, so a later approved
provider can replace the platform adapters without changing the conversation.

Speech recognition requires microphone permission and an installed Arabic
speech service. Text-to-speech requires a device Arabic voice. Availability and
quality vary by device. The adapters do not send audio to SOFRA or configure a
cloud speech provider; the operating system's speech service may have its own
network and privacy behavior, which must be reviewed on supported devices.
Voice input currently transcribes text into the composer; the user submits it
using the same text-search path.

The Flutter client's cart is a draft only. It does not create backend orders,
collect payment, or call an LLM. Do not treat test catalog fixtures or test
delivery fees as real offers.
