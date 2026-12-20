# OpenCode Final Ownership Closure Report

**Date:** 2026-11-28  
**D-17 update:** 2026-11-29; documentation-only update from the D-17 closure report.  
**Purpose:** formally close the OpenCode-owned scope using the reviewed closure reports and the final clean E2E result.  
**Reviewed sources:**

- [OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md)
- [OPENCODE_FINAL_E2E_STABILITY_REPORT.md](./OPENCODE_FINAL_E2E_STABILITY_REPORT.md)
- [OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md](./OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md)
- [OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md](./OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md)
- [OPENCODE_D17_E2E_HARNESS_CLOSURE_REPORT.md](./OPENCODE_D17_E2E_HARNESS_CLOSURE_REPORT.md)

**Classification legend:**

| Label | Meaning used here |
|---|---|
| `PASS` | Implemented and directly verified inside OpenCode ownership; previously passing work is not reopened without regression evidence. |
| `BLOCKED` | Required evidence or alignment is missing; no closure claim is made. |
| `OUT OF OWNERSHIP` | Belongs to Finance/Scheduler, canonical backend/console, Bot/Qoder or another owner; handoff only. |
| `DEFERRED` | Engineering is complete but an owner decision, designation, approval or opt-in environment is required; not a code defect. |

**Final ownership verdict:** **`PASS` for the OpenCode-owned engineering scope.** This does **not** claim production readiness. Non-owned and deferred items remain explicitly listed below.

## 1. Evidence snapshot

| Evidence | Result |
|---|---|
| Clean isolated Admin E2E (`npm run test:e2e:isolated`) | `39 passed / 0 failed in 1.9m`; affected `auth.spec.ts:55` passed in `2.1s`. |
| D-17 harness alignment verification | Default harness `39 passed / 0 failed`; isolated harness `39 passed / 0 failed`; separate disposable database for each run. Admin Dashboard Alembic lineage does not create `stores.test_data_key`; integration lineage is the required schema source for dashboard models in this test. No Admin Alembic repair or completeness claim. |
| Focused isolated rerun of the former timing failure | `1 passed (10.3s)`. |
| E2E timing root-cause verification | `NO CODE CHANGE REQUIRED`; no timeout, retry, assertion or application behavior changed. |
| Canonical cross-system pytest suite | `144 passed`. |
| Canonical backend full pytest | `1 failed, 1332 passed, 4 skipped`; only failure is the finance scheduler advisory-lock test. |
| Admin phone HTTP privacy suite | `10 passed`. |
| Focused Admin auth + partner integration lineage | `29 passed`; JWT-only `2 passed`. |
| Flutter static analysis / suite | `flutter analyze` clean; `149 passed, 1 skipped` (opt-in live journey). |
| Admin TypeScript / lint / build | clean / clean / successful. |

## 2. Final closure matrix

