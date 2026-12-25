# SOFRA — Independent Final Audit Report

Date: 2026-11-17 (audit pass), workspace `C:\dev\SOFRA\.worktrees\integration`,
branch `integration/phase-closure`, HEAD `4e50e74d506e13257df8ee47e1987b70f3c341db`.

**Phase status: OPEN.** The automated gates are green after this pass, but the
customer journey is still incomplete (no cart, checkout, order placement or
payment route in the mobile app), no signed Android/iOS artifact exists, no
physical device or device cloud has run the app, and no live OTP or PayTabs
sandbox transaction has been executed. Section 12 states the decision.

---

## 0. Scope and method

Every claim in
`docs/evidence/SOFRA_REMAINING_WORKSTREAMS_IMPLEMENTATION_REPORT.md` was
re-checked against source and by re-running the commands in this environment.
Where the report and reality differed, reality is recorded here. All work was
confined to the integration worktree; no Git write operation of any kind was
performed (nothing staged, committed, pushed, merged, reset, rebased, stashed
or checked out).

Out of scope and not attempted: the AI assistant phase, live OTP delivery,
live or sandbox payment charges, key generation, paid services.

---

## 1. Baseline

| Item | Value |
| --- | --- |
| Worktree | `C:\dev\SOFRA\.worktrees\integration` |
| Branch | `integration/phase-closure` |
| HEAD | `4e50e74d506e13257df8ee47e1987b70f3c341db` |
| Remote | none configured |
| Staged changes at start | none (`git diff --cached` empty) |
| Modified tracked files at start | 18 (`.gitignore`, six root reports, `backend/app/main.py`, `otp_providers.py`, `payments.py`, `test_security_headers.py`, five `egg-info` files, `e2e/import-protection.spec.ts`, `eslint.config.mjs`, `package-lock.json`, `playwright.config.ts`) |
| Untracked at start | `.github/`, `.gitleaksignore`, `docs/evidence/`, `mobile/`, `e2e/load/`, `e2e/mobile/`, two readiness reports, `backend/tests/test_db_failure_handling.py`, `backend/tests/test_paytabs_provider.py` |
| Protected master | `C:/dev/SOFRA`, branch `master`, HEAD `2c893c071228bc9effe8c988757d7cab1f0e11d3` — unchanged before and after; pre-existing dirty tree left untouched |
| Other worktrees | sms-otp `98bba95`, dashboard `1617fe5`, restaurant-data `9feb3df` — unchanged |

Toolchain actually used: Flutter 3.47.9, Dart from that SDK, Node v26.13.0,
npm 11.20.0, Python 3.14.7 (backend `.venv`), PostgreSQL 16 in
`backend-db-1`, gitleaks 8.30.1, actionlint 1.7.7, Android emulator
`emulator-5554`, local pre-existing backend on `127.0.0.1:8000`.

**Discrepancy found at baseline:** the previous report claimed the Playwright
gate was executable because it reused `C:\dev\SOFRA-admin-dashboard\backend`
and `C:/dev/SOFRA/.venv`. Re-running it with the repository's own backend
revealed two configuration defects (missing `AUTH_MFA_ENCRYPTION_KEY`, and a
`pg8000` driver that `uv.lock` does not install). Both are fixed in §8
(D-OPS-02 / D-OPS-03) and the suite now passes without external paths.

---

## 2. Files inspected

Backend: `app/services/payments.py`, `app/services/otp_providers.py`,
`app/api/routes/auth.py`, `app/api/deps.py`, `app/core/auth_settings.py`,
`app/db/migration_target.py`, `app/main.py`, `tests/test_paytabs_provider.py`,
`tests/test_mfa_crypto.py`, `tests/test_db_failure_handling.py`,
`scripts/seed_e2e_environment.py`, `scripts/import_restaurant_data.py`,
`migrations/`.

Mobile: `lib/app.dart`, all of `lib/features/auth/data/*`,
`features/auth/presentation/*`, `features/location/data/*`,
`features/location/presentation/location_screen.dart`,
`features/profile/presentation/profile_screen.dart`, `core/locale`, `l10n/*`,
`android/app/build.gradle.kts`, `AndroidManifest.xml` (main + debug),
`ios/Runner/Info.plist`, `project.pbxproj`, `test/*`, `integration_test/*`.

