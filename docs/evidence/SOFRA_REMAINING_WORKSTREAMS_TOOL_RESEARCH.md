# SOFRA — Remaining Phase-Closure Workstreams: Tool & Service Research

**Document type:** research report (tool selection input). **Nothing in this document has been implemented.**
**Date:** 16 November 2026
**Workstream:** `integration/phase-closure`
**Prepared for:** SOFRA owner (approval required before any implementation)
**Repository state examined:** `.worktrees/integration` at the time of writing (read-only inspection)

---

## 0. How to read the evidence labels

Every material claim in this document carries one of three labels:

| Label | Meaning |
|---|---|
| **[Verified]** | Read directly from the vendor's own documentation, pricing page, GitHub repository, package registry, or from SOFRA's own source code on 16 Nov 2026 (or from the vendor page dated in the citation). |
| **[Estimate]** | A reasoned engineering judgement from the verified material — effort, complexity, or behaviour that has *not* been observed in a running system. |
| **[Owner-confirm]** | Cannot be resolved without the owner: an account, a contract, a regional onboarding decision, a legal/tax question, or a vendor statement that only their sales team will give. |

No account was created, no trial started, no device session opened, no SMS/WhatsApp message sent, no payment made, no keystore generated, no secret read or written, no file outside this report modified.

---

## 1. Method and evidence limits

**Priority of sources actually used**

1. SOFRA source code in this worktree (backend routes, services, models, schemas; Flutter client; Gradle signing block; existing workflow).
2. Official vendor documentation: `docs.github.com`, `developer.apple.com`, `docs.flutter.dev`, `developer.android.com`, `developers.facebook.com`, `twilio.com`, `browserstack.com`, `aws.amazon.com`, `paytabs.com`, `hyperpay.com`, `stripe.com`, `openstreetmap.org` operations policy.
3. Official package registry pages (`pub.dev`) and the canonical GitHub organisations (`fleaflet`, `maplibre`, `Baseflow`, `juliansteenbakker`, `jaumard`, `subosito`, `r0adkll`, `JimScope`).
4. Vendor pricing pages as published in October–November 2026.

**Where this research stops**

- No vendor call was made; sales-gated pricing (payment MDR, enterprise device plans, Xcode Cloud overage) is therefore absent or marked **[Owner-confirm]**.
- No regional onboarding was tested: Apple/Google/Meta/PayTabs/HyperPay KYC cannot be exercised without the owner's legal entity documents.
- Device-cloud claims about *Flutter on iOS* are taken from vendor documentation, not from a run.
- Prices are vendor-published list prices; currency, tax and annual-commitment terms are the owner's to accept.

**What SOFRA already has (verified in this worktree, and relevant to every section)**

| Area | Present today | Gap |
|---|---|---|
| iOS CI | `.github/workflows/ios-simulator.yml` — unsigned simulator build, `simctl` boot/install/launch, `flutter test`, artifact upload, `macos-latest`, Flutter pinned `3.47.9`, 45-minute timeout, no signing, no TestFlight | Never executed on GitHub; no signed IPA path; no Apple account |
| Android signing | `mobile/android/app/build.gradle.kts` conditionally uses `android/key.properties`; falls back to debug signing when absent (HTTPS-only release behaviour already enforced earlier in the phase) | No keystore, no `key.properties`, no CI secret wiring, no Play upload |
| Auth client | `mobile/lib/features/auth/data/auth_repository.dart` — `flutter_secure_storage` (pinned `^9.2.4`), `http`, access+refresh+session persisted | No refresh call, no rotation handling, no MFA challenge branch, no logout-all |
| Auth backend | `/auth/login` returns `TokenResponse` **or** `MfaChallengeResponse`; `expires_in=120`; `/auth/mfa/verify`; `RefreshSession` + `RefreshTokenHistory` rotation with a rotation budget; `/logout-all`; invitation routes | — (server side is ahead of the client) |
| Maps | `mobile/lib/features/location/presentation/location_screen.dart` — `flutter_map` `^7.0.2`, `geolocator` `^13.0.2`, tiles from `https://tile.openstreetmap.org/{z}/{x}/{y}.png` | Public OSM tile usage without an identifying User-Agent or attribution widget; no licensed tile source |
| Coordinates API | `Branch.location` is a PostGIS `POINT(4326)`; branch detail returns `latitude`/`longitude`; branch create/update accepts them; catalog search accepts `latitude`/`longitude` proximity filters | None — no new backend contract is required for map display or nearby search |
| OTP | `backend/app/services/otp_providers.py` supports Meta WhatsApp Cloud API and `vendel`/`twilio` SMS, environment-gated | No delivery-status webhooks consumed, no channel failover |
| Payments | `backend/app/services/payments.py` defines a `PaymentProvider` `Protocol`; `get_payment_provider()` raises `PaymentProviderNotConfigured` | No provider, no webhook route, no reconciliation |
| Real devices | No device-cloud integration anywhere in the repo | Everything |

---

## 2. Executive summary

| # | Workstream | Recommended primary | Fallback | Recurring cost | Blocking dependency |
|---|---|---|---|---|---|
| 1 | iOS CI | **GitHub Actions `macos-latest`** (already scaffolded) + **fastlane** with an **App Store Connect API key** for signed builds | **Codemagic** (`mac_min2`, Flutter-first) | $0 for public repo; $0.062/min macOS on private; Apple $99/yr for signing | Apple Developer Program enrolment + app record |
| 2 | Real-device testing | **BrowserStack App Automate** (Device Cloud, 1 parallel, unlimited minutes) for automated runs + **owner's own Android/iPhone** for manual OTP/payment QA | **AWS Device Farm** (only if AWS is already in play) | $199/mo billed annually (cancel after the run) | BrowserStack account; app build + integration-test APK/IPA |
| 3 | Backend auth integration | **Keep `http` + `flutter_secure_storage`**, upgrade storage to **11.2.0**, add single-flight refresh/rotation and the MFA challenge branch; **`sms_autofill`** for Android OTP autofill | `local_auth` biometric gate (UI only) | $0 | None (client work only) |
| 4 | Maps & location | **`flutter_map` 8.3.2 + `geolocator` 14.1.2** with a **licensed raster tile provider** (MapTiler free tier → Flex) | **`maplibre_gl` 0.28.0** + OpenFreeMap/self-hosted PMTiles | $0 on MapTiler free tier; $30/mo Flex if volume grows | Tile provider account (free tier, no card for the free plan) |
| 5 | Android production signing | **Play App Signing + one owner-held upload keystore**, exposed to CI as four GitHub secrets, verified with `apksigner`, published with `r0adkll/upload-google-play@v1.1.5` | Manual `flutter build appbundle` on the owner's machine | $25 one-time (Play Console) | Owner generates and backs up the keystore; Play Console account |
| 6 | Live OTP & payments | OTP: **Meta WhatsApp Cloud API direct** (already coded) with **Twilio SMS** fallback. Payments: **PayTabs Jordan** (JOD) with **HyperPay** as fallback | Vendel for dev/staging OTP only; Telr as a third payment option | WhatsApp ≈ **$0.0091** per Jordan authentication message; SMS ≈ **$0.4429**/segment; payment MDR **[Owner-confirm]** | Meta business verification + template approval; PayTabs/HyperPay KYC and trade licence |

**Five conclusions that shape the plan**

1. **The cheapest wins need no new accounts.** The iOS simulator workflow, the auth refresh/rotation gap, the OSM tile-policy exposure, and the signing-secret layout are all code-level and can be closed before any purchase. **[Verified from repo]**
2. **The 120-second access token is the single most important client fact.** `TokenResponse.expires_in` is the literal `120` and the access-token lifetime is deliberately not configurable (`backend/app/core/auth_settings.py`). Any device QA of authenticated flows will fail within two minutes unless refresh-with-rotation is implemented first. **[Verified]**
3. **Do not build on Firebase Test Lab.** It is deprecated with a shutdown date of 30 September 2027; its successor (Google Cloud Developer Device Platform) is in preview and its iOS story is contradictory across Google's own pages. **[Verified deprecation; iOS support Owner-confirm]**
4. **The map data problem is a licensing problem, not a package problem.** SOFRA already receives branch coordinates from its own API and already renders them; the only real defect is using `tile.openstreetmap.org` in a shipping app without an identifying User-Agent, attribution, or a commercial agreement. **[Verified]**
5. **Payments are the longest-lead item, not the hardest.** PayTabs demonstrably supports Jordan and JOD; the lead time is KYC and merchant onboarding, so it should start earliest even though it lands last in code. **[Verified currency/country; onboarding duration Owner-confirm]**

---

## 3. Workstream 1 — iOS CI

### 3.1 What exists, precisely

`.github/workflows/ios-simulator.yml` (verified in this worktree):

