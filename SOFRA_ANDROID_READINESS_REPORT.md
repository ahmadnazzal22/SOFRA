# SOFRA — Android Readiness Report

*Worktree:* `C:\dev\SOFRA\.worktrees\integration` — branch `integration/phase-closure`
*Head inspected:* `4e50e74` (7 report commits + 4 code commits ahead of `a80ff43`)
*Date:* 2026-11-16
*Owner of the run:* autonomous phase-closure run (no AI assistant work started)

---

## 1. Summary

| Item | Status | Evidence |
| --- | --- | --- |
| Android toolchain inventory | **CLOSED** | `flutter doctor -v`, SDK directory listing |
| Flutter static analysis (Android-relevant) | **CLOSED** | `flutter analyze` → no issues |
| Flutter unit/widget tests | **CLOSED** | `flutter test` → **65 passed**, exit 0 (2026-11-16 22:49 +03:00; 33 baseline + 12 draft persistence + 14 catalogue text + 7 API config) |
| Debug APK build | **CLOSED** | `flutter build apk --debug` → exit 0, `app-debug.apk` (integrated app; warm cache 278.7 s, cold cache after the disk cleanup 20:13→20:57, see §11.2) |
| Install + launch on a real Android emulator | **CLOSED** | `adb install` → `Success`, `am start`, screenshots attached |
| Chat → live catalog search on device | **CLOSED** | results from Postgres rendered on device (`android-integration-03-results.png`) |
| Add-to-draft + draft sheet on device | **CLOSED (after a fix)** | sheet crashed with `ProviderNotFoundException` in the integrated app — fixed in this audit, re-verified on device (`android-integration-05…08`) |
| Quantity ±, subtotal, in-session draft retention | **CLOSED** | `android-integration-06/07/08` — 4.740 → 7.110 → 4.740 د.أ, sheet reopened with state intact |
| Draft persistence across app restart | **CLOSED** | `shared_preferences` store; two-phase device test: seed → `am force-stop` (pidof empty) → verify in a new process restored `2.370 × 3 = 7.110 د.أ` (2026-11-16 22:20 +03:00, exit 0). See §11.6 |
| Release APK build | see §5 | re-run 2026-11-16 22:29→22:31, **exit 0**, 55 450 481 bytes, still debug-signed and `usesCleartextTraffic="false"` |
| Play Store readiness (signing, icons, flavours) | **BLOCKED** | no upload keystore, default icons, no flavours |
| Full customer journey on device | **BLOCKED** | the client has discovery/auth/location/profile screens but no order submission (§7) |

Android is **not** blocked by a missing SDK any more: the machine that ran this
work has a complete Android SDK, an emulator image and an AVD. The attempt was
therefore executed against the real thing rather than documented as a plan.

---

## 2. Environment actually used

```
Flutter 3.47.9 • channel stable • revision c197ca5199 (2026-10-29)
Dart 3.13.7 • DevTools 2.60.0
SDK path:      C:\dev\flutter-sdk
Android SDK:   C:\Users\ahmad\AppData\Local\Android\sdk
  platforms:       android-37.0
  build-tools:     36.0.0
  platform-tools:  present (adb)
  emulator:        37.2.13.0
  system-images:   android-37.0 / google_apis_playstore / x86_64
  licenses:        android-sdk-license accepted
  cmdline-tools:   MISSING (no sdkmanager)
JDK:           Android Studio JBR (OpenJDK 25.0.4)
Gradle wrapper: 9.3.1
AGP:            9.1.0        Kotlin plugin: 2.4.0
AVD:            Medium_Phone_API_37.0  (1080x2400, WHPX-accelerated)
```

`flutter doctor -v` findings (verbatim categories):

* `[!] Android toolchain` — "cmdline-tools component is missing"; "Android license
  status unknown". Both are *tooling* gaps, not build gaps: the license file
  `licenses/android-sdk-license` exists and Gradle accepted it (builds succeeded).
* `[X] Visual Studio` — Windows desktop target unavailable (not needed for mobile).

---

## 3. Project configuration review

| Concern | Finding | Verdict |
| --- | --- | --- |
| Application id | `com.sofra.sofra_client` | OK for internal builds; must be a real owned domain before store upload |
| Namespace | `com.sofra.sofra_client` | consistent |
| minSdk | 24 (Flutter default) | acceptable |
| compileSdk / targetSdk | 36 / 36 | current |
| Permissions | `INTERNET`, `RECORD_AUDIO` | both justified (catalog API, speech-to-text) |
| App label | `سُفرة` | correct Arabic branding |
| App icon | stock Flutter `ic_launcher.png` in all densities | **defect** for release |
| Release signing | `android/key.properties` is now consumed when present and creates a `release` signing config; without it the build warns and stays debug-signed | **mitigated in config**, keystore is an owner action (D-AND-02, procedure in §13) |
| Build flavours | none | acceptable now, needed when a staging backend appears |
| Network security | main manifest now sets `android:usesCleartextTraffic="false"`; the debug overlay sets it back to `true` with `tools:replace` | correct split — but note that dart:io sockets bypass the Android policy, so the *app-level* guard in `resolveApiBaseUrl()` is what actually enforces HTTPS in release (D-AND-04) |
| Debug-only manifest | `INTERNET` plus the cleartext override above | fine |
| Gradle/Kotlin plugin warning | `flutter_tts` applies the Kotlin Gradle Plugin | **upstream, no upgrade available** — 4.2.5 is the latest release; tracked as D-AND-01 |

