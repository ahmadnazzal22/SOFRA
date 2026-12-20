# SOFRA Credentials, Permissions & UI — Final Verification Report

Date: 2026-11-27  
Repositories:

- Backend: `C:\dev\SOFRA` (HEAD `2c893c071228bc9effe8c988757d7cab1f0e11d3`)
- Admin Dashboard: `C:\dev\SOFRA-admin-dashboard` (HEAD `1617fe5589cf243cf052e1ca7aafa8f41b312a00`)
- Flutter App: `C:\dev\SOFRA-flutter-app` (HEAD `13a553378d0cc4dab8b93f07c8a4c1bd94d2a959`)

Scope: PayTabs credential/configuration audit, `finance.refund.approve` permission audit, Admin Dashboard and Flutter UI regression/integration verification. No bot/assistant code, prompts, models, tool orchestration, memory, or bot tests were touched. No real payments/refunds, production credentials, deployments, shared databases, Docker volumes/services, or Git index/destructive operations were used. No secret values are printed or copied into this report.

## 1. Readiness labels

| Gate | State | Basis |
| --- | --- | --- |
| **Local Verified — Backend credentials/RBAC** | **YES** | Code audit, safe presence/status-only env check, tracked-file secret scan, and 109 targeted backend tests passed |
| **Local Verified — Admin Dashboard** | **YES** | Typecheck, lint, build clean; 32/32 Playwright tests passed in two consecutive full runs on an isolated disposable database |
| **Local Verified — Flutter** | **YES** | `flutter analyze` clean; full suite 146 passed / 1 skipped; targeted regressions 45 passed |
| **Device Verified — Android / physical device** | **NO** | No Android emulator or physical device detected; only Windows, Chrome, and Edge were available |
| **Browser/E2E Verified — Admin** | **YES** | Chromium desktop, Arabic RTL and English LTR, accessibility, mobile/tablet responsive checks, auth/branch/menu/finance-gating specs |
| **PayTabs Sandbox Verified** | **NO** | Real provider calls were explicitly out of scope; no sandbox or production credential was activated |
| **Operationally Activated** | **NO** | No credentials, scheduler, deployment, environment activation, real payment, or real refund was performed |
| **Production Ready** | **NO** | Pending sandbox verification, credential injection, owner decisions on two Freebuff-owned items, stale external docs, merged-backend bot dependency, and Android device verification |

---

## 2. PayTabs configuration audit

### 2.1 Required variables and read sites

| Variable | Read/validation location | Result |
| --- | --- | --- |
| `PAYTABS_ENABLED` | `backend/app/services/payments.py:97-102`; `backend/app/core/security_settings.py:33-37` | Required true-like flag (`1/true/yes`; startup also accepts `on`). Absent locally. |
| `PAYTABS_PROFILE_ID` | `payments.py:97-102`, `210-217` | Required non-empty when enabled. Absent locally. |
| `PAYTABS_SERVER_KEY` | `payments.py:97-102`, `210-224`; `finance/webhooks.py:256-262` | Required non-empty when enabled; also used as webhook HMAC fallback. Absent locally. |
| `PAYTABS_REGION` | `payments.py:105-114` | Allowlist `{jordan,sa,uae,egypt,global}`, default `jordan`. Absent locally → default. |

Safe local status check (values never emitted):

```powershell
$n=@('PAYTABS_ENABLED','PAYTABS_PROFILE_ID','PAYTABS_SERVER_KEY','PAYTABS_REGION')
$m=@{}; $envPath='C:\dev\SOFRA\backend\.env'
if(Test-Path -LiteralPath $envPath){
  foreach($l in Get-Content -LiteralPath $envPath){
    if($l -match '^\s*([A-Za-z_]\w*)\s*=\s*(.*?)\s*$'){ $m[$matches[1]]=$matches[2] }
  }
}
foreach($x in $n){
  $inFile=$m.ContainsKey($x)
  $v=if($inFile){$m[$x]}else{[System.Environment]::GetEnvironmentVariable($x)}
  '{0}: present={1}; blankOrAbsent={2}' -f $x,($inFile -or ($null -ne $v)),[string]::IsNullOrWhiteSpace($v)
}
```

Result:

```text
PAYTABS_ENABLED: present=False; blankOrAbsent=True; shape=blank
PAYTABS_PROFILE_ID: present=False; blankOrAbsent=True; shape=n/a
PAYTABS_SERVER_KEY: present=False; blankOrAbsent=True; shape=n/a
PAYTABS_REGION: present=False; blankOrAbsent=True; shape=blank-default
```

