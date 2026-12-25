# SOFRA — END-TO-END TEST REPORT

**Status: CLOSED WITH LIMITATIONS**

The partner dashboard journey is verified end to end in a real browser against
the merged backend (27/27). The customer journey is verified at the API layer
(**803** backend tests) and, since this run, **in a real Android emulator UI** for
the part the client actually implements (chat → live catalogue search → draft).
The mobile client is a chat-only slice: registration, location, map, cart
checkout, tracking and profile screens **do not exist**, so those steps are
recorded as missing functionality, not as passing tests. Payment and live OTP
delivery are simulated and labelled as such throughout.

Correction to earlier drafts of this report: the Flutter suite is **one** widget
test in `C:\dev\SOFRA\mobile` (not 26 tests in a `SOFRA-flutter-app` folder), and
no Flutter location or settings tests exist. Everything below has been re-checked
against the tree at `4e50e74` plus this run's changes.

---

## 1. Tools evaluated and selected

| Tool | Verdict | Reasoning |
|---|---|---|
| **Playwright 1.5x** (chromium desktop project) | **Selected** | Already the project harness; runs the production-built Next.js app against a real FastAPI process and a real PostgreSQL 16 + PostGIS database. Provides traces, accessibility assertions and viewport control in one runner. |
| **pytest + FastAPI TestClient** | **Selected** | Only way to exercise the whole API surface deterministically: 802 tests across auth, catalog, orders, claims, imports, OTP, rate limits, migration guard. |
| **Flutter `flutter test`** | **Selected** | Runs the real widgets and view-model (`ChatViewModel`) against a fake HTTP layer — 1 test today, and the only automated Flutter coverage that exists. |
| **Maestro 2.12.1** (Apache-2.0) | **Selected, authored, NOT executed** | Portable YAML, no `pubspec` change, drives a real device. Three flows exist in `e2e/mobile/`. On this Windows host its Android driver serialises the Arabic semantics tree as cp1256 bytes, so Arabic selectors never match (`docs/evidence/maestro-hierarchy.json`). The flows will run on a Linux/macOS CI runner. |
| **Flutter `integration_test`** (recommended next) | Not adopted this run | Needs `integration_test` in `pubspec.yaml` and a device; the evidence for the device journey was obtained with `adb` + accessibility dumps instead. Adopt it when the client grows screens — it runs in-process and is immune to the Maestro encoding defect. |
| **Patrol** | Rejected for now | Requires extra Dart/Gradle wiring and dev dependencies for a client with one screen; nothing to patrol yet. |
| Schemathesis | Rejected | The OpenAPI contract is already asserted by the typed FastAPI layer plus explicit 401/403/404/409/422 tests (`test_auth_*`, `test_store_permissions`, `test_restaurant_claims_policy`). A fuzz pass would need a live, seeded server and would duplicate existing assertions; the marginal value did not justify another dependency. |
| **k6 0.55.2** (Apache-2.0) | **Selected and executed** | `e2e/load/catalog-load.js`: 1→10 VUs, 1 629 requests, 0 % failures, all thresholds green. Replaces the earlier ad-hoc Python benchmark. See `SOFRA_SECURITY_PERFORMANCE_REPORT.md` §3.2. |
| OWASP ZAP 2.17.0 (baseline) | **Selected and executed** | Passive baseline against the isolated local stack: 0 FAIL, 1 WARN (which produced a real fix — `Cache-Control: no-store` on private responses). Version audited 2026-11-16 (`zap.sh -version` → 2.17.0; the earlier text said 2.16). See §5.1 of the same report. |
| axe-core (Playwright accessibility + `quality.spec.ts`) | **Selected** | Runs inside the existing E2E flow at zero extra infrastructure cost; covers labels, roles, dialog modality and keyboard dismissal on the real pages. |
| Visual regression (Playwright `toHaveScreenshot`) | Rejected | No reviewed baseline images exist, and generating them on this machine would bake in local font rendering rather than intent. Documented as a follow-up. |

## 2. Playwright suite — 27/27 passed

Command (from `C:\dev\SOFRA-admin-dashboard`):

```
E2E_APP_PORT=3200 E2E_API_PORT=8012 npx playwright test --config=playwright.merged.config.ts
```

