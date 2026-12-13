# OpenCode-Owned Workstreams — Final Evidence Audit Report

**Date:** 2026-11-27  
**Baseline HEADs (re-verified at the end of this audit):**

| Repository | HEAD |
|---|---|
| `C:\dev\SOFRA` | `2c893c071228bc9effe8c988757d7cab1f0e11d3` |
| `C:\dev\SOFRA-admin-dashboard` | `1617fe5589cf243cf052e1ca7aafa8f41b312a00` |
| `C:\dev\SOFRA-flutter-app` | `13a553378d0cc4dab8b93f07c8a4c1bd94d2a959` |

**Audit rule applied:** a `YES` label is used only where there is direct code/test/artifact evidence in the named scope. `Integration Verified = YES` below means isolated local cross-component evidence only; it never means external provider, device, shared database, or production integration. All external/production activation gates remain `NO`.

---

## 1. Files and components reviewed

### 1.1 Reports and decision records

- `C:\dev\SOFRA\backend\docs\SOFRA_CREDENTIALS_PERMISSIONS_UI_FINAL_VERIFICATION_REPORT.md`
- `C:\dev\SOFRA\backend\docs\SOFRA_ADMIN_MFA_UI_E2E_SUPPLEMENTAL_REPORT.md`
- `C:\dev\SOFRA\backend\docs\SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md`
- `C:\dev\SOFRA\backend\docs\SOFRA_PHASE3_PLANNING_FINAL_REPORT.md`
- `C:\dev\SOFRA\backend\docs\SOFRA_PAYMENT_LOYALTY_IMPLEMENTATION_MASTER_PLAN.md`
- `C:\dev\SOFRA\backend\docs\SOFRA_PHASE3_IMPLEMENTATION_PLAN.md`
- `C:\dev\SOFRA\docs\pricing\README.md`
- `C:\dev\SOFRA\docs\pricing\completion-register.md`
- `C:\dev\SOFRA\docs\pricing\ownership-overlap-report.md`
- `C:\dev\SOFRA\SOFRA_FLUTTER_ADMIN_FUNCTIONAL_CLOSURE_REPORT.md`
- `C:\dev\SOFRA-admin-dashboard\SOFRA_ADMIN_DASHBOARD_FINAL_REPORT.md`
- `C:\dev\SOFRA-admin-dashboard\SOFRA_SIX_WORKSTREAMS_CLOSURE_REPORT.md`
- `C:\dev\SOFRA-flutter-app\docs\SOFRA_FLUTTER_NON_BOT_COMPLETION_REPORT.md`
- `C:\dev\SOFRA-flutter-app\docs\SOFRA_FLUTTER_FINAL_ENGINEERING_CLOSURE_REPORT.md`
- Umbrella closure/gap reports for backend integration, full E2E lifecycle, and final engineering closure were read only for boundary and residual-gap context.

### 1.2 Backend order, pricing, promotion and loyalty implementation

Viewed/read-only; no source files were edited.

