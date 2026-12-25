# SOFRA — FINAL PHASE CLOSURE REPORT

**Status: CLOSED WITH LIMITATIONS — the backend and dashboard close; the customer
client does not.**

The integration branch carries every approved workstream, one migration head, a
verified database state, green automated suites (backend **805**, dashboard **77**,
Playwright **27**, Flutter **65**), a real Android-emulator journey, a k6 load run
and an OWASP ZAP 2.17.0 baseline. Everything closable inside this machine's
environment is closed.

**Revision 2026-11-16 22:57 (+03:00):** the third pass raised the backend suite to
805 (new DB-outage tests) and Flutter to 65 (draft persistence, catalogue text,
API config), closed the draft-loss defect with a real `am force-stop` device proof,
stripped markdown at render time, made release signing conditional on
`android/key.properties`, enforced HTTPS fail-closed in release builds, took npm to
0 vulnerabilities and gitleaks to 0 findings. Details:
`docs/evidence/SOFRA_INTEGRATION_CLOSURE_20261116.md` §6–§8, §11.1,
`SOFRA_ANDROID_READINESS_REPORT.md` §5a, §11.6, §13.

What does **not** close is the product surface the phase was aimed at: the Flutter
client has registration/login screens that are non-functional stubs, a map screen
whose chosen point never reaches the API, and no cart-to-checkout, tracking or
profile flow, it is **not in git at all**, and the order service refuses to run
outside a database literally named `sofra_test`. Those are recorded in §7, §8 and
the defect register in §9 with exact resolution paths. The AI assistant phase was
**not started**.

---

## 1. Branches, commits and what this run added

