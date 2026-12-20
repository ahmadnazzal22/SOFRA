# OpenCode Remaining E2E / Cross-System Integration Closure Report

**Date:** 2026-11-28  
**Purpose:** re-verify the remaining E2E, Admin-integration and cross-system gaps using fresh evidence, close only OpenCode-owned defects, and preserve an honest production-readiness decision.  
**Scope:** OpenCode-owned Admin Dashboard backend/frontend, non-bot Flutter client, order truth/final amount, promotions/discounts, loyalty ledger/review, order records/contracts, and the owned pricing console. Bot/Qoder, finance/PayTabs/payment/refund/settlement/COD execution, canonical shared Auth/Admin surfaces, shared/production databases, Docker/production settings, activation and provider actions remain outside ownership.  
**Evidence rule:** `CLOSED` means implemented and directly verified in the named owned scope. `BLOCKED` means an external harness/timing or canonical-owner defect remains. `OUT OF OWNERSHIP` means another owner owns the work. `NOT APPLICABLE` means no approved requirement exists or the action is intentionally excluded/forbidden.  
**Production readiness: `NO`.** See §10.

## 1. Re-verified inputs and authoritative decisions

This report rechecks:

- `backend/docs/OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md`
- `backend/docs/OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md`
- `backend/docs/OPENCODE_LOYALTY_ADMIN_PRIVACY_GAP_CLOSURE_REPORT.md`
- Admin E2E evidence (`35 passed / 4 failed` historical) and Admin integration evidence (`79 passed / 1 failed` historical).

Historical results were treated as inputs, not assumptions. The following prior decisions remain authoritative and were not reopened:

- Trusted payment fact is the persisted local `orders.payment_status == "paid"`; raw provider/client responses are not award facts.
- Awarded points remain after partial/full refund; no reverse-on-refund was invented.
- Review decisions are only `KEEP_POINTS` and `REVERSE_POINTS`; no loyalty permission/role was invented.
- Phone-reveal key is exactly `admin.users.phone.reveal`, seeded with zero grants; default masking, reason validation and masked audit remain closed.
- Reviewer/grantee appointments are deferred owner actions; they do not block engineering or tests.
- No bot/Qoder, payment execution, refund, settlement, financial ledger, COD, MFA/shared auth, shared database or production setting was changed.

Supersessions recorded here:

- The prior `D-21` classification (`OUT OF OWNERSHIP`) is superseded: the historical Admin JWT failure was signature tampering at `tests/test_auth_services.py:136`, not a canonical `now=1120` expiry defect. Root cause was in owned Admin Dashboard `backend/app/services/tokens.py`; it is now `CLOSED`.
- The prior `D-27` classification (`NOT APPLICABLE`) is superseded for this round: non-bot Flutter cross-system client gaps were explicitly in scope and are now `CLOSED` for the fixes listed in §4.

## 2. Baseline and final HEADs

| Repository | Baseline HEAD | Final HEAD |
|---|---|---|
| `C:\dev\SOFRA` | `2c893c071228bc9effe8c988757d7cab1f0e11d3` | unchanged |
| `C:\dev\SOFRA-admin-dashboard` | `1617fe5589cf243cf052e1ca7aafa8f41b312a00` | unchanged |
| `C:\dev\SOFRA-flutter-app` | `13a553378d0cc4dab8b93f07c8a4c1bd94d2a959` | unchanged |

All work remains uncommitted/untracked. All pre-existing user work was preserved.

## 3. Verification evidence: before and after

| Gate | Historical / baseline | Re-verified result in this round |
|---|---|---|
| Canonical backend full `pytest -q` | `1324 passed, 4 skipped` | `1 failed, 1332 passed, 4 skipped, 621 warnings in 1004.24s (0:16:44)`. The single failure is finance scheduler test `tests/finance/test_scheduler_postgres_concurrency.py::test_advisory_lock_is_released_when_the_connection_closes`; it reproduces in isolation and is `OUT OF OWNERSHIP` (§5). |
| Backend focused permission/migration suite | `13 passed` | `35 passed, 621 warnings in 29.32s` on an ephemeral PostgreSQL lineage. |
| Canonical cross-system pytest suite | not previously run in this closure | `144 passed, 621 warnings in 127.07s` on an isolated lineage. |
| Admin phone HTTP privacy suite | `10 passed` | `10 passed, 621 warnings in 4.10s` after migrating the canonical head to ephemeral database `sofra_test`. |
| Admin backend integration lineage | `79 passed, 1 failed` (JWT tampering) | Focused auth + partner lineage: `29 passed, 621 warnings in 10.45s`; JWT-only: `2 passed in 1.37s`. |
| Admin TypeScript / lint / build | clean | `npx tsc --noEmit`, `npm run lint`, `npm run build` clean/successful after frontend E2E edits. |
| Changed Admin Python static checks | clean | `ruff check` → `All checks passed!`; `py_compile` clean for `tokens.py`, `partner.py`, `test_auth_services.py`, `test_partner_routes.py`. |
| Flutter static analysis | not part of prior closure | `flutter analyze` → `No issues found!`. |
| Flutter full suite | not part of prior closure | `149 passed, 1 skipped`; skip is the opt-in `test/live_quote_journey_test.dart` requiring `SOFRA_LIVE_*` environment values. |
| Admin Playwright isolated E2E | `35 passed, 4 failed` | Baseline this round `38 passed, 1 failed` (menu price refresh); after canary fix `38 passed, 1 failed` (category creation); after broad commit fix `38 passed, 1 failed` (expired-token sign-in timeout). Focused isolated rerun of that exact case: `1 passed`. The phone-canary, menu price and menu category cases all passed in the final full run. |