| Area | Files and evidence locations |
|---|---|
| Order routes | `backend/app/api/routes/orders.py:42-184` |
| Order service | `backend/app/services/orders.py:240-323`, `331-363`, `366-446`, `449-579`, `624-657`, `684-885`, `888-955`, `1046-1059`, `1062-1140`, `1159-1374` |
| Order model/schema | `backend/app/models/orders.py:28-246`, `283-297`; `backend/app/schemas/orders.py:22-219` |
| Money rules | `backend/app/services/money.py:3-125` |
| Catalog/delivery price storage | `backend/app/models/catalog.py:469`; `backend/app/models/delivery_pricing.py:142-158`, `219-223`, `313` |
| Promotion engine/service/model/schema/routes | `backend/app/services/promotions/engine.py:1-20`, `107-143`, `231-537`; `backend/app/services/promotions/service.py:1-15`, `281-461`, `629-844`; `backend/app/models/promotions.py:1-10`, `51-144`, `240-295`; `backend/app/schemas/promotions.py:19-152`; `backend/app/api/routes/promotions.py:24-112` |
| Loyalty routes/service/model/schema | `backend/app/api/routes/loyalty.py:33-190`; `backend/app/services/loyalty/service.py:1-16`, `61-62`, `131-213`, `216-280`, `290-349`, `352-445`, `453-585`, `588-699`, `702-728`, `820-1021`, `1051-1084`; `backend/app/models/loyalty.py:1-11`, `89-305`, `330-385`; `backend/app/schemas/loyalty.py:74-161` |
| Audit/delivery triggers | `backend/app/services/audit.py:47-65`; `backend/app/services/delivery_tracking.py:237-264`, `800-834` |
| Tests mapped | `backend/tests/test_money.py`, `test_promotions_engine.py`, `test_phase4_client_pricing_bypass.py`, `test_orders_integration.py`, `test_order_lifecycle_e2e.py`, `test_order_integration_closure.py`, `test_order_migration.py`, `test_delivery_tracking.py`, `test_client_contracts.py`, `test_delivery_pricing_engine.py`, `test_pricing_migration.py`, `test_catalog_migration.py`, `tests/conftest.py:25-39` |

### 1.3 Admin Dashboard

- Auth/MFA UI: `app/login/page.tsx:25-69`, `app/mfa/page.tsx:24-139`, `components/auth-provider.tsx:79-152`, `lib/mfa-session.ts:1-70`, `lib/session.ts:15-65`.
- RBAC and shell: `lib/permissions.ts:3-55`, `components/permission-gate.tsx:9-44`, `components/app-shell.tsx:42-156`.
- UI states: `components/ui.tsx:285-399`, `575-606`; representative pages: `(dashboard)/page.tsx`, `branches/page.tsx`, `branches/[branchId]/branch-detail.tsx`, `loyalty/page.tsx`, `promotions/page.tsx`, `audit/page.tsx`, `staff/page.tsx`.
- Network/session/errors: `lib/api.ts:33-165`, `lib/errors.ts:5-49`.
- Sensitive-data controls: `lib/insights.ts:1-9`, `e2e/insights.spec.ts:219-272`, `playwright.mfa.config.ts:3-32`, `playwright.config.ts:25-40`.
- E2E specs mapped: `e2e/auth.spec.ts`, `e2e/admin-mfa.spec.ts`, `e2e/branches.spec.ts`, `e2e/dashboard.spec.ts`, `e2e/insights.spec.ts`, `e2e/import-protection.spec.ts`, `e2e/menu.spec.ts`, `e2e/quality.spec.ts`.

### 1.4 Flutter non-bot app

- Router/session: `lib/core/router/app_router.dart:27-111`, `lib/core/session/session_controller.dart:10-240`.
- Auth/profile/location: `lib/features/auth/presentation/sign_in_screen.dart:16-255`, `lib/features/profile/presentation/profile_screen.dart:40-144`, `lib/features/location/presentation/location_screen.dart:51-150`.
- Discovery/catalog: `lib/features/discovery/presentation/home_screen.dart:318-511`, `lib/features/catalog/presentation/branch_screen.dart:55-155`.
- Orders/loyalty/promotions display: `lib/features/orders/presentation/orders_screen.dart:49-198`, `checkout_review_screen.dart:65-84`, `405-573`, `lib/features/orders/data/orders_repository.dart:16-104`, `lib/features/orders/data/loyalty_repository.dart:13-92`.
- Notifications/network/i18n: `lib/features/notifications/**`, `lib/core/network/api_client.dart:7-192`, `lib/core/network/json.dart:1-11`, `lib/core/ui/error_presenter.dart:4-39`, `lib/core/format/formatters.dart:1-94`, `lib/core/models/money.dart:3-24`.
- Tests mapped without bot detail: `test/accessibility_test.dart`, `api_client_test.dart`, `branch_not_found_test.dart`, `canonical_quote_contract_test.dart`, `customer_journey_e2e_test.dart`, `formatters_test.dart`, `location_pin_test.dart`, `loyalty_contract_test.dart`, `notifications_contract_test.dart`, `order_flow_test.dart`, `profile_presentation_test.dart`, `responsive_test.dart`, `routes_test.dart`, `rtl_ltr_test.dart`, `session_controller_test.dart`, `welcome_test.dart`, `widget_test.dart`.

