# Android emulator journey — 2026-11-16 (post-fix)

Device: Android emulator `Medium_Phone_API_37.0` (API 37 Play Store x86_64 image),
headless (`-no-window -gpu swiftshader_indirect`), 1080x2400 @ 420 dpi.
Host: Windows, 16 GB RAM. No physical device was available — every result below is
**emulator-only coverage**, not physical-device validation.

Backend target: the running local API at `http://127.0.0.1:8000` reached from the
emulator as `http://10.0.2.2:8000` (app default), backed by the Docker DB service
`backend-db-1` (volume `sofra_phase_b_postgres_data`, port 55427 loopback ->
`127.0.0.1:55432`).

APK under test: `mobile/build/app/outputs/flutter-apk/app-debug.apk`
(debug, `com.sofra.sofra_client`), built at the end of this session with
`flutter build apk --debug` (exit 0), installed with `adb install -r`.

## Journey steps and results

| Step | Action | Evidence | Result |
| --- | --- | --- | --- |
| 1 | Launch app | `android-integration-01-welcome.png` | Welcome screen renders (Arabic RTL, «أهلاً بك في سُفرة», زر «ابدأ») |
| 2 | Tap «ابدأ» | `android-integration-02-chat.png` | Chat opens with greeting, quick prompts «وجبة مشبعة / إشي خفيف / حار ولذيذ» |
| 3 | Tap «وجبة مشبعة» | `android-integration-03-results.png` | Live API results: «وجبة اطفال بيف» and «وجبة اطفال تشكن», 2.370 د.أ, برجر ميكرز — فرع تجريبي 1 |
| 4 | Tap «أضف» on both results | `android-integration-04-draft-two-lines.png` | Draft badge shows `2` |
| 5 | Tap the draft badge | `android-integration-05-draft-sheet.png` | «مسودة طلبك» sheet lists both lines, quantity 1 each, «المجموع التقديري للأصناف 4.740 د.أ» |
| 6 | Tap «زيادة الكمية» on line 1 | `android-integration-06-quantity-increment.png` | Quantity 2, total recalculated to 7.110 د.أ |
| 7 | Tap «تقليل الكمية» on line 1 | `android-integration-07-quantity-decrement.png` | Quantity 1, total back to 4.740 د.أ |
| 8 | Dismiss sheet, reopen it | `android-integration-08-draft-reopened.png` | Draft state survives closing/reopening the sheet (same route) |
| 9 | Force-stop, relaunch, open chat | `android-integration-09-after-restart.png` | Draft and chat history are gone — expected: `ChatViewModel` is route-scoped and in-memory, there is no persistence layer |
| 10 | Tap badge with an empty draft | `android-integration-10-after-restart-badge.png` | Badge icon disabled, nothing opens (guard `viewModel.hasDraft`) |

## Defect found and fixed in this session

Before the fix, step 5 crashed the whole screen with:

```
Error: Could not find the correct Provider<ChatViewModel> above this DraftOrderSheet Widget
```

Cause: `showModalBottomSheet` builds its sheet through the app-level `Navigator`,
which sits *above* the `/chat` route where `ChangeNotifierProvider<ChatViewModel>`
is created, so `context.watch<ChatViewModel>()` inside `DraftOrderSheet` had no
provider in scope. This reproduced on the emulator even though the widget suite
was green, because no existing test opened the sheet.

Fix: `_openDraft` now re-provides the existing instance
(`ChangeNotifierProvider<ChatViewModel>.value`) to the sheet instead of relying on
route scope. Regression test: `test/draft_order_test.dart` (fails with
`ProviderNotFoundException` on the previous code).

## Crash analysis (emulator instability earlier in the session)

Symptom: the emulator went `device offline` right after app launch and
`sys.boot_completed` never became `1`; `system_server` crash-looped with
`IllegalStateException: Failed to read /data/misc/apexdata/com.android.permission/access.abx`
(`XmlPullParserException: Unexpected magic 00000000`).

Cause: the AVD userdata image was corrupted. The host disk reached 0 bytes free
during an earlier boot/wipe (`df` showed `C: 238G 238G 0 100%`), so guest writes
produced zero-filled holes. `-wipe-data` alone did not help because the qcow2
overlay still carried the damaged allocation.

Remedy (emulator state only, no application or user data involved):
1. free disk space (removed `~/.gradle/caches`, the stale AVD snapshot copy and
   temp installer artifacts) — 48 GB free,
2. delete `userdata-qemu.img`, `userdata-qemu.img.qcow2`, `cache.img*` and
   `snapshots/` for that AVD (the previous hard kill held them open: the process is
   `qemu-system-x86_64-headless.exe`, which the earlier stop command missed),
3. boot fresh; `sys.boot_completed=1` returned in ~200 s and the app then ran
   stably through all steps above.

Log of the failing boot: `docs/evidence/emulator-integration.log` was overwritten by
the successful boot; the corrupt-userdata crash text is quoted in this file and was
captured from `adb logcat -b crash` before the wipe.

## Re-verification of the sheet cycle (21:20)

The first pass produced `-08-draft-reopened.png` with the same bytes as the
preceding frame, which is weak evidence for a close/reopen cycle. The cycle was
re-run from a cold start and captured as separate frames:

| Step | Action | Frame | Observation |
|---|---|---|---|
| 1 | force-stop, relaunch, «ابدأ», chip «وجبة مشبعة», «أضف» ×2 | `-11-draft-before-sheet.png` | two result cards, badge `2`, no sheet |
| 2 | tap the badge | `-12-sheet-open.png` (09:20) | sheet: 2 lines × qty 1, subtotal **4.740 د.أ** |
| 3 | tap the scrim above the sheet | `-13-sheet-closed.png` (09:20) | sheet gone, chat visible, badge still `2` |
| 4 | tap the badge again | `-14-sheet-reopened.png` (09:20) | same 2 lines and 4.740 د.أ — state survived the sheet lifecycle |

Frames 11/13 and 12/14 are pixel-identical because the rendered state is
identical; the differing pairs (11 vs 12) prove the sheet opened and closed.

## Not covered here

- Physical device (none available): USB install, OEM location permissions, real
  GPS, real microphone/speech plugins.
- Draft persistence across app restarts (not implemented — see step 9).
- Maestro E2E flows in `e2e/mobile/*.yaml`: still written for the previous app that
  opened directly into chat, and Maestro cannot run on this Windows host.