| Worktree | Branch | Head |
|---|---|---|
| `C:\dev\SOFRA\.worktrees\integration` | `integration/phase-closure` | `4e50e74` (+ this run's uncommitted deliverables) |
| `C:\dev\SOFRA\` (protected master) | `master` | `2c893c0` — untouched |
| `C:\dev\SOFRA\.worktrees\sms-otp` | `feature/otp-sms-providers` | `98bba95` — merged |
| `C:\dev\SOFRA-admin-dashboard` | `agent/admin-dashboard-backend` | `1617fe5` — merged |
| `C:\dev\SOFRA-restaurant-data` | `agent/restaurant-data-ingestion` | `9feb3df` — merged |

Head inspected at the start of this run: `4e50e74`, i.e. the six phase reports
committed on top of `a80ff43`. Nothing was staged, committed, pushed, reset,
rebased or reverted during this run, and `master` was never touched.

Uncommitted files this run added to the worktree:

| Path | Purpose |
|---|---|
| `.github/workflows/ios-simulator.yml` | the free iOS cloud path (lint-clean) |
| `e2e/mobile/{01-chat-search,02-draft-order,03-empty-result}.yaml` | Maestro device flows |
| `e2e/load/catalog-load.js` | k6 load scenario |
| `mobile/` | source-only copy of the untracked client, so the CI workflow and Flutter checks have a target inside the branch |
| `backend/app/main.py` | `Cache-Control: no-store` on private responses (**fix**) |
| `backend/tests/test_security_headers.py` | test pinning that fix |
| `docs/evidence/**` | build logs, screenshots, accessibility dumps, k6/ZAP/pip-audit/actionlint output |
| `SOFRA_ANDROID_READINESS_REPORT.md`, `SOFRA_IOS_FREE_CLOUD_BUILD_REPORT.md` | new reports |
| the five existing reports | corrected/updated with this run's measurements |

Integration history (newest committed first):

```
4e50e74 docs: phase reports
f3041bc …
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

## 2. Workstream status

| Workstream | Outcome | Status |
|---|---|---|
| Controlled merge of three worktrees | Six conflicts resolved as supersets, then verified | CLOSED |
| Migration collision | One head `d20261117merge` over 13 revisions | CLOSED |
| Database compatibility | Disposable DBs rebuilt from the unified lineage; `sofra_dev` backed up, rehearsed, additively upgraded; parity proven | CLOSED |
| Dashboard ↔ backend | 77 dashboard tests, `next build`, `tsc --noEmit` clean | CLOSED |
| Browser E2E | 27/27 Playwright against the merged backend | CLOSED |
| Dashboard **orders** capability | no order screens, no order specs | BLOCKED |
| Backend API | 803 tests, 4 explained skips | CLOSED |
| Order lifecycle & price integrity | 7 order tests + 2 price-history tests, real DB | CLOSED (in `sofra_test` only — §7.4) |
| Flutter client (code) | analyzer clean, 1 widget test | CLOSED WITH LIMITATIONS |
| Flutter client (Android device) | built, installed, driven on a real emulator | CLOSED WITH LIMITATIONS (no checkout; sign-in is a stub) |
| Flutter client (iOS) | free CI workflow implemented, cannot run | BLOCKED |
| Customer journey A–Z | chat/discovery/draft verified; registration, map, checkout, tracking, profile absent | BLOCKED |
| OTP delivery | adapters + 86 contract tests; live delivery not attempted (deferred by instruction) | BLOCKED (deferred) |
| Rank licensing | gate enforces `unverified` | BLOCKED (deferred by instruction) |
| Payments | provider fails closed | BLOCKED (deferred by instruction) |
| Security / performance | headers, CORS, authz, rate limits, pip-audit, ZAP baseline, k6 | CLOSED WITH LIMITATIONS |
| AI assistant | not started | NOT STARTED (by instruction) |

## 3. Test evidence (commands actually run)

| Suite | Command | Result | Log |
|---|---|---|---|
| Merged backend | `pytest -q -rs` (`TEST_DATABASE_URL` → `sofra_test`) | **803 passed, 4 skipped** (96 s) | `docs/evidence/backend-suite-after-cache-fix.log` |
| Backend, before this run's fix | same | 802 passed, 4 skipped (96 s) | `docs/evidence/backend-suite.log` |
| Dashboard backend | `pytest tests` on `sofra_test_admin` | **77 passed** | previous run |
| Browser E2E | `E2E_APP_PORT=3200 E2E_API_PORT=8012 npx playwright test --config=playwright.merged.config.ts` | **27 passed** | previous run (+ its HTML report) |
| Flutter analyze | `flutter analyze` in `mobile/` | No issues found (18.6 s) | `docs/evidence/flutter-integration-analyze.log` |
| Flutter test | `flutter test` in `mobile/` | **28 passed** (26 integrated + 2 added by the post-integration audit) | `docs/evidence/flutter-integration-test.log` |
| Android debug build | `flutter build apk --debug` | success, exit 0 | `docs/evidence/flutter-integration-apk-debug.log` |
| Android release build | `flutter build apk --release --dart-define=…` | success, 49.1 MB — **pre-integration app**, not re-run | `docs/evidence/android-build-release.log` |
| Android device journey | `adb install` + `am start` + user-level taps | 10 steps: welcome → chat → live results → 2-line draft → sheet → ± quantity → reopen → restart | `docs/evidence/android-integration-journey-20261116.md` + `android-integration-0*.png` |
| k6 load | `k6 run --summary-export … e2e/load/catalog-load.js` | 1 629 reqs, **0 % failures**, thresholds green | `docs/evidence/k6-run.log`, `k6-summary.json` |
| OWASP ZAP baseline | `zap-baseline.py -t http://host.docker.internal:8000` (×2 targets) | **0 FAIL**, 1 WARN → fixed | `docs/evidence/zap-*.log`, `docs/evidence/zap/*.html` |
| iOS workflow lint | `actionlint .github/workflows/ios-simulator.yml` | exit 0 | `docs/evidence/actionlint.log` |
| Dependency audit | `pip-audit --path .venv/Lib/site-packages` | no known vulnerabilities | `docs/evidence/pip-audit.log` |
| Migration graph | `alembic heads`; `alembic_version` read from `sofra_test` | single head `d20261117merge` | database report §10 |

Details: `SOFRA_END_TO_END_TEST_REPORT.md`, `SOFRA_ANDROID_READINESS_REPORT.md`,
`SOFRA_IOS_FREE_CLOUD_BUILD_REPORT.md`, `SOFRA_SECURITY_PERFORMANCE_REPORT.md`,
`SOFRA_DATABASE_COMPATIBILITY_REPORT.md`, `SOFRA_RELEASE_READINESS_REPORT.md`.

### Skipped tests — every one accounted for

`4 skipped`, all of them the same thing:

```
tests/test_ollama_assistant_integration.py:45,57,73,83
  "Set SOFRA_OLLAMA_MODEL to run local Ollama integration tests."
```

They require a running local Ollama server and a pulled model. Two reasons they stay
skipped: the model is not installed on this machine, and they belong to the **AI
assistant phase, which this run must not start**. They are environment-gated by
design, not silently failing. Everything else in the suite executes against real
PostgreSQL.

Earlier drafts of this report also mentioned catalogue-ingestion tests skipped on a
missing `data/source/menus_ar_2026.md`; the source file **is** present in the
restaurant-data worktree, and in the current run those tests execute (they are part
of the 803). No `pytest.skip`, `xfail` or marker was added anywhere in this run.

## 4. Defects found and fixed in this phase

1. **Dashboard DBs could not be reconciled by stamping.** Their schema was a strict
   subset of the unified one. Rebuilt from the unified lineage instead. Stamping was
   rejected and never applied.
2. **`sofra_e2e` was outside the migration guard's allowlist**, so the E2E database
   could not be provisioned through the approved path. Added as an explicit isolated
   entry (`30c4d29`), with the guard test updated to pin it.
3. **The E2E suite was hard-wired to ports 3100/8010** and to a stale ingestion CLI
   that drops `name_en`. Ports are env-overridable, imports go through the merged CLI
   (`84c2fd6`).
4. **Four E2E defects** fixed: imported-badge assumption, reused opening-hours slot,
   stale import CLI, and a reload assertion that only passed for the default menu
   (`1617fe5`).
5. **WhatsApp OTPs were sent as free-form text**, which Meta rejects outside a
   24-hour window — a real production failure invisible to mocked tests. Now sends an
   approved `authentication` template (`d496190`).
6. **BranchResponse mismatch** between the two merged surfaces (`932c7d4`).
7. **No HTTP hardening headers at all** — added on every response, HSTS only over
   HTTPS (`a80ff43`), with tests.
8. **The dashboard branch's permission-seed fix and E2E work were never merged**, so
   the integration tree would have failed its own browser suite. Merged as `164720a`.
9. **(this run) No `Cache-Control` anywhere in the API.** `/orders`, `/partner/…`
   and any authenticated response could be stored by a shared cache. Found by the ZAP
   baseline scan; fixed in `add_security_headers` (`no-store` for `Authorization`
   requests and private prefixes), pinned by a new test. Public catalogue responses
   are deliberately left cacheable. Full suite re-run green: 803 passed.

### Corrected earlier claims (self-audit)

| Claim in an earlier draft | Reality |
|---|---|
| "26 Flutter tests pass in `C:\dev\SOFRA-flutter-app`" | **This correction was itself wrong.** At the time, `mobile/` held the old single-test chat app and the 26 tests belonged to the standalone project. That project has since been integrated into `mobile/`, which now runs **28** tests (26 integrated + 2 regression tests). |
| "Flutter location / settings tests cover map pin and profile" | The standalone project does ship location and profile **screens** with routing/locale tests, but no test exercises the map pin, geolocation permission flow or a real profile edit; and nothing in the client submits an order. Those journey rows stay *not implemented*. |
| "Android/iOS builds BLOCKED — no SDK on this machine" | An Android SDK, an emulator image and an AVD **do** exist; the app was built and run on it. iOS remains blocked for the reasons in the iOS report. |
| "k6 and ZAP not run" | Both were installed and run in this run (§3), with the artefacts listed. |

## 5. Files added / changed in this run

Changed: `backend/app/main.py` (cache policy),
`backend/tests/test_security_headers.py` (new test), `.gitignore` (local tool
binaries, backups, JVM crash dumps), `SOFRA_END_TO_END_TEST_REPORT.md`,
`SOFRA_SECURITY_PERFORMANCE_REPORT.md`, `SOFRA_RELEASE_READINESS_REPORT.md`,
`SOFRA_DATABASE_COMPATIBILITY_REPORT.md`, `SOFRA_FINAL_PHASE_CLOSURE_REPORT.md`.

Added: `SOFRA_ANDROID_READINESS_REPORT.md`,
`SOFRA_IOS_FREE_CLOUD_BUILD_REPORT.md`, `.github/workflows/ios-simulator.yml`,
`e2e/mobile/*.yaml`, `e2e/load/catalog-load.js`, the integrated `mobile/` app
(115 source files, replacing the old one-slice chat app),
`docs/evidence/**` including the 2026-11-16 audit logs and device screenshots.

Inside `mobile/` the audit changed `lib/features/chat/presentation/chat_screen.dart`
(draft sheet provider scope), `lib/features/chat/view_models/chat_view_model.dart`
(no longer closes the app-scoped repository), `test/draft_order_test.dart` (new),
`android/gradle.properties` (heap sized for a 16 GB host),
`android/app/src/main/AndroidManifest.xml` (location permissions for the map screen),
`ios/Runner/Info.plist` (`NSLocationWhenInUseUsageDescription`).

Deleted: nothing from the repository. Emulator AVD state and regenerable host
caches were removed (see the Android report §11.3); no user data, database or
Docker volume was touched.

## 6. Tools evaluated in this run

| Tool | Decision | Reason / version / licence |
|---|---|---|
| Playwright | **used** (existing harness) | 27 browser scenarios against the real stack |
| pytest | **used** | 803 tests; the only way to cover the API surface deterministically |
| Flutter `test` + `analyze` | **used** | 28 tests, analyzer clean |
| **Maestro** | **authored, blocked on this OS** | 2.12.1, Apache-2.0; cp1256 Arabic semantics defect on Windows (evidence: `maestro-hierarchy.json`); flows kept for Linux/macOS CI |
| Flutter `integration_test` | **recommended next, not adopted** | needs `pubspec` dev dep + device; `adb`-driven evidence used instead |
| Patrol | **rejected for now** | extra Dart/Gradle wiring, dev deps, one screen to patrol |
| **k6** | **used** | 0.55.2, AGPL-3.0 (self-hosted binary, no service), 1 629 requests |
| **OWASP ZAP** | **used (baseline only)** | 2.17.0 (audited 2026-11-16; earlier text said 2.16), Apache-2.0, Docker image; passive scan of an isolated local stack; active scan requires staging authorisation |
| **actionlint** | **used** | 1.7.7, MIT; validates the iOS workflow |
| pip-audit | **used** | 2.10.1, Apache-2.0; clean |
| npm audit | **used** (dashboard) | 0 production vulnerabilities; 7 moderate dev-only in the ESLint chain |
| axe-core | **used** via Playwright | accessibility assertions in `e2e/quality.spec.ts` |
| Schemathesis | **rejected** | typed FastAPI + explicit 401/403/404/409/422 tests already assert the contract; a fuzz pass needs a live seeded server for marginal gain |
| Visual regression (`toHaveScreenshot`) | **rejected** | no reviewed baselines; capturing them here would bake in local font rendering |
| Trivy / OSV-Scanner | **not run** | no container image is built in this phase |

## 7. Remaining limitations and exact resolution paths

| # | Limitation | Missing input | Resolution path |
|---|---|---|---|
| 7.1 | Live WhatsApp / SMS delivery unverified | WABA with an approved `authentication` template (or Twilio + Jordan sender ID) and one approved destination number | Deferred by the owner's instruction to the evening; procedure and variable names in `SOFRA_OTP_LIVE_DELIVERY_REPORT.md` |
| 7.2 | Customer client lacks the A–Z journey | product build work | Registration/login, permissions + map pin, cart→checkout, tracking, profile/settings screens in `mobile/lib` |
| 7.3 | iOS cannot run CI | a GitHub repository (the app is untracked, no remote) | iOS report §6: one commit + one remote + run the workflow |
| 7.4 | Orders disabled outside `sofra_test` | a product decision | `orders.py::_require_test_database` — replace the name check with an explicit feature flag before any non-test deployment |
| 7.5 | Dashboard has no orders UI | product build work | add order list/detail/status screens and their Playwright specs |
| 7.6 | Rank commercial licensing | written permission from Rank | `backend/docs/rank_permission_request.md`; `assert_publishable()` keeps catalogue publication blocked until a grant is recorded |
| 7.7 | Human review of translations | a human reviewer | machine output is labelled as such; QC queue in the ingestion report |
| 7.8 | Payment provider | approved PSP account | `app/services/payments.py` fails closed; contract tested |
| 7.9 | iOS simulator launch asserts nothing visual | — | add `simctl io booted screenshot` + a golden check after the first successful run |
| 7.10 | ZAP active scan, Trivy, TLS/HSTS on a real origin | a staging deployment | run them against staging |

## 8. Final acceptance gate

Legend: **CLOSED** = verified with reproducible evidence · **CLOSED WITH
LIMITATIONS** = tested, limitation stated · **BLOCKED** = needs an external input ·
**IN PROGRESS** = work remains.

| # | Requirement | Status | Evidence / blocker |
|---|---|---|---|
| 1 | Inspect the merged code at the real HEAD | CLOSED | `4e50e74` inspected before any change |
| 2 | Research and select testing tools | CLOSED | §6 |
| 3 | First launch / onboarding | CLOSED WITH LIMITATIONS | app launches (device screenshot); no onboarding flow exists |
| 4 | Customer registration & login (UI) | BLOCKED | backend CLOSED (auth suites); no client screens |
| 5 | Authentication & session behaviour (API) | CLOSED | `test_jwt_security`, `test_token_lifecycle`, `test_auth_*`, `test_http_auth` (30) |
| 6 | Permission handling & location selection | BLOCKED | not implemented in the client |
| 7 | Map pin placement / manual adjustment | BLOCKED | not implemented anywhere |
| 8 | Restaurant & branch discovery | CLOSED | API suites + on-device search against real rows |
| 9 | Menu, category, item, price, availability | CLOSED | API + on-device rendering incl. JOD 3-decimal price |
| 10 | Arabic chat + non-AI ordering capabilities | CLOSED WITH LIMITATIONS | RTL chat verified on device; ordering is draft-only by design |
| 11 | Cart create / edit / quantities / removal | CLOSED WITH LIMITATIONS | draft badge, ±, subtotal verified on device; removal path untested on device |
| 12 | Delivery distance & fee | CLOSED (API) | `orders.py` subtotal + `delivery_fee`, radius check, `delivery_fee_source` |
| 13 | Checkout validation & order creation | CLOSED (API) / BLOCKED (client) | HTTP order test; order endpoints gated to `sofra_test` (§7.4) |
| 14 | Order state transitions | CLOSED | full lifecycle + history tests |
| 15 | Restaurant acceptance & preparation | CLOSED (API) / BLOCKED (UI) | lifecycle tests; no dashboard order screen |
| 16 | Courier assignment & delivery transitions | CLOSED (API status only) | `out_for_delivery`/`delivered` transitions; no courier assignment model |
| 17 | Customer tracking & notifications | BLOCKED | not implemented |
| 18 | Order completion & history | CLOSED (API) / BLOCKED (UI) | `get_customer_order`, price history test |
| 19 | Profile, language, settings | CLOSED (dashboard) / BLOCKED (mobile) | Playwright #15/#16; mobile locale hard-wired |
| 20 | Admin auth + MFA | CLOSED | `test_mfa_lifecycle` (9), `test_mfa_security` (12), Playwright #4 |
| 21 | Admin permissions & audit logging | CLOSED | `test_audit_append_only` (7), `test_permission_provisioning`, `test_api_authorization_surface` (7) |
| 22 | Owner/staff boundaries | CLOSED | `test_store_permissions`, `test_partner_access` (9), Playwright #6/#14/#22 |
| 23 | Store ↔ branch relationships | CLOSED | `test_multi_branch_ingestion_targeting` (8) incl. sibling-isolation tests |
| 24 | Branch profile, location, hours | CLOSED | Playwright #10 |
| 25 | Menu/category management & item editing | CLOSED | Playwright #19/#21, `test_catalog_crud_integration` |
| 26 | Branch-specific prices & availability | CLOSED | `test_prices_stay_independent_under_targeted_replacement`, `test_availability_stays_independent_under_reimport` |
| 27 | Order reception/accept/reject | CLOSED (API) / BLOCKED (UI) | lifecycle tests; no dashboard surface |
| 28 | Unclaimed restaurant restrictions | CLOSED | `test_restaurant_claims_policy` (7); 409 at order creation |
| 29 | Claim submission/authorisation/audit | CLOSED | same suite, audit rows asserted |
| 30 | Catalogue import, provenance, duplicate prevention, manual-edit protection | CLOSED WITH LIMITATIONS | full suite + Playwright #17/#18/#19; residual markdown in some imported descriptions (D-01) |
| 31 | Price snapshots in `order_items` | CLOSED | `test_order_price_history_e2e` (5.00 → 7.00 → old order stays 5.00) |
| 32 | Decimal arithmetic & currency precision | CLOSED | `Numeric(10,3)` JOD throughout; Decimal assertions |
| 33 | Cart totals, discounts, fees | CLOSED WITH LIMITATIONS | subtotal + delivery fee asserted; **no discount model exists** |
| 34 | Rejection, cancellation, retries, duplicates, concurrency | CLOSED | 3 cancellation tests, idempotency test, `test_refresh_concurrency` (8) |
| 35 | Payment success/failure simulation | CLOSED WITH LIMITATIONS | provider fails closed until a real PSP is approved (deferred by instruction) |
| 36 | AuthN/AuthZ boundaries, IDOR | CLOSED | `test_api_authorization_surface`, `test_catalog_authorization`, store-scope tests |
| 37 | Session/refresh-token behaviour | CLOSED | `test_token_lifecycle`, `test_refresh_concurrency` |
| 38 | Admin MFA protections | CLOSED | MFA suites + Playwright #4 |
| 39 | OTP throttling & abuse (mocked) | CLOSED | `test_otp_verification_protection` (13), `test_login_rate_limit` (13) |
| 40 | Input validation & injection resistance | CLOSED | Pydantic validation + 422 suites; ORM-bound parameters |
| 41 | CORS & security headers | CLOSED | `test_cors_is_an_explicit_allowlist`, hardening-header tests, ZAP pass |
| 42 | Rate limits & concurrent requests | CLOSED WITH LIMITATIONS | per-route Redis-free limiter tests pass; **no distributed limiter** (single process) |
| 43 | Audit log append-only | CLOSED | enforced at the database level, `test_audit_append_only` (7) |
| 44 | Migration safety / rollback / re-upgrade | CLOSED | round trip on `sofra_test_migrations`, 343/92/199 parity |
| 45 | Dependency vulnerabilities | CLOSED WITH LIMITATIONS | pip-audit clean; npm audit 0 prod / 7 dev-only moderate |
| 46 | Arabic RTL & English LTR | CLOSED WITH LIMITATIONS | dashboard E2E #15/#16 + device screenshot; mobile has no language switch |
| 47 | Locale persistence | BLOCKED (mobile) | fixed `ar_JO`; dashboard locale cookie covered by E2E |
| 48 | Text overflow / truncation / number & currency format | CLOSED WITH LIMITATIONS | Playwright overflow specs; JOD formatting correct on device; raw markdown leak (D-01) |
| 49 | Responsive layouts (mobile/tablet/desktop) | CLOSED (dashboard) | Playwright #26/#27; mobile is a single layout |
| 50 | Keyboard navigation & accessibility basics | CLOSED (dashboard) | Playwright #23/#24/#25 |
| 51 | Contrast & accessible labels | CLOSED WITH LIMITATIONS | axe-core assertions pass on the dashboard; **mobile not audited** (no axe for Flutter) |
| 52 | Loading / empty / error / offline / retry states | CLOSED WITH LIMITATIONS | dashboard specs #2/#3/#8/#11/#22 + mobile empty/error strings; no offline mode anywhere |
| 53 | Android configuration & Gradle compatibility | CLOSED | Android report §3 |
| 54 | Android static checks & tests | CLOSED | analyze clean, 1 test, debug + release APK built |
| 55 | Android real device journey | CLOSED WITH LIMITATIONS | emulator run, 10 steps discovery→draft; no checkout (Android report §4, §12) |
| 56 | Android release readiness (signing, icons, flavours) | BLOCKED | debug-signed release, stock icons (D-AND-02/03) |
| 57 | iOS free cloud build path implemented | CLOSED (implemented) / BLOCKED (execution) | workflow lint-clean; no repo/remote to run it on |
| 58 | iOS signed IPA / TestFlight / physical install | BLOCKED | requires paid Apple Developer enrolment |
| 59 | No billing can occur without authorization | CLOSED | standard runners only; spending-limit guidance in the iOS report |
| 60 | Continuous defect loop applied | CLOSED | 9 defects fixed (§4), 1 fixed by ZAP, 1 corrected claim set (§4 self-audit) |
| 61 | Deferrals respected (OTP/SMS, Rank, payments, AI) | CLOSED | none started; recorded as deferred |
| 62 | No push / merge / commit / reset / rebase | CLOSED | `git status` shows only uncommitted work; `master` untouched |
| 63 | Seven reports produced | CLOSED | see the list at the end |

**Result across the 63 requirements above: 37 CLOSED · 13 CLOSED WITH
LIMITATIONS · 6 CLOSED AT ONE LAYER / BLOCKED AT ANOTHER (API done, client or UI
missing) · 7 BLOCKED · 0 IN PROGRESS.**

The honest reading: every backend, database, security and dashboard-partner
requirement is closed or closed with a stated limitation. Everything the customer
would touch on a phone is either missing (registration, map, checkout, tracking,
profile), gated (`sofra_test`-only orders) or distribution-blocked (iOS, Android
signing).

## 9. Defect register (open items, priority order)

| ID | Pri | Defect | Impact | Root cause | Status |
|---|---|---|---|---|---|
| D-01 | **P0** | `mobile/` is untracked in every branch; repo has no remote | no CI, no clone, no collaboration; iOS CI cannot run | client developed outside version control | owner action: commit + remote (iOS report §6) |
| D-02 | **P0** | Customer client cannot complete a purchase | the A–Z customer journey stops at a local draft: no checkout, no order submission, no tracking, and «login» is a 400 ms fake that routes to chat | client scope never built; backend `/auth` and `/orders` are implemented | open (see the Android report §7a and D-AND-11…13) |
| D-03 | **P1** | `orders.py::_require_test_database` disables order placement outside a DB named `sofra_test` | orders cannot work in dev/staging/production | safety guard from `98bba95` awaiting a product decision | open, documented (§7.4) |
| D-04 | **P1** | Dashboard has no order screens or order specs | restaurants cannot receive/accept orders in the UI | not built | open |
| D-05 | **P1** | No signed iOS distribution path | no TestFlight / App Store | Apple Developer enrolment is paid | deferred |
| D-06 | **P1** | Android release signed with debug keystore, stock icons | cannot ship to Play | template TODOs | open |
| D-07 | **P2** | Imported item descriptions contain raw markdown (`**2.37 دينار أردني** ---`) | visible garbage in the customer UI | `parse.py` strips `**` from price lines but leaves wrapped price segments in the description | open — needs a re-import decision |
| D-08 | **P2** | `/branches` p95 449 ms under 10 VUs | slow first paint on the client | whole-tree serialisation of 22 branches / 1 152 items | open — N+1/over-fetch review |
| D-09 | **P2** | `flutter_tts` applies the Kotlin Gradle Plugin | future Flutter releases will refuse to build | plugin not migrated to Built-in Kotlin | open — plugin upgrade |
| D-10 | **P3** | Mobile app has no accessibility audit | unknown mobile a11y quality | no Flutter a11y harness adopted | open |
| D-11 | **P3** | No offline/retry mode in any client | poor behaviour on flaky networks | not built | open |
| D-12 | **P3** | Maestro cannot run on this Windows host (cp1256 semantics) | device automation is manual here | tool defect | documented; use Linux/macOS CI or `integration_test` |

**Fixed during this phase:** 9 defects (§4), including the OTP template failure,
the missing hardening headers and (this run) the missing cache policy.

## 10. What is actually tested vs simulated

* **Actually tested:** backend API against real PostgreSQL (803), dashboard against
  the real API in a real browser (27), Android app on a real emulator image, load
  behaviour with k6, passive security scanning with ZAP, dependency audits,
  migration round trips, accessibility assertions on the dashboard.
* **Simulated:** WhatsApp/SMS transport (provider adapters mocked; the **live**
  send was not attempted and is deferred), payment authorisation (provider fails
  closed by design), and translation quality (machine output, never marked
  human-reviewed).
* **Not tested:** any iOS build or run (the workflow has never executed — no
  remote), the mobile client against real catalogue data (every device screenshot
  came from the `sofra_test` fixtures), mobile sign-in/registration/checkout,
  ZAP active scanning, container image scanning, TLS/HSTS on a real origin.
* **Not started:** the AI assistant phase — by instruction.

## 11. The seven reports

1. `SOFRA_FINAL_PHASE_CLOSURE_REPORT.md` (this file)
2. `SOFRA_END_TO_END_TEST_REPORT.md`
3. `SOFRA_ANDROID_READINESS_REPORT.md`
4. `SOFRA_IOS_FREE_CLOUD_BUILD_REPORT.md`
5. `SOFRA_DATABASE_COMPATIBILITY_REPORT.md`
6. `SOFRA_SECURITY_PERFORMANCE_REPORT.md`
7. `SOFRA_RELEASE_READINESS_REPORT.md`

Supporting, pre-existing: `SOFRA_OTP_LIVE_DELIVERY_REPORT.md`,
`SOFRA_ADMIN_DASHBOARD_FINAL_REPORT.md`,
`SOFRA_GITHUB_RESEARCH_AND_FINAL_VERIFICATION_REPORT.md`,
`SOFRA_SIX_WORKSTREAMS_CLOSURE_REPORT.md`.

## 12. Phase gate

The AI assistant phase was **not started**. From an integration standpoint the
backend and dashboard are ready to enter it: one migration head, all suites green,
no pending schema work.

It must **not** be presented as a releasable product yet. In priority order, the
release blockers are:

1. **D-02** finish the customer journey: wire the existing sign-in/registration
   screens to `/auth/*` (today «login» is a 400 ms stub that routes to chat), add
   checkout/order submission, order tracking and profile persistence, and connect
   the map to branch selection. Without them there is no product to release.
2. **D-01** put the client in version control and give the repository a remote —
   this also unblocks the iOS workflow, which has never run.
3. **D-03 / D-04** enable orders outside the `sofra_test` guard and give
   restaurants a way to accept them (dashboard has no orders UI).
4. **D-06 / D-05** real Android signing and an Apple decision for iOS
   (signed IPA/TestFlight requires paid enrolment).
5. **D-07 / D-08** catalogue text hygiene (1152 `sofra_test` items still carry raw
   markdown) and `/branches` performance.
6. Resolve the deferred external inputs (live WhatsApp/SMS delivery, Rank licence,
   PSP account) when the owner schedules them.