- Triggers: `workflow_dispatch`, push to `master` / `integration/phase-closure` on `mobile/**`, and PRs touching the same paths.
- `runs-on: macos-latest`, `timeout-minutes: 45`, `permissions: contents: read`, concurrency cancel-in-progress.
- Steps: checkout → print `xcode-select`/`xcodebuild`/`sw_vers` → `subosito/flutter-action@v2` pinned to Flutter `3.47.9` → `flutter pub get` → `flutter analyze` → `flutter test` → `flutter build ios --simulator --debug --dart-define=SOFRA_API_BASE_URL=...` → boot first available iPhone simulator via a `simctl` Python probe, `install`, `launch` → zip and upload `Runner.app`.
- Deliberately unsigned: no certificate, no provisioning profile, no Apple account, no TestFlight. The header comment says so explicitly.

**Therefore "first successful CI execution" is not a design task — it is a run of an existing workflow.** Requirements: the repository must exist on GitHub with Actions enabled, the workflow file must be on the triggering branch, and the run must be permitted by the org's policy. No Apple account is needed for this step. **[Verified file; runtime unverified]**

### 3.2 Candidates

| Tool | Role | Official site | GitHub | License | Latest / activity | Flutter/iOS fit |
|---|---|---|---|---|---|---|
| GitHub-hosted macOS runners | Host | https://docs.github.com/en/actions/reference/runners/github-hosted-runners | — (platform) | Proprietary service | `macos-latest` = macOS 26, arm64 (M1, 3 vCPU); `macos-14` retired 2 Nov 2026 | Native Xcode images, `simctl`, no extra setup |
| `subosito/flutter-action` | SDK install | https://github.com/marketplace/actions/flutter-action | https://github.com/subosito/flutter-action | MIT | v2.23.0, actively maintained | Installs/caches a pinned Flutter SDK; already used |
| fastlane (`pilot`, `match`) | Signing + TestFlight upload | https://fastlane.tools | https://github.com/fastlane/fastlane | MIT | Actively maintained | `upload_to_testflight` accepts an App Store Connect API key (`api_key_path`), no Apple ID password |
| Xcode Cloud | Apple-native CI | https://developer.apple.com/xcode-cloud/ | — | Proprietary | Shipping | Requires App Store Connect app record; Flutter needs custom `ci_scripts`; weakest fit of the three |
| Codemagic | Managed Flutter CI | https://codemagic.io | — | Proprietary | Shipping | Flutter-first, macOS M2/M4 instances, built-in App Store Connect publishing |

### 3.3 Pricing, verified as published