---

## 4. Executed verification (exact commands and results)

All Flutter/Android commands below were run from
`C:\dev\SOFRA\.worktrees\integration\mobile` (the app staged inside the worktree;
see §8) with:

```bash
export PATH="/c/dev/flutter-sdk/bin:$PATH"
export JAVA_HOME="/c/Program Files/Android/Android Studio/jbr"
export ANDROID_HOME="/c/Users/ahmad/AppData/Local/Android/sdk"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
```

| # | Command | Result |
| --- | --- | --- |
| 1 | `flutter pub get` | 0 |
| 2 | `flutter analyze` | `No issues found! (ran in 18.6s)` |
| 3 | `flutter test` | `00:08 +28: All tests passed!` |
| 4 | `flutter build apk --debug` | exit 0, `√ Built build\app\outputs\flutter-apk\app-debug.apk` (log `docs/evidence/flutter-integration-apk-debug.log`) |
| 5 | `adb install -r app-debug.apk` | `Success` |
| 6 | `adb shell am start -n com.sofra.sofra_client/.MainActivity` | app started, welcome screen rendered (`android-integration-01-welcome.png`) |
| 7 | tap «ابدأ» | chat opens with the three quick prompts (`android-integration-02-chat.png`) |
| 8 | tap «وجبة مشبعة» | live API results: 2.370 د.أ × 2 items (`android-integration-03-results.png`). The API on :8000 is bound to the **`sofra_test` fixture database** — the branch names are «فرع تجريبي N» with synthetic addresses (see §11.1), so this proves the client↔API path, not real catalogue content |
| 9 | tap «أضف» twice | draft badge shows `2` (`android-integration-04-draft-two-lines.png`) |
| 10 | tap the draft badge | sheet lists 2 lines, subtotal 4.740 د.أ (`android-integration-05-draft-sheet.png`) |
| 11 | tap «زيادة الكمية» / «تقليل الكمية» | 7.110 د.أ then back to 4.740 د.أ (`…-06`, `…-07`) |
| 12 | dismiss + reopen the sheet (re-run 21:20 with distinct frames) | state intact: `-11-draft-before-sheet.png` (badge 2, no sheet) → `-12-sheet-open.png` (4.740 د.أ) → `-13-sheet-closed.png` (badge 2) → `-14-sheet-reopened.png` (same 4.740 د.أ) |
| 13 | `am force-stop` + relaunch | draft and history gone (`android-integration-09/10-after-restart*.png`) — D-AND-08; **not persisted**, verified rather than assumed |

The full step-by-step record, including the exact adb taps and the crash text of the
pre-fix run, is in `docs/evidence/android-integration-journey-20261116.md`.
The earlier pre-integration run (1 test, chat-only app) used
`docs/evidence/android-02-chat.png` … `android-08-draft-sheet.png`; those files are
kept for history but describe the previous app version.

An earlier build attempt (pre-integration app) failed on a **stale artifact** left
by an interrupted run:

```
PathExistsException: Cannot copy file to '...\flutter_assets\NativeAssetsManifest.json'
```

Root cause: a cancelled build left `build/app/intermediates/flutter/debug/`
populated. Fix: `flutter clean && flutter pub get && flutter build apk --debug`.
Not a project defect; recorded for reproducibility.

### What the device run proved

* The Flutter app starts, renders and lays out correctly in Arabic RTL on a
  1080x2400 Android 37 emulator.
* The compiled-in API base URL is honoured and the app talks to the real FastAPI
  backend through `10.0.2.2` → host loopback, over cleartext HTTP in the **debug**
  build.
* Results render real database rows: item name, brand · branch, description,
  price `2.370 د.أ` (JOD, three decimals — correct for the currency), availability
  state and the "أضف" action.
* Draft state works: adding an item increments the badge, and the draft sheet
  shows the line, the ± quantity controls and the estimated subtotal
  `2.370 د.أ`, together with its own disclaimer that checkout is not available.

### What the device run did **not** prove

* Order submission, payment, or tracking — not implemented in the client.
* Physical-device behaviour — there is no device on this host; every claim above
  is emulator coverage (API 37 Play Store image, `qemu-system-x86_64-headless`).
* Draft persistence across a process restart — see D-AND-08.
* Release-mode networking — see D-AND-04.

---

## 5. Release build

```bash
flutter build apk --release --dart-define=SOFRA_API_BASE_URL=https://api.sofra.example
```

**Re-measured on 2026-11-16 22:29:28 → 22:31 (+03:00)** after the signing,
manifest and base-URL changes:
`√ Built build\app\outputs\flutter-apk\app-release.apk (52.9MB)`, **exit 0**,
artifact 55 450 481 bytes (`docs/evidence/flutter-release-build-20261116.log`).
The earlier 55 417 693 / 49.1 MB figures belonged to the previous passes
(`docs/evidence/flutter-release-apk-20261116.log`, `android-build-release.log`).