### 2.2 Fail-closed behavior

- `get_payment_provider()` re-checks `_paytabs_configured()` and raises `PaymentProviderNotConfigured("No payment provider has been approved or configured.")` (`payments.py:210-217`, `443-448`).
- Customer Visa start returns HTTP 503 with a stable message when unconfigured (`app/api/routes/finance.py:348-351`).
- PayTabs IPN resolves the webhook secret first and fails closed with 503 if missing (`finance.py:511-513`, `finance/webhooks.py:256-262`).
- Startup validation runs via `enforce_security_settings()` (`app/main.py:76-84`); in strict/production mode it requires profile + server key when `PAYTABS_ENABLED` is truthy. Errors mention variable names only.
- `SOFRA_TESTING=1` bypasses strict startup checks for isolated tests.

### 2.3 Secret leakage review

Protections found:

- Global log redaction covers env values whose names contain `SECRET|KEY|TOKEN|PASSWORD|PASSWD`, plus header/credential/PII/card patterns (`app/core/logging.py:24-76`, `79-96`, `102-156`).
- Structured and exception logs are redacted recursively.
- Finance service uses `_safe_detail()` and bounded redacted `last_error` (`finance/service.py:165-176`, `370-405`, `1370-1371`).
- Webhook responses use an allowlist that excludes raw body, signature, and last error (`finance.py:96-114`).
- Admin audit details use an allowlist and key redaction (`admin.py:55-69`, `750-755`).
- Generic `PaymentProviderError` handler returns a fixed message: provider text is not echoed (`main.py:187-196`).

Residual gap requiring Freebuff owner decision (not changed):

- `app/api/routes/finance.py:352-353` catches `PaymentProviderError` on the customer Visa-start path and returns `detail=str(exc)`. Provider errors are constructed from `httpx.HTTPError` and provider response text (`payments.py:269-278`, `328-341`, `376-385`, `419-422`), while the generic handler explicitly states provider text can echo credentials. No concrete leaked secret was observed, but this bypass is inconsistent with the global redaction policy. **Owner: Freebuff.** Recommendation: return the same stable 502 message as `main.py:187-196` and keep details in redacted logs only.

### 2.4 Sandbox/production separation

- No code-level sandbox flag or sandbox host exists; `PAYTABS_REGION` maps only to production PayTabs hosts (`payments.py:105-114`).
- The `test` payment/webhook adapter is available only under `SOFRA_ENVIRONMENT=test` and must be explicitly registered (`finance/webhooks.py:239`, `357-378`; `finance/service.py:446-453`).
- Migration target guard blocks `SOFRA_TESTING` and requires an explicit isolated database target (`app/db/migration_target.py:49-85`).
- No real PayTabs call was made; prior completion reports also record sandbox verification as outstanding.

Additional configuration gap requiring Freebuff owner decision (not changed):

- Unknown `PAYTABS_REGION` values fall back to `jordan` (`payments.py:105-114`) instead of failing closed. This can misroute a configured provider. **Owner: Freebuff.**

### 2.5 Templates and documentation

- `backend/.env.example:27-33` correctly lists all required names with disabled/blank defaults.
- `C:\dev\SOFRA\.env.example` contains no PayTabs variables; backend loads only `backend/.env` (`backend/app/core/env_loader.py`).
- Stale names were found in `docs/archive/2026-11-20-financial-research/05-component-assessment.md`, `docs/archive/2026-11-20-financial-research/08-freebuff-handoff.md`, and older reports: `PAYMENTS_PROVIDER`, `PAYTABS_API_URL`. No code reads them. These are documentation-only defects and were not rewritten because they sit in Freebuff financial handoff material.
- `backend/docs/external_integrations.md:33-51` correctly documents the activation names and 503 fail-closed behavior.

### 2.6 Git-tracked secret scan

Safe scan classified assignments by label and printed only `file:line [category]`; no values were emitted.