---

## 2. Approved decisions verified against implementation

| Approved decision / requirement | Result | Direct evidence |
|---|---|---|
| OpenCode owns final amount; Freebuff owns payment execution/finance ledger | **Applied in code boundary** | `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md:13-22`; order service stores authoritative amounts at `orders.py:779-809` and reads from storage at `:624-657`. No payment execution/financial ledger file was edited. |
| Server/order record is source of truth for final amount due | **Applied** | `orders.py:779-809` writes subtotal, delivery fee, discount components, total, snapshots and sources; `orders.py:624-657` builds responses from stored fields. |
| JOD with 3 decimals; `Decimal`, never float | **Applied** | `money.py:20` exponent 3; `:36-61` rejects float/bool/non-finite; `:72-81` quantizes half-up to `0.001`; order/catalog/delivery models use `Numeric`/`Decimal`. |
| Later product price changes do not mutate past orders | **Applied** | `orders.py:812-827` copies `unit_price`, `line_total`, item name and discount amount into `OrderItem`; `tests/test_orders_integration.py:177-209` asserts historical values survive a catalog price/name change. |
| Discounts respect caps and are not applied twice | **Applied for promotion engine/service** | `promotions/engine.py:280-298` caps by base/max/quantum; `:360-537` tracks remaining bases; `promotions/service.py:724-811` rechecks limits and relies on unique `(promotion_id, order_id)` at `models/promotions.py:263-265`. |
| Retry does not re-apply discounts or points | **Applied for order idempotency and stable loyalty keys** | `orders.py:701-726` returns stored order under advisory lock; `:256-323` binds coupon/points/reward/referral into quote fingerprint; loyalty keys at `loyalty/service.py:303`, `511`, `570`, `618`, `694`, `713`, `942`, `954`, `998`. |
| Client cannot set final price/discount data | **Applied** | `schemas/orders.py:22-40` exposes only IDs, quantities, address, coupon/points/reward/referral inputs with `extra="forbid"`; `tests/test_phase4_client_pricing_bypass.py:65-80` rejects client-supplied total/subtotal/discount/fee/price fields. |
| Every financial change in an order is traceable | **Applied for order/promotion/loyalty events** | `orders.promotion_snapshot` and `delivery_fee_breakdown` stored at `orders.py:759-797`; `OrderEvent` rows appended at `:660-681`, `853-861`, `1101-1110`, `1174-1183`, `1332-1352`; audit events via `services/audit.py:47-65`. |
| Loyalty ledger is auditable, append-only and idempotent | **Mechanically applied; policy gaps remain** | `models/loyalty.py:204-264` stores signed points, balance-after, type, order, idempotency key, reason, source entry and actor; `loyalty/service.py:150-213` inserts only and reuses existing keys; reversals create new `reverse` rows at `:588-652`. Direct ledger test coverage was not found. |
| No unauthorized negative loyalty balance | **Applied in code** | `loyalty/service.py:182-187` rejects negative movement; `models/loyalty.py:161-163`, `215-222` add DB checks; reversal clamps at `:621-625`, expiry at `:686-688`. |
| Loyalty movements linked to order/event | **Applied except expiry audit event** | Order-linked entries at `loyalty/service.py:326-336`, `506-514`, `565-574`, `627-637`, `937-958`, `1004-1013`; expiry entries at `:655-699` do not call `record_event`. |
| Loyalty awarded only after receipt **and** confirmed payment | **NOT applied in current code** | Owner rule: `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md:94-103`; conflict listed at `:162`. `loyalty/service.py:293-349` gates only on `order.status == "delivered"` and programme active; no `payment_status` check. No fix made: Phase 3 implementation is not authorized (`SOFRA_PHASE3_PLANNING_FINAL_REPORT.md:1-6`). |
| Awarded points remain after later partial/full refund | **NOT applied in scoped cancellation path** | Owner rule: `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md:101-106`; conflict at `:163`. `orders.py:1046-1059` reverses loyalty/promotions on rejection/cancellation (`:1092-1097`, `:1167-1173`, `:1321-1331`). No refund execution was inspected or changed. |
| Delivery-discount creator/bearer recorded | **NOT applied in scoped order/promotion code** | Owner rule: `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md:110-120`; conflict at `:167`. Amounts/breakdown are stored at `models/orders.py:123-125`, `140` and `orders.py:533`, `774-797`, but no funder field was found. |
| Phase 3 implementation | **Not started / not authorized** | `SOFRA_PHASE3_PLANNING_FINAL_REPORT.md:5-6`; `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md:4`. No Phase 3 code was added. |
| Admin MFA UI closure | **Previously closed; direct artifact evidence retained** | `SOFRA_ADMIN_MFA_UI_E2E_SUPPLEMENTAL_REPORT.md:171-188`: `Backend MFA Verified = YES (unchanged)`, `MFA UI E2E Complete = YES`, `Admin Dashboard E2E Regression = YES`, `Production Ready = NO`. Not rerun: no new defect evidence appeared. |