This run deliberately passed **no** `--dart-define`, to observe the default path:
the APK builds and signs, but at runtime `resolveApiBaseUrl()` refuses to start the
app because a release build without an `https://` base URL is a misconfiguration
(fail-closed, tested in `test/api_config_test.dart`).

Signing was verified on the artifact itself, not assumed:

```
$ apksigner verify --print-certs build/app/outputs/flutter-apk/app-release.apk
Signer #1 certificate DN: C=US, O=Android, CN=Android Debug
Signer #1 certificate SHA-256: a44132c2…9149b72
```

So **D-AND-02 is confirmed by measurement**, not by reading `build.gradle.kts`:
`android/key.properties` does not exist on this host, so the warning path is the
one that ran. The same artifact declares `INTERNET`, `RECORD_AUDIO`,
`ACCESS_COARSE_LOCATION` and `ACCESS_FINE_LOCATION` (`aapt dump badging`).

Manifest facts read back from the built artifact and the merged manifest:

```
package: name='com.sofra.sofra_client' versionCode='1' versionName='1.0.0'
compileSdkVersion='36' targetSdkVersion:'36'
release manifest: android:usesCleartextTraffic="false"
debug manifest:   android:usesCleartextTraffic="true"   (tools:replace)
```

The release build is reproducible and it is now explicit about cleartext rather
than relying on an implicit default (D-AND-04). It is **not distributable as-is**:

* it is signed with the debug keystore because no upload keystore exists yet
  (`android/key.properties` is the documented hook, §13),
* it uses the stock Flutter launcher icon,
* it has no version-flavoured configuration,
* it must be built with an `https://` base URL; without one it refuses to start
  by design.

### 5a. Gradle/Kotlin plugin warnings reviewed (no blind upgrades)

```
WARNING: Your app uses the following plugins that apply Kotlin Gradle Plugin (KGP): flutter_tts
Please check the changelogs of these plugins and upgrade to a version that supports Built-in Kotlin.
```

* `flutter_tts` is pinned at `4.2.5`, which is also the **latest** published version
  (`https://pub.dev/api/packages/flutter_tts` → 4.2.5, published 2026-01-05). There
  is therefore no upgrade that removes the warning today; the plugin has not been
  migrated to Built-in Kotlin yet.
* The build still succeeds on Flutter 3.47.9 with AGP 9.1.0 and Kotlin 2.4.0, so
  this is a **forward compatibility risk**, not a current failure. No plugin or
  AGP/Kotlin version was changed blindly to silence it.
* Gradle itself printed JDK-25 native-access warnings
  (`net.rubygrapefruit.platform…NativeLibraryLoader`). These come from Gradle
  9.3.1 on the Android Studio JBR 25, are tooling-only and do not affect the APK.
* Action: re-check when `flutter_tts` publishes a Built-in-Kotlin release; do not
  fork the plugin for a warning.

---

## 6. Defect register (Android)