```powershell
$root='C:\dev\SOFRA'; $files = git -C $root ls-files
$patterns=@(
  @{Label='nonempty_paytabs_server_key';Re='PAYTABS_SERVER_KEY\s*=\s*\S'},
  @{Label='nonempty_paytabs_profile_id';Re='PAYTABS_PROFILE_ID\s*=\s*\S'},
  @{Label='nonempty_jwt_signing_secret';Re='AUTH_JWT_SIGNING_SECRET\s*=\s*\S'},
  @{Label='nonempty_otp_hmac_secret';Re='AUTH_OTP_HMAC_SECRET\s*=\s*\S'},
  @{Label='nonempty_mfa_encryption_key';Re='AUTH_MFA_ENCRYPTION_KEY\s*=\s*\S'}
)
foreach($f in $files){ ... }  # prints path + line number + label only
```

Result: `scan_complete` with **no non-empty secret assignments** reported in Git-tracked files. The `.env.example` placeholders are blank. No secret was requested from the user or extracted from any external system.

---

## 3. `finance.refund.approve` permission audit

### 3.1 Catalog and role matrix

- Definition: `backend/app/services/finance/permissions.py:22-38` (`REFUND_APPROVE`).
- Role matrix: `permissions.py:44-68`; migration snapshot: `backend/migrations/versions/e20261121_finance_core.py:25-56`, `637-660`.
- Migration grants are additive/idempotent (`ON CONFLICT DO NOTHING`); they do not override a deliberate admin revocation.

| Actor | `finance.refund.approve` | Notes |
| --- | --- | --- |
| Store `owner` | Granted | May approve/process only refunds whose order belongs to that store |
| `manager` | Not granted | Denied by scoped permission check |
| `order_staff` | Not granted | Denied |
| `menu_staff` | Not granted | Denied |
| Customer | No store role | Denied |
| Global admin | Bypass via central-admin check | `authorization.py:49-55`; central admin endpoints are separate |

Important scope clarification: the requirement to prevent Store Owners from “admin operations” is satisfied for central operations (reconcile, resolve, settlement approval, audit reading). Store Owners intentionally retain store-scoped refund approval/processing for their own store; they cannot access another store’s refund.

### 3.2 Sensitive endpoint matrix

| Endpoint | Authorization | IDOR / evidence enforcement |
| --- | --- | --- |
| `POST /finance/refunds/{id}/approve` | `get_current_user` + scoped `REFUND_APPROVE` | Store derived from refund → order (`finance.py:121-125`, `161-165`, `676-685`) |
| `POST /finance/refunds/{id}/process` | `get_current_user` + scoped `REFUND_APPROVE` | Caller-supplied reference ignored; provider-backed submission/verification (`finance.py:688-709`) |
| `POST /finance/refunds/{id}/reconcile` | `get_admin_user` only | Service re-queries provider and binds cart/amount/currency (`service.py:2096-2127`) |
| `POST /finance/refunds/{id}/resolve` | `get_admin_user` only | Operator reference is a query key only; provider verification required before posting (`service.py:2129-2171`) |
| `POST /finance/payment-intents/{id}/reconcile` | `get_current_user` + `PAYMENT_MANAGE` | Store derived from intent; body status untrusted; provider re-query |
| `POST /finance/provider/reconciliation` | `get_admin_user` | Bounded sweeps only |
| `POST /finance/webhooks/paytabs` | HMAC, no JWT | Raw-body HMAC, freshness, `tran_ref` binding, dedupe |
| Settlement/COD/income-expense approvals | `get_admin_user` | Not delegable to store roles |
| `GET /admin/audit-log` | `get_admin_user` | Allowlisted detail fields only |

No caller-supplied provider reference or status is treated as proof of a refund. Admin UI permissions are never accepted as backend authorization; all checks are server-side via `authorization.py` and route dependencies.

### 3.3 Grant / revoke / review documentation

A standalone runbook was added because none existed:

- `backend/docs/finance_refund_permission_runbook.md`

It documents:

- `GET /admin/stores/{store_id}/roles` and `GET /admin/permissions` for review.
- `PUT /admin/store-roles/{role_id}/permissions` as a **full replacement**; revoke means submit the set without `finance.refund.approve`.
- `memberships.manage` is non-assignable and rejected with 422.
- Verification via role re-read and `GET /admin/audit-log?event_type=admin.store_role.permissions_changed`.
- Pre-activation review checklist and matrix-parity regression command.

### 3.4 Backend verification commands and results

Executed with the backend virtual environment (global Python lacks `prometheus_client`):