Warnings are pre-existing `pytest-asyncio`, `deepeval` and `langsmith` deprecation warnings. All backend gates used the repository virtual environment, not the global interpreter.

## 4. Root causes and owned fixes

### E-01 — Phone-canary E2E defect (`CLOSED`)

The historical assertion `••••••01 must not be rendered` used an already-masked API value as a raw-phone canary, so the display value was guaranteed to be found in the rendered DOM. `e2e/dashboard.spec.ts` now uses the known seeded raw values (`OWNER.phone`, `MENU_STAFF.phone`) as canaries and separately asserts that `/auth/me` and staff-list values are masked. No masking behavior was weakened. Final E2E phone test passed.

### E-05 — Immediate catalog reload race (`CLOSED`)

`backend/app/db/session.py::get_db` commits after `yield`; FastAPI finalizes generator dependencies after the response is sent. An immediate dashboard reload after a successful 200 could therefore read the pre-mutation snapshot. The first observed failure was the price refresh at `e2e/menu.spec.ts:99`; after fixing only that path, the same race appeared on category creation at `e2e/menu.spec.ts:74`. All 13 successful partner mutation endpoints in `backend/app/api/routes/partner.py` now call `session.commit()` before returning, and `backend/tests/test_partner_routes.py` asserts immediate price visibility. Final E2E menu creation/category/item/price case passed.

### E-06 — Admin JWT signature-tampering flake (`CLOSED`)

`backend/app/services/tokens.py` used lenient `base64.urlsafe_b64decode`. A 32-byte HS256 signature encodes to 43 base64url characters; the final character has unused bits, so a neighboring alphabet character can decode to identical bytes. This made signature tampering non-deterministically accepted (~5–6% flake). The decoder now uses `validate=True` and re-encodes to require canonical base64url. A deterministic regression test mutates the final character of a known signature. JWT-only tests: `2 passed`; focused auth + partner lineage: `29 passed`.

### E-02/E-03/E-04/E-07 — Sign-in timing family (`BLOCKED`)

Historical menu-staff, dashboard-overview and locale-reload timeouts did not recur in the final full run. A different sign-in case, `auth.spec.ts:55` (expired token), timed out at `helpers.ts:37` in the final full run, while the identical helper/account passed in adjacent cases and a focused isolated rerun passed in `1 passed (10.3s)`. No application behavior was changed and no Playwright timeout was raised (`playwright.config.ts` remains `timeout: 60_000`, `expect.timeout: 10_000`). This remains an external harness/timing gap, not a proven owned product defect.

### M1 — Canonical quote handle precedence (`CLOSED`)

Canonical quote confirmation is fingerprint/expiry bound (`quote_fingerprint`, `issued_at`, `expires_at`); the legacy opaque `quote_id` is not the canonical handle. `orders_repository.dart` reads `X-Quote-Fingerprint` / `X-Quote-Expires-At`, and `order_flow_controller.dart` prefers the canonical fingerprint while retaining legacy fallback. The opt-in live journey now asserts the canonical handle.

### M2 — Idempotency-key conflict classification (`CLOSED`)

The canonical message `This Idempotency-Key was already used with a different request.` was being treated as a consumed quote. It now maps to `QuoteValidity.changed`; the persisted idempotency key remains stable so an ambiguous retry still maps to the same operation. Regression test added in `test/order_flow_test.dart`.

### M3 — Generic refresh failure handling (`CLOSED`)