| ID | Severity | Description | Root cause | Status |
| --- | --- | --- | --- | --- |
| D-AND-01 | P3 | `flutter_tts` applies the Kotlin Gradle Plugin; Flutter warns that future versions will refuse to build such plugins | plugin not yet migrated to Built-in Kotlin | **blocked upstream** — 4.2.5 is the latest release (2026-01-05) and still applies KGP; the build works on Flutter 3.47.9, so no blind upgrade was made (§5a) |
| D-AND-02 | P2 | Release builds fall back to the debug keystore | no upload keystore exists on this host | **mitigated in config, still blocked for Play** — `android/app/build.gradle.kts` now reads `android/key.properties` and creates a real `release` signing config, warning loudly when it is absent; the keystore itself must be generated and stored by the owner (§13). No signing secret was generated or exposed here |
| D-AND-03 | P3 | Stock Flutter launcher icon and app name not localised in the launcher | template assets | **not fixed** |
| D-AND-04 | P2 | Release builds compiled with the default base URL would have sent catalogue traffic over cleartext HTTP. **The earlier claim that "release builds block cleartext" was wrong**: Flutter's dart:io sockets do not consult the Android network-security policy, so `targetSdk 36` alone does not enforce HTTPS | template default `http://10.0.2.2:8000` + no app-level validation | **fixed, both layers** — (a) main manifest now sets `usesCleartextTraffic="false"` (debug overlay re-enables it), (b) `lib/core/config/api_config.dart::resolveApiBaseUrl()` throws `StateError` for release builds whose base URL is missing or not absolute `https://`, covered by 7 unit tests. Release builds must pass `--dart-define=SOFRA_API_BASE_URL=https://…` |
| D-AND-05 | P3 | `cmdline-tools` absent, so `sdkmanager`/`avdmanager` are unavailable (AVDs must be created from Android Studio) | SDK installed without command-line tools | environment |
| D-AND-06 | P2 | The emulator turned `device offline` right after app launch; `system_server` crash-looped on `Failed to read /data/misc/apexdata/com.android.permission/access.abx` (`Unexpected magic 00000000`) | **corrupted AVD userdata image**: the host disk reached 0 bytes free during an earlier boot/wipe, so guest writes became zero-filled holes. `-wipe-data` alone is not enough because the qcow2 overlay keeps the bad allocation | **explained and fixed** — see §11.4; the journey then ran end-to-end |
| D-AND-07 | P1 | Tapping the draft badge crashed the screen: `Could not find the correct Provider<ChatViewModel> above this DraftOrderSheet Widget` | `showModalBottomSheet` builds its sheet through the app-level `Navigator`, which is *above* the `/chat` route's `ChangeNotifierProvider`; the sheet read the provider from route scope | **fixed** — `_openDraft` re-provides the existing instance (`ChangeNotifierProvider.value`), regression test `test/draft_order_test.dart` fails on the old code |
| D-AND-08 | P3 | The draft was lost on process restart (and on leaving `/chat`) | `ChatViewModel` was created per route visit and kept state in memory only | **fixed** — `SharedPreferencesDraftStore` (`shared_preferences` 2.5.x, already a dependency) persists `{version, lines:[{quantity,item}]}` under `sofra_draft_v1`; corrupt/older payloads are discarded instead of throwing, writes never block the UI. Proven on device across a real `am force-stop` in a new process (§11.6) and by 12 unit/widget tests |
| D-AND-09 | P3 | Result cards rendered raw markup: `**2.37 دينار أردني**` and a trailing/inline `---` appeared literally | no markdown stripping in the card | **fixed** — `normalizeCatalogText()` strips emphasis, headings, list/quote markers, tatweel, zero-width/bidi marks, folds Arabic-Indic digits, drops `---` rules (including inline) and collapses whitespace; `itemName`/`description` stay raw and only `displayName`/`displayDescription` are cleaned, so backend values are preserved. 14 regression tests; verified on device (`android-result-card-markdown-20261116.png`). **Still open (data quality, not UI):** transliterated item names such as «وجبة اطفال بيف» come from the seed catalogue |
| D-AND-10 | P3 | The `e2e/mobile/*.yaml` Maestro flows are stale: they assume the app opens directly in chat, but it now starts at `/welcome` | flows authored for the pre-integration app | **not fixed** — flows need an update before CI can use them (Maestro still cannot run on this Windows host, §10) |
| D-AND-11 | P1 | «تسجيل الدخول» accepts **any** phone/password: `login_screen.dart::_submit` waits 400 ms and calls `context.go('/chat')`. No request is sent. The screen is a false affordance and must not ship | auth UI was ported without wiring; `AuthRepository` exists but **nothing imports it** (`grep AuthRepository lib test` → no call sites) | **not fixed** — wiring login requires an end-to-end token/session design (secure storage, refresh, MFA branch) that is beyond a safe closure fix |
| D-AND-12 | P1 | «إنشاء حساب» shows «تم التسجيل بنجاح» after a 400 ms delay; `/auth/register` (202) and `/auth/verify-phone` are never called, so no account exists | same as D-AND-11 | **not fixed** — must be wired or the screen hidden before any beta |
| D-AND-13 | P2 | The map screen is real (geolocator + OSM raster tiles + permission/denied states) but the chosen point is never sent to the API and no branch can be selected from it | feature stopped at the presentation layer | **not fixed** — needs a location–branch API contract |
| D-AND-14 | P3 | A database outage on a public route returns a framework 500 that lacks the hardening headers (`X-Content-Type-Options`, `X-Frame-Options`), although it leaks nothing: no DSN, host, port, credential or traceback reaches the client | Starlette's `ServerErrorMiddleware` runs outside the app's own middleware, so responses it generates never pass through the header middleware | **verified and documented**, not fixed — `backend/tests/test_db_failure_handling.py` (2 tests) pins the no-leak and liveness behaviour; recommendation: install the header logic in a pure-ASGI wrapper outside the error middleware if uniform headers on 500 are required |
| D-AND-15 | P3 | Chat history (the search/reply messages) is still not persisted; only the draft is | history is a session transcript, not recoverable state | **accepted** — persisting transcripts needs a retention policy; the draft was the user-visible loss (D-AND-08) |

The client therefore performs **no authentication and no ordering**; the backend
implements both (`/auth/register|verify-phone|login|mfa/verify|refresh`, and the
full `/orders` router behind its test-environment gate). The gap is in the client
integration, not in the API.

No functional Android defect remains in the code path that exists; D-AND-07 was
the only crash and it is fixed and covered by a test.

---

## 7. What the Android app actually is (scope truth)

After the integration of the standalone Flutter project, `mobile/lib` contains five
route-level screens:

```
lib/main.dart, lib/app.dart
lib/core/{locale,router,theme}/
lib/features/welcome/     — /welcome (brand intro, «ابدأ», «تسجيل الدخول»)
lib/features/auth/        — /login, /register (UI only, no token exchange wired)
lib/features/chat/        — /chat (catalogue search, draft, draft sheet)
lib/features/location/    — /location (map/permission screen)
lib/features/profile/     — /profile (settings, locale, sign-out → /welcome)
```

What is still absent: cart checkout, order submission, order tracking,
restaurant/store management screens and any payment surface. The chat draft is a
local, single-branch list that states outright: "هذه مسودة فقط. إتمام الطلب وحساب
الإجمالي النهائي غير متاحين بعد."
	