```powershell
& 'C:\dev\SOFRA\backend\.venv\Scripts\python.exe' -m pytest -q `
  tests/finance/test_rbac_idor_postgres.py `
  tests/finance/test_paytabs_contract.py `
  tests/test_phase4_logging_redaction.py `
  tests/test_phase4_startup_security.py `
  tests/test_api_authorization_surface.py `
  tests/test_permission_provisioning.py `
  tests/test_store_authorization.py `
  tests/test_http_auth.py `
  -p no:cacheprovider --disable-warnings
```

Result:

```text
109 passed, 621 warnings in 283.28s (0:04:43)
```

The finance RBAC/IDOR module uses an ephemeral PostgreSQL cluster on a random loopback port and never contacts `sofra_dev` or a shared database. Coverage included: code/migration/DB matrix parity, admin allow, owner own-store allow, manager deny, staff/customer deny, cross-store 403, COD actor binding, webhook binding/replay, provider-backed refund HTTP boundary, resolution, and log redaction.

Prior full-suite evidence remains authoritative and was not invalidated: `1168 passed, 4 skipped, 621 warnings in 693.36s`; Ruff clean; compileall clean; Alembic single head `l20261126financecustody`.

---

## 4. Admin Dashboard verification

### 4.1 Static gates

Commands and results from `C:\dev\SOFRA-admin-dashboard`:

```text
npx tsc --noEmit    → no output / exit 0
npm run lint        → clean / exit 0
npm run build       → successful; Next.js 16.4.5; 14 routes generated
```

The build output includes `/`, `/audit`, `/branches`, `/branches/[branchId]`, `/finance`, `/login`, `/loyalty`, `/menu`, `/promotions`, `/settings`, `/staff`.

### 4.2 Isolated E2E environment

A disposable PostgreSQL 18 cluster was created in an OS temp directory on `127.0.0.1:55432`; only role `sofra` and database `sofra_e2e` were created. The integration backend lineage was migrated with `SOFRA_MIGRATION_DATABASE=sofra_e2e`, seeded with `scripts/seed_e2e_environment.py`, and the restaurant dataset was imported with `scripts/import_restaurant_data.py apply`.

```text
alembic upgrade head        → completed to single head
seed_e2e_environment.py     → store_id=83321265-a370-4bff-8d9b-8d6029162d9a
import_restaurant_data.py   → applied 2270, skipped 10, conflicts 0, failures 0
```

The cluster was stopped and removed after verification; ports 55432, 8010, and 3100 were confirmed free. No Docker daemon or shared service was touched.

### 4.3 E2E results

```powershell
npm run test:e2e
```

Two consecutive full runs after fixes:

```text
32 passed (1.6m)
32 passed (2.5m)
```

Executed coverage:

- Auth: anonymous redirect, empty credentials, generic wrong-password error, real sign-in/reload/sign-out, expired token clearing, menu-staff sign-in with hidden staff section.
- Branches: imported list/detail, validation, create, profile/location/hours/timezone editing, unknown-branch not-found state.
- Dashboard shell: overview, all navigation sections, read-only staff directory, AR↔EN RTL/LTR switch, locale persistence.
- Import protection: manual edit survives re-import; provenance visible through partner API.
- Insight gating: finance/loyalty/promotions/audit behind canonical permissions; allowlisted DTO fields only; store finance users cannot open admin audit; canonical payment-state labels.
- Menu/catalog: provenance badges, branch/menu switching, create menu/category/item/price, unauthenticated API refusal.
- Quality: axe serious/critical gates in both languages, modal dialog semantics, mobile 390×844 navigation without horizontal overflow, tablet 820×1180 table usability.

### 4.4 Defects found and fixed in Admin scope

1. **Sign-in navigation race** — `app/login/page.tsx` navigated to `/` immediately after storing tokens, before `/auth/me` confirmed the session. The shell could mount hidden and be redirected back to login. Removed the duplicate `router.replace("/")`; the existing authenticated-status effect now owns navigation. This eliminated the intermittent `#main-content hidden` failure.
2. **Repeatable opening-hours test** — `e2e/branches.spec.ts` derived a “fresh” time from row count, which collided with existing intervals on reused databases. It now selects a time absent from the rendered opening-hours table.
3. **Lint scanned generated Playwright report assets** — `eslint.config.mjs` now ignores `e2e/artifacts/**`. Lint is clean again.

### 4.5 Admin integration caveats