The canonical `/auth/refresh` response `Refresh session is unavailable.` is intentionally generic. The Flutter client no longer claims a device conflict unless an explicit reuse marker is present, and an offline transport failure no longer destroys a still-valid token pair. Tests cover generic expiry, explicit reuse and offline preservation.

### M4 — Canonical `/auth/me` fixture shape (`CLOSED`)

The test harness now emits canonical fields (`id`, `phone_e164`, `status`, `phone_verified_at`, `global_role`). Optional `full_name` / `email` fields are used only in explicit tolerant-parser tests.

### M5/M6 — Out-of-scope surfaces

M5 canonical documentation describes phone masking/reveal routes/files that do not exist in the canonical backend; raw canonical phone surfaces are `OUT OF OWNERSHIP`. M6 promotion funding metadata is backend-internal; the Flutter client has no funding references, so there is no Flutter requirement (`NOT APPLICABLE`).

## 5. Reproducible full-backend failure outside ownership

`tests/finance/test_scheduler_postgres_concurrency.py::test_advisory_lock_is_released_when_the_connection_closes` fails deterministically in isolation (`1 failed, 621 warnings in 32.04s`). The test takes a session-scoped PostgreSQL advisory lock via `pg_try_advisory_lock`, then calls SQLAlchemy `Session.close()` and `Connection.close()`. With the default pool those calls return the backend connection to the pool rather than terminating its server session, so the session-scoped lock remains held when the assertion runs. The module's own autouse reset fixture terminates holders and disposes the pool only after the assertion.

This is finance/scheduler-owned test infrastructure, was not modified in this round, and posts no money movement. It is classified `OUT OF OWNERSHIP`; no assertion was deleted, weakened or given a longer timeout.

## 6. Complete gap classification register

### 6.1 Prior D-gaps (reverified; supersessions noted)