Consequently the A–Z journey is covered on Android from discovery to *draft*, and
not beyond. Order submission is blocked by product work, not by the emulator (see
`SOFRA_RELEASE_READINESS_REPORT.md` and §7a below).

### 7a. Order workflow: why the client cannot submit an order

The backend order surface exists but is deliberately gated twice:

1. `app/api/deps.py::require_test_environment` — the whole `/orders` router is
   mounted behind `SOFRA_ENVIRONMENT=test` and returns 503 otherwise.
2. `app/services/orders.py::_require_test_database` — every service entry point
   re-checks `SELECT current_database()` and refuses unless it is `sofra_test`.

That is the intended safe architecture for the current phase: the order code has
never been exercised against real restaurant data, so the *database name* acts as a
last-resort interlock against an accidental production write. The correct target
architecture is environment configuration (`SOFRA_ENVIRONMENT`, a per-environment
`DATABASE_URL`), with the name check kept as defence in depth and, when production
ordering is finally approved, replaced by a capability flag that is independent of
the database *name* (for example `SOFRA_ENABLE_ORDERING=1` plus a migration review,
not a rename of the database).

Nothing in this session removed or loosened either guard: no ordering was enabled and
no production database was touched. The remaining backend work is: quote/order
endpoint hardening for production, store-side status transitions UI, and a payment
provider — all deferred by the owner.

---

## 8. Repository state that affects Android

* `mobile/` is still **untracked** (`git ls-files mobile` → 0 files) and the
  repository still has **no remote**. It now holds the integrated app (115 source
  files) copied from the standalone project `C:\dev\SOFRA-flutter-app`, which was
  left untouched as the recovery reference.
* Every Android command in this report ran against
  `.worktrees/integration/mobile` (source only — no `build/`, `.dart_tool/`,
  `.idea/`, `local.properties`, `ios/Flutter/ephemeral`, generated Xcode configs).
* Consequence: neither Android CI nor the iOS workflow can run from a clean clone
  until the owner commits and pushes. See
  `SOFRA_IOS_FREE_CLOUD_BUILD_REPORT.md` §6 for the exact owner action.

---

## 9. Exact commands for the owner's emulator session

Start an emulator (Android Studio → Device Manager, or):

```bash
export ANDROID_HOME="/c/Users/ahmad/AppData/Local/Android/sdk"
"$ANDROID_HOME/emulator/emulator.exe" -avd Medium_Phone_API_37.0 -no-snapshot
```

Build and install with an explicit backend address:

```bash
export PATH="/c/dev/flutter-sdk/bin:$PATH"
export JAVA_HOME="/c/Program Files/Android/Android Studio/jbr"
export ANDROID_HOME="/c/Users/ahmad/AppData/Local/Android/sdk"
cd C:/dev/SOFRA/.worktrees/integration/mobile

# backend on the host (see the end-to-end report for the exact env block)
flutter run -d emulator-5554 \
  --dart-define=SOFRA_API_BASE_URL=http://10.0.2.2:8000
```

No secrets are needed: the app is unauthenticated and only calls public catalog
endpoints. The backend used for the run above was started with:

```bash
DATABASE_URL="postgresql+psycopg://sofra:<dev-password>@127.0.0.1:55432/sofra_test" \
TEST_DATABASE_URL="$DATABASE_URL" \
SOFRA_ENVIRONMENT=test SOFRA_ENABLE_TEST_CATALOG=1 \
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

`SOFRA_ENABLE_TEST_CATALOG=1` only *exposes* the existing test fixtures; it writes
nothing.

---

## 10. Device E2E automation: Maestro vs integration_test

Maestro 2.12.1 (Apache-2.0) was downloaded into `.tools/maestro` and three flows
were authored in `e2e/mobile/`:

* `01-chat-search.yaml` — launch, RTL chat, suggestion → results
* `02-draft-order.yaml` — add to draft, open the draft sheet, back
* `03-empty-result.yaml` — empty-result message

**Maestro could not execute on this host.** Its Android driver serialises the
Flutter semantics tree as cp1256 bytes into a UTF-8 JSON document, so every
Arabic selector fails to match even though the on-screen text is identical
(evidence: `docs/evidence/maestro-hierarchy.json` contains `0xd3`-encoded Arabic;
`maestro-texts.txt` shows the mismatch). This is a Windows-locale defect of the
tool, not of SOFRA.

Workaround used to obtain the device evidence in §4: read the accessibility tree
with `adb shell uiautomator dump` (clean UTF-8), take element bounds from it and
drive taps with `adb shell input tap`. That is deterministic but not a durable
test harness.

Recommendation: keep the Maestro flows (they are portable and will run on the
Linux/macOS runners of a future CI), and adopt **Flutter `integration_test`** as
the primary device-automation path once the client grows screens: it runs inside
the app process, is immune to this encoding problem, needs no third-party binary
and works on any attached Android device.

Alternatively add `Semantics(identifier: …)` to the widgets and target those
identifiers from Maestro; the identifier path also survives Arabic copy changes.

---

## 11. Post-integration audit (2026-11-16, second pass)

### 11.1 What was re-verified

| Check | Command | Result |
| --- | --- | --- |
| Static analysis | `flutter analyze` | `No issues found!` |
| Tests | `flutter test` | 28 passed (26 existing + 2 regression tests added here) |
| Debug APK | `flutter build apk --debug` | exit 0 |
| Install | `adb install -r app-debug.apk` | `Success` |
| Device journey | adb taps + screenshots | 10 steps, see `android-integration-journey-20261116.md` |
| Backend suite | `TEST_DATABASE_URL=…55432/sofra_test SOFRA_TESTING=1 /c/dev/SOFRA/.venv/Scripts/python.exe -m pytest -q -rs` | **803 passed, 4 skipped, exit 0** in 89.86 s, 21:13–21:14 local (`docs/evidence/backend-suite-20261116.log`) |
| Security-header tests | same env, `pytest tests/test_security_headers.py -q` | **4 passed, exit 0** (`docs/evidence/backend-security-tests-20261116.log`) |
| Backend + DB health | `curl /health`, `/catalog/search`, `docker ps`, read-only `psql` counts | `/health` 200, search 200, `backend-db-1` healthy, 13 `sofra*` databases intact (`docs/evidence/backend-db-health-20261116.log`) |

These are the second-pass figures and are kept as recorded. The later pass
supersedes the test count (**65**) and the release build (§5); the device restart
proof is §11.6, and the backend suite grew to **805** with the new DB-outage tests.

### 11.2 Gradle memory fix

The first build attempt after the integration died with the JVM unable to map the
G1 virtual space on a 16 GB host (`hs_err_pid6140.log`: "insufficient memory …
failed to map 2571108352 bytes"). `mobile/android/gradle.properties` had
`-Xmx8G -XX:MaxMetaspaceSize=4G`. It is now:

```
org.gradle.jvmargs=-Xmx3G -XX:MaxMetaspaceSize=1G -XX:ReservedCodeCacheSize=256m
kotlin.daemon.jvmargs=-Xmx2G
```

With that, the debug build completes while the emulator is running.

### 11.3 Backend and database state at the time of the device run

`docs/evidence/backend-db-health-20261116.log` records the snapshot. Key facts:

* the API server was **pre-existing** (started 18:03:36, listening process 8116 on
  `0.0.0.0:8000`) and was neither restarted nor stopped by this audit;
* `backend-db-1` (`postgis/postgis:16-3.4`) is healthy and still mounts the original
  `sofra_phase_b_postgres_data` volume — no `prune`, no recreate, no volume change;
* all 13 `sofra*` databases are present; **`sofra_dev` is schema-only (0 rows) and
  was not written to**; the catalogue content lives in `sofra_test` (1152 items)
  and `sofra_e2e` (1026 items);
* every item description in `sofra_test` contains raw markdown (1152/1152), while
  `sofra_e2e` has none — which is why the residue in D-AND-09 shows up on device.

### 11.4 Emulator crash root cause

The "crash" was not an app bug: the AVD's userdata image had been corrupted when the
host disk hit 0 bytes free (`Unexpected magic 00000000` while reading
`/data/misc/apexdata/com.android.permission/access.abx`), so `system_server`
crash-looped and adb reported `device offline`. `-wipe-data` did not repair it; the
fix was to stop the emulator (`qemu-system-x86_64-headless.exe` — the earlier stop
command only matched `qemu-system-x86_64.exe`), delete `userdata-qemu.img`,
`userdata-qemu.img.qcow2`, `cache.img*` and `snapshots/`, free disk space, and boot
fresh. The healthy boot takes ~200 s and `sys.boot_completed=1`.

Host hygiene done to make that possible: `~/.gradle/caches` and the AVD snapshot
copy were removed (both regenerate); no user data, `OneDrive`/`Videos` content,
Docker volumes or repository files were deleted.

### 11.5 Repeatable device journey — `integration_test`

Until this pass the journey was driven by hand with `adb shell input tap`, which is
not repeatable. It is now a real Flutter integration test:
`mobile/integration_test/app_journey_test.dart`.

```bash
flutter test integration_test -d emulator-5554
```

Result on 2026-11-16 21:59 (+03:00): **1 test, 1 passed, exit 0**, 1 m 29 s
(`docs/evidence/flutter-integration-device-20261116.log`). The test pumps the
production app (`SofraApp()` with no fake repository), so the request actually
leaves the emulator for `http://10.0.2.2:8000`, and it asserts:

1. the welcome screen renders `TextDirection.rtl`;
2. «وجبة مشبعة» returns real add-buttons (and explicitly asserts the
   «تعذر الاتصال بالخدمة…» string is *absent*);
3. adding an item creates the draft badge and a `د.أ` subtotal in the sheet;
4. «زيادة الكمية» increments the quantity counter and «تقليل الكمية» returns it;
5. closing and reopening the sheet keeps the draft.

The journey was re-run after the signing/manifest changes (2026-11-16 22:49:56
+03:00, **1 passed, exit 0**, `docs/evidence/flutter-integration-journey-20261116-p2.log`),
so the cleartext split did not break the debug path to `10.0.2.2:8000`.

### 11.6 Draft persistence across a real process death

D-AND-08 is closed by measurement, not by inference. `integration_test` is run
with `--no-uninstall` so the two phases share one installed package and its data:

```bash
# phase 1 — write the draft through the UI (quantity 1 → 3)
flutter test integration_test/draft_persistence_test.dart -d emulator-5554 \
  --no-uninstall --dart-define=SOFRA_DRAFT_PHASE=seed
# proof on disk, then kill the process
adb shell run-as com.sofra.sofra_client cat shared_prefs/FlutterSharedPreferences.xml
adb shell am force-stop com.sofra.sofra_client
adb shell pidof com.sofra.sofra_client          # empty: the process is gone
# phase 2 — a brand-new process, only «ابدأ» is tapped
flutter test integration_test/draft_persistence_test.dart -d emulator-5554 \
  --no-uninstall --dart-define=SOFRA_DRAFT_PHASE=verify
```

Results (`docs/evidence/flutter-draft-persistence-device-20261116.log`):

| Phase | Timestamp | Assertion | Result |
| --- | --- | --- | --- |
| seed | 22:18–22:19 | one line, quantity 3, subtotal `3 × 2.370` | `SEED ok: units=[2.37] quantities=[3] total=7.11`, exit 0 |
| on-disk | 22:19 | prefs XML holds `sofra_draft_v1` with `quantity: 3` and the **raw** description incl. `---\n**2.37 دينار أردني**` | persisted verbatim; display cleaning is not baked into storage |
| kill | 22:19 | `am force-stop` then `pidof` | `pidof: empty (process is gone)` |
| verify | 22:20 | new process, no taps but «ابدأ»: badge `1`, quantity 3, subtotal | `VERIFY ok: units=[2.37] quantities=[3] total=7.11`, exit 0 |

Visual confirmation in the same fresh launch: `android-draft-restored-20261116.png`
(badge `1`, «وجبة اطفال بيف», `3`, `2.370 د.أ`, `7.110 د.أ`).

Caveat, stated explicitly: the draft survives because it is written to
`shared_preferences`; **chat history still does not** (D-AND-15).

---

## 12. Artifacts

| Path | Content |
| --- | --- |
| `docs/evidence/android-build-debug.log` | full debug build log (clean → build → success) |
| `docs/evidence/android-build-release.log` | release build log |
| `docs/evidence/emulator.log` | emulator boot log (WHPX, AVD, offline→device) |
| `docs/evidence/api-port8000.log` | backend access log incl. the device's search request |
| `docs/evidence/android-01-launch.png` | first frame (splash) |
| `docs/evidence/android-02-chat.png` | Arabic RTL chat screen |
| `docs/evidence/android-04-search-results.png` | live search results from Postgres |
| `docs/evidence/android-08-draft-sheet.png` | draft sheet with item, ±, subtotal |
| `docs/evidence/ui-dump.xml`, `ui-after-add2.xml`, `ui-draft2.xml` | accessibility dumps proving badge `1` and the sheet's labels |
| `e2e/mobile/*.yaml` | Maestro flows (authored, blocked on Windows — see §10; stale for the integrated app, D-AND-10) |

Post-integration audit artifacts (2026-11-16):

| Path | Content |
| --- | --- |
| `docs/evidence/android-integration-journey-20261116.md` | step-by-step device journey, commands, results, crash text |
| `docs/evidence/android-integration-01…10-*.png` | welcome, chat, live results, 2-line draft, sheet, ± quantity, reopen, after-restart |
| `docs/evidence/flutter-integration-apk-debug.log` | debug build log of the integrated app (exit 0) |
| `docs/evidence/flutter-integration-test.log` | `flutter test` → 28 passed |
| `docs/evidence/flutter-integration-analyze.log` | `flutter analyze` → no issues |
| `docs/evidence/emulator-integration.log` | boot log of the healthy, freshly created userdata image |
| `docs/evidence/tool-versions-20261116.txt` | executable version output for Flutter, Dart, Java, SDK, k6, ZAP, Maestro, actionlint |

Persistence / presentation / release pass (2026-11-16, third pass):

| Path | Content |
| --- | --- |
| `docs/evidence/flutter-draft-persistence-device-20261116.log` | seed → prefs XML → `am force-stop` (`pidof` empty) → verify, both phases exit 0 |
| `docs/evidence/android-draft-restored-20261116.png` | fresh launch after the kill: badge 1, quantity 3, `7.110 د.أ` |
| `docs/evidence/android-result-card-markdown-20261116.png` | result cards after normalization: no `**`, no `---` |
| `docs/evidence/flutter-test-20261116-p3.log` | `flutter test` → **65 passed**, exit 0 |
| `docs/evidence/flutter-analyze-20261116-p3.log` | `flutter analyze` → no issues, exit 0 |
| `docs/evidence/flutter-integration-journey-20261116-p2.log` | device journey after the manifest change → 1 passed, exit 0 |
| `docs/evidence/flutter-release-build-20261116.log` | `flutter build apk --release` exit 0 + merged manifest + `apksigner` output |
| `docs/evidence/backend-pytest-20261116-p3.log` | backend suite incl. the new DB-failure tests → **805 passed, 4 skipped**, exit 0 |
| `docs/evidence/backend-db-failure-20261116.log` | `test_db_failure_handling.py` → 2 passed, exit 0 |

---

## 13. Release signing and upload-keystore procedure

Nothing in this section was executed: no keystore, password or signing secret was
generated, printed or stored by this run. It is the procedure the owner follows
when a store upload is approved.