---

## 3. Tests, commands and exact results

### 3.1 Backend — scoped OpenCode order/promotion/money/loyalty-adjacent tests

Executed from `C:\dev\SOFRA\backend` using the local virtualenv. `conftest.py:25-39` rewrites test URLs to a disposable cluster; no shared database was contacted.

```powershell
& 'C:\dev\SOFRA\backend\.venv\Scripts\python.exe' -m pytest -q -p no:cacheprovider --disable-warnings tests/test_order_lifecycle_e2e.py tests/test_orders_integration.py tests/test_order_integration_closure.py tests/test_order_migration.py tests/test_promotions_engine.py tests/test_money.py
```

Result: `52 passed, 621 warnings in 64.24s (0:01:04)`, `PYTEST_EXIT=0`  
Log: `C:\Users\ahmad\AppData\Local\Temp\opencode\audit-backend-scope-rerun.log`

```powershell
& 'C:\dev\SOFRA\backend\.venv\Scripts\python.exe' -m pytest -q -p no:cacheprovider --disable-warnings tests/test_delivery_pricing_engine.py tests/test_pricing_migration.py tests/test_catalog_migration.py
```

Result: `20 passed, 621 warnings in 16.50s`, `PYTEST_EXIT=0`  
Log: `C:\Users\ahmad\AppData\Local\Temp\opencode\audit-backend-pricing.log`

```powershell
& 'C:\dev\SOFRA\backend\.venv\Scripts\python.exe' -m pytest -q -p no:cacheprovider --disable-warnings tests/test_phase4_client_pricing_bypass.py tests/test_delivery_tracking.py tests/test_client_contracts.py
```

Result: `50 passed, 621 warnings in 53.70s`, `PYTEST_EXIT=0`  
Log: `C:\Users\ahmad\AppData\Local\Temp\opencode\audit-backend-contracts.log`

The warnings are the existing `pytest-asyncio` configuration warning. An earlier `Tee-Object` invocation displayed shell exit `1` because stderr was elevated to a native error; the clean reruns above used redirection and verified exit `0`.

### 3.2 Admin Dashboard

Fresh static gates from `C:\dev\SOFRA-admin-dashboard`:

| Command | Result | Log |
|---|---|---|
| `npx tsc --noEmit` | no output / exit `0` | `C:\Users\ahmad\AppData\Local\Temp\opencode\audit-admin-tsc.log` |
| `npm run lint` | clean / exit `0` | `C:\Users\ahmad\AppData\Local\Temp\opencode\audit-admin-lint.log` |
| `npm run build` | successful; Next.js `16.4.5`; 15 routes including `/mfa` | `C:\Users\ahmad\AppData\Local\Temp\opencode\audit-admin-build.log` |

Closed E2E evidence was verified from artifacts and not rerun:

| Command | Result | Artifact |
|---|---|---|
| `npm run test:e2e:mfa` | `10 passed (46.0s)`; `[mfa] artifact secret scan: clean`; disposable PostgreSQL removed | `C:\dev\SOFRA-admin-dashboard\e2e\artifacts\mfa-suite-final.log` |
| `npm run test:e2e:isolated` | `32 passed (1.7m)`; disposable PostgreSQL removed | `C:\dev\SOFRA-admin-dashboard\e2e\artifacts\full-suite-final.log` |

The MFA suite exercised the real canonical backend MFA contract on an ephemeral database at canonical head `m20261126schedulercontrol`. No backend MFA code, RBAC enforcement or migration was rerun or modified.

### 3.3 Flutter non-bot app

Executed from `C:\dev\SOFRA-flutter-app`:

| Command | Result | Log |
|---|---|---|
| `flutter analyze` | `No issues found! (ran in 80.9s)` | `C:\Users\ahmad\AppData\Local\Temp\opencode\audit-flutter-analyze.log` |
| `flutter test --reporter expanded` | `All tests passed!` (`+146`, `~1 skipped`) | `C:\Users\ahmad\AppData\Local\Temp\opencode\audit-flutter-test.log` |

Targeted non-bot subset:

```powershell
flutter test --reporter expanded test/accessibility_test.dart test/api_client_test.dart test/branch_not_found_test.dart test/canonical_quote_contract_test.dart test/customer_journey_e2e_test.dart test/formatters_test.dart test/location_pin_test.dart test/loyalty_contract_test.dart test/notifications_contract_test.dart test/order_flow_test.dart test/profile_presentation_test.dart test/responsive_test.dart test/routes_test.dart test/rtl_ltr_test.dart test/session_controller_test.dart test/welcome_test.dart test/widget_test.dart
```

Result: `+94: All tests passed!`  
Log: `C:\Users\ahmad\AppData\Local\Temp\opencode\audit-flutter-nonbot.log`

The full suite was executed as a repository gate. Bot implementation, prompts, models, tool orchestration, memory, chat ordering, bot tests and bot contracts were not reviewed, modified or reported in detail. The skipped test is the opt-in live quote journey requiring `SOFRA_LIVE_*` values, which were deliberately not supplied.

---

## 4. Defects discovered, fixes and regression tests

No new source defect was introduced by this audit. No in-scope source fix was applied because every behavioral deviation found is tied to an owner/Phase 3 decision that is not authorized for implementation here.