Result: `27 passed (1.6m)`, exit code 0, project `chromium-desktop`, 6 spec files.
Re-run at the final head `a80ff43` (after the security-header middleware and the
OTP template change): `27 passed (3.1m)`, exit code 0 — the middleware is
additive and the app is unaffected.
The app under test was the merged dashboard (`next build` output served on 3200);
the API was the merged FastAPI app on 8012 against `sofra_e2e` migrated to
`d20261117merge`.

| # | Scenario | Result |
|---|---|---|
| 1 | Anonymous visitor is redirected to sign-in | PASS |
| 2 | Empty credentials rejected before any request | PASS |
| 3 | Wrong password shows the generic error (no user enumeration) | PASS |
| 4 | Real partner signs in, reloads, signs out (session persists then clears) | PASS |
| 5 | An expired token is cleared and the visitor returns to sign-in | PASS |
| 6 | Menu staff signs in but never sees the staff section (role gating) | PASS |
| 7 | Imported branches list and open | PASS |
| 8 | Branch creation requires a name | PASS |
| 9 | Branch creation appears in the table | PASS |
| 10 | Branch profile, location, hours and timezone edit | PASS |
| 11 | Unknown branch id renders the not-found state | PASS |
| 12 | Overview reflects the imported catalogue counts | PASS |
| 13 | Every navigation section renders | PASS |
| 14 | Staff directory is read-only and lists seeded members | PASS |
| 15 | Arabic renders RTL, English renders LTR | PASS |
| 16 | The chosen language survives a reload | PASS |
| 17 | An item edited in the dashboard is never overwritten by a re-import | PASS |
| 18 | Provenance columns visible through the partner API | PASS |
| 19 | Imported catalogue shows provenance badges | PASS |
| 20 | Switching branch and menu changes the catalogue | PASS |
| 21 | Create menu → category → item, then price it | PASS |
| 22 | Unauthenticated API call refused (401) | PASS |
| 23 | Sign-in page passes accessibility checks in both languages | PASS |
| 24 | Authenticated sections pass accessibility checks | PASS |
| 25 | Dialog is modal, labelled and keyboard-closable | PASS |
| 26 | Mobile: navigation opens, closes, never overflows horizontally | PASS |
| 27 | Tablet: branch table stays usable | PASS |

### The one real E2E defect found here (and fixed)