- **GitHub Actions, private repo:** macOS minutes are billed at **$0.062/min** with a **10× multiplier** against included minutes; GitHub Free includes 2,000 minutes/month, so a private repo effectively gets ~200 macOS minutes. **[Verified — GitHub billing docs, Oct 2026]**
- **GitHub Actions, public repo:** standard runners (including macOS) are free. **[Verified — GitHub billing docs]**
- **Codemagic:** 500 free macOS M2 minutes/month on the personal plan; M2 **$0.095/min**, M4 **$0.114/min** beyond that. **[Verified — codemagic.io/pricing, Oct 2026]**
- **Xcode Cloud:** 25 compute hours/month included with the **$99/yr** Apple Developer Program; a 100-hour standalone tier is listed at **$49.99/mo**. **[Estimate — confirm on Apple's page before budgeting]**
- **Apple Developer Program:** **$99/yr**, required for certificates, App Store Connect and TestFlight. **[Verified]**

### 3.4 Signing path (what "signed iOS" actually requires)

Two viable shapes, both owner-dependent:

1. **App Store Connect API key + fastlane** — create a Team API key in App Store Connect, store the `.p8` and key/issuer IDs as secrets, let `match` (or manual `.p12` + `.mobileprovision` in secrets) supply the certificate/profile, then `flutter build ipa --export-options-plist=...` and `fastlane pilot upload --api_key_path ...`. This avoids 2FA, avoids Apple ID passwords in CI, and is the shape fastlane documents as preferred. **[Verified — docs.fastlane.tools/actions/upload_to_testflight]**
2. **Manual/`xcodebuild`** — owner builds and uploads from a Mac with Xcode's automatic signing. Simple, not reproducible, and does not answer "CI produces a signed build".

**Recommendation:** GitHub Actions `macos-latest` for both the unsigned simulator job (already written) and a separate, secret-gated signed job using fastlane + App Store Connect API key. **Fallback:** Codemagic, which removes signing plumbing but adds a vendor and per-minute cost.

**Rejected:** Xcode Cloud as primary — it adds an Apple-side workflow that still needs hand-written Flutter build scripts, while the repository already has a working GitHub Actions shape.

### 3.5 Integration complexity and known limitations

- **Complexity: low** for the existing simulator job (a run, not a build-out); **medium** for signed builds (API key, bundle id `com.sofra.sofraClient`, app record, export options, provisioning).
- Runner Xcode versions move; pinning `flutter-version` is already done, but an Xcode major bump can break a Flutter release. `macos-14` retirement is the concrete precedent. **[Verified]**
- Simulator launch proves packaging, not runtime correctness; no backend is started in CI, so the API base URL is a placeholder. **[Verified from workflow]**
- `flutter build ios --simulator` cannot catch arm64 device-slice or entitlement problems. **[Estimate]**
- Artifact retention is 7 days in the current workflow — fine for debugging, useless as a release record.

---

## 4. Workstream 2 — Real physical-device testing

### 4.1 What the app needs proven on real hardware

From the worktree: OTP entry (SMS/WhatsApp), secure-storage behaviour across app restarts, map rendering and permission dialogs, RTL Arabic layout, push-free session refresh, and — later — a payment redirect returning to the app. None of these are covered by widget tests or a simulator. **[Estimate, from feature set]**

### 4.2 Candidates compared

| Platform | Real iOS + Android | Flutter support | Pricing (published) | GitHub/CI integration | Status |
|---|---|---|---|---|---|
| **BrowserStack App Automate** | Yes — 30,000+ "device units" claimed | **Documented Flutter integration-test flow** (upload app + test APK/IPA, REST build trigger) | **$199/mo** Device Cloud, billed annually, 1 parallel, unlimited minutes; **$249/mo** Device Cloud Pro; **$39/mo** App Live (manual) | REST API + username/access key secrets; a plain `curl`/bash step is enough | Active |
| **AWS Device Farm** | Yes, real devices | Appium, Instrumentation (Espresso/JUnit), XCTest/XCUITest — **no Flutter-native runner** | **$0.17/device-min**; 1,000 free minutes one-time; **$250/mo** unmetered | AWS CLI / SDK in Actions | Active |
| **Google Cloud Developer Device Platform (DDP)** | Android certain; **iOS contradictory** | Android instrumentation/emulator; iOS preview claims vary by page | Device Run: **$0.083/device-min** physical (preview), **$0.20** standard from Apr 2027; emulators **$0.017/min** | gcloud CLI | **Preview since 12 Aug 2026** |
| **Firebase Test Lab** | Yes (legacy) | Android instrumentation; iOS XCTest | Legacy tiers | gcloud | **Deprecated — shutdown 30 Sep 2027** |
| **Owner's own devices** | Yes | `flutter run` / `flutter drive` on a cabled device | $0 | none | Always available |

Sources: https://www.browserstack.com/pricing?product=app-automate · https://www.browserstack.com/docs/app-automate/flutter/getting-started · https://aws.amazon.com/device-farm/pricing/ · https://docs.aws.amazon.com/devicefarm/latest/developerguide/test-types.html · https://cloud.google.com/device-platform (pricing/announcement pages) · Firebase Test Lab deprecation notice.

**[Verified]** BrowserStack documents the exact Flutter path SOFRA needs: build the app APK plus the `androidTest` APK (or the iOS equivalent), upload both via REST, then trigger a build by `app_url` + `test_suite_url` with `framework: flutter-integration-tests`. The docs page read on 16 Nov 2026 is titled "Run your Flutter integration tests" and carries Android and iOS tabs.

**[Owner-confirm]** DDP's iOS support. One Google page describes the platform as Android-first with iOS "coming soon" while the device-run page describes physical iOS XCTest execution. Do not plan iOS coverage on DDP until Google states it in writing.

### 4.3 Cost reality check

- One automated regression pass on BrowserStack is **$199** for the month (annual billing) — cheap for a release gate, wasteful as a permanent subscription nobody uses. **[Estimate]**
- The same pass on AWS Device Farm at $0.17/device-min: 3 devices × 8 min ≈ **$4**, consumed from the one-time 1,000 free minutes first. The trade-off is that Flutter's `integration_test` must be driven through Appium or wrapped as instrumentation, which is real engineering. **[Estimate + Verified framework list]**
- DDP preview pricing ($0.083/device-min) is currently the cheapest per-minute physical option, with preview-stability risk. **[Verified pricing]**

### 4.4 Recommendation

**Primary: BrowserStack App Automate, Device Cloud, one parallel, taken for the weeks a release is being validated** — because it is the only vendor that documents SOFRA's exact test artifact flow for both platforms, needs no test-framework rewrite, and its unlimited-minutes plan removes the "did the CI bill explode" risk during a debugging session.

**Fallback: AWS Device Farm**, if the owner already holds AWS spend or wants per-minute economics and accepts Appium/XCTest rework.

**Always: the owner's own Android phone and iPhone** for OTP delivery, WhatsApp template rendering, permission prompts, RTL, and payment-app hand-off. No cloud device can verify an SMS arriving at a Jordanian number. **[Estimate]**

**Rejected:** Firebase Test Lab (EOL inside the planning horizon); DDP for iOS today (contradictory documentation).

### 4.5 Limitations to state plainly

- Cloud iOS devices are shared and can be re-imaged; keychain/biometric behaviour may differ from a personal iPhone. **[Estimate]**
- BrowserStack's "unlimited minutes" is per purchased parallel; concurrency, not time, is the real constraint. **[Verified plan structure]**
- Flutter integration tests on iOS require a signed, runnable IPA — which loops back to Workstream 1's Apple account. **[Estimate]**
- None of these platforms validates App Store/Play review behaviour, in-app purchase, or carrier delivery.

---

## 5. Workstream 3 — Backend authentication integration

### 5.1 The contract the client must satisfy (verified in this worktree)

`backend/app/schemas/auth.py`:

```text
POST /auth/login  ->  TokenResponse | MfaChallengeResponse
TokenResponse:        access_token, token_type="bearer", expires_in=120, refresh_token, session_id
MfaChallengeResponse: requires_mfa=true, challenge_token, expires_in=300
POST /auth/mfa/verify: {challenge_token, code: "^[0-9]{6}$"} -> TokenResponse
```

- `AuthSettings.access_token_ttl_seconds = 120`, explicitly *not* environment-configurable (comment: approved policy, contract pins `expires_in=120`). **[Verified]**
- Refresh is a rotation service: `app/services/refresh.py` issues a new refresh token per use, records `RefreshTokenHistory`, and calls `enforce_session_rotation_budget` — i.e. **reuse of a rotated token is treated as a security event, not a retry**. **[Verified]**
- `/auth/logout`, `/auth/logout-all`, `/auth/invitations/*`, `/auth/me` exist. **[Verified]**
- Login returns an MFA challenge *instead of* tokens for MFA-enrolled accounts. **[Verified]**

### 5.2 What the Flutter client does today (verified)

`mobile/lib/features/auth/data/auth_repository.dart`:

- Stores `sofra_access_token`, `sofra_refresh_token`, `sofra_session_id` via `flutter_secure_storage ^9.2.4`.
- `login()` posts to `/auth/login` and **unconditionally casts the body to the token shape** — an MFA-enrolled account returns `{requires_mfa, challenge_token, expires_in}`, so this cast fails at runtime. **[Verified code fact]**
- No `refresh` method, no 401 interceptor, no rotation handling, no `logout-all`, no MFA verify call.
- `logout()` deletes local keys and does **not** call the server, leaving the refresh session live server-side. **[Verified]**

**Consequence:** authentication on real devices cannot be signed off until refresh-with-rotation, the MFA branch, and server-side logout exist. This is the highest-value code gap in the whole remaining scope. **[Estimate, from verified contract]**

### 5.3 Candidate packages

| Package | Purpose | pub.dev / docs | GitHub | License | Latest | Platforms | Verdict |
|---|---|---|---|---|---|---|---|
| **`flutter_secure_storage`** | Keychain / Android keystore-backed storage | https://pub.dev/packages/flutter_secure_storage | https://github.com/juliansteenbakker/flutter_secure_storage | BSD-3-Clause | **11.2.0** (verified publisher `steenbakker.dev`) | Android, iOS, desktop, web | **Keep, upgrade** from `^9.2.4` |
| **`http`** | API transport | https://pub.dev/packages/http | https://github.com/dart-lang/http | BSD-3-Clause | current | all | **Keep** — already the app's client |
| **`sms_autofill`** | Android SMS Retriever autofill | https://pub.dev/packages/sms_autofill | https://github.com/jaumard/sms_autofill | MIT | 2.6.1 | **Android only** (iOS autofill is OS-provided) | Optional, high UX value |
| **`app_links`** | Universal/app links for invite + payment return | https://pub.dev/packages/app_links | https://github.com/llfbandit/app_links | Apache-2.0 | 7.2.2 | Android, iOS, desktop, web | Needed only when invites/payment return land |
| **`local_auth`** | Biometric gate before reading stored session | https://pub.dev/packages/local_auth | https://github.com/flutter/packages | BSD-3-Clause | 3.0.2 | Android, iOS | Optional hardening, not authentication |
| `dio` | Transport with interceptors | https://pub.dev/packages/dio | https://github.com/cfug/dio | MIT | 5.11.1 | all | **Rejected** — `http` + a small wrapper is enough; adding a second client duplicates retry/logging policy |
| Firebase Auth / Supabase Auth | Managed identity | — | — | — | — | — | **Rejected** — SOFRA owns its FastAPI auth, MFA, and rotation model; a second IdP would fork identity |

### 5.4 Recommended architecture

1. **Access token in memory only**; **refresh token + session id** in secure storage (`iOSOptions(accessibility: KeychainAccessibility.first_unlock_this_device)`, Android encrypted prefs default). Drop the persisted access token — with a 120-second TTL it has no offline value and only widens the blast radius. **[Estimate]**
2. **Single-flight refresh:** one in-flight refresh future shared by all callers; on `401` refresh once, retry the original request once, then hard-fail to login. Rotation means concurrent refreshes must be collapsed, or the second one trips reuse detection. **[Verified rotation design → Estimate for client implementation]**
3. **Persist the new refresh token before retrying**, and treat a rotation-rejection response as "session revoked" (clear storage, route to login) rather than retrying. **[Estimate]**
4. **MFA branch:** if the login body has `requires_mfa == true`, store only `challenge_token` in memory, show the 6-digit screen, `POST /auth/mfa/verify`, then persist the returned session. Never persist `challenge_token`. **[Verified contract]**
5. **Logout:** call `/auth/logout` (or `/logout-all`), then clear storage even if the network call fails. Do not leave a live refresh session after a user-initiated logout. **[Verified gap]**
6. **Do not log** tokens, OTPs, phone numbers, or refresh bodies; the repo already carries a `gitleaks` configuration, which should stay in the loop. **[Estimate]**
7. **Certificate pinning:** not recommended now — it breaks silently on certificate rotation and adds a hard-coded operational dependency; standard TLS plus HSTS-style enforcement is proportionate. **[Estimate]**

### 5.5 Compatibility notes and limitations

- `flutter_secure_storage` 9 → 11 is a **major** bump; migration notes must be read before upgrading, and the Android keystore migration path matters for any already-installed build. **[Estimate]**
- `sms_autofill` requires the SMS body to carry the app's 11-character signature hash, which the **backend** must append. That is only possible on the SMS channel — a WhatsApp OTP can never autofill. This couples Workstream 3 to Workstream 6's channel choice. **[Verified package constraint]**
- The MFA flow is administrative (enrolment routes are admin-scoped); the consumer app still needs the challenge branch for any account that has MFA. **[Verified routes]**
- Refresh rotation plus a mobile client is the classic place to get retries wrong: an automatic retry of a refresh that already succeeded server-side logs the user out. **[Estimate]**

---

## 6. Workstream 4 — Map and location integration

### 6.1 What exists (verified)

- `mobile/lib/features/location/presentation/location_screen.dart` builds a `FlutterMap` whose `TileLayer.urlTemplate` is `https://tile.openstreetmap.org/{z}/{x}/{y}.png`, centres on the `geolocator` position, and prints the selected coordinate. `flutter_map ^7.0.2`, `geolocator ^13.0.2`, `latlong2 ^0.9.1`. **[Verified]**
- No `RichAttributionWidget`/attribution text and no `userAgentPackageName` on the tile layer. **[Verified by inspection of the widget tree]**
- Backend: `Branch.location` = PostGIS `POINT(geometry_type="POINT", srid=4326)` with a GiST index; `BranchResponse` exposes `latitude`/`longitude`; branch create/update accept `latitude`/`longitude`; catalog search accepts `latitude`/`longitude` and does a PostGIS proximity filter. **[Verified]**

**Therefore the "send coordinates to FastAPI" requirement is already satisfied by the existing contract** — no schema change, migration, or new endpoint is needed for showing branches or for nearby search. The only new backend surface that *could* be wanted is reverse geocoding/address search, which is an owner decision, not a requirement. **[Verified]**

### 6.2 Candidates

| Package | Purpose | pub.dev / docs | GitHub | License | Latest | Android / iOS | Notes |
|---|---|---|---|---|---|---|---|
| **`flutter_map`** | Pure-Dart raster/vector map widget | https://pub.dev/packages/flutter_map · https://docs.fleaflet.dev | https://github.com/fleaflet/flutter_map | BSD-3-Clause | **8.3.2** (prerelease 8.4.0-dev.1) | Both; also web/desktop | Already in the app; upgrade 7→8 is breaking |
| **`geolocator`** | Device location + permission state | https://pub.dev/packages/geolocator | https://github.com/Baseflow/flutter-geolocator | MIT | **14.1.2** (verified publisher `baseflow.com`) | Both | 13→14 is a major bump |
| **`permission_handler`** | Unified permission API (camera, notifications) | https://pub.dev/packages/permission_handler | https://github.com/Baseflow/flutter-permission-handler | MIT | **13.0.2** | Both | Only if permissions beyond location are needed; `geolocator` already exposes location permission state |
| **`maplibre_gl`** | Native vector maps (MapLibre Native) | https://maplibre.org/flutter-maplibre-gl · https://pub.dev/packages/maplibre_gl | https://github.com/maplibre/flutter-maplibre-gl | BSD-3-Clause | **0.28.0** | Both; also web | Requires Flutter ≥3.44, Dart ≥3.12, iOS ≥15.5, Android API 24, **JDK 21**; adds a native SDK per platform |
| `google_maps_flutter` | Google Maps | https://pub.dev/packages/google_maps_flutter | https://github.com/flutter/packages | BSD-3-Clause | current | Both | Requires a Google Cloud billing account + API key, per-platform key restrictions, and Google's terms; heavier vendor coupling |

### 6.3 Tile sources — the actual decision

| Source | Cost | Terms that matter | Fit |
|---|---|---|---|
| **`tile.openstreetmap.org`** (current) | $0 | [OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/): valid identifying User-Agent, visible attribution, caching ≥7 days where allowed, **no bulk downloading**, no SLA, heavy use is blocked | **Not acceptable for a released app** — best-effort community infrastructure |
| **MapTiler** | Free tier; Flex **$30/mo** | Commercial licence, API key, per-style usage | Best low-effort upgrade: same raster tiles, one key |
| **Protomaps (PMTiles)** | Self-host; free demo key | Open data, single-file tiles on object storage, range requests | Cheapest at scale, real ops work |
| **OpenFreeMap** | Free | No key, no limits published; community-funded | Pairs with `maplibre_gl` (vector styles) |
| Stadia / Thunderforest | Paid tiers | Commercial licence, attribution rules | Viable alternates if MapTiler terms change |

**[Verified]** OSM's policy page requires a valid, identifying User-Agent, prohibits heavy/bulk use, and states no availability guarantee. A shipping app with an unattributed public tile URL is both a policy violation and an outage waiting to happen.

### 6.4 Recommendation

**Primary: keep `flutter_map`, upgrade to 8.3.2, upgrade `geolocator` to 14.1.2, and move tiles to a licensed provider (MapTiler free tier first; Flex at $30/mo when volume justifies it).** Set `userAgentPackageName: 'com.sofra.sofraClient'` on the `TileLayer`, add an attribution widget, and keep the existing `latlong2` types.

**Fallback: `maplibre_gl` 0.28.0 + OpenFreeMap or self-hosted PMTiles** if vector styling, smooth zoom, or offline regions become requirements. This is a genuine rewrite of the map screen plus native build constraints (JDK 21, iOS 15.5).

**Rejected:** Google Maps — needs a billing-enabled Google Cloud project and per-platform key handling for a feature that is currently one screen.

### 6.5 Permission handling requirements (Android + iOS)

- iOS `Info.plist`: `NSLocationWhenInUseUsageDescription` with a real, specific sentence; no background location entitlement. Android: `ACCESS_COARSE_LOCATION` + `ACCESS_FINE_LOCATION` in the manifest; no `ACCESS_BACKGROUND_LOCATION`. **[Verified platform requirements; not yet present in the app — check before shipping]**
- Request **on user action**, never at launch; if denied or denied-forever, fall back to a manually panned map pin and offer "open settings". **[Estimate]**
- Send coordinates **only** on an explicit confirm ("deliver to this pin"), never continuously; the backend already validates ranges (`latitude BETWEEN -90 AND 90`, `longitude BETWEEN -180 AND 180` on order addresses). **[Verified constraint]**
- Do not store a location history client-side; a single confirmed delivery pin is the only persisted value. **[Estimate]**

### 6.6 Complexity and limitations

- **Complexity: low–medium.** The screen exists; the work is an upgrade (two breaking majors), a tile-provider swap, attribution/UA compliance, and permission-flow hardening. **[Estimate]**
- `flutter_map` 8 reworked several `TileLayer`/`MapOptions` APIs; `geolocator` 14 changes permission/`LocationSettings` details. Both require reading changelogs, not blind `pub upgrade`. **[Estimate]**
- Raster tiles at high zoom look poor on retina; vector (`maplibre_gl`) is the long-term answer if the map becomes a primary surface. **[Estimate]**
- MapTiler free tier has request ceilings; a launch spike can exhaust them silently. Add a client-side error state. **[Estimate]**
- Reverse geocoding is **not** in the current backend; if the UX needs "street, city" from a pin, that is a provider decision (MapTiler geocoding or Nominatim with the same policy caution) and a new endpoint. **[Verified absence]**

---

## 7. Workstream 5 — Android production signing

### 7.1 What exists (verified)

`mobile/android/app/build.gradle.kts` loads `android/key.properties` **only if the file exists**, builds a `release` signing config from `storeFile`/`storePassword`/`keyAlias`/`keyPassword`, and otherwise falls back to debug signing so that debug builds keep working. The comment points at `SOFRA_ANDROID_READINESS_REPORT.md` §13. **[Verified]**

No keystore, no `key.properties`, no signing secrets, and no Play upload exist in the repository. **[Verified]**

### 7.2 Official guidance and tooling

| Item | Source | What it establishes |
|---|---|---|
| Sign your app / Play App Signing | https://developer.android.com/studio/publish/app-signing | App signing key vs **upload key**; upload key signs the bundle, Play re-signs with the app signing key; upload-key reset procedure exists if the key is lost |
| Flutter iOS/Android release builds | https://docs.flutter.dev/deployment/android | `flutter build appbundle`, `key.properties`, `--build-number` |
| GitHub encrypted secrets | https://docs.github.com/en/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions | Secrets are write-only, masked in logs, scoped to repo/environment |
| `r0adkll/upload-google-play` | https://github.com/r0adkll/upload-google-play | MIT, **v1.1.5** (Apr 2026), uploads AAB/APK via Play Developer API v3, supports tracks and service-account JSON |
| `keytool` | JDK tooling (documented on the Android page) | `-genkeypair`, `-validity`, `-keystore`, alias/passwords |

### 7.3 Recommended design

1. **Owner generates one upload keystore offline** (Android Studio wizard or `keytool -genkeypair -v -keystore upload-keystore.jks -keyalg RSA -keysize 2048 -validity 10000 -alias upload`), stores it in a password manager **and** an offline backup. **The agent must not generate it.** **[Owner action]**
2. **Play App Signing stays enabled** so Google holds the app signing key; the upload key is the only secret SOFRA manages and can be reset if compromised. **[Verified guidance]**
3. **Four repository/environment secrets:** `ANDROID_KEYSTORE_BASE64` (base64 of the `.jks`), `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`. Optionally `PLAY_SERVICE_ACCOUNT_JSON` for publishing. The keystore is decoded to `$RUNNER_TEMP`, never committed, never echoed. **[Estimate, standard pattern]**
4. **Workflow shape:** build → `flutter build appbundle --release --build-number=$GITHUB_RUN_NUMBER` → `apksigner verify --print-certs` on the generated APK and `jarsigner -verify` on the AAB → upload artifact → (secret-gated) `r0adkll/upload-google-play@v1.1.5` to the `internal` track. **[Estimate]**
5. **Fail closed:** if `key.properties` is absent in a release job, the job must fail rather than ship a debug-signed artifact. The current Gradle fallback is correct for local builds and must be neutralised in CI by asserting the artifact's signer. **[Estimate]**
6. **Rotate on exposure:** if the keystore or passwords leak, generate a new upload key and request an upload-key reset in Play Console (documented path). Plan the reset before it is needed. **[Verified]**

### 7.4 Complexity and limitations

- **Complexity: low.** The Gradle plumbing is already conditional; the remaining work is secrets, verification and one upload action. **[Estimate]**
- **Irreversible risk:** losing the upload key without Play App Signing means losing update capability for the listing. Backups are not optional. **[Verified]**
- Base64-in-a-secret is a pragmatic pattern, not a vault. If the repo is public, use **environment-scoped** secrets with required reviewers, and keep `gitleaks` in CI. **[Estimate]**
- Google Play requires new apps to target recent API levels and to use AAB for new listings; the signing choice does not change that. **[Estimate — check current Play target-API policy at implementation time]**
- CI cannot verify Play Console policy compliance, data-safety declarations, or the closed-testing requirement for new personal developer accounts — those are owner tasks. **[Owner-confirm]**

---

## 8. Workstream 6 — Live OTP and payment integrations

### 8.1 What the backend already supports (verified)

`backend/app/services/otp_providers.py`:

- **Meta WhatsApp Cloud API** sender (Graph API message send with an authentication-style template), configured by environment variables.
- **SMS** via `vendel` (HTTP gateway) and `twilio` (REST), same environment-gated contract.
- **No webhook receiver** for delivery status; the provider is chosen by configuration. **[Verified]**

`backend/app/services/payments.py`:

- A `PaymentProvider` `Protocol` and `get_payment_provider()` raising `PaymentProviderNotConfigured`. Nothing else. **[Verified]**

### 8.2 OTP providers

| Provider | Channel | Official site / docs | GitHub | License | Pricing (published) | Fit for SOFRA |
|---|---|---|---|---|---|---|
| **Meta WhatsApp Cloud API (direct)** | WhatsApp authentication template | https://developers.facebook.com/docs/whatsapp/cloud-api · pricing: https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing | — (platform) | Proprietary service | Jordan ("Rest of Middle East"): **$0.0091** per authentication/utility message, **$0.0392** marketing; first **1,000 service messages/month free** (from 1 Oct 2026) | **Primary.** Already coded; cheapest per OTP in Jordan; requires business verification + template approval |
| **Twilio (SMS + Verify)** | SMS, WhatsApp, voice | https://www.twilio.com/en-us/messaging · https://www.twilio.com/en-us/verify/pricing | SDK: https://github.com/twilio/twilio-python | MIT (SDK) | Jordan SMS **$0.4429/segment**; Verify **$0.05** per successful verification + channel fee | **Fallback SMS.** Mature SDK, status callbacks; **two-way SMS not supported in Jordan**, alphanumeric sender ID needs registration |
| **Vendel** | SMS via own Android phones / USB modems | https://vendel.cc | https://github.com/JimScope/vendel | MIT | Self-hosted free; hosted from **$0.99/mo** | **Dev/staging only.** No SLA, number reputation and handset uptime are yours; carrier filtering risk |
| Vonage / Infobip / local aggregators | SMS/WhatsApp | — | — | — | not assessed in this pass | Not evaluated — no verified Jordan pricing obtained |

**[Verified]** WhatsApp moved to per-message pricing on 1 July 2025; Jordan authentication/utility messages are **$0.0091** on the 1 Oct 2026 rate card. **[Verified]** Twilio's Jordan SMS price is **$0.4429** per segment and Twilio states two-way SMS is not supported there.

**Delivery reports and fallback**

- Meta: subscribe the app to `messages` webhooks; delivery status arrives as `statuses[]` with `sent/delivered/read/failed` and error codes. Requires a public HTTPS endpoint and `X-Hub-Signature-256` verification. **[Verified docs]**
- Twilio: `StatusCallback` per message; validate `X-Twilio-Signature`. **[Verified docs]**
- Vendel: gateway-level delivery callbacks from the device. **[Estimate]**
- **Fallback policy:** try WhatsApp; if no `delivered` status within N seconds or a terminal failure arrives, send SMS; cap attempts per user/hour; never send both channels simultaneously. **[Estimate]**
- **Autofill interaction:** only SMS can carry the `sms_autofill` app hash; WhatsApp OTPs must be typed or pasted. **[Verified package constraint]**

### 8.3 Payment providers for Jordan / JOD

| Provider | Jordan availability | JOD support | Onboarding | Docs | Verdict |
|---|---|---|---|---|---|
| **PayTabs** | **Yes** — dedicated Jordan gateway page; regional HQ presence | **Yes** — Jordan processes **USD, JOD, SAR, EUR, AED, ILS**, settled in local currency | Trade licence + KYC documents; sandbox available before go-live | https://www.paytabs.com/en/jordan-payment-gateway/ · https://www.paytabs.com/en/faq/ | **Primary** |
| **HyperPay** | **Yes** — official site lists Jordan among its countries | **JOD appears in its currency list** (third-party integration documentation); confirm directly | Merchant onboarding via local acquirer; provides hosted COPYandPAY + mobile SDKs | https://www.hyperpay.com · docs hosted under `hyperpay.docs.oppwa.com` | **Fallback** |
| **Telr** | Yes — publishes a Jordan pricing page | Not confirmed in this pass | Trade licence required | https://telr.com | Third option; **[Owner-confirm]** |
| **Stripe** | **No** — Jordan is absent from Stripe's official global availability list | n/a | n/a | https://stripe.com/global | **Excluded** |
| **eFAWATEERcom** | Jordan national bill presentment (JoPACC/Madfooat) | JOD | Requires biller onboarding | https://efawateercom.jo | **Not a merchant checkout** — useful only for invoicing/bill payment, not card acceptance |
| Network International N-Genius | Present in Jordan | JOD | Enterprise acquiring | https://www.network.ae | Enterprise alternative; **[Owner-confirm]** |

**[Verified]** PayTabs' own FAQ publishes the Jordan row: `USD, JOD, SAR, EUR, AED, ILS`, with settlement in the merchant's selected local currency. **[Verified]** Stripe's global page (read 16 Nov 2026) lists no Jordan entity; the only Middle East entry is the UAE. **[Owner-confirm]** HyperPay's JOD handling, Telr's Jordan requirements, and every MDR.

### 8.4 Recommended payment integration shape

1. **Hosted payment page / COPYandPAY-style redirect** rather than a native card form. The app opens the provider's page (or an in-app WebView) and returns via a deep link; **card data never touches SOFRA code**, keeping PCI scope at SAQ A. **[Estimate]**
2. **Backend-only secret usage:** provider profile/entity ID and access token live in backend environment variables; the mobile client receives only a payment URL and a status. **[Estimate]**
3. **Implement behind the existing `PaymentProvider` Protocol** — `create_payment(order) -> url`, `verify(webhook_payload) -> PaymentResult`, with amount/currency re-read **server-side** from the order, never from the client. **[Verified Protocol exists]**
4. **Webhook verification + idempotency:** verify the provider signature, deduplicate by provider transaction id, and reconcile with a polling fallback for missed callbacks. Order state transitions must be idempotent. **[Estimate]**
5. **JOD is a 3-decimal currency** — store and transmit minor units consistently (the backend already uses `Numeric(10,3)` for delivery fees, so 3-decimal handling is the house pattern). **[Verified schema detail]**
6. **Refunds and partial captures** are provider-specific; agree the contract before building the UI. **[Owner-confirm]**

### 8.5 Complexity and limitations

- OTP: **low code complexity, high external lead time** — Meta business verification, display-name approval, and template approval can take days; start early. **[Estimate]**
- Payments: **medium code, long commercial lead time** — KYC, trade licence, bank account, and acquirer approval. Sandbox work can proceed in parallel. **[Estimate]**
- WhatsApp OTP to a number that has no WhatsApp account cannot be delivered; SMS fallback is mandatory, not optional. **[Estimate]**
- Per-message WhatsApp charges apply on delivery attempts; retry logic must be capped to avoid cost amplification. **[Verified pricing model]**
- Vendel's economics are attractive and its reliability is entirely yours; do not present it to the owner as a production OTP path. **[Estimate]**
- Payment provider sandboxes rarely reproduce Jordanian 3-DSecure behaviour exactly; a small live transaction with the owner's approval is the only real proof. **[Estimate]**

---

## 9. Consolidated comparison tables

### 9.1 One row per workstream

| Workstream | Primary | Why it wins | Fallback | Why not the fallback first |
|---|---|---|---|---|
| iOS CI | GitHub Actions `macos-latest` + fastlane + App Store Connect API key | Free for public repos, workflow already written, no new vendor, API-key auth avoids 2FA | Codemagic | Adds a vendor and per-minute cost for plumbing that is ~30 lines of fastlane |
| Device testing | BrowserStack App Automate (Device Cloud) | Documented Flutter integration-test flow on both platforms, unlimited minutes, no framework rewrite | AWS Device Farm | Cheaper per minute but needs Appium/XCTest rework |
| Auth client | `http` + `flutter_secure_storage` 11 + refresh/MFA logic | Matches the existing backend contract exactly; no new identity system | `local_auth` biometric gate | Cosmetic security, not authentication |
| Maps | `flutter_map` 8.3.2 + `geolocator` 14.1.2 + MapTiler tiles | Smallest diff from today's code; licensed tiles remove the policy risk | `maplibre_gl` 0.28 + OpenFreeMap/PMTiles | Native rewrite, JDK 21 / iOS 15.5 constraints, only worth it for vector/offline needs |
| Android signing | Play App Signing + owner upload keystore + 4 CI secrets + `upload-google-play@v1.1.5` | Gradle is already conditional; minimal, reversible, industry standard | Manual local build | Not reproducible, no release audit trail |
| OTP | Meta WhatsApp Cloud API direct | Cheapest in Jordan (~$0.0091), already implemented server-side | Twilio SMS | ~49× the per-message cost; needed only as failover |
| Payments | PayTabs (JOD) | Verified Jordan + JOD + local settlement; hosted page keeps PCI scope low | HyperPay | JOD handling unconfirmed by the vendor in this pass |

### 9.2 Cost per release cycle (estimate, not a quote)

| Item | Unit cost | Per release (est.) | Notes |
|---|---|---|---|
| iOS simulator CI | $0 public / $0.062 per macOS min private | $0–$1.50 (one ~20-min run) | Private-repo 10× multiplier applies |
| Signed iOS build + TestFlight | included in Apple $99/yr | $0 marginal | Apple Developer Program |
| Device cloud regression | $199/mo | $199 (one month, then cancel) | Annual billing; monthly is higher |
| Map tiles | $0 free tier / $30/mo Flex | $0–$30 | Depends on monthly map loads |
| OTP | $0.0091 WhatsApp / $0.4429 SMS | ≈ $0.01–$0.45 per login attempt | 1,000 free service messages/month do not cover authentication templates |
| Payments | MDR % of GMV | **[Owner-confirm]** | Requires a merchant quote |

---

## 10. Verified links

All links below were read on 16 November 2026 (or on the vendor page date noted) and point at the intended project or official service.

### 10.1 Platforms and CI

| Resource | URL | Confirms |
|---|---|---|
| GitHub-hosted runners | https://docs.github.com/en/actions/reference/runners/github-hosted-runners | `macos-latest` image/architecture; runner labels |
| GitHub Actions billing | https://docs.github.com/en/billing/managing-billing-for-your-products/about-billing-for-github-actions | macOS $0.062/min, 10× multiplier, free public-repo runners |
| GitHub encrypted secrets | https://docs.github.com/en/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions | Secret handling semantics |
| `subosito/flutter-action` | https://github.com/subosito/flutter-action | MIT, v2.23.0, maintained |
| fastlane | https://github.com/fastlane/fastlane · https://docs.fastlane.tools/actions/upload_to_testflight/ | MIT; App Store Connect API key auth (`api_key_path`) |
| fastlane `match` | https://docs.fastlane.tools/actions/match | Certificate/profile sync design |
| Apple Developer Program | https://developer.apple.com/programs/ | $99/yr membership |
| Xcode Cloud | https://developer.apple.com/xcode-cloud/ | Apple-native CI; allowance to re-check |
| Codemagic pricing | https://codemagic.io/pricing | Free macOS minutes; M2/M4 rates |
| Flutter iOS deployment | https://docs.flutter.dev/deployment/ios | `flutter build ipa`, export options, TestFlight |
| Flutter Android deployment | https://docs.flutter.dev/deployment/android | `key.properties`, `flutter build appbundle` |

### 10.2 Device clouds

| Resource | URL | Confirms |
|---|---|---|
| BrowserStack App Automate pricing | https://www.browserstack.com/pricing?product=app-automate | $199/mo annual Device Cloud, 1 parallel, unlimited minutes; Pro $249 |
| BrowserStack Flutter guide | https://www.browserstack.com/docs/app-automate/flutter/getting-started | Flutter integration-test upload + REST build flow |
| AWS Device Farm pricing | https://aws.amazon.com/device-farm/pricing/ | $0.17/device-min, 1,000 free minutes, $250/mo unmetered |
| AWS Device Farm test frameworks | https://docs.aws.amazon.com/devicefarm/latest/developerguide/test-types.html | Appium, Instrumentation, XCTest/XCUITest; no Flutter-native runner |
| Google Cloud Developer Device Platform | https://cloud.google.com/device-platform | Successor preview, pricing (physical $0.083/min preview, $0.20 standard from Apr 2027; emulators $0.017/min) |
| Firebase Test Lab deprecation | https://firebase.google.com/docs/test-lab | Deprecated; shutdown 30 Sep 2027 |

### 10.3 Flutter packages

| Package | pub.dev | GitHub | License |
|---|---|---|---|
| flutter_secure_storage | https://pub.dev/packages/flutter_secure_storage | https://github.com/juliansteenbakker/flutter_secure_storage | BSD-3-Clause |
| flutter_map | https://pub.dev/packages/flutter_map | https://github.com/fleaflet/flutter_map | BSD-3-Clause |
| geolocator | https://pub.dev/packages/geolocator | https://github.com/Baseflow/flutter-geolocator | MIT |
| permission_handler | https://pub.dev/packages/permission_handler | https://github.com/Baseflow/flutter-permission-handler | MIT |
| maplibre_gl | https://pub.dev/packages/maplibre_gl | https://github.com/maplibre/flutter-maplibre-gl | BSD-3-Clause (documented on maplibre.org) |
| sms_autofill | https://pub.dev/packages/sms_autofill | https://github.com/jaumard/sms_autofill | MIT |
| app_links | https://pub.dev/packages/app_links | https://github.com/llfbandit/app_links | Apache-2.0 |
| latlong2 | https://pub.dev/packages/latlong2 | https://github.com/jifalops/latlong | Apache-2.0 |

### 10.4 Maps and location policy

| Resource | URL | Confirms |
|---|---|---|
| OSM tile usage policy | https://operations.osmfoundation.org/policies/tiles/ | User-Agent identity, attribution, no bulk use, no SLA |
| MapTiler pricing | https://www.maptiler.com/cloud/pricing/ | Free tier, Flex $30/mo |
| Protomaps | https://protomaps.com | PMTiles self-hosting |
| OpenFreeMap | https://openfreemap.org | Keyless vector tiles for MapLibre |

### 10.5 Android signing

| Resource | URL | Confirms |
|---|---|---|
| Android app signing | https://developer.android.com/studio/publish/app-signing | Upload key vs app signing key, Play App Signing, upload-key reset |
| Play Console | https://play.google.com/console/ | Console entry point |
| Upload key reset | https://support.google.com/googleplay/android-developer/answer/7384423 | Documented recovery path |
| `upload-google-play` | https://github.com/r0adkll/upload-google-play | MIT, v1.1.5, Play Developer API v3 |

### 10.6 OTP and payments

| Resource | URL | Confirms |
|---|---|---|
| WhatsApp Cloud API | https://developers.facebook.com/docs/whatsapp/cloud-api | Cloud API capabilities incl. OTP/MFA, webhooks for delivery status |
| WhatsApp webhooks | https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/overview | Status payloads, signature verification |
| WhatsApp pricing | https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing | Per-message model; Jordan authentication/utility $0.0091 |
| Twilio Verify pricing | https://www.twilio.com/en-us/verify/pricing | $0.05/successful verification + channel fees |
| Twilio SMS pricing | https://www.twilio.com/en-us/sms/pricing | Jordan $0.4429/segment |
| Twilio Python SDK | https://github.com/twilio/twilio-python | MIT SDK |
| Vendel | https://github.com/JimScope/vendel · https://vendel.cc | MIT self-hosted SMS gateway; hosted from $0.99/mo |
| PayTabs Jordan | https://www.paytabs.com/en/jordan-payment-gateway/ | Jordan gateway |
| PayTabs FAQ (currencies) | https://www.paytabs.com/en/faq/ | Jordan processes USD, JOD, SAR, EUR, AED, ILS |
| HyperPay | https://www.hyperpay.com | Availability in Jordan; mobile SDKs |
| HyperPay docs | https://hyperpay.docs.oppwa.com | Integration guide (OPPWA-hosted documentation) |
| Stripe global availability | https://stripe.com/global | Jordan not listed; only UAE in the region |
| eFAWATEERcom | https://efawateercom.jo | National bill presentment, not merchant checkout |

> **Note on link hygiene:** two vendor documentation sets are hosted on partner domains — HyperPay's under `hyperpay.docs.oppwa.com` (HyperPay is OPPWA-powered) and Meta's WhatsApp webhook pages under the new `developers.facebook.com/documentation/...` path. Both resolve to the vendor's own documentation, not to third-party mirrors.

---

## 11. License and security assessment

### 11.1 Licenses

| Component | License | Commercial use | Obligation |
|---|---|---|---|
| flutter_secure_storage | BSD-3-Clause | Yes | Attribution in notices |
| flutter_map | BSD-3-Clause | Yes | Attribution |
| geolocator / permission_handler | MIT | Yes | Attribution |
| maplibre_gl | BSD-3-Clause | Yes | Attribution; MapLibre Native BSD terms |
| sms_autofill | MIT | Yes | Attribution |
| app_links | Apache-2.0 | Yes | NOTICE file, patent grant |
| subosito/flutter-action | MIT | Yes | Attribution |
| fastlane | MIT | Yes | Attribution |
| upload-google-play | MIT | Yes | Attribution |
| Vendel | MIT | Yes | Attribution; **self-hosted service has no SLA** |
| Twilio SDK | MIT | Yes | Attribution |
| Meta / Twilio / PayTabs / HyperPay / BrowserStack / AWS / MapTiler | Proprietary service terms | Yes, under contract | Acceptable-use, data-processing, and per-message/per-minute terms |
| OpenStreetMap data | ODbL 1.0 | Yes | Attribution + share-alike for derived databases (not for a rendered map) |
| MapTiler / Protomaps / OpenFreeMap tiles | Provider terms | Yes | Attribution and usage limits |

**[Estimate]** No candidate introduces a copyleft obligation that would force SOFRA to publish its own source. ODbL's share-alike applies to derived *data*, which SOFRA does not create; on-screen attribution is still required.

### 11.2 Security and privacy

| Area | Risk if done naively | Control |
|---|---|---|
| Token storage | Refresh tokens in plain `SharedPreferences`; access tokens persisted for 120 s of value | `flutter_secure_storage` (Keychain / Android keystore), access token memory-only |
| Refresh rotation | Concurrent refreshes trip reuse detection and log users out; retries duplicate sessions | Single-flight refresh, persist-before-retry, treat rejection as revocation |
| MFA | Challenge token persisted or logged; challenge confused with a session | In-memory challenge only; 6-digit code never logged; 300 s expiry respected |
| OTP | Unlimited sends, enumeration of registered numbers, OTP in logs | Existing server rate limits and HMAC OTP storage stay; client caps resends; no OTP logging |
| Location | Continuous tracking, background permission, location history on device | Foreground, on-action only, single confirmed pin, no history |
| Maps | Public OSM tile server hammered by a released app; key leaked in client | Licensed provider with restricted key (bundle-id/app restrictions where offered); UA/attribution |
| CI secrets | Keystore or ASC key in repo, echoed in logs, usable from fork PRs | Environment-scoped secrets, no secrets on `pull_request` from forks, `gitleaks` in CI, write-only secrets |
| Signing key | Lost upload key with Play App Signing disabled | Play App Signing on, offline backup, documented reset path |
| Payments | Card data in app/backend; client-supplied amount; unsigned webhook | Hosted page, server-side amount/currency, signature verification, idempotency |
| WhatsApp | Access token in client; unverified webhook | Token backend-only; `X-Hub-Signature-256` verification |
| Device cloud | Production data on shared devices | Test accounts, staging backend, no real customer PII in test data |

### 11.3 Data-protection notes

- Phone numbers are personal data; WhatsApp/Meta and Twilio are processors — the owner should confirm the DPA and retention terms before production traffic. **[Owner-confirm]**
- Location pins are personal data; store the delivery pin with the order, not as a movement trail. **[Estimate]**
- Payment providers are PCI-DSS certified; staying on a hosted page keeps SOFRA at SAQ A. **[Estimate]**

---

## 12. Recommended technology stack

```text
iOS CI            GitHub Actions (macos-latest)
                  └─ subosito/flutter-action@v2 (pinned Flutter)
                  └─ unsigned simulator job (already written)
                  └─ fastlane + App Store Connect API key → TestFlight

Device testing    BrowserStack App Automate (Flutter integration_test)
                  └─ owner's Android phone + iPhone for OTP/payment/RTL

Auth (client)     http (existing) + flutter_secure_storage 11
                  └─ single-flight refresh w/ rotation, MFA challenge branch
                  └─ sms_autofill (Android) · app_links (invites, payment return)

Maps              flutter_map 8.3.2 + geolocator 14.1.2 + latlong2
                  └─ MapTiler raster tiles (free → Flex $30/mo)
                  └─ existing FastAPI /branches lat/lon + proximity search

Android signing   Play App Signing + owner upload keystore
                  └─ 4 GitHub secrets, apksigner verification,
                     r0adkll/upload-google-play@v1.1.5 → internal track

OTP               Meta WhatsApp Cloud API (primary, backend-only token)
                  └─ Twilio SMS fallback with status callbacks
                  └─ Vendel: local/staging only

Payments          PayTabs Jordan hosted page (JOD) behind PaymentProvider
                  └─ HyperPay as fallback · webhook + polling reconciliation
```

**Deliberately excluded:** Firebase Test Lab (EOL), Firebase/Supabase Auth (duplicate identity), `dio` (duplicate HTTP client), Google Maps (billing + key sprawl), Stripe (no Jordan), native card forms (PCI scope), keystore generation by the agent, self-hosted SMS as production OTP.

---

## 13. Required external accounts, credentials, devices and costs

| Item | Who | Needed for | Cost | Notes |
|---|---|---|---|---|
| GitHub repository with Actions enabled | Owner | iOS CI run | $0 | Already the working assumption |
| Apple Developer Program | Owner | Certificates, App Store Connect, TestFlight, real iOS devices | **$99/yr** | Enrollment can take days; individual vs organisation differs |
| App Store Connect app record | Owner | Signed builds, TestFlight | $0 | Bundle id `com.sofra.sofraClient` |
| App Store Connect API key (`.p8`, key id, issuer id) | Owner | Fastlane upload | $0 | Store as secrets; never in chat or repo |
| Google Play Console | Owner | Android release, Play App Signing | **$25 one-time** | New personal accounts face closed-testing requirements |
| Android upload keystore + passwords | Owner (offline) | Signed AAB | $0 | Agent must not generate it; back up offline |
| BrowserStack account | Owner | Real-device automation | **$199/mo** (annual) | Cancel after the validation window |
| MapTiler account | Owner | Production tiles | $0 free / **$30/mo** Flex | Key restricted to the app |
| Meta Business portfolio + WhatsApp Business number + verified display name | Owner | WhatsApp OTP | per message (~**$0.0091**) | Business verification required before templates |
| Twilio account + Jordan sender registration | Owner | SMS fallback | **$0.4429**/segment + fees | Alphanumeric sender ID needs registration |
| PayTabs merchant account (Jordan) | Owner | JOD card payments | **MDR [Owner-confirm]** | Trade licence + KYC + bank account |
| HyperPay merchant account | Owner | Fallback gateway | **[Owner-confirm]** | Only if PayTabs onboarding stalls |
| Real Android device + iPhone | Owner | OTP, WhatsApp, payments, RTL, permissions | already owned | Cloud devices cannot receive the OTP |
| Domain for webhooks | Owner | Meta/Twilio/payment callbacks | existing | HTTPS, signature verification |

**No spend has been incurred. No account has been created.**

---

## 14. Risks, blockers and compatibility concerns

| # | Risk | Severity | Evidence | Mitigation |
|---|---|---|---|---|
| 1 | No Apple Developer Program → no signed iOS build, no TestFlight, no real iOS device install | **High** | Enrollment is owner-only | Start enrollment first; simulator CI proceeds in parallel |
| 2 | Client cannot refresh tokens; sessions die after 120 s; MFA login crashes the cast | **High** | `expires_in=120`, unconditional cast in `auth_repository.dart` | Implement refresh/rotation + MFA branch before any authenticated device QA |
| 3 | Public OSM tiles in a shipping app violate the usage policy and can be blocked | **High** | OSM policy page; `tile.openstreetmap.org` in `location_screen.dart` | Licensed provider + UA + attribution before release |
| 4 | Package drift: `flutter_secure_storage 9→11`, `flutter_map 7→8`, `geolocator 13→14` are all majors | **Medium** | pub.dev versions vs `pubspec.yaml` | Upgrade in one dedicated change with changelog review and a full test run |
| 5 | Firebase Test Lab shut down inside the planning horizon | **Medium** | Deprecation notice, 30 Sep 2027 | Do not adopt; use BrowserStack/AWS |
| 6 | DDP iOS support contradictory across Google pages | **Medium** | Device-platform overview vs device-run docs | Treat iOS as unavailable on DDP |
| 7 | WhatsApp business verification and template approval delay go-live | **Medium** | Meta docs | Start early; keep SMS fallback coded from day one |
| 8 | PayTabs/HyperPay onboarding depends on trade licence and KYC | **Medium** | PayTabs FAQ KYC docs | Begin commercial onboarding now; build against sandbox |
| 9 | Upload keystore loss blocks app updates | **High** | Android signing docs | Play App Signing + offline backup + documented reset |
| 10 | CI secret leakage via logs or fork PRs | **High** | GitHub secrets model | Environment secrets, no fork secrets, `gitleaks`, no `echo` of values |
| 11 | BrowserStack subscription renewed unnoticed | **Low** | Annual billing | Calendar reminder; cancel after the run |
| 12 | JOD 3-decimal rounding errors in payment amounts | **Medium** | `Numeric(10,3)` house pattern | Transmit integer minor units; server computes totals |
| 13 | Vendel deliverability/number reputation if used in production | **Medium** | Self-hosted design | Restrict to dev/staging |
| 14 | Cloud iOS device behaviour differs from a personal iPhone (keychain, biometrics) | **Low** | Shared-device model | Final manual pass on the owner's iPhone |
| 15 | GitHub macOS runner/Xcode drift breaks an old Flutter pin | **Medium** | `macos-14` retirement | Pin Flutter, re-run after image updates, keep Codemagic as fallback |
| 16 | `sms_autofill` needs the app hash inside the SMS body — impossible on WhatsApp | **Low** | Package docs | Treat autofill as an SMS-only nicety |

**Hard blockers (cannot be worked around by code):** Apple Developer Program, Play Console account, owner-held keystore, Meta business verification, PayTabs/HyperPay KYC.

---

## 15. Prioritized implementation sequence

Sequenced by dependency, not by size. Each phase has an exit criterion so "done" is observable.

### Phase A — Zero-account, zero-cost closure (can start immediately)

1. Run `.github/workflows/ios-simulator.yml` on GitHub; fix whatever the first run exposes (SDK pin, simulator probe, artifact path). **Exit:** a green run with an uploaded `Runner.app`. **[no Apple account]**
2. Implement client auth: refresh single-flight with rotation, MFA challenge branch, server-side logout, access token memory-only, `flutter_secure_storage` upgrade. **Exit:** an authenticated session survives >10 minutes across a 120-second access-token lifetime, and an MFA-enrolled account reaches the code screen instead of crashing. **[no external account]**
3. Map hardening: licensed tile key, `userAgentPackageName`, attribution, permission flow, foreground-only. **Exit:** the map renders from the licensed provider, shows attribution, and never requests location at launch. **[free tile tier]**
4. Signing preparation: add the secret-gated release job and the `apksigner` verification, with a temporary local keystore only on the owner's machine. **Exit:** a locally built AAB verifies with the upload certificate; CI fails closed without secrets. **[owner keystore]**

### Phase B — Store accounts (owner, long lead time — start in parallel with A)

5. Apple Developer Program enrolment → app record → App Store Connect API key → fastlane lane → TestFlight build. **Exit:** a signed build appears in TestFlight.
6. Play Console account → upload keystore registered → Play App Signing confirmed → internal-track upload. **Exit:** an AAB installs from the internal track.

### Phase C — Real-device proof

7. Take BrowserStack for one month; run the existing `integration_test` suite on 2–3 Android and 2 iOS devices; capture failures. **Exit:** a documented pass/fail matrix, then cancel.
8. Manual pass on the owner's devices: OTP delivery, WhatsApp template rendering, permissions, RTL Arabic, payment redirect. **Exit:** signed-off checklist.

### Phase D — Live OTP

9. Meta business verification, display name, authentication template, webhook endpoint with signature verification; keep Twilio SMS failover. **Exit:** an OTP delivered to a real Jordanian number on both channels, with delivery status recorded server-side.

### Phase E — Payments

10. PayTabs sandbox: implement `PaymentProvider` behind the existing Protocol, hosted page, webhook + polling, idempotent order transitions, JOD minor units. **Exit:** sandbox payment completes and the order reaches `paid` exactly once, including a duplicated-webhook test.
11. KYC/live onboarding; one small live transaction with owner approval. **Exit:** a real JOD payment settles and reconciles.

### Phase F — Close-out

12. Update the readiness report and the evidence set with what was actually run, what was skipped, and the remaining owner actions. **Exit:** phase-closure decision ready for the owner.

**Dependency notes:** Phase B gates 5–6 and 7's iOS half; Phase D/E gate nothing in A; Phase A step 2 gates every authenticated device test.

---

## 16. Verified facts vs estimates vs owner confirmations

### 16.1 Verified (read from source or official documentation on 16 Nov 2026 unless dated)

- SOFRA ships an unsigned iOS simulator workflow at `.github/workflows/ios-simulator.yml`; it has never been shown to pass here.
- `TokenResponse.expires_in` is the literal `120`; the access-token TTL is not environment-configurable.
- `/auth/login` returns `TokenResponse` **or** `MfaChallengeResponse`; `/auth/mfa/verify` accepts a 6-digit code and a `challenge_token`.
- Refresh uses rotation with history and a per-session budget; `/logout-all` exists.
- The Flutter client has no refresh call, no MFA branch, and its `login()` casts the response unconditionally.
- Branch coordinates are PostGIS `POINT(4326)`; branch detail returns `latitude`/`longitude`; catalog search accepts a lat/lon proximity filter; order addresses enforce lat/lon ranges.
- The map screen uses `tile.openstreetmap.org` with no attribution widget and no `userAgentPackageName`.
- Android release signing is conditional on `android/key.properties` and falls back to debug signing.
- OTP providers are environment-gated Meta WhatsApp Cloud API plus `vendel`/`twilio`; no delivery webhooks are consumed.
- Payments have a `Protocol` and a not-configured guard only.
- GitHub `macos-latest` = macOS 26 arm64 (M1, 3 vCPU); macOS $0.062/min; public-repo standard runners free; `macos-14` retired 2 Nov 2026.
- BrowserStack App Automate Device Cloud $199/mo annual, 1 parallel, unlimited minutes; Flutter integration-test flow documented for Android and iOS.
- AWS Device Farm $0.17/device-min, 1,000 free minutes, $250/mo unmetered; Appium/Instrumentation/XCTest only.
- Google Cloud DDP: physical $0.083/device-min preview, $0.20 standard from Apr 2027, emulators $0.017/min, preview since 12 Aug 2026; Firebase Test Lab shuts down 30 Sep 2027.
- WhatsApp Jordan authentication/utility $0.0091, marketing $0.0392; 1,000 free service messages/month from 1 Oct 2026; Cloud API documents OTP/MFA use and delivery webhooks.
- Twilio Verify $0.05 per successful verification plus channel fees; Jordan SMS $0.4429/segment; two-way SMS unsupported in Jordan.
- Vendel: MIT, `github.com/JimScope/vendel`, self-hosted SMS via own devices; hosted from $0.99/mo.
- PayTabs publishes Jordan with USD, JOD, SAR, EUR, AED, ILS and local-currency settlement.
- Stripe's official global page lists no Jordan; only the UAE in the region.
- HyperPay states it is available in Jordan; its docs live under `hyperpay.docs.oppwa.com`.
- OSM tile policy: identifying User-Agent, attribution, caching, no bulk use, no SLA.
- Package versions: `flutter_secure_storage` 11.2.0 (BSD-3), `flutter_map` 8.3.2 (BSD-3), `geolocator` 14.1.2 (MIT), `permission_handler` 13.0.2 (MIT), `maplibre_gl` 0.28.0 (BSD-3; Flutter ≥3.44, JDK 21, iOS ≥15.5), `sms_autofill` 2.6.1 (MIT, Android-only), `app_links` 7.2.2 (Apache-2.0), `local_auth` 3.0.2 (BSD-3).
- `subosito/flutter-action` v2.23.0 MIT; fastlane MIT with App Store Connect API-key auth; `upload-google-play` v1.1.5 MIT.

### 16.2 Estimates (engineering judgement, not observed)

- Phase A step 2 effort and the exact shape of the refresh/rotation client (a day or two of careful work, plus tests).
- BrowserStack and AWS effort/complexity comparisons beyond their documented framework support.
- MapTiler free-tier ceilings relative to SOFRA's real traffic.
- Payment MDR percentages and settlement timing (no quotes obtained).
- Onboarding durations for Meta, PayTabs, HyperPay, Apple and Google.
- That `apksigner`/`jarsigner` verification will catch every mis-signed artifact (it verifies the signature, not Play's acceptance).
- That a single BrowserStack month is sufficient for the regression pass.

### 16.3 Needs owner confirmation

1. Apple Developer Program membership type (individual vs organisation) and whether an app record already exists.
2. Play Console account type and any closed-testing obligation attached to it.
3. Who generates, stores and backs up the Android upload keystore (agent must not).
4. HyperPay's JOD processing and settlement for a Jordanian merchant.
5. Telr's Jordan requirements and pricing.
6. Payment MDR, settlement currency/timing, refund rules, and 3-DSecure configuration for PayTabs and HyperPay.
7. Whether production OTP may send WhatsApp messages (business verification, display name, template copy, opt-in wording).
8. Whether Vendel may be used at all, and only for non-production environments.
9. Whether a Google Cloud billing account exists (only relevant if DDP or Google Maps were chosen — neither is recommended).
10. Whether reverse geocoding / address search is required (it would add a provider and a backend endpoint).
11. Whether the repository is public (changes macOS minute economics) and whether secrets may be environment-scoped with reviewers.
12. Approval for any spend at all — **nothing in this report has been purchased or activated.**

---

## 17. Closing recommendation

Use **GitHub Actions with `macos-latest` plus fastlane and an App Store Connect API key** for iOS CI; **BrowserStack App Automate** for automated real-device runs alongside the owner's own phone and iPhone for OTP and payment checks; **`http` + `flutter_secure_storage` 11 with single-flight refresh, rotation and an MFA branch** as the authentication client; **`flutter_map` 8.3.2 + `geolocator` 14.1.2 with a licensed MapTiler tile key** for maps, reusing the coordinates the FastAPI backend already exposes; **Play App Signing with one owner-held upload keystore** wired into CI as four secrets and verified with `apksigner`; **Meta WhatsApp Cloud API direct with a Twilio SMS fallback** for OTP; and **PayTabs Jordan** for JOD payments behind the existing `PaymentProvider` Protocol, with **HyperPay** as the fallback.

The three items that most deserve the owner's attention before any code moves are the **Apple Developer Program enrolment**, the **owner-generated Android upload keystore**, and **PayTabs/Meta onboarding**, because all three have lead times measured in days and none can be unblocked by engineering. The single most valuable code change is the **client refresh/rotation path**, because the backend's 120-second access token makes every authenticated device test unreliable until it exists.

**This report is research only. No implementation, installation, account creation, key generation, message, payment, or device session has occurred. Awaiting explicit owner approval before any work begins.**