| ID | Finding | Evidence | Action taken |
|---|---|---|---|
| D-01 | Loyalty earn is gated on `delivered`, not on confirmed payment, conflicting with approved owner decision. | `loyalty/service.py:293-349`; `delivery_tracking.py:237-264`; decision `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md:94-106`, conflict `:162`. | **Not fixed.** Requires owner/Phase 3 authorization. |
| D-02 | Cancellation path reverses loyalty/promotion benefits unconditionally; the approved no-withdrawal-after-refund rule is not implemented. Distinction between pre-receipt cancellation and post-award refund is not decided in scoped code. | `orders.py:1046-1059`, `1092-1097`, `1167-1173`, `1321-1331`; decision `:101-106`, conflict `:163`. | **Not fixed.** Requires owner decision. |
| D-03 | Delivery-discount funder/source metadata absent from scoped order/promotion code. | decision `:110-120`, conflict `:167`; amounts stored at `models/orders.py:123-125`, `140` and `orders.py:533`, `774-797`, but no funder field. | **Not fixed.** Phase 3 not authorized. |
| D-04 | No dedicated loyalty-ledger pytest coverage found; idempotency/caps/negative-balance/reversal/append-only are implemented but not directly confirmed by a ledger-focused test suite. | Searches and mapping of `backend/tests/*.py`; existing tests only assert order/delivery status, e.g. `test_delivery_tracking.py:325-350`, `test_order_lifecycle_e2e.py:288-312`. | Documented as coverage gap; no new test added because no behavior fix was authorized. |
| D-05 | Expiry ledger entries lack a corresponding audit event. | `loyalty/service.py:655-699`; compare earn/redeem/reward/reverse/adjust audit calls. | Documented; no policy confirms expiry must emit `record_event`. |
| D-06 | Concurrent duplicate-key race may surface as `LoyaltyConflict`; no application-level handler was found. Duplicate prevention itself is confirmed. | `loyalty/service.py:209-212`; no handler found in scoped search. | Hypothesis only; not exercised. No change. |
| D-07 | Reversal clamps negative targets to available balance; full reversal after points are spent is not performed. Policy for that case is not decided. | `loyalty/service.py:621-625`. | Documented; no invented behavior. |
| D-08 | `discount_total` excludes `delivery_discount`; traceability exists through separate fields/breakdown. | `models/orders.py:54-65`; `orders.py:774-777`, `533`. | Documented; no approved aggregate change. |
| D-09 | Promotion reversal marks redemption `reversed` but does not rewrite stored order amounts; consistent with immutable orders, but “reverses discounts” is only confirmed at status/audit level. | `promotions/service.py:814-844`; order amounts remain stored. | Documented; no change. |
| D-10 | Admin displays phone numbers unmasked in the authenticated shell/staff UI. No approved masking policy was found. | `components/app-shell.tsx:186-190`; `app/(dashboard)/staff/page.tsx:79-83`. | **Not fixed.** Would require a product/privacy decision. |
| D-11 | No dedicated Admin `/orders` or `/reports` page; overview contains placeholders and E2E asserts the placeholder. | `app/(dashboard)/page.tsx:137-150`; `e2e/dashboard.spec.ts:18-21`. | Documented; no approved requirement to add pages. |

**Regression tests added during this final audit:** none.  
**Source files changed during this final audit:** none.

---

## 5. Constraints and residual gaps

| Gap | Reason it remains open |
|---|---|
| Payment confirmation gate for loyalty, no-withdrawal-on-refund, delivery-discount funder metadata | Approved decisions exist, but Phase 3 implementation is explicitly not authorized (`SOFRA_PHASE3_PLANNING_FINAL_REPORT.md:5-6`; decision document `:4`). |
| Direct loyalty-ledger runtime verification | No dedicated ledger suite was found; existing scoped tests verify order/delivery behavior only. |
| Database-backed runtime verification of migration guards | `test_pricing_migration.py` asserts migration source strings; no shared database or migration application was used. |
| PayTabs sandbox / real provider integration | Real provider calls and credentials are out of scope; prior report labels `PayTabs Sandbox Verified = NO`. |
| Android physical device / iOS device | No device/emulator and no macOS/Xcode environment; prior labels remain `NO`. |
| Flutter live quote journey | Opt-in `SOFRA_LIVE_*` environment not supplied; test skipped. |
| Push provider, release flavors/signing, deep-link domains, map tile policy | Platform/product decisions and credentials are external to this audit. |
| Admin merged-backend E2E | Prior report records missing `pydantic_ai`; bot dependency surface intentionally untouched. |
| External provider/sandbox/ordering activation | No deploy, activation, real payment, refund, message, shared DB, Docker volume/service or production setting was used. |
| Prior report count conflicts (e.g. 27 vs 32 E2E, 94/102 vs 146 Flutter) | Current audit uses fresh static/unit results and the retained MFA/full-suite artifacts; historical counts are not treated as current. |
| Promotion reversal semantics | Order record immutability is preserved; commercial treatment of reversed discounts after cancellation is not further defined by an approved policy in scope. |