| Area / item | Classification | Report link | Test evidence and disposition |
|---|---|---|---|
| **Order truth and final amount — owned local-fact, quote-fingerprint and promotion-snapshot path** | `PASS` | [Owner decisions §5, §10–§11](./OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md); [Remaining E2E closure §4](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md) | Trusted fact is persisted `orders.payment_status == "paid"`, never a raw provider/client response. Award requires `delivered` plus trusted paid in both event orders. Quote fingerprint binds funding; `orders.promotion_snapshot` and redemption snapshot persist the owned final-amount derivation. `tests/test_loyalty_ledger.py`, `tests/test_promotion_funding.py`, and cross-system suite `144 passed`. Finance capture/COD that writes the paid state remains `OUT OF OWNERSHIP` and is not reopened. |
| **Promotions and discounts — owned funding validation, deterministic split and snapshots** | `PASS` | [Owner decisions §9–§11, §20](./OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md); [Loyalty/phone closure §6](./OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md) | `SOFRA`/`Restaurant`/`Shared` per-campaign funding; non-delivery metadata rejected; legacy `NULL` rows fail closed; integer-fil split floors restaurant first; order and redemption snapshots tested by `tests/test_promotion_funding.py`. Focused backend permission/migration suite `35 passed`; pricing console build clean. Finance ledger posting, freebuff consumption, settlement and tax remain `OUT OF OWNERSHIP`. |
| **Loyalty review and reversal — implementation** | `PASS` | [Loyalty/phone closure §3.1, §5–§6](./OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md); [Owner decisions §8](./OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md) | Only `KEEP_POINTS` and `REVERSE_POINTS` are accepted; admin role plus MFA plus explicit designation gate; immutable audit; replay returns stored decision, conflict returns `409`; `REVERSE_POINTS` appends at most one linked ledger reversal and posts no financial movement. `tests/test_loyalty_ledger.py` targeted decision/reversal suite `18 passed`. |
| **Loyalty review — operational reviewer designation** | `DEFERRED` | [Loyalty/phone closure §7](./OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md) | `loyalty_review_decision_authorizations` is intentionally seeded empty. No reviewer was invented or auto-granted. Owner designation is required before operational decisions; this is not a regression. |
| **Admin permissions and phone masking/reveal — implementation** | `PASS` | [Loyalty/phone closure §3.2, §5–§6](./OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md); [Owner decisions §13–§14, §21](./OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md) | Exact key `admin.users.phone.reveal`, seeded with zero grants. Default masking on owned API/UI surfaces; live grant check; 8–500 character reason; masked-only audit; revocation denies immediately; store-role assignment rejected. `backend/tests/test_phone_privacy_network.py` `10 passed`; permission/migration checks `13 passed`; E2E phone-privacy cases pass within the clean `39 passed` run. |
| **Phone reveal — operational grantee designation** | `DEFERRED` | [Loyalty/phone closure §7](./OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md) | Zero grants are intentional. No role, store role, admin or invitation path receives the protected key automatically. An owner must name grantees before reveal is operationally available. |
| **Canonical backend/console raw-phone surfaces** | `OUT OF OWNERSHIP` | [Owner decisions §15, §21](./OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md); [Remaining E2E closure §6.1 D-41/D-42](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md) | Read for handoff only; canonical `/auth/*`, `/admin/*`, invitations, memberships, orders, courier summaries and `admin-console*.tsx` were not edited. |
| **Admin Dashboard — owned app, masking, catalog and auth fixes** | `PASS` | [Remaining E2E closure §4 E-01/E-05/E-06](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md) | Phone-canary defect, mutation reload race and JWT canonical-base64 defect were fixed and verified. `npx tsc --noEmit`, `npm run lint`, `npm run build` clean/successful; clean E2E `39 passed / 0 failed`. No previously passing case was reopened without regression evidence. |
| **Default E2E harness lineage alignment (D-17)** | `PASS` | [D-17 harness closure](./OPENCODE_D17_E2E_HARNESS_CLOSURE_REPORT.md); [Remaining E2E closure §6.1 D-17](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md); [Final E2E stability §5](./OPENCODE_FINAL_E2E_STABILITY_REPORT.md) | Default harness `39 passed / 0 failed` and isolated harness `39 passed / 0 failed`, each on a separate disposable database. The prior block was a schema-source definition gap, not a proven application or harness defect. Caveat retained: Admin Dashboard Alembic lineage does not create `stores.test_data_key`; integration lineage is the required schema source for dashboard models in this test. This report does not claim that Admin Alembic was repaired or is complete. |
| **Flutter customer app — non-bot client fixes and offline harness tests** | `PASS` | [Remaining E2E closure §4 M1–M4, §3](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md) | Canonical quote fingerprint/expiry header handling, idempotency conflict classification, generic refresh handling and canonical `/auth/me` fixture shape are verified. `flutter analyze` clean; `149 passed, 1 skipped`; cross-system pytest `144 passed`. Bot/Qoder files untouched. |
| **Flutter live `SOFRA_LIVE_*` journey / provider or device flow** | `DEFERRED` | [Remaining E2E closure §3 and §7](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md) | The live journey is opt-in and skipped because live environment values are absent. No provider call, device activation or real money movement was authorized; this flow is `NOT PROVEN` by design and is not claimed as closed. |
| **Admin E2E suite and sign-in stability** | `PASS` | [Final E2E stability §2, §6](./OPENCODE_FINAL_E2E_STABILITY_REPORT.md) | Prior full run `38 passed / 1 failed` during overlapping heavy backend load; focused exact-case rerun `1 passed (10.3s)`; clean full rerun `39 passed / 0 failed`, affected case `2.1s`. Config unchanged (`timeout: 60_000`, `expect.timeout: 10_000`, `retries: 0`). Final classification `NO CODE CHANGE REQUIRED`. |
| **Cross-system integration suite** | `PASS` | [Remaining E2E closure §3](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md) | `144 passed, 621 warnings in 127.07s` on an isolated lineage. No shared or production database contacted. |
| **Admin backend integration/auth lineage** | `PASS` | [Remaining E2E closure §3, §4 E-06](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md) | Focused auth + partner lineage `29 passed`; JWT-only `2 passed` after the owned canonical base64url fix. Historical pre-existing canonical schema mismatch is not reopened. |
| **Finance Scheduler advisory-lock failure** | `OUT OF OWNERSHIP` | [Remaining E2E closure §5, §6.4 F-01](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md) | `tests/finance/test_scheduler_postgres_concurrency.py::test_advisory_lock_is_released_when_the_connection_closes` fails in the full backend run and in isolation. It is finance/scheduler-owned test infrastructure; no assertion, timeout or pool behavior was changed. No fix attempted. |
| **Shared/production database, deployment, activation, provider, Bot/Qoder and MFA/Auth foundations** | `OUT OF OWNERSHIP` | [Owner decisions §3 and §23](./OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md); [Loyalty/phone closure §8](./OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md) | Explicitly excluded and untouched. No shared DB, deploy, activation, provider call, bot file, Qoder file, PayTabs/refund/COD change or MFA/Auth foundation change was made. |