- The Admin worktree backend (`SOFRA-admin-dashboard\backend`) contains auth/admin/partner routers only; finance, loyalty, promotions, orders, courier, notifications, and MFA routes live in the canonical backend. The insight specs use route mocks/canaries; they verify gating, DTO allowlisting, and state labels, **not** live finance/loyalty/promotion transactions.
- `playwright.merged.config.ts` points at `C:\dev\SOFRA\.worktrees\integration\backend`, but that backend cannot start in this environment because `pydantic_ai` is not installed. Installing it would touch the bot dependency surface and was intentionally not done. The standard config was used successfully.
- MFA UI flow is not covered by the available E2E specs. Backend MFA endpoints and migration exist; administrative MFA UI activation still needs an appropriate test environment/decision.
- No production UI mock dataset was found; canaries/fakes are confined to E2E specs and seeded disposable accounts.

---

## 5. Flutter UI regression verification

### 5.1 Commands and results

From `C:\dev\SOFRA-flutter-app` with Flutter 3.47.9 / Dart 3.13.7:

```text
flutter analyze
  → No issues found! (ran in 70.5s)

flutter test --reporter expanded
  → All tests passed!  (+146, ~1 skipped)

flutter test --reporter expanded \
  test/accessibility_test.dart \
  test/rtl_ltr_test.dart \
  test/notifications_contract_test.dart \
  test/order_flow_test.dart \
  test/payment_contract_test.dart \
  test/api_client_test.dart \
  test/responsive_test.dart
  → All tests passed!  (+45)
```

The single skip is `test/live_quote_journey_test.dart`, which is opt-in and requires `SOFRA_LIVE_*` environment values. No live backend journey was executed.

### 5.2 Verified areas

- Auth/MFA and session: `session_controller_test.dart`, `api_client_test.dart` — token refresh, single-flight rotation, offline refresh preservation, rejected refresh/session expiry, 401 handling.
- Profile: LTR phone/email inside RTL profile (`profile_presentation_test.dart`).
- Notifications: pagination, unread filters/count, mark-one, read-all, 404 propagation, append/de-dup/total updates, load-more offsets, retry after 503, AR/EN labels.
- Branch selection and invalid links: `branch_not_found_test.dart`, catalog/route tests.
- Map/location: `location_pin_test.dart`, `platform_config_test.dart`.
- Order draft/quote: server-side amounts, opaque quote id, canonical fingerprint/expiry headers, idempotency, expired/consumed/changed quote handling.
- Payments: hosted checkout URL is not success; retry-key reuse; refund summaries; `expired` distinct from `failed`, `refunded`, and success; backend status labels localized.
- RTL/LTR, accessibility, responsive: semantics labels, ≥44px tap targets, 2× text scale, goldens, mobile/tablet layouts.
- Backend/offline errors: status mapping (400/401/403/404/409/428/503/5xx), FastAPI `detail` parsing, malformed bodies, timeouts, no ambiguous-write replay.
- No `MockClient`/fixtures in `lib/**`; production injection uses real `ApiClient`, secure token store, persistent idempotency store, and platform adapters. Fakes are confined to `test/**`.

### 5.3 Device status

`flutter devices --machine` reported only:

- Windows (`windows-x64`)
- Chrome (`web-javascript`)
- Edge (`web-javascript`)

No Android emulator or physical device is available, so `integration_test/*` device flows were not executed. This remains a Device Verified gap.

### 5.4 Bot boundary

No files under `lib/features/chat/**` or `test/chat_test.dart` were modified. Conversational contracts, prompts, models, tool orchestration, and memory remain Qoder-owned and untouched.

---

## 6. Admin/Flutter ↔ Backend integration compatibility

| Concern | Admin Dashboard | Flutter App | Result |
| --- | --- | --- | --- |
| Request/response schemas | `lib/insights.ts` DTO allowlist; `lib/partner.ts` wrappers | Repository schemas in `lib/features/**/data`, quote headers, notification envelope | Compatible with canonical backend contracts; no raw sensitive fields rendered |
| Auth/token refresh | `lib/api.ts:50-80`, `153-165`; single-flight refresh; clears on refresh failure | `api_client.dart:174-203`; `session_controller.dart:172-233`; single-flight rotation | Compatible; expired sessions handled |
| HTTP status handling | `ApiError` normalization, field issues, 204/invalid JSON | `ApiFailure` taxonomy and localized `error_presenter.dart` | Compatible; internal provider text not exposed by UI |
| Pagination/filters | Admin audit/report allowlists; branch/menu tables | Notifications `limit/offset/unread_only`; finance report paging | Compatible |
| Permission errors | `PermissionGate` + backend `can()` gating; nav filtering | Server-side failures surfaced as localized authorization errors | UI gating is never a substitute for backend checks |
| Payment/refund states | Canonical state labels verified in insight specs | `unpaid|pending|authorized|captured|paid|failed|expired|refunded|partially_refunded` parsed and labeled distinctly | Compatible; hosted URL not shown as success |
| No mock data on real paths | No production mocks; canaries only in E2E | No production mocks; fixtures only in tests | Verified |
| Domain ownership | Finance execution/refund/reconciliation untouched; admin UI only | Order/final amount/discount/loyalty contracts untouched; bot untouched | Preserved |