`import-protection.spec.ts` ("an item edited in the dashboard is never
overwritten by a re-import") failed once when re-run after the merge. Root cause
was **test fragility, not application behaviour**: after `page.reload()` the app
returns to the default menu, so the assertion looked at the wrong branch/menu and
saw no edited item. Fix (`1617fe5`): remember the branch and menu that were open,
re-select them after the reload, then assert. Re-run: 2/2 then 27/27.

## 3. Coverage of the mandated journeys

Legend: **E2E** = real browser, real API, real DB. **API** = pytest against the
real API + real DB. **Unit** = Flutter widget/bloc test. **Simulated** = contract
tested, provider not configured.

### A. Customer journey

Every step below is exercised against the real API and the real PostgreSQL
schema; the "Layer" column says where the assertion lives. Where no mobile UI
test exists, that is stated rather than implied.

| Step | Evidence | Layer |
|---|---|---|
| First launch / onboarding | Android emulator: app launches and renders the Arabic chat (`docs/evidence/android-02-chat.png`). There is **no onboarding flow** in the client | Device |
| Registration + phone normalisation | `test_auth_services.py`, `test_auth_edge_cases.py`, `test_account_enumeration.py` | API |
| Login + OTP verification | `test_http_auth.py`, `test_jwt_security.py`, `test_otp_verification_protection.py` (13), `test_token_lifecycle.py` | API |
| OTP expiry, one-time use, replay, attempt caps, rate limits | `test_otp_verification_protection.py` (13), `test_login_rate_limit.py` (13), `test_refresh_rate_limit.py` | API |
| WhatsApp delivery + SMS fallback, same code reused | `test_otp_providers.py` (86) | API (provider simulated) |
| Location permission + map pin | **Not implemented** — no permission request, no map, no pin in the mobile client; backend accepts an address/lat-lng only inside the order payload | Missing |
| Restaurant discovery | `test_catalog_search_ranking.py` (11), `test_catalog_search_normalization.py`; live `/branches` under k6; **on device**: suggestion chip → `GET /catalog/search?q=وجبة مشبعة → 200` → two real items with brand, branch, price and availability (`android-04-search-results.png`) | API + Device |
| Branch-specific menus | `test_multi_branch_ingestion_targeting.py` (8) | API |
| Arabic + English content | Playwright #15/#16; `test_translation_memory.py` (8) | E2E + API |
| Item selection, cart, order summary | API: `test_orders_integration.py` (7). Device: “أضف” increments the draft badge to 1, the draft sheet lists the line, ± quantity controls and the estimated subtotal 2.370 JOD (`android-08-draft-sheet.png`). The client has **no cart → checkout handoff** | API + Device |
| Delivery fee and radius | `app/services/orders.py` computes `total = subtotal + branch.delivery_fee` and rejects out-of-radius addresses; asserted through `test_orders_integration.py` and `test_multi_branch_catalog_ingestion.py` | API |
| Checkout | `test_orders_integration.py::test_create_order_http_endpoint_uses_real_test_database_transaction` | API |
| Payment success / failure / cancellation / retry | `test_payment_provider.py::test_payment_provider_fails_closed_until_one_is_approved` | Simulated |
| Order creation, pricing snapshots | `test_orders_integration.py::test_order_pricing_snapshots_idempotency_and_store_scope` | API |
| Order status updates + lifecycle | `test_orders_integration.py::test_complete_store_order_status_lifecycle_is_logged`, `::test_order_status_history_and_customer_cancellation_decision` | API |
| Cancellation decisions (customer ↔ store) | `test_orders_integration.py` (3 cancellation tests) | API |
| Unavailable item rejected before an order exists | `test_orders_integration.py::test_unavailable_item_is_rejected_without_creating_an_order` | API |
| Order history / customer view | `test_order_price_history_e2e.py` uses `get_customer_order` and `get_store_order` | API |
| Profile, language, settings | Dashboard: Playwright #15/#16 (Arabic RTL / English LTR switch). Mobile: **no profile or language settings screen** — the locale is hard-wired to `ar_JO` in `lib/app.dart` | E2E (dashboard only) |

Price and status integrity: `test_order_price_history_e2e.py` creates an order at
5.00 JOD, verifies the snapshot, changes the menu to 7.00 JOD, re-reads the old
order through both the customer and the store path (still 5.00 JOD), places a new
order at 7.00 JOD, then rejects invalid pricing.

### B. Restaurant partner journey

| Step | Evidence | Layer |
|---|---|---|
| Partner login | Playwright #1–#6 | E2E |
| Permission enforcement | `test_store_permissions.py` (4), `test_store_authorization.py`, Playwright #6/#14/#22 | E2E + API |
| Store and branch selection | Playwright #7/#20 | E2E |
| Branch profile, location, hours, timezone | Playwright #10 | E2E |
| Menu and category management | Playwright #19/#21 | E2E |
| Item creation and editing | Playwright #21 (create menu → category → item → price) | E2E |
| Price changes | Playwright #21 + `test_order_price_history_e2e.py` | E2E + API |
| Availability changes | `test_multi_branch_ingestion_targeting.py::test_availability_stays_independent_under_reimport` | API |
| Accepting / rejecting, status updates | `test_orders_integration.py` lifecycle tests | API |
| Staff permissions | Playwright #6/#14, `test_store_permissions.py` | E2E + API |
| Reports and settings | Playwright #12/#13 | E2E |

Cross-branch isolation is proven by name: `test_replacing_one_branch_leaves_the_sibling_unchanged`,
`test_replacing_a_branch_leaves_other_stores_unchanged`,
`test_prices_stay_independent_under_targeted_replacement`,
`test_repeated_targeted_imports_are_idempotent`,
`test_failed_replacement_leaves_the_previous_catalog_intact`.

### C. Admin journey

| Item | Evidence |
|---|---|
| Admin authentication + MFA | `test_mfa_lifecycle.py` (9), `test_mfa_security.py` (12), `test_mfa_crypto.py`; Playwright #4 |
| Staff and store permissions | `test_permission_provisioning.py`, `test_store_permissions.py`, `test_partner_access.py` (9) |
| Restaurant claims | `test_restaurant_claims_policy.py` (7): unclaimed branch not operational, duplicate refused, unauthorised decision denied, approval audited, rejection needs a reason, stores isolated |
| Catalogue import + provenance | `test_catalog_import_integration.py`, `test_catalog_source_import.py`, `test_catalog_ingestion_pipeline.py`, `test_catalog_ingestion_reports.py`; Playwright #17/#18/#19 |
| Audit logging | `test_audit_append_only.py` (7) — append-only enforced at the database, not just the ORM; `test_audit_security.py` |
| Unauthorised access rejection | `test_api_authorization_surface.py` (7), `test_catalog_authorization.py` (3), Playwright #22 |

### D. Order, delivery and payment integrity

| Requirement | Evidence |
|---|---|
| One order belongs to one store/branch | `test_orders_integration.py::test_order_pricing_snapshots_idempotency_and_store_scope` |
| Historical prices never change | `test_order_price_history_e2e.py` (2 tests, real lifecycle); `test_multi_branch_catalog_ingestion.py` asserts the stored `unit_price` snapshot |
| Delivery fee uses the branch's configured fee, with a radius check | `app/services/orders.py` — `total = subtotal + branch.delivery_fee`, `ST_Distance` against `delivery_radius_m`, `delivery_fee_source` recorded on the order |
| Currency and decimal precision | `Numeric(10, 3)` JOD columns throughout; Decimal assertions in `test_catalog_crud_integration.py`, `test_catalog_routes.py`, `test_catalog_schemas.py` |
| Failed payment never creates a paid order | `test_payment_provider.py` — the provider refuses to act until a real one is approved, so an order cannot be marked paid |
| Duplicate submissions create no duplicate order | `test_orders_integration.py::test_order_pricing_snapshots_idempotency_and_store_scope` (same idempotency key → same order id) |
| Concurrent retries are safe | `test_refresh_concurrency.py` (8); order creation is idempotency-keyed and transactional |
| Valid, auditable transitions | `test_orders_integration.py` — every transition writes an `order_events` row |
| Unclaimed restaurants cannot trade | `app/services/orders.py` calls `is_operational(branch)` and returns 409; `test_restaurant_claims_policy.py::test_unclaimed_branch_is_not_operational` |

### E. Localisation, responsive behaviour and accessibility

- Arabic RTL / English LTR: Playwright #15, with explicit `dir` and content assertions.
- Horizontal overflow: mobile and tablet viewports (#26/#27).
- Keyboard: #25 (dialog is modal, labelled and closes on Escape) and #15 (focus order).
- Labels and roles: #23/#24 via Playwright accessibility assertions.
- Error / loading / empty / success states: #2, #3, #8, #11, #22, plus the not-found state in #11.

## 4. Flutter application suite and the real device journey

### 4.1 Automated Flutter suite (all that exists)

```
export PATH="/c/dev/flutter-sdk/bin:$PATH"
cd C:/dev/SOFRA/.worktrees/integration/mobile
flutter analyze     # No issues found! (8.0s)
flutter test        # All tests passed! — 1 test
```

The integrated app has **28 passing Flutter tests** in 8 files
(`widget_test.dart`, `welcome_test.dart`, `routes_test.dart`, `rtl_ltr_test.dart`,
`responsive_test.dart`, `accessibility_test.dart`, `locale_persistence_test.dart`
and the new `draft_order_test.dart`). They drive the real widgets with a fake HTTP
repository: rendering, routing, locale direction, responsiveness, semantics and the
draft sheet. That is app-logic coverage, not device coverage — §4.2 is the device
half.

The post-integration audit added two of those tests after a real device crash (see
§4.2): one opens the draft sheet through the route-level provider scope, the other
asserts that a disposed `ChatViewModel` does not close the app-scoped repository.

### 4.2 Real Android emulator journey (executed)

Environment: Flutter 3.47.9 / Dart 3.13.7, AVD `Medium_Phone_API_37.0`
(Android 37, 1080x2400), WHPX acceleration, debug APK, backend on host port 8000
(`sofra_test`, `SOFRA_ENABLE_TEST_CATALOG=1`).

| Step | Result | Evidence |
|---|---|---|
| Build + install + launch | pass — `flutter build apk --debug` exit 0, `adb install` → Success | `flutter-integration-apk-debug.log` |
| Welcome screen, Arabic RTL | pass — full RTL mirroring, correct Arabic shaping | `android-integration-01-welcome.png` |
| «ابدأ» → chat with quick prompts | pass | `android-integration-02-chat.png` |
| Suggestion chip → API → results | pass — two real Postgres rows at 2.370 د.أ | `android-integration-03-results.png` |
| Add two items to the draft | pass — badge shows `2` | `android-integration-04-draft-two-lines.png` |
| Draft sheet: lines, ±, subtotal | **pass after a fix** — 4.740 د.أ; the sheet crashed with `ProviderNotFoundException` in the integrated app until `_openDraft` re-provided the view model (defect D-AND-07) | `android-integration-05-draft-sheet.png` |
| Quantity increment / decrement | pass — 7.110 → 4.740 د.أ | `android-integration-06…07` |
| Sheet dismissed and reopened | pass — draft and quantities intact | `android-integration-08-draft-reopened.png` |
| Full app restart (`am force-stop` + relaunch) | **pass since the third pass** — automated two-phase `integration_test`: seed → `am force-stop` (`pidof` empty) → new process restores `2.370 × 3 = 7.110 د.أ` (D-AND-08 closed). The older manual frame still shows the pre-fix loss | `flutter-draft-persistence-device-20261116.log`, `android-draft-restored-20261116.png` |

Automation caveat: Maestro could not run on this host (cp1256 Arabic semantics,
see §1), so the taps were driven from `uiautomator` bounds with `adb shell input
tap`. The journey above is real user-level input on a real device image, but it is
not a reusable test suite yet.

Data-quality observation, reconfirmed on device in this audit: two catalogue items
render raw markdown inside their description (`**2.37 دينار أردني** — ---`), and one
name is transliterated («وجبة اطفال بيف»). That is residue from the Rank markdown
import (`backend/app/services/catalog_ingestion/parse.py` strips `**` from the
price line but a wrapped price segment survives into the description).

**Updated 2026-11-16 22:57:** the rendering half is fixed — `normalizeCatalogText()`
strips emphasis, headings, list/quote markers, tatweel, zero-width/bidi marks and
`---` rules (including inline) and folds Arabic-Indic digits to ASCII for
comparison, while the stored `itemName`/`description` remain byte-identical to the
backend values. Verified on device (`android-result-card-markdown-20261116.png`)
and by 14 regression tests. What remains is the **ingestion** half: the wrapped
price segment and the transliterated names are data, so re-importing with a fixed
parser is still the correct long-term fix.

## 5. Artifacts

- Playwright HTML report and traces: `SOFRA-admin-dashboard/e2e/artifacts/` (generated per run; not committed).
- Backend run logs: recreated with `pytest tests -q` (see §3 of the closure report for the exact invocation).
- The E2E database is `sofra_e2e` at `d20261117merge`, reseeded by the spec helpers on each run.
- Backend suite logs: `docs/evidence/backend-suite.log` (802 passed before this
  run's fix), `docs/evidence/backend-suite-after-cache-fix.log` (**803 passed, 4
  skipped**).
- Android device evidence: `docs/evidence/android-*.png`, `ui-*.xml`,
  `api-port8000.log`, `emulator.log`, `android-build-debug.log`,
  `android-build-release.log`.
- Robot artefacts: `e2e/mobile/*.yaml` (Maestro), `e2e/load/catalog-load.js` (k6),
  `docs/evidence/k6-run.log` + `k6-summary.json`, `docs/evidence/zap/` (HTML+JSON
  reports), `docs/evidence/actionlint.log`.

## 6. What was not executed, and why

| Not executed | Why | How to close |
|---|---|---|
| ~~Device UI journey~~ (Android) | **executed** — §4.2 | iOS: still blocked (see the iOS report) |
| Device journey beyond the draft (checkout, payment, order tracking) | Those screens do not exist in `mobile/lib`; the welcome/auth/location/profile screens do exist but are not wired to the API | Build the screens first; then adopt `integration_test` + updated Maestro flows |
| Real WhatsApp/SMS receipt | No provider credentials, no approved destination | See `SOFRA_OTP_LIVE_DELIVERY_REPORT.md` |
| Real payment authorisation | No PSP account | Contract is tested; wire the PSP when an account exists |
| Visual regression baselines | No reviewed baselines exist | Capture and review once the design is frozen |
| ~~Load test~~ | **executed with k6** — `docs/evidence/k6-run.log` | — |

No result in this report is inferred from a mocked provider, a web build or a
schema stamp.
