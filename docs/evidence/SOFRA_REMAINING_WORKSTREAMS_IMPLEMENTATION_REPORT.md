# SOFRA — Remaining Phase-Closure Workstreams: Implementation Report

Date: 2026-11-16 (evening pass), workspace `C:\dev\SOFRA\.worktrees\integration`
(branch `integration/phase-closure`). All verification below ran between
2026-11-16T20:35Z and 2026-11-16T21:15Z unless a log says otherwise.

**Phase status: OPEN.** Nothing in this report justifies closing the phase: no
signed Android/iOS artifact exists, no real device other than the local emulator
has run the app, and no live OTP or payment has been attempted.

---

## 0. Workspace and safety baseline

| Rule | How it was honoured |
| --- | --- |
| Work only in the integration worktree | Every command ran in `C:\dev\SOFRA\.worktrees\integration` (or its `backend`/`mobile` subdirectory). |
| Never edit the protected master checkout | No edit, build or test ran in `C:\dev\SOFRA`. The Playwright config *reads* `C:\dev\SOFRA-admin-dashboard\backend` and `C:/dev/SOFRA/.venv` (pre-existing coupling, logged as D-OPS-02). |
| No branch/commit/remote/stash operations | `git status` was read only. Nothing was staged, committed, pushed, reset, rebased or stashed. |
| Preserve uncommitted work | All pre-existing modifications (`.gitignore`, root reports, `backend/app/main.py`, `backend/tests/test_security_headers.py`, `eslint.config.mjs`, `package-lock.json`, …) are untouched apart from the additions listed in §9. |
| No production DB, no `sofra_dev`, no volume changes | Migrations ran on the disposable `sofra_test_ws1` (created for this run, dropped after). The backend suite used the designated `sofra_test` fixture database. No Docker volume was created, modified or removed; `sofra_dev` was never connected to. |
| No secrets created, printed or committed | No keystore, password, certificate or service-account file was generated. The PayTabs/OTP credentials remain environment placeholders. `TEST_DATABASE_URL` used the documented local-only test password already present in `backend/.env.example`. |
| No paid service activated | No BrowserStack/PayTabs/Meta/Twilio account was created; no live message or charge was sent. |
| No AI-assistant or unrelated feature work | None started. |

Environment: Windows 11 host, Git Bash, Flutter 3.47.9 / Dart 3.13.7,
Python 3.14 via `uv`, Node/npm with the repo lockfile, Android emulator
`emulator-5554` (Medium_Phone_API_37.0), Docker `backend-db-1`
(`postgis/postgis:16-3.4`, `127.0.0.1:55432`).

---

## 1. Implemented and verified

### 1.1 Client authentication (workstream 3)

| Capability | Status | Tests |
| --- | --- | --- |
| `POST /auth/register` (202), `POST /auth/verify-phone`, `POST /auth/resend-otp` wired to real screens | implemented | `auth_api_test`, `auth_repository_test`, `login_screen_test` |
| `POST /auth/login`; MFA challenge → `/auth/mfa/verify` | implemented, `requires_mfa`/`challenge_token`/`expires_in` honoured | `auth_api_test`, `auth_session_test`, `login_screen_test` |
| Access token in memory only; refresh token + session id in `flutter_secure_storage` | implemented | `auth_token_store` covered by session tests |
| Single-flight refresh; rotated token persisted **before** it is exposed | implemented | `auth_session_test` (concurrent refresh issues one request) |
| Refresh reuse/401 = terminal sign-out and cleared storage; transient network error keeps the session | implemented | `auth_session_test` |
| Rate limits (429 + `Retry-After`), expired challenge, malformed body, timeout | mapped to localised Arabic/English messages | `auth_api_test` (15 cases) |
| Logout / logout-all call the API and clear local state | implemented | `auth_repository_test`, `auth_session_test` |
| Phone normalisation (`+962` expansion, Arabic-Indic digits) | implemented | `auth_repository_test` (table) |