Dashboard/CI: `playwright.config.ts`, `e2e/*.spec.ts`, `e2e/helpers.ts`,
`e2e/load/catalog-load.js`, `eslint.config.mjs`, `package.json`,
`.github/workflows/{android-release,ios-release,ios-simulator}.yml`,
`.gitleaksignore`, `docs/evidence/*`.

---

## 3. Files modified in this audit

| File | Change |
| --- | --- |
| `backend/app/services/payments.py` | Removed undocumented `cart_idempotency_key`; `X` → `expired`, unknown code → `unknown`; reject non-finite amounts; query result now carries `amount`/`currency`; reject a query whose `tran_ref` differs from the requested one |
| `backend/tests/test_paytabs_provider.py` | +5 regression tests (expired, unknown, amount reconciliation, reference mismatch, NaN/Infinity) → 29 tests |
| `mobile/lib/features/location/presentation/location_screen.dart` | Manual pin on map tap + proximity search, shared submit/error mapping, loading and empty branch states, tile-config fallback panel |
| `mobile/lib/features/location/data/tile_config.dart` | Release builds refuse OSM community tiles without a licensed provider |
| `mobile/lib/features/auth/data/auth_session.dart` | `signOutEverywhere` refreshes an expired access token before revoking |
| `mobile/lib/app.dart` | Locale controller and draft store created once (not per build); saved locale restored from SharedPreferences |
| `mobile/lib/l10n/app_{ar,en}.arb` + generated `app_localizations*.dart` | `tapMapToChoose`, `noBranchesOnMap`, `tilesUnconfigured` |
| `mobile/test/{location_screen,auth_session,tile_config}_test.dart`, new `locale_restore_test.dart` | 8 new/extended regression tests |
| `mobile/android/app/build.gradle.kts` | Task-level `verifyReleaseSigning`: release packaging fails without `key.properties` unless explicitly allowed; debug builds unaffected |
| `mobile/android/hs_err_pid6140.log` | Deleted (JVM crash dump left in the source tree) |
| `.github/workflows/ios-release.yml` | `flutter analyze` step; removed `-allowProvisioningUpdates` from manual-signing archive/export; `always()` keychain/profile cleanup |
| `playwright.config.ts` | Repo-relative backend/Python defaults, platform-correct venv path, `psycopg` driver, added `AUTH_MFA_ENCRYPTION_KEY` |
| `e2e/import-protection.spec.ts` | Repo-relative backend/Python/source defaults instead of `C:/dev/...` |
| `e2e/load/catalog-load.js` | Named k6 default export (clears the only lint warning) |
| `eslint.config.mjs` | Ignore Playwright's generated `e2e/artifacts/**` report bundle, which otherwise fails the lint gate after any e2e run |
| `e2e/artifacts/` | Removed generated Playwright report/trace output (gitignored) |
| `.gitleaksignore` | Two narrowly scoped directory-scan fingerprints for the two test fixtures |
| `docs/evidence/gitleaks-final-audit-20261117.{json,log}` | New scan evidence |
| This report, `SOFRA_INTEGRATION_CLOSURE_20261116.md` §15.4, `SOFRA_REMAINING_WORKSTREAMS_IMPLEMENTATION_REPORT.md` §5.1 | Evidence-backed status updates; historical rows preserved |

No dependency was added or upgraded; no secret was created, read, printed or
modified.

---

## 4. Gitleaks: all 36 original findings accounted for

Original evidence: `docs/evidence/gitleaks-report-ws-20261116.json` (36
findings, directory scan of a 1.85 GB tree, values redacted).

