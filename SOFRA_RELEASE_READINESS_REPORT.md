# SOFRA — RELEASE READINESS REPORT

**Overall: CLOSED WITH LIMITATIONS**

The integrated application is internally consistent, fully migrated and green on
every suite that can run in this environment. It is **not** releasable to real
customers yet, for six concrete external reasons listed in §4 — all of them
inputs, none of them integration debt. AI assistant work was deliberately not
started.

---

## 1. Where the code stands

| Item | Value |
|---|---|
| Integration branch | `integration/phase-closure` |
| Head commit | `4e50e74` (report commits on top of `a80ff43`) + this run's uncommitted deliverables (see `SOFRA_FINAL_PHASE_CLOSURE_REPORT.md` §1) |
| Migration head | `d20261117merge` — single head, 13 revisions |
| Diet of work merged | OTP providers, dashboard partner app + API, restaurant-data ingestion |
| Protected `master` | untouched at `2c893c0` |
| Force-push / reset / revert | none |

Key commits in this closure:

```
a80ff43 feat(api): add baseline hardening headers and cover the CORS allowlist
0f897ab docs(otp): document the WhatsApp authentication template variables
d496190 fix(otp): send WhatsApp OTPs as an approved authentication template
164720a merge: dashboard verification fixes into the integration branch
30c4d29 feat(backend): allow the disposable sofra_e2e database to be migrated
7b75010 docs: record the controlled merge, its verification and the open database decisions
932c7d4 fix(integration): make the merged surfaces agree on BranchResponse
9edaf7d merge: restaurant-data ingestion pipeline into the integration branch
4ef1809 merge: dashboard partner app and partner API into the integration branch
8fc34c1 Merge branch 'feature/otp-sms-providers' into integration/phase-closure
```

## 2. Verification results

| Suite | Result | Command |
|---|---|---|
| Merged backend | **803 passed, 4 skipped** (96 s) after this run's `Cache-Control` fix | `pytest tests -q -rs` with `TEST_DATABASE_URL` → `sofra_test` |
| Dashboard backend | **77 passed** | `pytest tests` on `sofra_test_admin` |
| Browser E2E (Playwright) | **27 passed** (1.6 m; re-run 27 passed at `a80ff43`) | `E2E_APP_PORT=3200 E2E_API_PORT=8012 npx playwright test --config=playwright.merged.config.ts` |
| Flutter app | **28 passed**, `flutter analyze` clean | `flutter test` in `mobile/` after the app integration (26 project tests + 2 added by the post-integration audit; the old "1 test" figure described the pre-integration chat-only app) |
| Android device journey | real emulator (API 37 image), 10 steps verified, including ± quantity, subtotal and sheet reopen | `adb install/launch` + `adb shell input tap` + screenshots, `docs/evidence/android-integration-journey-20261116.md` |
| Load (k6 0.55.2) | 1 629 requests, 0 % failures, thresholds green | `k6 run e2e/load/catalog-load.js` |
| OWASP ZAP baseline (2.17.0) | 0 FAIL, 1 WARN (fixed) | `zap-baseline.py -t http://host.docker.internal:8000` |
| iOS workflow lint | clean | `actionlint .github/workflows/ios-simulator.yml` |
| Migration round trip | upgrade → downgrade → re-upgrade reproduces 343/92/199 | `alembic downgrade base && alembic upgrade head` |
| Python dependency audit | no known vulnerabilities | `pip-audit --path .venv/Lib/site-packages` |
| Dashboard production deps | 0 vulnerabilities | `npm audit --omit=dev` |
| Lint (touched files) | clean | `ruff check` |

## 3. Readiness by area