## 3. Closure judgment

1. **Owned engineering scope:** `PASS`. All seven requested areas have direct report and test evidence inside the stated ownership boundary. Previously passing work was not reopened; the clean `39 passed / 0 failed` E2E run found no regression.
2. **D-17:** now `PASS`. [D-17 harness closure](./OPENCODE_D17_E2E_HARNESS_CLOSURE_REPORT.md) verifies default harness `39 passed / 0 failed` and isolated harness `39 passed / 0 failed`, each on a separate disposable database. The prior block was a schema-source definition gap, not a proven application or harness defect. Caveat retained: Admin Dashboard Alembic lineage does not create `stores.test_data_key`; integration lineage is the required schema source for dashboard models in this test. This update does not claim that Admin Alembic was repaired or is complete.
3. **Remaining non-owned/deferred items:** Finance Scheduler failure, canonical/finance surfaces, Bot/Qoder and MFA/Auth foundations are `OUT OF OWNERSHIP`; reviewer/grantee designations and opt-in live/provider flows are `DEFERRED`.
4. **Production readiness:** `NO`. Ownership closure is not an operational-readiness claim. No deploy, activation, shared-database migration, provider contact, real payment/refund/message or production secret was used.

## 4. Safety and repository-state confirmation

- No Git operation was executed; no commit, push, reset, checkout, clean, restore, merge or history rewrite was performed.
- All existing files and pre-existing uncommitted/untracked work were preserved; only the requested report files were created in `backend/docs/`.
- No shared, staging-with-real-data or production database was contacted.
- No Finance, Scheduler, Bot, Qoder, PayTabs, Refund, COD or MFA/Auth foundation file was modified.
- No timeout, retry or assertion was weakened to hide a failure.

**Final classification for OpenCode ownership closure: `PASS`.**