---

## 6. Changes made and affected files

### 6.1 This final evidence audit

| Change | File |
|---|---|
| Created this final audit report | `C:\dev\SOFRA\backend\docs\OPENCODE_OWNED_WORKSTREAMS_FINAL_AUDIT_REPORT.md` |

No backend, Admin Dashboard or Flutter source/test/config file was edited in this final audit. No regression test was added. No migration was created, modified or applied. No DB, process, volume or service state was changed by this audit.

### 6.2 Already-closed MFA supplemental work retained as prior evidence

The MFA UI E2E closure artifact `C:\dev\SOFRA\backend\docs\SOFRA_ADMIN_MFA_UI_E2E_SUPPLEMENTAL_REPORT.md` and its Admin-only harness/spec/config changes were already completed before this final audit. They are treated as evidence only and were not rerun or modified here.

All pre-existing uncommitted and untracked work in all three repositories was preserved.

---

## 7. Boundary confirmation

Confirmed: this audit did **not** modify, inspect in detail, or expand into any of the following:

- Bot/assistant implementation, prompts, models, tool orchestration, conversation memory, chat ordering, bot tests or bot contracts. The full Flutter suite was executed as a repository gate, but bot files were not reviewed or reported in detail.
- Freebuff-owned payment execution, PayTabs, refunds, settlement, financial ledger or COD execution.
- Backend MFA, backend RBAC enforcement or MFA migrations. The Admin MFA UI closure was verified from existing artifacts only.
- Shared/production databases, including `sofra_dev`; Docker volumes or shared services; production settings or credentials.
- Deploy, activation, real payments, real refunds, real messages or external provider calls.

Only OpenCode-owned order/discount/loyalty, Admin Dashboard UI, and Flutter non-bot surfaces were mapped and tested.

---

## 8. Git operations confirmation

No `git add`, `commit`, `push`, `reset`, `clean`, `checkout` or `restore` was executed.

Only read-only Git queries were used (`rev-parse`, `status`, `diff`, `diff --check`) to confirm baseline HEADs, preserved working-tree changes and whitespace state. Final HEADs match the baseline listed at the top of this report.

---

## 9. Separate classification per track

### 9.1 Order record / final amount source of truth

| Classification | Result | Basis |
|---|---|---|
| **Engineering Complete** | **YES — closed scope only** | Server-authoritative quote/create, stored amounts/snapshots, Decimal/JOD 3dp, idempotency and event traceability are implemented at `orders.py:240-885`, `1046-1374`; `money.py:20-125`. Phase 3 amount corrections are not included. |
| **Local Tests Verified** | **YES** | 52 + 20 + 50 scoped backend tests passed with exit `0`; exact commands in §3.1. |
| **Integration Verified** | **YES — local isolated only** | HTTP order lifecycle/idempotency tests ran against disposable PostgreSQL via `tests/conftest.py:25-39`; no external provider involved. |
| **Production Activated** | **NO** | No deploy, activation, shared DB or production setting was used. |
| **Production Ready** | **NO** | Owner/Phase 3 policy gaps and external gates remain; see §5. |

### 9.2 Discounts / Promotions