| # | File (tail) | Rule | Classification |
| --- | --- | --- | --- |
| 1 | `.next/dev/cache/.rscinfo` | generic-api-key | Generated Next.js dev-cache key; gitignored build output, not committed |
| 2–3 | `.next/cache/.previewinfo` | generic-api-key | Generated preview signing/encryption keys; gitignored |
| 4 | `.next/cache/.rscinfo` | generic-api-key | Generated build cache; gitignored |
| 5 | `.next/dev/server/server-reference-manifest.json` | generic-api-key | Generated encryption key reference; gitignored |
| 6–7 | `.next/dev/server/preview-props.json` | generic-api-key | Generated preview keys; gitignored |
| 8–9 | `.next/prerender-manifest.json` | generic-api-key | Generated preview keys; gitignored |
| 10 | `.next/dev/static/chunks/_0ilow6ckwznt9._.js` | generic-api-key | Generated chunk hash, not a secret; gitignored |
| 11–12 | `.next/server/preview-props.json` | generic-api-key | Generated preview keys; gitignored |
| 13 | `.next/server/server-reference-manifest.json` | generic-api-key | Generated encryption key; gitignored |
| 14 | `.tools/gitleaks/README.md:47` | sidekiq-secret | Documentation example (`SIDEKIQ_SECRET` demo); vendored tool README, gitignored |
| 15 | `.tools/gitleaks/README.md:574` | generic-api-key | Documentation example; vendored, gitignored |
| 16–17 | `backend/.venv/.../cryptography/.../hpke.pyi` | generic-api-key | Type-stub parameter named `private_key:`; vendored package, gitignored |
| 18 | `backend/.venv/.../sqlalchemy/orm/mapped_collection.py` | generic-api-key | SQLAlchemy `keyfunc` argument; vendored, gitignored |
| 19 | `backend/.venv/.../sqlalchemy/orm/unitofwork.py` | generic-api-key | SQLAlchemy `key` argument; vendored, gitignored |
| 20 | `backend/tests/test_mfa_crypto.py:19` | generic-api-key | RFC 6238 Appendix B public test vector; harmless fixture, narrowly ignored |
| 21, 23–36 | `mobile/.dart_tool/.../app.dill`, `mobile/build/test_cache/...` | twilio-api-key | Compiled Dart binary: Google Fonts family name `Playwrite SK` plus a 32-hex content hash; build artifact, not a credential |
| 22 | `mobile/test/auth_api_test.dart:56` | generic-api-key | Invented session UUID in a test fixture; narrowly ignored |

No real credential was found, committed or exposed. The two fixture entries are
the only allowlist additions; they are file+rule+line fingerprints, not
directory-wide suppressions.

**Final scan (tracked + untracked non-ignored files only):** 601 files,
13.75 MB (including `docs/evidence` images and generated l10n), with generated
output and virtualenvs excluded.

```
gitleaks dir . --redact --report-format json --report-path report.json
→ INF scanned ~14417920 bytes (13.75 MB)
→ INF no leaks found
```

Evidence: `docs/evidence/gitleaks-final-audit-20261117.json` (`[]`) and
`docs/evidence/gitleaks-final-audit-20261117.log`. Exit code 0.

---

## 5. Workstream A — Flutter authentication and session

Verified by source review plus 141 unit/widget tests (analyzer clean):

| Requirement | Status |
| --- | --- |
| Login parsing incl. MFA challenge | Implemented; contract matches `TokenResponse | MfaChallengeResponse`; tests cover both |
| Secure token storage | Refresh token + session id only in secure storage; access token memory-only |
| Access expiry and refresh | 120 s token, proactive refresh, single-flight (concurrent callers share one refresh) |
| Rotation and reuse | Rotated refresh token persisted; 401 refresh clears local state; tests |
| Logout | `signOut` posts the refresh token even after access expiry; local clear on network failure |
| Logout everywhere | **Fixed**: refresh first, then `/auth/logout-all` with the new access token (regression test) |
| Network failures/timeouts | Mapped to localized messages; no raw backend detail shown |
| Token leakage | No logging in auth code; error text is a fixed mapping; no token in exceptions |

Known gaps (not defects introduced here): no client-side forgot/reset-password
screens although the backend exposes them; a successful mobile login cannot be
device-verified without live OTP delivery.

---

## 6. Workstream B — Location and maps

| Requirement | Status |
| --- | --- |
| Permission handling | granted / denied / deniedForever / serviceDisabled mapped to distinct messages |
| Manual pin | **Fixed**: tapping the map moves the pin and immediately queries proximity; hint shown until a pin exists |
| Lat/long correctness | Tap coordinates submitted unchanged; repository contract (`lat`, `long`, `radius_m`, `browse=true`) matches `/catalog/search` |
| Branch discovery | `GET /branches` markers; proximity results deduped by branch and sorted by distance |
| Loading/empty/error | Added branch-loading spinner and explicit empty state; server/unauthorized/malformed now map to “location unavailable” instead of “network error” |
| Attribution | Always-visible `SimpleAttributionWidget`; configured provider requires its attribution |
| OSM policy | **Fixed**: release builds without `SOFRA_TILE_URL` fail closed instead of embedding `tile.openstreetmap.org`; debug keeps OSM for development |