| ID | Gap | Classification | Evidence / disposition |
|---|---|---|---|
| D-01 | Earn gated on `delivered` only, not trusted payment | `CLOSED` | Loyalty service checks delivered + local paid; both event orders covered. |
| D-02 | Unconditional reversal on cancellation | `CLOSED` | Customer paths suppress loyalty withdrawal; store paths reverse pre-award benefits only; earn blocks reversal. |
| D-03 | Delivery-discount funder/source metadata absent | `CLOSED` | Funding fields, validation, constraints and snapshots implemented. |
| D-03a | Earlier creator-based cost wording | `CLOSED` | Superseded by per-campaign source selection. |
| D-04 | No dedicated loyalty-ledger suite | `CLOSED` | `test_loyalty_ledger.py` covers idempotency, caps, append-only, concurrency and decisions. |
| D-05 | Expiry ledger entries lack audit event | `NOT APPLICABLE` | No approved requirement in this decision set. |
| D-06 | Concurrent duplicate-key race | `CLOSED` | Two-session ephemeral PostgreSQL test asserts one earn row. |
| D-07 | Full reversal after points are spent | `NOT APPLICABLE` | Approved policy preserves awarded points. |
| D-08 | `discount_total` excludes `delivery_discount` | `NOT APPLICABLE` | Separate fields remain authoritative. |
| D-09 | Promotion reversal rewording | `NOT APPLICABLE` | Redemption status reversal is idempotent; stored amounts stay immutable. |
| D-10 | Owned Admin raw-phone render surfaces | `CLOSED` | Boundary/render masking and E2E canary now verified. |
| D-11 | Missing Admin `/orders` and `/reports` pages | `NOT APPLICABLE` | No approved requirement in this decision set. |
| D-12 | Loyalty-review final decision and withdrawal | `CLOSED` | `KEEP_POINTS`/`REVERSE_POINTS`, designation gate, immutable audit and one linked reversal. |
| D-12a | Justification classification or penalty | `CLOSED` | No inference added; original text preserved. |
| D-12b | Operational reviewer designation | `CLOSED` | Authorization table intentionally seeded empty; appointment is a deferred owner action. |
| D-16 | Migration applied to shared/production database | `NOT APPLICABLE` | Additive revisions applied only to disposable PostgreSQL clusters. |
| D-17 | Default E2E harness uses integration lineage while webServer serves Admin Dashboard backend | `BLOCKED` | Structural mismatch remains; no current failure is proven to be caused by it. Harness alignment belongs to the harness owner. |
| D-18 | `••••••01 must not be rendered` E2E failure | `CLOSED` | Confirmed test defect: masked API value used as raw canary. Fixed with seeded raw canaries plus API masking assertions (E-01). |
| D-19 | Three E2E sign-in timeouts | `BLOCKED` | Historical cases did not recur, but final full run timed out at `helpers.ts:37` on another sign-in case; focused rerun passed. Harness timing not changed. |
| D-20 | Canonical Admin backend schema mismatch | `OUT OF OWNERSHIP` | Pre-existing canonical lineage defect (`brands.source_key`, permission catalog). |
| D-21 | Admin integration-lineage JWT failure | `CLOSED` | Superseded: owned lenient base64url decoder fixed; deterministic mutation test added; `2 passed`, `29 passed`. |
| D-22 | Global Python missing `prometheus_client` | `NOT APPLICABLE` | All gates use `backend/.venv/Scripts/python.exe`. |
| D-23 | Backend MFA/Auth/RBAC basics or auto grants | `NOT APPLICABLE` | Enforcement basics untouched; only approved zero-grant key seeded. |
| D-24 | Bot/assistant implementation, prompts, models or tests | `NOT APPLICABLE` | Explicitly out of scope; untouched. |
| D-25 | Four pending COD owner items | `OUT OF OWNERSHIP` | Freebuff COD execution; no rule invented. |
| D-26 | Deploy, activation, provider calls, production secrets | `NOT APPLICABLE` | Not authorized in this round. |
| D-27 | Flutter app changes or gates | `CLOSED` | Superseded for in-scope non-bot client gaps M1–M4; `flutter analyze` clean; `149 passed / 1 skipped`. |
| D-29 | Stale loyalty decision/closure wording | `CLOSED` | Decision, plan and historical reports reconciled. |
| D-30 | Non-delivery promotions must not carry funding | `CLOSED` | Schema, service, engine and DB constraint reject metadata. |
| D-31 | Legacy unfunded campaigns not backfilled or activated | `CLOSED` | Nullable legacy fields retained; activation/evaluation fail closed. |
| D-32 | Deterministic split with integer fils | `CLOSED` | Restaurant floored first, SOFRA residual; 1-fil test passes. |
| D-33 | Funding snapshot in order and redemption | `CLOSED` | Both snapshot paths tested. |
| D-34 | Use `created_by_user_id` as funder mapping | `NOT APPLICABLE` | Explicitly rejected; creator ID remains audit metadata. |
| D-35 | Finance ledger posting, journal accounts, settlement, tax | `OUT OF OWNERSHIP` | Freebuff/finance-owned. |
| D-36 | Freebuff consumption of funding metadata | `OUT OF OWNERSHIP` | Snapshot available for handoff; no worker activated. |
| D-37 | Refund execution, PayTabs and settlement | `OUT OF OWNERSHIP` | No provider, refund or settlement code touched. |
| D-38 | Server HTTP bodies exposed raw phones | `CLOSED` | `/auth/me`, staff list, invitation/user create/list masked; `10 passed` re-verified. |
| D-39 | Malformed/non-string phone values could echo | `CLOSED` | Both helpers return `?` and never echo raw input. |
| D-40 | Phone reveal for any role | `CLOSED` | Exact zero-grant key, live check, reason validation, masked audit and immediate revocation; grantees deferred. |
| D-40a | Protected key attached to a role or auto-granted | `CLOSED` | Store-role assignment rejected; no automatic grants. |
| D-41 | Canonical backend auth/admin/invitations/memberships/orders/courier surfaces | `OUT OF OWNERSHIP` | Different owner; handoff only. |
| D-42 | Canonical `app/manage/admin-console*.tsx` surfaces | `OUT OF OWNERSHIP` | Not edited; handoff only. |
| D-43 | Login phone input masked | `NOT APPLICABLE` | Intentional credential identifier. |

### 6.2 E-gaps from the current E2E / Admin integration evidence

| ID | Gap | Classification | Evidence / disposition |
|---|---|---|---|
| E-01 | Phone canary asserted a masked display value as raw phone | `CLOSED` | Seeded raw canaries added; API masking asserted; final E2E case passed. |
| E-02 | Menu-staff sign-in timeout | `BLOCKED` | Harness timing family; did not recur in final full run; no owned defect proven. |
| E-03 | Dashboard-overview sign-in timeout | `BLOCKED` | Harness timing family; did not recur in final full run. |
| E-04 | Language-survives-reload sign-in timeout | `BLOCKED` | Harness timing family; did not recur in final full run. |
| E-05 | Menu price/category reload after successful mutation returned stale data | `CLOSED` | Explicit commit in all 13 successful partner mutation endpoints; immediate-visibility assertion added; final E2E case passed. |
| E-06 | Admin JWT signature tampering could pass non-canonical base64url | `CLOSED` | Strict canonical decoder plus deterministic mutation test; `2 passed`, `29 passed`. |
| E-07 | Final full-run expired-token sign-in timeout at `helpers.ts:37` | `BLOCKED` | Same helper passed in adjacent cases and focused isolated rerun `1 passed`; no timeout raised and no application behavior changed. |