| Classification | Result | Basis |
|---|---|---|
| **Engineering Complete** | **YES — engine/service scope** | Caps, exact allocation, deterministic stacking, redemption uniqueness and snapshots implemented in `promotions/engine.py` and `promotions/service.py`; client price fields rejected. Funder metadata remains pending. |
| **Local Tests Verified** | **YES** | Promotion engine/client-bypass/order suites passed; exact commands in §3.1. |
| **Integration Verified** | **YES — local isolated only** | Promotion/discount behavior exercised through order quote/create tests on disposable DB; no live provider or campaign activation. |
| **Production Activated** | **NO** | No campaigns, permissions, credentials or production data were activated. |
| **Production Ready** | **NO** | Funder metadata and commercial decisions remain unresolved. |

### 9.3 Loyalty points ledger / reversals

| Classification | Result | Basis |
|---|---|---|
| **Engineering Complete** | **NO — approved policy not fully implemented** | Append-only/idempotent ledger mechanics exist, but payment-confirmation gating and no-withdrawal-on-refund are absent; conflicts listed in owner decisions `:162-163`. |
| **Local Tests Verified** | **PARTIAL** | Scoped order/delivery tests passed, but no dedicated loyalty-ledger pytest suite was found; no direct ledger assertions for idempotency/caps/reversals/append-only. |
| **Integration Verified** | **NO** | No direct cross-component ledger integration evidence was found; no refund execution was inspected. |
| **Production Activated** | **NO** | No loyalty programme activation, data or rewards were changed. |
| **Production Ready** | **NO** | Requires owner/Phase 3 decisions and direct ledger test evidence. |

### 9.4 Admin Dashboard (including MFA UI)

| Classification | Result | Basis |
|---|---|---|
| **Engineering Complete** | **YES** | Auth/MFA UI, hydration-gated route protection, UI RBAC gating, loading/empty/error/denied states, network/401 handling and insight DTO allowlists are implemented. Backend enforcement unchanged. |
| **Local Tests Verified** | **YES** | Fresh `tsc`/lint/build clean; retained MFA `10 passed (46.0s)` and full `32 passed (1.7m)` artifacts. |
| **Integration Verified** | **YES — local isolated only** | MFA and full suites ran against disposable PostgreSQL and real API/UI; artifact secret scan clean. |
| **Production Activated** | **NO** | No admin credential/TOTP/token/deployment activation was performed. |
| **Production Ready** | **NO** | Device/sandbox/ops gaps, merged-backend `pydantic_ai` blocker, and unapproved masking/orders/reports decisions remain. |

Exact closure labels retained from the supplemental report:

```text
Backend MFA Verified = YES (unchanged)
MFA UI E2E Complete = YES
Admin Dashboard E2E Regression = YES
Production Ready = NO
```

### 9.5 Flutter customer app — non-bot parts only

| Classification | Result | Basis |
|---|---|---|
| **Engineering Complete** | **YES — listed safe non-bot items** | Auth/profile display, location, discovery/menu, order history/status display, notifications, server-authored price/discount/loyalty presentation, localized errors, RTL/LTR and accessibility implemented in `C:\dev\SOFRA-flutter-app`. |
| **Local Tests Verified** | **YES** | `flutter analyze` clean; full suite `+146 / ~1 skipped`; targeted non-bot subset `+94`. |
| **Integration Verified** | **NO** | Live quote journey skipped; prior verification is contract/mock-level. No real backend/provider integration was performed in this audit. |
| **Production Activated** | **NO** | No device, release, signing, push provider or environment activation. |
| **Production Ready** | **NO** | Android/iOS device, PayTabs sandbox, live quote, release/signing, push provider and API contract gaps remain open. |

---

## Final judgment

The audited OpenCode-owned surfaces are locally verified and internally traceable for the already-closed engineering scope. The Admin MFA UI E2E gap remains closed with direct artifact evidence. However, approved loyalty/payment-confirmation and refund policy decisions are not implemented in the scoped code, several ledger behaviors lack direct test coverage, and all external device/sandbox/activation gates remain open.

Therefore: **Engineering Complete is not universal, Local Tests Verified is strong within the executed scopes, Integration Verified is limited to isolated local evidence, and Production Activated / Production Ready are NO for every track.**