| Area | Status | Why |
|---|---|---|
| Database schema & migrations | CLOSED | one head; every workspace DB at head with identical schema; `sofra_dev` upgraded only after a rehearsal and a backup |
| Backend API | CLOSED | **805** tests, 4 skipped (803 at first measurement + 2 DB-outage tests on 2026-11-16); auth, catalogue, orders, claims, imports, OTP |
| Partner dashboard | CLOSED | builds, type-checks, lint-clean; 77 API tests; 27 browser E2E scenarios |
| Flutter customer app (logic) | CLOSED WITH LIMITATIONS | analyzer clean, **65** widget/unit tests (28 at first count + draft persistence 12, catalogue text 14, API config 7); auth, checkout and tracking have no implementation to test |
| Flutter customer app (device, Android) | CLOSED WITH LIMITATIONS | real emulator run: welcome → chat → live results → draft → sheet → ± → reopen → restart **with the draft restored** (automated two-phase test, 2026-11-16) (§4.2) |
| Flutter customer app (device, iOS) | BLOCKED | free CI workflow implemented, cannot run (no repo/remote); signed distribution needs Apple enrolment (§4.3) |
| Mobile app under version control | BLOCKED | `mobile/` is untracked in every branch; the repo has no remote (§4.4) |
| Order placement outside `sofra_test` | BLOCKED (P1 code guard) | `orders.py::_require_test_database` disables 9 order functions unless the DB name is literally `sofra_test` (§4.5) |
| Dashboard order screens | BLOCKED | the dashboard has branches, menu, staff, settings — **no orders UI** and no order E2E specs |
| Catalogue import & provenance | CLOSED | re-import cannot overwrite manual edits; provenance visible through API and UI |
| Historical order pricing | CLOSED | real lifecycle test: 5.00 → menu 7.00 → old order still 5.00 → new order 7.00 |
| Restaurant claims policy | CLOSED | unclaimed branch cannot trade (409 at order creation); duplicate/unauthorised decisions refused; every step audited |
| Rank commercial licensing | BLOCKED | no written permission; the gate keeps publishing disabled (§4.7) |
| Arabic/English translations | CLOSED WITH LIMITATIONS | translation memory preserved, QC automated; human review outstanding (§4.8) |
| OTP delivery | BLOCKED (delivery) / CLOSED (code) | adapters and contract tests complete; no credentials or approved destination (§4.1) |
| Payments | BLOCKED | no PSP account; provider fails closed; contract tested |
| Security posture | CLOSED WITH LIMITATIONS | headers, CORS, audits, authz, rate limits verified; ZAP baseline, Trivy fs and pip-audit executed, gitleaks 0 findings after a documented false-positive fingerprint, npm 0 vulnerabilities; no authenticated ZAP **active** scan (§4.9) |
| Performance | CLOSED WITH LIMITATIONS | measured on this machine only (§4.9) |
| AI assistant | NOT STARTED | deliberately out of scope for this phase |

## 4. What still keeps this from being releasable today

### 4.1 Real OTP delivery — BLOCKED

Missing: a Meta WhatsApp Business account with an approved `authentication`
template (plus token and phone number id), an SMS gateway (Vendel self-hosted or
Twilio with a registered Jordan sender ID), and one approved test destination.
Procedure and exact variable names: `SOFRA_OTP_LIVE_DELIVERY_REPORT.md` §4.

### 4.2 Android — the client itself, not the toolchain, is the gap

The toolchain arrived during this run: an Android SDK, an emulator image and an
AVD exist on this machine, and the app was **built, installed and driven on it**
(debug APK, 161 MB, installed 21:00). The release APK was re-measured twice
(55 417 693 B at 21:36, 55 450 481 B at 22:31 after the signing/manifest changes);
the earlier 49.1 MB figure belonged to the pre-integration app. The release build is
still debug-signed and requires an `https://` base URL — see
`SOFRA_ANDROID_READINESS_REPORT.md` §5 and §13.

What the client now has: welcome, login/register **screens**, chat with catalogue
search and a local draft, a map screen, and a profile/settings screen.

What it still does not do (all confirmed by reading the code and, for the draft,
by device testing):

| Customer-facing gap | Evidence |
|---|---|
| **Sign-in is not real** — «تسجيل الدخول» accepts any input after a 400 ms fake delay and goes to `/chat` | `login_screen.dart::_submit`; `AuthRepository` has **no call sites** |
| **Registration is not real** — shows «تم التسجيل بنجاح» without calling `/auth/register` or `/auth/verify-phone` | `register_screen.dart::_submit` |
| **No checkout / order submission** — the draft sheet states the total is not available | device screenshot `android-integration-05-draft-sheet.png` |
| **No order tracking, history or notifications** | no route, model or API client for orders in `lib/` |
| **Map is decorative** — real geolocation and OSM tiles, but no branch selection and no coordinates sent to the API | `location_screen.dart` |
| **Profile is local only** — language toggle and sign-out work; the other rows (`onTap: () {}`) do nothing and no profile API is called | `profile_screen.dart:82,105,111` |
| **Draft is not persisted** — lost on restart, verified on device | `android-integration-09-after-restart.png`, D-AND-08 |

The backend already implements everything above except payments: `/auth/register|
verify-phone|login|mfa/verify|refresh` and the `/orders` router. The gap is client
integration, not API surface. Details and screenshots:
`SOFRA_ANDROID_READINESS_REPORT.md`.

### 4.3 iOS — free CI implemented, distribution blocked

`.github/workflows/ios-simulator.yml` builds and tests the simulator app on a
GitHub-hosted macOS runner for free (public repo: unlimited; private: ≈200 macOS
minutes/month on the free plan). It cannot run yet because there is no GitHub
repository, and it can never produce a signed IPA or TestFlight build without paid
Apple Developer enrolment. See `SOFRA_IOS_FREE_CLOUD_BUILD_REPORT.md`.