### 6.3 Cross-system M-gaps

| ID | Gap | Classification | Evidence / disposition |
|---|---|---|---|
| M1 | Flutter used legacy `quote_id` instead of canonical fingerprint handle | `CLOSED` | Fingerprint/expiry headers read and preferred; legacy fallback retained; live journey fixture updated. |
| M2 | Canonical idempotency conflict misclassified as consumed quote | `CLOSED` | Mapped to `changed`; regression test added. |
| M3 | Canonical generic refresh failure misclassified as device conflict | `CLOSED` | Explicit reuse marker required; offline tokens preserved; tests added. |
| M4 | Test harness `/auth/me` shape diverged from canonical DTO | `CLOSED` | Canonical fields emitted; optional fields only in explicit tolerant tests. |
| M5 | Canonical docs describe missing phone reveal/masking surfaces | `OUT OF OWNERSHIP` | Canonical backend/console raw-phone surfaces not edited. |
| M6 | Promotion funding metadata expected in Flutter | `NOT APPLICABLE` | Backend-internal metadata; no Flutter funding surface or approved requirement. |

### 6.4 New full-suite failure

| ID | Gap | Classification | Evidence / disposition |
|---|---|---|---|
| F-01 | Finance scheduler advisory-lock close test fails deterministically | `OUT OF OWNERSHIP` | Session-scoped lock remains on pooled connection; finance/scheduler-owned test infrastructure; reproduced in isolation; not modified. |

## 7. Skipped tests and non-weakening confirmation

- Canonical backend retains four Ollama tests skipped because `SOFRA_OLLAMA_MODEL` is not configured. They were not deleted or weakened.
- Flutter retains one opt-in live quote journey skip requiring `SOFRA_LIVE_*` environment values. Its assertions were updated to the canonical handle, not relaxed.
- No assertion was deleted, narrowed or given a longer timeout. `playwright.config.ts` still uses `timeout: 60_000` and `expect: { timeout: 10_000 }`.
- The focused rerun command was a temporary harness script outside the repositories; it did not edit repository harness or config files.

## 8. Owner actions still required

1. Align the default E2E harness lineage with the Admin Dashboard backend it serves (`D-17`) and resolve the sign-in timing family (`D-19`, `E-02`–`E-04`, `E-07`).
2. Resolve the finance scheduler advisory-lock test/pool semantics (`F-01`) in the finance-owned test suite.
3. Assign canonical backend/console ownership for `D-20`, `D-41`, `D-42` and `M5`.
4. Designate loyalty reviewers and name phone-reveal grantees; both tables are intentionally seeded empty.
5. Assign finance/freebuff consumption of funding snapshots and decide journal, settlement and tax treatment (`D-35`–`D-37`).
6. Give separate explicit approval before any shared-database migration, deploy, activation, provider contact, real payment/refund/message or production secret use.

## 9. Safety, isolation and Git confirmation

- All migrations and HTTP/browser gates used disposable PostgreSQL clusters; no `sofra_dev`, shared, staging-with-real-data or production database was contacted.
- No payment intent, capture, refund, settlement, payout, provider webhook, real message, production secret, deploy or activation was used.
- No bot/Qoder/assistant code, prompt, model, contract or test was changed.
- No shared Docker volume, production setting, service or credential was used.
- No `git add`, `commit`, `push`, `reset`, `checkout`, `clean`, `restore`, `rebase`, merge or history rewrite was executed. Only read-only `git status`, `git diff` and `git rev-parse` queries were used.
- HEADs remain at the baseline values in §2; all pre-existing uncommitted and untracked work remains present.

## 10. Production readiness

**`NO`.** Owned E2E defects (`E-01`, `E-05`, `E-06`) and in-scope Flutter cross-system defects (`M1`–`M4`) are closed with fresh evidence, but production readiness cannot be claimed because:

- `D-17` harness lineage alignment and the `D-19`/`E-02`–`E-04`/`E-07` sign-in timing family remain `BLOCKED`;
- `F-01` is a reproducible full-suite failure outside ownership;
- finance/canonical/canonical-doc raw-phone surfaces remain `OUT OF OWNERSHIP`;
- reviewer and grantee appointments are deferred owner actions;
- no activation, deploy, provider action or shared/production change was authorized or performed.

**Final classification:** owned closures are `CLOSED`; external harness/timing issues are `BLOCKED`; finance/canonical items are `OUT OF OWNERSHIP`; intentionally excluded items are `NOT APPLICABLE`; production readiness remains `NO`.