Security contract preserved: no route guard was added (the existing router tests
pump `/chat` and `/profile` unauthenticated), the bearer header is attached only
when a session exists, and error mapping never downgrades a 401 into a success.

### 1.2 Map and location (workstream 4)

| Capability | Status |
| --- | --- |
| Branch markers from public `GET /branches` (lat/lon present in `BranchResponse`) | implemented |
| Coordinates submitted as `GET /catalog/search?latitude&longitude&browse=true&radius_m=…`, results deduped per branch and sorted by distance | implemented |
| Bearer token attached when signed in (monkeypatched user agent/headers are per-request) | implemented |
| Permission denied, services disabled, timeout/unavailable GPS, network failure, retry | implemented with distinct UI states |
| Approximate vs precise location (`accuracyM`, `isApproximate`) | implemented (`±N m` chip) |
| Tile policy | OSM public tiles are used for development only, with the required attribution always visible and a `userAgentPackageName` on the tile layer (OSM's policy requires a unique app identifier and forbids bulk/production use; the current value is tracked as D-AND-16); production must set `SOFRA_TILE_URL` + `SOFRA_TILE_ATTRIBUTION` to a licensed tile provider, and the build-time guard refuses a custom URL without attribution |
| Tests | `location_repository_test` (8), `location_screen_test` (10), `tile_config_test` (3) |

### 1.3 Backend payment provider (workstream 6, PayTabs sandbox)

`backend/app/services/payments.py` now contains a real PayTabs provider and
still fails closed by default:

* `POST /payment/request` (hosted page) and `POST /payment/query` (authoritative
  status) against the regional host, `PAYTABS_REGION` default `JOR`.
* JOD is handled with its **three** decimal places: amounts are quantised to
  `0.001`, and extra precision is rejected instead of rounded. Only JOD is
  accepted (`ALLOWED_CURRENCIES`), because prices are JOD.
* `provider_from_environment()` returns `None` when `PAYMENTS_PROVIDER` is unset,
  raises `PaymentConfigurationError` on a partial/misspelled configuration, and
  `get_payment_provider()` still raises `PaymentProviderNotConfigured` in the
  default state — no order can be charged by accident.
* Credentials are never logged or echoed; callback/return URLs must be HTTPS;
  callbacks are **not** trusted for state changes, the server re-queries PayTabs.
* Transport is the same bounded JSON POST used by the OTP providers (reused, not
  duplicated); 429/5xx are retried, 4xx are not.
* Tests: `backend/tests/test_paytabs_provider.py` (24 cases: payload, currency,
  precision, signer-independent error mapping, retry, timeout, malformed JSON,
  status map A/H/P/V/E/D, configuration failures, secret non-disclosure).

OTP adapters (`otp_providers.py`: Meta WhatsApp Cloud template/text, Twilio,
Vendel, console dev provider, dispatcher fallback) were inspected and reused
unchanged; their 87 existing tests still pass. A public alias `stdlib_post` was
added so the payment provider can reuse the transport.

### 1.4 CI and signing preparation (workstreams 1 and 5)

| Artifact | Purpose | Verified |
| --- | --- | --- |
| `.github/workflows/ios-simulator.yml` (extended) | unsigned simulator build/test/launch **plus** bundle-id + signing preflight and a release `--no-codesign` device build | `actionlint 1.7.7` exit 0; **never executed** (no remote) |
| `.github/workflows/ios-release.yml` (new) | owner-gated signed IPA: keychain import, profile/App-ID match check, manual-signing `xcodebuild archive` + `-exportArchive` (Flutter 3.47 has no `--codesign-team-id`, verified in the SDK), `codesign --verify`, ad-hoc rejection, artifact upload | `actionlint` exit 0, YAML parse OK; **never executed** |
| `.github/workflows/android-release.yml` (new) | manual signed AAB+APK: fails closed without the four signing secrets and `SOFRA_API_BASE_URL`, materialises `key.properties`, `apksigner`/`jarsigner` verification, debug-signer rejection, artifact upload, optional draft Play upload gated on `publish_to_play` | `actionlint` exit 0; **never executed** |
| `mobile/tool/verify_release_signing.sh` (new) | local `apksigner`/`jarsigner` verification with a hard failure on `CN=Android Debug` | shell review only, not run (no signed artifact) |
| `docs/evidence/ANDROID_UPLOAD_KEYSTORE_RUNBOOK.md` (new) | owner commands for `keytool -genkeypair`, base64 secret upload, Play App Signing enrolment, backup/reset, local build, verification | documentation |

Neither iOS workflow invents credentials: both stop with an `::error::` naming
the missing secret, and the simulator workflow only *reports* that no
`DEVELOPMENT_TEAM` is configured.

---

## 2. Implemented but not fully verified

| Item | What was verified | What was not |
| --- | --- | --- |
| Client auth on a device | 47 unit/widget tests, analyzer clean, full suite 133, **plus a device test** that submits a wrong password and receives the real backend 401 (error shown, still on the form) | A successful sign-in from the emulator: it needs live OTP delivery, which is blocked (§3). |
| Location on a device | 21 unit/widget tests (permission denied, services off, approximate, precise, timeout, network) | Real OS permission prompts and real GPS on Android/iOS hardware; the map widget's tiles are not fetched in tests (pre-existing `ClientException` noise). |
| Android signed release | Workflow + script + runbook, `actionlint` clean | A signed AAB/APK and the `apksigner` gate itself — the owner keystore does not exist. |
| iOS CI | Workflow syntax and release-path static review | Any execution: the repository has no remote and this workspace may not push. |
| Dashboard | lint (0 errors), build (exit 0, 10 routes), Playwright 27/27 | Nothing material; the suite depends on external paths (§4 D-OPS-02). |
| Payment provider | 24 fake-transport tests | Sandbox credentials/merchant profile, so no hosted page was created; no live charge was ever possible. |

---

## 3. Blocked by owner action or external requirements

| Blocker | Exact owner action | Why it cannot be done here |
| --- | --- | --- |
| Signed Android AAB/APK | Create the upload keystore with the runbook §1, back it up, add `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` as repository secrets, set variable `SOFRA_API_BASE_URL=https://…`, run **Android signed release** | Generating a key is explicitly forbidden, and a Play Console account (US$25 one-time) plus Play App Signing enrolment are account-level actions. |
| Signed iOS IPA / TestFlight | Apple Developer Program (US$99/year), distribution certificate `.p12` + App Store profile, then secrets `BUILD_CERTIFICATE_BASE64`, `P12_PASSWORD`, `PROVISIONING_PROFILE_BASE64`, `APPLE_TEAM_ID`; run **iOS signed IPA** | No Apple account, no macOS host, no certificate material. |
| First real CI execution | Add a remote and push `integration/phase-closure`; then run both workflows from the Actions tab | Branch/remote/push operations are prohibited in this workspace. |
| Real Android/iOS devices | Either attach a physical device (`flutter test integration_test -d <id>`) or create a BrowserStack account and set `BROWSERSTACK_USERNAME` / `BROWSERSTACK_ACCESS_KEY` (free trial: 100 App Automate minutes; paid Device Cloud from US$199/month billed annually for 1 parallel test, per BrowserStack's pricing page on 2026-11-16) | No device is attached (only `emulator-5554`), and no account or payment approval exists for a device cloud. Steps: `docs/evidence/DEVICE_TESTING_BROWSERSTACK_RUNBOOK.md`. |
| Live OTP delivery | Meta WhatsApp Business verification + approved authentication template, or Twilio/Vendel credentials; then `AUTH_WHATSAPP_*` / `AUTH_TWILIO_*` in the deployment secret store | Requires business verification, sender approval and provider accounts; sending live messages without authorization is forbidden. |
| Live payment | PayTabs Jordan merchant onboarding/KYC (trade licence, bank account), `PAYTABS_PROFILE_ID`, `PAYTABS_SERVER_KEY`, `PAYMENTS_CALLBACK_URL`, `PAYMENTS_RETURN_URL` | Merchant approval and MDR are commercial decisions; no live charge may be initiated. |
| Canonical app identifier | Choose one id for `com.sofra.sofra_client` (Android) vs `com.sofra.sofraClient` (iOS) and approve the change | Product/account decision (defect D-AND-16). |

---

## 4. Not implemented (out of this mission)

* Checkout / order submission from the client, courier assignment, delivery
  tracking, push notifications — unchanged; still listed as blockers in
  `SOFRA_INTEGRATION_CLOSURE_20261116.md` §16.
* Dashboard order-management UI.
* No new dependencies were added for this pass (the PayTabs client uses the
  standard library transport already used by the OTP providers).

---

## 5. Known defects and risks

| ID | Severity | Summary | State |
| --- | --- | --- | --- |
| D-BE-01 | P2 | DB-backed backend tests assert `current_database() = 'sofra_test'`, so a disposable clone (`sofra_test_ws*`) fails 29 tests + 7 errors on that single assertion. The suite therefore still runs against the shared `sofra_test` fixture DB; only the migration check uses a disposable database. | open (test-isolation debt) |
| D-OPS-02 | P3 | `playwright.config.ts` hard-codes `C:\dev\SOFRA-admin-dashboard\backend` and `C:/dev/SOFRA/.venv`, coupling this worktree's gate to another checkout. | open |
| D-AND-16 | P3 | Android `applicationId` `com.sofra.sofra_client` ≠ iOS bundle `com.sofra.sofraClient`; the map `TileLayer`'s `userAgentPackageName` uses the iOS spelling (`location_screen.dart:180`), so the OSM user agent does not match the Android package. | open |
| D-AND-01 | P3 | `flutter_tts` applies the Kotlin Gradle Plugin; Flutter warns that future versions will reject it. Build works on 3.47.9; no blind upgrade was made. | blocked upstream |
| D-AND-02 | P2 | Release builds fall back to the debug keystore when `key.properties` is absent. CI now rejects a debug-signed artifact, but the owner keystore is still missing. | mitigated, owner-blocked |
| RISK-01 | P3 | gitleaks (1.85 GB, `--no-git`) reports 36 findings, all inside generated output (`.next/`, `.dart_tool/`, `.dart_tool/flutter_build/*/app.dill`), the vendored `.tools/gitleaks/README.md`, and test fixtures (`backend/tests/test_mfa_crypto.py`, `mobile/test/auth_api_test.dart`). No live credential was found; the scan should be scoped to sources (or generated dirs ignored) before it is used as a gate. | documented |
| RISK-02 | P3 | PayTabs has no idempotency key; `cart_id` is the order id, so a duplicated create is traceable but not impossible. Reconciliation must use `payment/query`. Covered in the module docstring. | accepted/documentation |
| RISK-03 | P3 | The WhatsApp provider falls back to free-form text when no template is configured; Meta rejects that outside the 24-hour window. The provider logs a warning at startup; a template is required before enabling. | documented |

No critical or high severity defect is open in this scope.

### 5.1 Independent final audit (2026-11-17)

The rows above remain as written; this section records their current status and
the new findings. Full evidence:
`docs/evidence/SOFRA_INDEPENDENT_FINAL_AUDIT_REPORT.md`.

| ID | Sev | Summary | Current state |
| --- | --- | --- | --- |
| D-BE-01 | P2 | DB tests assert `current_database() = 'sofra_test'` | open (unchanged) |
| D-OPS-02 | P3 | Playwright config hard-coded another checkout's backend/venv | **fixed** — repo-relative defaults with env overrides |
| D-AND-16 | P3 | Android/iOS app-id mismatch; map user agent | open — owner decision |
| D-AND-02 | P2 | Release fell back to the debug keystore | **fixed** — `verifyReleaseSigning` fails release packaging without `key.properties`; debug builds unaffected; opt-in `-PallowDebugReleaseSigning=true` / `SOFRA_ALLOW_DEBUG_RELEASE_SIGNING=true` verified |
| RISK-01 | P3 | 36 gitleaks findings in a directory-wide scan | **resolved for the gate** — all 36 classified (generated `.next/`, vendored docs/venv, `.dill` false positives, two test fixtures); tracked-snapshot scan 0 findings |
| RISK-02 | P3 | PayTabs has no idempotency key | unchanged — reconcile by `tran_ref`/`cart_id`; query now validates both |
| RISK-03 | P3 | WhatsApp free-form fallback needs a template | unchanged |
| D-BE-02 | P2 | PayTabs: undocumented request field, `X`→pending, non-finite crash, no amount/currency, mismatched reference accepted | **fixed** — 29 provider tests |
| D-BE-03 | P2 | PayTabs not wired to any order/payment route | open — needs a sandbox-verifiable payment flow |
| D-OPS-03 | P2 | Playwright env missing `AUTH_MFA_ENCRYPTION_KEY` (503) and `psycopg` driver | **fixed** — 27/27 e2e on a fresh DB |
| D-OPS-04 | P3 | Import-protection e2e wrong relative paths | **fixed** |
| D-OPS-05 | P3 | Playwright report trace JS broke `npm run lint` after an e2e run | **fixed** — `e2e/artifacts/**` ignored and removed |
| D-AND-17/18/19 | P2 | Missing manual map pin; locale never restored; expired token in sign-out-everywhere | **fixed** with regression tests |
| D-AND-21 | P2 | OSM community tiles could ship in release | **fixed** — licensed provider required, graceful fallback |
| D-AND-22/23/24/25 | P3 | Error-state mapping, crash dump, lint warning, iOS workflow hygiene | **fixed** (iOS static only) |

Verification totals after the fixes: backend **834 passed / 4 skipped**; Flutter
**141 passed**, analyzer clean; emulator integration **3 passed**; dashboard lint
0/0, typecheck and build exit 0, Playwright **27/27** on a freshly seeded
disposable database; migration round trip exit 0; gitleaks **0 findings**.

No critical or high severity defect is open.

---

## 6. Verification evidence

### 6.1 Commands, exit codes and counts

| Check | Command (cwd) | Result | Log |
| --- | --- | --- | --- |
| Flutter analyzer | `flutter analyze` (`mobile`) | **exit 0** — “No issues found!” | `docs/evidence/flutter-analyze-ws-20261116.log` |
| Flutter tests | `flutter test` (`mobile`) | **exit 0 — 133 passed** | `docs/evidence/flutter-test-ws-20261116.log` |
| Android device integration | `flutter test integration_test -d emulator-5554` (`mobile`) | **exit 0 — 2 passed** (real catalogue journey + restart-proof draft) | `docs/evidence/flutter-integration-ws-20261116.log` |
| Android device auth wiring | `flutter test integration_test/auth_login_test.dart -d emulator-5554` (`mobile`) | **exit 0 — 1 passed** (real 401 from `10.0.2.2:8000`, localised error, no navigation) | `docs/evidence/flutter-auth-device-ws-20261116.log` |
| Backend targeted (PayTabs + existing payment) | `uv run --offline pytest -q tests/test_paytabs_provider.py tests/test_payment_provider.py` | **25 passed** | this report |
| Backend full suite | `TEST_DATABASE_URL=…/sofra_test uv run --offline python -m pytest -q` (`backend`) | **exit 0 — 829 passed, 4 skipped** (91.07 s) | `docs/evidence/backend-suite-ws-20261116.log` |
| Migration on disposable DB | `DATABASE_URL=…/sofra_test_ws1 SOFRA_MIGRATION_DATABASE=sofra_test_ws1 uv run --offline alembic upgrade head` then `alembic current` | **exit 0** — head `d20261117merge (mergepoint)` | `docs/evidence/alembic-disposable-ws-20261116.log` |
| Dashboard lint | `npm run lint` (root) | **exit 0** — 0 errors, 1 pre-existing warning (`e2e/load/catalog-load.js`) | `docs/evidence/dashboard-lint-ws-20261116.log` |
| Dashboard build | `npm run build` (root) | **exit 0** — TypeScript clean, 10 routes generated | `docs/evidence/dashboard-build-ws-20261116.log` |
| Dashboard e2e | `npm run test:e2e` (root) | **exit 0 — 27 passed** (2.9 m) | `docs/evidence/dashboard-e2e-ws-20261116.log` |
| Backend lint | `uv run --offline ruff check app/services/payments.py app/services/otp_providers.py tests/test_paytabs_provider.py` | **All checks passed** | this report |
| npm advisories | `npm audit --omit=dev` | **0 vulnerabilities** | this report |
| Dependency CVEs | `trivy fs --scanners vuln` (skipping `node_modules`, `.next`, `.dart_tool`, `.venv`, `build`, `.tools`) | **exit 0 — 0 vulnerabilities** in `backend/uv.lock`, `mobile/pubspec.lock`, `package-lock.json` | `docs/evidence/security-trivy-ws-20261116.log` |
| Secret scan | `gitleaks detect --no-git --source . --redact` | 36 findings, all generated/vendored/test-fixture paths (RISK-01) | `docs/evidence/gitleaks-report-ws-20261116.json` |
| Workflow syntax | `actionlint -oneline .github/workflows/*.yml` | **exit 0**, all four workflows | `docs/evidence/actionlint-ws-20261116.log` |

API contract checks are covered by the backend suite (OpenAPI/auth/order
contract tests all pass); no external API key was used.

### 6.2 CI runs

There are **no CI run URLs to cite**: the worktree has no git remote
(`git remote -v` is empty) and pushing is prohibited. Both iOS workflows and the
Android release workflow were validated locally with `actionlint 1.7.7`
(exit 0) and have never executed on GitHub Actions. Do not describe them as
passing CI.

### 6.3 Device evidence

`emulator-5554` (Medium_Phone_API_37.0) against the local backend on
`http://10.0.2.2:8000` (test-catalogue mode, existing process already serving
`GET /branches` and `GET /catalog/search`):
journey searches the catalogue, adds a line, changes quantity up/down, closes and
reopens the sheet, and the second test proves the draft survives a restart. A
third run (`integration_test/auth_login_test.dart`) posts a wrong password to the
live `/auth/login` and asserts the 401 surfaces as a localised error without
leaving the form, confirming the client auth wiring on the device.
Screenshots from earlier passes remain valid for the same build path:
`docs/evidence/android-integration-01…14*.png`,
`docs/evidence/android-integration-journey-20261116.md`.

---

## 7. Files added or changed in this pass

Added:

* `.github/workflows/android-release.yml`
* `.github/workflows/ios-release.yml`
* `mobile/tool/verify_release_signing.sh`
* `mobile/integration_test/auth_login_test.dart`
* `backend/tests/test_paytabs_provider.py`
* `docs/evidence/ANDROID_UPLOAD_KEYSTORE_RUNBOOK.md`
* `docs/evidence/DEVICE_TESTING_BROWSERSTACK_RUNBOOK.md`
* `docs/evidence/SOFRA_REMAINING_WORKSTREAMS_IMPLEMENTATION_REPORT.md` (this file)
* `docs/evidence/*-ws-20261116.log`, `gitleaks-report-ws-20261116.json`

Changed:

* `backend/app/services/payments.py` — PayTabs provider, environment wiring,
  amount/currency rules; default still fails closed
* `backend/app/services/otp_providers.py` — `stdlib_post` public alias only
* `.github/workflows/ios-simulator.yml` — signing preflight + release
  `--no-codesign` build
* `docs/evidence/SOFRA_INTEGRATION_CLOSURE_20261116.md` — defect register
  (§15.1 statuses, new §15.3), iOS table, blocker table
* `SOFRA_ANDROID_READINESS_REPORT.md` §14, `SOFRA_RELEASE_READINESS_REPORT.md` §7

The client authentication, location, localisation and test additions from the
earlier part of this mission are described in §1.1/§1.2 and were not modified
again after their final verification run.

---

## 8. Exact next actions

1. **Owner: Android signing.** Follow
   `docs/evidence/ANDROID_UPLOAD_KEYSTORE_RUNBOOK.md` §1–§3 (create + back up the
   keystore, enrol in Play App Signing, add the four secrets and
   `SOFRA_API_BASE_URL`). Then run **Android signed release** with
   `publish_to_play = false`, verify the printed certificate SHA-256 against the
   Play Console upload certificate, and attach the run URL here.
2. **Owner: Apple.** Enrol in the Apple Developer Program, create an App Store
   distribution certificate and profile for `com.sofra.sofraClient`, add the four
   `ios-release.yml` secrets, run the workflow, and confirm `codesign --verify`
   and the bundle id in the artifact log.
3. **Owner: enable CI.** Add a remote, push the branch, let `ios-simulator.yml`
   run once (watch SwiftPM vs CocoaPods with `flutter_tts`, `geolocator`,
   `shared_preferences`), and link the run.
4. **Owner: devices.** Choose a physical Android device on the host or a
   BrowserStack trial (`docs/evidence/DEVICE_TESTING_BROWSERSTACK_RUNBOOK.md`),
   then run the two integration tests on at least one real Android and one real
   iOS device.
5. **Owner: OTP.** Complete Meta business verification and template approval (or
   provision Twilio), set `AUTH_WHATSAPP_*`/`AUTH_TWILIO_*`, and run one
   authorized end-to-end registration on the emulator so the signed-in
   auth/location path is verified on a device for the first time.
6. **Owner: payments.** Complete PayTabs Jordan onboarding, set
   `PAYMENTS_PROVIDER=paytabs` plus `PAYTABS_*`/`PAYMENTS_CALLBACK_URL`/
   `PAYMENTS_RETURN_URL`, create one sandbox hosted page, and confirm the
   server-side `payment/query` mapping before any live charge is considered.
7. **Engineering: fix D-BE-01** so the suite can run on a disposable clone
   (replace the hard-coded database-name assertion with the existing
   `is_allowed_migration_database`-style check), then make isolated test DBs the
   default.
8. **Engineering: decide D-AND-16** (one canonical app id) and update the
   geolocator `userAgentPackageName` accordingly.
9. **Engineering: scope gitleaks** to sources (ignore `.next`, `.dart_tool`,
   `build`, `.venv`) so its signal stays actionable, and re-run after each
   release build.

---

## 9. Phase verdict

| Workstream | Verdict |
| --- | --- |
| 1. iOS CI | **Implemented, not executed** — workflows complete and lint-clean; execution blocked by the absent remote and signing credentials. |
| 2. Physical-device testing | **Emulator verified only**; platform selected (BrowserStack) with cost/account documented; real-device execution blocked. |
| 3. Backend authentication | **Implemented and verified** by unit/widget tests plus a device-level rejected-login round trip; a successful signed-in device run awaits OTP credentials. |
| 4. Map and location | **Implemented and verified** in widget tests; hardware permission/GPS verification pending. |
| 5. Android production signing | **Prepared, owner-blocked** — no keystore, no signed artifact, no `apksigner` run. |
| 6. Live OTP and payment | **Adapters complete and tested; inactive by design.** PayTabs sandbox provider implemented; WhatsApp/SMS providers reused. No live message or charge. |

The phase **remains OPEN** until items 1, 2, 5 and the live halves of 6 have
owner-supplied credentials/devices and produce real evidence.