### 4.4 The mobile app is not in version control — P0 process blocker

`git ls-files mobile` returns nothing on any branch, and `git remote -v` is empty.
The entire Flutter client exists only as files in `C:\dev\SOFRA\mobile`. No cloud
CI, no colleague and no fresh clone can build it. Owner action is a single commit
plus a remote (exact commands in the iOS report §6).

### 4.5 Order endpoints are hard-gated to a database named `sofra_test` — P1 code blocker

`backend/app/services/orders.py::_require_test_database` raises unless the session
is bound to a database whose name is literally `sofra_test`. Nine order functions
are wrapped by it (creation, pricing, status transitions, customer/store reads).
Effect: orders work in tests and e2e, and are **disabled** in development and in
any real deployment. It was introduced deliberately in `98bba95` to keep a
destructive workflow off real data; removing it now needs the explicit product
decision it was waiting for, so it is reported, not silently deleted.

### 4.6 Payment provider — BLOCKED

`app/services/payments.py` fails closed: no order can be marked paid
without an approved provider. Success/failure/cancellation paths are covered by
contract tests; a real authorisation needs a PSP account.

### 4.7 Rank dataset licensing — BLOCKED

The ingestion pipeline reads Rank data and refuses to publish commercially while
`RANK_COMMERCIAL_USE` is `unverified`. No permission was invented. A permission
request draft exists (`backend/docs/rank_permission_request.md`); the alternative
is a differently licensed dataset.

### 4.8 Human review of translations — CLOSED WITH LIMITATIONS

The translation memory is preserved and machine output is labelled as machine
output, never as human-reviewed. Remaining work is a human reading the Arabic →
English catalogue names and descriptions; the QC report flags duplicates,
untranslated strings and suspicious mappings for that reviewer.

### 4.9 Security and performance breadth — CLOSED WITH LIMITATIONS

Application-level controls are tested. This run added the two missing measurements:
a **k6** load run (1 629 requests, 0 % failures, `/branches` p95 449 ms — the one
performance lead worth chasing) and an **OWASP ZAP** baseline scan (0 FAIL, 1 WARN,
which found a real missing `Cache-Control` policy, now fixed). Still not exercised:
ZAP **active** scan, authenticated ZAP contexts, Trivy image scanning, TLS/HSTS on a
real origin, and every infrastructure control (WAF, secret manager, monitoring,
backup schedule).

## 5. Launch checklist for the owner

1. Supply the six inputs in §4 (Meta, SMS, PSP, Rank permission, human review,
   device toolchains).
2. Run the live OTP procedure end to end and keep the handset evidence.
3. Build and smoke-test the Android release; iOS on a Mac.
4. Deploy the backend with `CORS_ALLOWED_ORIGINS` set to the real dashboard
   origin, HTTPS only, and the secrets in a secret store (never in Git).
5. Point the dashboard at that API origin, run the Playwright suite against
   staging, and re-check HSTS now that the origin is HTTPS.
6. Restore the `sofra_dev` backup once into a staging database to prove the
   operational restore path with real credentials.
7. Only then start the AI assistant phase.

## 6. What was deliberately not done

- No production database was touched; no Docker volume was deleted.
- No Alembic stamp was used to fake a schema state.
- No test was weakened or skipped to make a suite pass. The one E2E failure this
  phase was fixed by making the test faithful to the app (re-selecting the menu
  after reload), not by loosening the assertion.
- No secret, OTP or token value appears in any report, log excerpt or commit.
- The AI assistant phase was not started.

---

## 7. Remaining-workstream pass (2026-11-16, evening)

Status of the six workstreams is tracked in
`docs/evidence/SOFRA_REMAINING_WORKSTREAMS_IMPLEMENTATION_REPORT.md`. Short
version: client authentication, client map/location, the PayTabs provider
(sandbox-configured, inactive without credentials), the Android signed-release
workflow and the iOS simulator/release workflows are implemented; device
integration tests pass on the local Android emulator; the phase stays **OPEN**
until real devices, a signed AAB/IPA and live OTP/payment credentials exist.

Gates re-run in this pass: backend `829 passed, 4 skipped`; Flutter
`133 passed` with a clean analyzer; dashboard lint exit 0, build exit 0,
Playwright `27 passed`; `npm audit --omit=dev` 0 vulnerabilities; trivy 0
vulnerabilities in all three lockfiles; gitleaks findings limited to generated
build output, vendored tool docs and test fixtures; `actionlint` exit 0 on all
workflows.