Not verified: real OS permission dialogs and real GPS on hardware, and live
tile fetching through a licensed provider (no provider key). Widget tests
produce expected `ClientException` tile noise.

---

## 7. Workstream C — Backend and PayTabs

Provider status: **implemented and unit-tested; not wired to any order/payment
route**, so no end-to-end payment flow exists. Sandbox execution is blocked
(no merchant credentials), and no live charge was attempted.

| Requirement | Status |
| --- | --- |
| JOD precision | 3 decimals enforced; amount formatted with 3 decimals; NaN/±Infinity now rejected instead of crashing |
| Currency/amount validation | JOD only for this market; positive finite amount; ISO exponent table |
| Hosted request | `POST /payment/request` with profile, sale/ecom, cart id = order id |
| HTTPS URLs | Callback/return must be absolute `https://` with host, no userinfo, no fragment |
| Auth | Server key sent only in the `authorization` header; never logged |
| Status reconciliation | Query endpoint authoritative; status map A/H/P/V/E/D/**X(expired)** and unknown code → `unknown` |
| Duplicate callbacks | Provider has no idempotency key; reconciliation by `tran_ref`/`cart_id`; query result now carries amount/currency and rejects a mismatched `tran_ref` |
| Retries/timeouts | Bounded attempts on configured statuses and transport errors; no retry on validation errors |
| Client-supplied status | Never trusted: only `get_intent(tran_ref)` is authoritative |
| Sensitive logging | Only path, HTTP status and exception type are logged |
| Undocumented request field | **Fixed**: `cart_idempotency_key` removed; `idempotency_key` remains on the request type for the future route that must persist it |

Tests: `uv run --offline python -m pytest -q tests/test_paytabs_provider.py`
→ **29 passed**.

---

## 8. Workstreams D/E/F — release, integrity, journey

### 8.1 Android

- Release packaging now **fails closed**:
  `flutter build apk --release` → exit 1,
  `Execution failed for task ':app:verifyReleaseSigning'`, message tells the
  owner to create `android/key.properties`.
- Explicit local escape hatch verified:
  `SOFRA_ALLOW_DEBUG_RELEASE_SIGNING=true flutter build apk --release` → exit 0,
  `app-release.apk` 53.2 MB, warning that it is debug-signed.
- Debug builds and integration tests are unaffected (verified by the device run
  below); an earlier configuration-time version of the guard broke them and was
  replaced.
- CI still verifies `apksigner`/`jarsigner` and rejects the debug signer;
  owner keystore and Play account remain missing, so no store-ready artifact.
- Manifest review: `INTERNET`, `RECORD_AUDIO` (speech input in chat) and
  coarse/fine location are declared and each is used by a shipped screen;
  `usesCleartextTraffic="false"` in the main manifest, overridden to `true`
  only in `debug/` for `http://10.0.2.2:8000`. No signing material or secret is
  read from source; the keystore path/passwords come from the untracked
  `key.properties`. Bundle-id mismatch remains D-AND-16.

### 8.2 iOS

Static review only; nothing was executed (no macOS, no Apple account):

- `flutter analyze` added before tests.
- Manual signing no longer passes `-allowProvisioningUpdates` (which can contact
  Apple and mutate profiles); the installed profile and explicit identity are
  used, matching `signingStyle: manual`.
- Signing keychain, provisioning profile and temporary plists are removed in an
  `if: always()` step.
- actionlint 1.7.7 exit 0; all three workflows parse as YAML.

### 8.3 Backend, dashboard, database

| Check | Command | Result |
| --- | --- | --- |
| Backend full suite | `TEST_DATABASE_URL=…/sofra_test uv run --offline python -m pytest -q` | **834 passed, 4 skipped, 1 warning, 85.40 s, exit 0** |
| Skipped tests | same with `-rs` | 4 × `test_ollama_assistant_integration.py`: `Set SOFRA_OLLAMA_MODEL…` (AI phase, out of scope) |
| Warning | same | Third-party `StarletteDeprecationWarning`: FastAPI's TestClient suggests `httpx2`; no project code change appropriate |
| Migration round trip | fresh `sofra_test_audit_20261117b`: `alembic upgrade head` → `downgrade base` → `upgrade head` | exit 0 / 0 / 0; 36 public tables; `alembic current` = `d20261117merge (head) (mergepoint)` |
| Dashboard lint | `npm run lint` | exit 0, 0 errors, 0 warnings (k6 warning removed) |
| Dashboard typecheck | `npx tsc --noEmit` | exit 0 |
| Dashboard build | `npm run build` | exit 0, 10 routes |
| Dashboard e2e | `npx playwright test` on a **freshly created, migrated and seeded** disposable DB (`sofra_test_sofra_e2e_audit`) | **27 passed (1.6 m)** |
| Device integration | `flutter test integration_test -d emulator-5554` | **3 passed (4:48), exit 0** |
| Flutter analyzer | `flutter analyze` | No issues found |
| Flutter tests | `flutter test` | **141 passed** |
| Workflow lint | `actionlint .github/workflows/*.yml` | exit 0 (all three) |

Important honesty note: the first e2e run against the shared, long-lived
`sofra_e2e` database passed 26/27 — the import-protection test could not find a
menu item still marked “Imported” because earlier runs had already edited items.
The same test passed on a freshly seeded disposable database, and the whole
suite then passed 27/27 there. That is test-data accumulation, not a product
failure, but a CI gate must seed a fresh database per run.

Logs kept with this report: `backend-suite-final-audit-20261117.log`,
`flutter-analyze-final-audit-20261117.log`,
`flutter-test-final-audit-20261117.log`,
`flutter-device-integration-20261117.log`,
`alembic-roundtrip-final-audit-20261117.log`,
`android-signing-final-audit-20261117.log`,
`dashboard-final-audit-20261117.log`,
`playwright-e2e-fresh-db-20261117.log`,
`actionlint-final-audit-20261117.log`,
`gitleaks-final-audit-20261117.{log,json}`.

Security boundaries re-verified by those suites: authorization/store isolation,
immutable historical order prices, order state transitions, append-only audit,
JWT/refresh semantics, security headers, DB-outage handling.

---

## 9. End-to-end customer journey matrix

| # | Step | Status |
| --- | --- | --- |
| 1 | App launch | Implemented, verified on emulator (`app_journey_test`) |
| 2 | Registration | Client implemented and unit-tested; **not verified end-to-end** (live OTP blocked) |
| 3 | Login | Implemented; wrong-password 401 verified against the real backend on the emulator; successful sign-in not device-verified (needs OTP) |
| 4 | Session persistence / refresh | Implemented and unit-tested; not device-verified |
| 5 | Location permission + manual pin | Permission states implemented/tested; manual pin added and widget-tested; OS prompts/GPS not hardware-verified |
| 6 | Nearby branches | Implemented; proximity contract verified in tests; not device-verified against the live API |
| 7 | Menu/item browsing | Implemented through chat/search; verified on emulator against the real catalogue |
| 8 | Cart and delivery fees | **Not implemented** (local draft only; no priced cart) |
| 9 | Order creation/confirmation | **Not implemented in the app**; backend order routes exist but are unused by mobile |
| 10 | Dashboard receives/manages orders | **Not implemented** (no orders page) |
| 11 | Status transitions | Backend implemented/tested; no customer or dashboard UI |
| 12 | Courier assignment/tracking | **Not implemented** |
| 13 | Payment sandbox flow | **Not implemented end-to-end**; provider only, no route/UI, sandbox blocked |
| 14 | Logout / re-login | Logout implemented and unit-tested; dashboard sign-out verified in e2e; mobile re-login not device-verified |

The phase cannot be called complete while rows 8–13 remain unimplemented: they
are the core ordering journey, not polish.

---

## 10. Defects found in this audit

| ID | Sev | Finding | Status |
| --- | --- | --- | --- |
| D-BE-02 | P2 | PayTabs sent undocumented `cart_idempotency_key`, mapped `X` to `pending`, crashed on NaN/Infinity, returned no amount/currency for reconciliation, and accepted a mismatched `tran_ref` | **fixed**, 5 regression tests |
| D-BE-03 | P2 | PayTabs provider is not connected to any order/payment route; no reconciliation or callback endpoint exists | open — needs a designed, sandbox-verifiable payment flow; deliberately not half-built |
| D-AND-17 | P2 | No manual map-pin selection: a customer who denies location could not choose a delivery point | **fixed**, widget test |
| D-AND-18 | P2 | Saved locale was never restored and the controller was rebuilt per frame (language could reset) | **fixed**, regression tests |
| D-AND-19 | P2 | “Sign out everywhere” used a possibly expired access token, leaving other sessions alive while reporting success | **fixed**, regression test |
| D-AND-20 | P2 | Release builds silently fell back to the debug key (`D-AND-02`) | **fixed**: task-level fail-closed gate + explicit opt-in; debug builds unaffected |
| D-AND-21 | P2 | Release builds could ship OSM community tiles, violating the tile usage policy | **fixed**: release fails closed without `SOFRA_TILE_URL`; debug fallback retained |
| D-AND-22 | P3 | Server/unauthorized proximity errors were shown as network errors; no branch loading/empty state | **fixed**, widget tests |
| D-AND-23 | P3 | JVM crash dump `hs_err_pid6140.log` committed inside `mobile/android` | **fixed** (removed) |
| D-AND-24 | P3 | k6 script triggered the only ESLint warning | **fixed**; lint now 0 warnings |
| D-AND-25 | P3 | iOS release workflow left the signing keychain/profile behind, lacked analysis, and allowed provisioning updates during manual signing | **fixed** (static only; not executed) |
| D-OPS-02 | P3 | Playwright gate hard-coded another checkout's backend and virtualenv | **fixed**: repo-relative defaults, overridable |
| D-OPS-03 | P2 | Playwright backend env lacked `AUTH_MFA_ENCRYPTION_KEY` (API answered 503) and used the uninstalled `pg8000` driver | **fixed**; suite now self-contained |
| D-OPS-04 | P3 | Import-protection e2e resolved the dataset with the wrong relative depth and external paths | **fixed** |
| D-OPS-05 | P3 | Running Playwright generated `e2e/artifacts/**` whose minified trace-viewer JS made `npm run lint` fail with 2 955 problems | **fixed**: generated artifacts ignored and removed; lint exit 0 |
| D-AND-16 | P3 | Android application id `com.sofra.sofra_client` vs iOS `com.sofra.sofraClient`; tile user agent uses the iOS spelling | open — needs one owner-approved canonical id |
| D-BE-01 | P2 | DB-backed tests assert `current_database() = 'sofra_test'`, so the suite cannot run on a clone | open — test-isolation debt |
| RISK-01 | P3 | Directory-wide gitleaks scan produced 36 noise findings | **resolved** for the gate: tracked-file snapshot scan, 0 findings, two narrow fixture ignores |

No critical or high severity defect is open in this scope.

---

## 11. Remaining owner actions and blockers

| Blocker | Exact next action |
| --- | --- |
| Complete ordering journey | Implement cart with delivery fee, `/orders/quote` + `/orders` checkout, order confirmation, dashboard order list/status actions, courier flow; add e2e/device tests |
| PayTabs end-to-end | Create a PayTabs merchant sandbox profile; add payment intent/order linkage, callback/IPN verification and reconciliation jobs; build `SOFRA_TILE_URL`-style secrets `PAYTABS_PROFILE_ID` / `PAYTABS_SERVER_KEY` server-side; run sandbox cards only |
| Signed Android artifact | Follow `docs/evidence/ANDROID_UPLOAD_KEYSTORE_RUNBOOK.md`: create upload keystore, add `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`; set `SOFRA_API_BASE_URL`; run the Android workflow |
| Signed iOS artifact / TestFlight | Apple Developer Program; distribution `.p12` + App Store profile; secrets `BUILD_CERTIFICATE_BASE64`, `P12_PASSWORD`, `PROVISIONING_PROFILE_BASE64`, `APPLE_TEAM_ID`; run the iOS workflow |
| Any real CI execution | Add a remote and push the branch, then dispatch both workflows (prohibited in this workspace) |
| Physical device testing | Attach hardware (`flutter test integration_test -d <id>`) or create a BrowserStack account (`BROWSERSTACK_USERNAME`/`BROWSERSTACK_ACCESS_KEY`), per `docs/evidence/DEVICE_TESTING_BROWSERSTACK_RUNBOOK.md` |
| Live OTP | Meta WhatsApp Business verification + approved authentication template, or Twilio/Vendel credentials in the deployment secret store |
| Licensed map tiles | Choose a provider, then build with `--dart-define=SOFRA_TILE_URL=… --dart-define=SOFRA_TILE_ATTRIBUTION=…`; release builds now require both |
| Canonical app id (D-AND-16) | Owner decision, then align `applicationId`, iOS bundle id, `userAgentPackageName`, deep links and store entries |
| Test isolation (D-BE-01) | Parameterize the `current_database()` assertions and run each suite against its own disposable database |

---

## 12. Preservation and Git state

- `sofra_dev`: read-only inspection only — `current_database()=sofra_dev`,
  alembic `d20261117merge`, 1 user, 0 orders; no migration, seed, write or
  connection from this audit changed it.
- Docker volumes/databases: none deleted, recreated or pruned. Verification used
  newly created disposable databases `sofra_test_audit_20261117b` and
  `sofra_test_sofra_e2e_audit`; the pre-existing `sofra_test`/`sofra_e2e` were
  never reset.
- Protected master and the other worktrees: HEADs and dirty state unchanged.
- Secrets: none printed, copied, modified or generated. The PayTabs server key
  stays in server-side configuration; e2e secrets are random per run and never
  written to disk.
- Git: `git diff --cached` empty; no commit, push, merge, reset, rebase, revert,
  stash or branch/remote operation. `git status` shows only the pre-existing
  modifications plus this audit's edits, all unstaged/untracked:

```
 M .gitignore
 M SOFRA_DATABASE_COMPATIBILITY_REPORT.md
 M SOFRA_END_TO_END_TEST_REPORT.md
 M SOFRA_FINAL_PHASE_CLOSURE_REPORT.md
 M SOFRA_RELEASE_READINESS_REPORT.md
 M SOFRA_SECURITY_PERFORMANCE_REPORT.md
 M SOFRA_SIX_WORKSTREAMS_CLOSURE_REPORT.md
 M backend/app/main.py
 M backend/app/services/otp_providers.py
 M backend/app/services/payments.py
 M backend/sofra_backend.egg-info/PKG-INFO
 M backend/sofra_backend.egg-info/SOURCES.txt
 M backend/sofra_backend.egg-info/dependency_links.txt
 M backend/sofra_backend.egg-info/requires.txt
 M backend/sofra_backend.egg-info/top_level.txt
 M backend/tests/test_security_headers.py
 M e2e/import-protection.spec.ts
 M eslint.config.mjs
 M package-lock.json
 M playwright.config.ts
?? .github/
?? .gitleaksignore
?? SOFRA_ANDROID_READINESS_REPORT.md
?? SOFRA_IOS_FREE_CLOUD_BUILD_REPORT.md
?? backend/tests/test_db_failure_handling.py
?? backend/tests/test_paytabs_provider.py
?? docs/evidence/
?? e2e/load/
?? e2e/mobile/
?? mobile/
```

`git diff --cached` is empty (0 bytes), `git log -1` is still the
pre-audit commit `4e50e74`, and no remote exists.

---

## 13. Verified vs unverified vs blocked

**Verified by execution:** backend suite (834/4 skipped); PayTabs unit suite
(29); migration upgrade→downgrade→upgrade on a fresh disposable DB; dashboard
lint/typecheck/build; dashboard e2e 27/27 on a freshly seeded DB; Flutter
analyzer and 141 unit/widget tests; 3 emulator integration journeys; Android
release fail-closed behavior and opt-in debug-signed release build; actionlint
and YAML parsing; gitleaks 0 findings on a 601-file tracked snapshot (13.75 MB).

**Implemented but not verified:** iOS workflows (static only), mobile successful
login/session on a device, real GPS/permission dialogs, licensed tile provider,
Android signed artifact, PayTabs sandbox behavior.

**Blocked:** signed Android/iOS store artifacts; CI execution (no remote);
physical devices/device cloud; live OTP; live/sandbox payments; licensed map
tiles; canonical app-id decision.

---

## 14. Final decision

**Phase remains OPEN.** The fixes in this pass remove real security and
correctness defects and make every local gate reproducible, but the phase
requires a complete customer journey, provider integration, device verification
and release artifacts. The mobile app still has no cart, checkout, order
placement, order tracking or payment UI; the dashboard has no order management;
no signed artifact or physical-device run exists; PayTabs is not connected to an
order; and maps cannot ship without a licensed tile provider. Those are product
and owner-account blockers, not documentation gaps, so closure is not justified.