Known integration caveats:

- Flutter `SOFRA_FLUTTER_API_INTEGRATION_CONTRACT.md` is explicitly DRAFT and partly stale (`/catalog/branches`, `/auth/logout-all`); code correctly uses `/branches` and `/auth/logout`.
- Admin merged-backend E2E is blocked by a missing bot dependency; standard-backend E2E passes but does not exercise live finance/loyalty/promotion routes.
- Old Phase C report’s “Flutter SDK unavailable” statement is superseded by Flutter 3.47.9 being available and verified.

---

## 7. Files changed in this task

### Backend — `C:\dev\SOFRA`

- Added `backend/docs/finance_refund_permission_runbook.md` — grant/revoke/review procedure for `finance.refund.approve`.

No backend application, migration, finance logic, or bot file was changed.

### Admin Dashboard — `C:\dev\SOFRA-admin-dashboard`

- Modified `app/login/page.tsx` — removed duplicate pre-auth navigation; redirect now waits for authenticated status.
- Modified `e2e/branches.spec.ts` — state-independent opening-hours slot selection.
- Modified `eslint.config.mjs` — ignore generated `e2e/artifacts/**`.
- Generated/refreshed test artifacts under `e2e/artifacts/` only.

### Flutter App — `C:\dev\SOFRA-flutter-app`

- No source files changed.

All pre-existing uncommitted/untracked changes in all three repositories were preserved. No Git add/commit/push/reset/clean/checkout/restore was executed. Final HEADs match the baseline listed in Section 1.

---

## 8. Blockers and decisions required

| Item | Owner / environment needed | Why it remains open |
| --- | --- | --- |
| Raw provider error on customer Visa start (`finance.py:352-353`) | Freebuff | Security-hardening mismatch with global provider-text redaction; finance route change not made without owner approval |
| Unknown `PAYTABS_REGION` falls back to `jordan` (`payments.py:105-114`) | Freebuff | Invalid config should fail closed; payment provider logic not changed without owner approval |
| PayTabs sandbox verification | Security/ops + sandbox credentials | Real provider calls and credentials explicitly out of scope |
| Credential injection/activation | Ops | Variables absent locally; no production activation performed |
| Stale financial docs with `PAYMENTS_PROVIDER` / `PAYTABS_API_URL` | Freebuff doc owner | Names are not code-backed; handoff docs not rewritten |
| Merged-backend Playwright startup | Bot/env owner | `pydantic_ai` missing; bot dependency surface intentionally untouched |
| Admin MFA UI E2E | Admin UI test environment | No available spec exercising the MFA UI flow end-to-end |
| Android/device verification | Device/emulator environment | No Android emulator or physical device detected |
| Live Flutter quote journey | `SOFRA_LIVE_*` test environment | Opt-in test skipped; no live backend credentials supplied |

---

## 9. Final judgment

- **Credentials audit:** required variables are documented correctly and absent locally; fail-closed paths and log redaction are in place. No secret was found in Git-tracked files. Two Freebuff-owned hardening items remain for owner decision.
- **Permissions audit:** `finance.refund.approve` is cataloged, migration-seeded, role-scoped, auditable, and covered by passing RBAC/IDOR/provider-backed tests. Grant/revoke/review is now documented.
- **Admin Dashboard:** local static and browser E2E verification is green after three safe fixes; live finance/loyalty/promotion transaction coverage and MFA UI E2E remain environment-limited.
- **Flutter:** non-bot regression surface is green locally; Android device verification and live quote journey remain environment-limited.
- **Production readiness:** **NO**. This report verifies engineering/local behavior only; it does not claim operational activation, sandbox success, or production readiness.