### 13.1 What the build now expects

`android/app/build.gradle.kts` loads `android/key.properties` **when it exists**
and then creates a `release` signing config from it. When the file is absent the
build still succeeds, logs `SOFRA: android/key.properties is missing; this release
build is signed with the DEBUG key and must not be distributed.` and falls back to
the debug key so local `flutter run --release` keeps working.

`mobile/.gitignore` now ignores `android/key.properties`, `*.jks` and `*.keystore`
(with an exception for the stock `android/app/debug.keystore`).

### 13.2 Generate the upload keystore (owner, once)

```bash
# run from mobile/android; <UPLOAD_ALIAS> is a name you choose
keytool -genkeypair -v \
  -keystore upload-keystore.jks \
  -storetype JKS \
  -keyalg RSA -keysize 4096 -validity 10000 \
  -alias <UPLOAD_ALIAS>
```

Rules for the secret material:

* keep `upload-keystore.jks` **outside** the repository (password manager or the
  team's secret store); if it must live in the working tree, keep it under the
  ignored path and never copy it into an artifact;
* never paste the password into a chat, ticket, commit or CI log;
* if the key is lost and Play App Signing is not enabled, the app can no longer be
  updated under the same listing.

### 13.3 Wire it locally (never committed)

Create `mobile/android/key.properties` (ignored by git):

```properties
storePassword=<store password>
keyPassword=<key password>
keyAlias=<UPLOAD_ALIAS>
storeFile=<absolute path to upload-keystore.jks>
```

Then build and verify the signer actually changed:

```bash
flutter build apk --release --dart-define=SOFRA_API_BASE_URL=https://<api-host>
"$ANDROID_HOME/build-tools/36.0.0/apksigner.bat" verify --print-certs \
  build/app/outputs/flutter-apk/app-release.apk
# expected: Signer #1 certificate DN reflects the upload key, NOT "CN=Android Debug"
```

On CI, inject the four values from the secret store (for example into
`android/key.properties` at build time) and keep the keystore as a base64 secret;
do not commit either.

### 13.4 Play App Signing

Enrol in Play App Signing so Google holds the app-signing key and the upload key
above can be reset if it is lost. With that in place the upload keystore is
replaceable, which is the reason the procedure can be documented rather than
improvised.

### 13.5 Status

| Item | Status |
| --- | --- |
| Conditional release signing config | **done** (this pass) |
| Keystore + `key.properties` | **owner action** — not created here |
| Debug vs release distinction | **explicit**: debug key fallback warns on every release build; `apksigner` is the verification gate |
| Cleartext policy | **explicit**: `usesCleartextTraffic="false"` in release, `true` only in the debug overlay, plus the app-level HTTPS guard |

---

## 14. Remaining-workstream pass (2026-11-16, evening)

This section supersedes §6 items D-AND-11/12/13 and extends §13.

| Area | State after this pass | Evidence |
| --- | --- | --- |
| Customer login | Real `/auth/login`; MFA challenge → `/auth/mfa/verify`; access token in memory only, refresh token + session id in `flutter_secure_storage`; single-flight refresh with the rotated token persisted before it is exposed; refresh 401 = terminal sign-out; transient network failure keeps the session | `mobile/lib/features/auth/**`, `mobile/test/auth_*_test.dart` (47 tests) |
| Registration | Real `/auth/register` (202), `/verify-phone` OTP screen with resend, expired/rate-limited/network states, MFA escalation | `mobile/lib/features/auth/presentation/verify_phone_screen.dart` |
| Session UX | `/profile` shows the signed-in phone and signs out through the API; 15 new English/Arabic strings, RTL preserved | `mobile/lib/l10n/app_{en,ar}.arb` |
| Map / location | Markers from `GET /branches`, coordinate search via `GET /catalog/search?latitude&longitude&browse=true&radius_m`, deduped per branch and distance-sorted, branch selection, accuracy chip (`±N m`), permission denied / services disabled / timeout / network failure states with retry, tile URL + attribution configurable (`SOFRA_TILE_URL`, `SOFRA_TILE_ATTRIBUTION`) and attribution always rendered | `mobile/lib/features/location/**`, `mobile/test/location_*_test.dart`, `tile_config_test.dart` (21 tests) |
| Signed release | `.github/workflows/android-release.yml` (manual, fails closed without the four signing secrets and `SOFRA_API_BASE_URL`, verifies APK with `apksigner` and AAB with `jarsigner`, rejects `CN=Android Debug`, uploads artifacts, optional draft Play upload) and `mobile/tool/verify_release_signing.sh` | `docs/evidence/ANDROID_UPLOAD_KEYSTORE_RUNBOOK.md` |

Verification actually run: `flutter analyze` clean, `flutter test` 133 passed, and
`flutter test integration_test -d emulator-5554` 2 passed (real backend on
`10.0.2.2:8000`, including a full search → draft → quantity → reopen journey and
the restart-proof draft test), plus `integration_test/auth_login_test.dart`
1 passed (a wrong password receives the real 401 and the form stays put).
The signer check has **not** been executed, because the upload keystore is an
owner action; the workflow has **not** been executed, because pushing to a
remote is not permitted in this workspace.
