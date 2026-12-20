# OpenCode Final Gap Closure Report — Loyalty Review Decisions & Admin Phone Reveal

**Date:** 2026-11-27  
**Scope:** `C:\dev\SOFRA` (canonical backend and pricing console) and `C:\dev\SOFRA-admin-dashboard` (Admin Dashboard backend/frontend).  
**Purpose:** final evidence-based closure of the owner-approved `KEEP_POINTS` / `REVERSE_POINTS` loyalty-review decisions and the exact `admin.users.phone.reveal` permission/workflow, with a complete classification of every gap raised in the prior audit.  
**Evidence rule:** `CLOSED` means implemented and test-verified inside the stated ownership scope. `BLOCKED` means an external harness or canonical-owner defect remains. `OUT OF OWNERSHIP` means another owner owns the work. `NOT APPLICABLE` means no approved requirement exists or the action was explicitly forbidden/intentionally excluded.  
**Production readiness: `NO`.** No deploy, activation, shared-database migration, provider contact, real payment/refund/message, or production secret was used.

## 1. Baseline and final HEADs

| Repository | Baseline HEAD | Final HEAD |
|---|---|---|
| `C:\dev\SOFRA` | `2c893c071228bc9effe8c988757d7cab1f0e11d3` | unchanged |
| `C:\dev\SOFRA-admin-dashboard` | `1617fe5589cf243cf052e1ca7aafa8f41b312a00` | unchanged |
| `C:\dev\SOFRA-flutter-app` | `13a553378d0cc4dab8b93f07c8a4c1bd94d2a959` | unchanged |

All work remains uncommitted/untracked. No `git add`, `commit`, `push`, `reset`, `checkout`, `clean`, `restore`, merge or history rewrite was executed.

## 2. Final owner-approved decisions applied

- The trusted payment fact remains the persisted local `orders.payment_status == "paid"`, written by finance capture/COD. A raw provider/client response is not an award fact.
- Loyalty award requires `delivered` **and** trusted `paid`; the order-scoped earn key awards once regardless of event order.
- Awarded points remain after partial/full refund. There is no automatic reverse-on-refund or reverse-on-cancel-after-award.
- Pre-award cancellation/rejection may reverse pre-award benefits only; `reverse_for_order` returns `0` when an earn entry exists.
- A customer cancellation opens one pending review case. Opening or waiting for review never withdraws points.
- The only final decisions are `KEEP_POINTS` and `REVERSE_POINTS`. Each records actor, reason, evidence, decision time and an immutable audit event, and is idempotent per case.
- `KEEP_POINTS` closes the case with no ledger movement. `REVERSE_POINTS` appends one linked, append-only loyalty-ledger reversal for the reviewed order only; it posts no financial movement.
- No loyalty permission or role was invented. Decision authority uses the existing global `admin` role plus administrative MFA at the API boundary **and** an explicit owner-designation row. The migration seeds zero designations.
- The phone-reveal permission key is exactly `admin.users.phone.reveal`. It is seeded with **zero grants**; no role, store role, admin or invitation path receives it automatically.
- Every reveal requires a live server-side grant check and a specific operational reason. Reveal audits contain actor, time, reason, target and masked phone only.
- Phone numbers remain masked by default on owned API/UI surfaces. The login phone input remains an intentional credential field.
- Delivery-campaign funding remains per-campaign (`SOFRA`, `Restaurant`, `Shared`) with deterministic integer-fil split and snapshots; legacy unfunded delivery rows stay `NULL` and fail closed.

## 3. Implementation evidence

### 3.1 Loyalty review decisions (canonical backend)

| Artifact | Evidence |
|---|---|
| Migration | Final head `o20261127loyaltyreviewreveal` revises `n20261127fundingreview`; adds `loyalty_review_decisions`, `loyalty_review_decision_authorizations`, `admin_permission_grants`, the zero-grant phone key, immutable decision constraints, and a reviewed append-only trigger that forbids editing/deleting history. Downgrade refuses to drop existing authorization, decision or grant history. |
| Models | `LoyaltyReviewDecision` is unique per `case_id` and stores decision, status, reason, evidence, actor, event link, reversal link and creation time. `LoyaltyReviewDecisionAuthorization` is the owner-designation table. Canonical `AdminPermissionGrant` is explicit and role-independent. |
| API | `GET /admin/loyalty/reviews` lists cases with optional status filter. `POST /admin/loyalty/reviews/{case_id}/decision` accepts strict `decision`, `reason`, `evidence` and `idempotency_key`; `extra` fields are forbidden. Both endpoints require the existing admin boundary. |
| Service | `decide_review()` re-checks admin role and designation, locks the case, replays an identical decision idempotently, rejects a conflicting decision with `409`, and posts at most one reversal. |
| Audit/events | Immutable review events use `loyalty-review-decision:{case_id}`; reversal ledger entries use `loyalty-review-reverse:{case_id}` and link to the original earn. Audit events are `loyalty.admin_review_decision_recorded` and, only when points move, `loyalty.points_reversed`. No financial movement field is ever set. |
| Authority | The global admin role alone is insufficient: `_require_review_decision_authorization()` rejects an absent `loyalty_review_decision_authorizations` row with `403`. |

### 3.2 Admin phone reveal (Admin Dashboard backend)

| Artifact | Evidence |
|---|---|
| Permission | `PHONE_REVEAL_PERMISSION = "admin.users.phone.reveal"`, seeded once by the final canonical migration with zero grants. |
| Grant lifecycle | `POST /admin/users/{id}/phone-reveal-grants` and `DELETE /admin/users/{id}/phone-reveal-grants` require SOFRA Admin, a specific reason and an active global-admin target. Events: `admin.users.phone_reveal.granted` and `admin.users.phone_reveal.revoked`. |
| Reveal endpoints | `POST /admin/users/{id}/phone-reveal` and `POST /admin/invitations/{id}/phone-reveal` require the live grant and an 8–500 character operational reason. |
| Default masking | `/auth/me`, staff list, invitation and user create/list responses mask phones by default; render boundaries in the owned console also mask. |
| Audit | Events `admin.users.phone.revealed` and `admin.invitation.phone.revealed` contain the masked value, never the full number. Actor, subject, time and reason are recorded. |
| Fail-closed guards | Missing/blank reason is rejected; non-admin grantees are rejected; revocation denies on the next request; store-role assignment of the protected key returns `422`. |

## 4. Files changed by this closure

| Area | Files |
|---|---|
| Loyalty decisions | `backend/app/services/loyalty/service.py`, `backend/app/models/loyalty.py`, `backend/app/models/__init__.py`, `backend/app/schemas/loyalty.py`, `backend/app/api/routes/loyalty.py` |
| Identity / migration | `backend/app/models/identity.py`, `backend/migrations/versions/o20261127_loyalty_review_phone_reveal.py`, `backend/migrations/versions/n20261127_funding_loyalty_review.py`, `backend/tests/finance/test_scheduler_migration.py`, `backend/tests/test_phase1_integration.py` |
| Canonical tests | `backend/tests/test_loyalty_ledger.py`, `backend/tests/test_permission_provisioning.py`, `backend/tests/test_migration_sql_safety.py` |
| Admin Dashboard | `backend/app/models/identity.py`, `backend/app/models/__init__.py`, `backend/app/services/phone.py`, `backend/app/schemas/auth.py`, `backend/app/api/routes/admin.py`, `backend/tests/test_phone_privacy_network.py` |
| Owned frontend / docs | `app/manage/pricing/pricing-console.tsx`; `backend/docs/SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md`, `SOFRA_PAYMENT_LOYALTY_IMPLEMENTATION_MASTER_PLAN.md`, `SOFRA_PHASE3_IMPLEMENTATION_PLAN.md`, `SOFRA_PHASE3_PLANNING_FINAL_REPORT.md`, `OPENCODE_LOYALTY_ADMIN_PRIVACY_GAP_CLOSURE_REPORT.md`, `OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md` |

No pre-existing uncommitted or untracked work was deleted or overwritten.

## 5. Verification commands and exact results

| Command | Result |
|---|---|
| `& 'C:\dev\SOFRA\backend\.venv\Scripts\python.exe' -m pytest -q` (`C:\dev\SOFRA\backend`) | `1324 passed, 4 skipped, 621 warnings in 701.44s` |
| `pytest tests/test_migration_sql_safety.py tests/test_permission_provisioning.py -q` | `13 passed` |
| `pytest tests/test_loyalty_ledger.py -q` (targeted decision/reversal suite) | `18 passed` |
| Admin phone HTTP tests via `run_admin_phone_tests.py` | `10 passed` |
| Ruff on all changed canonical and Admin Dashboard Python files | `All checks passed!` |
| `py_compile` on all changed canonical and Admin Dashboard Python files | clean |
| `npx tsc --noEmit` (`C:\dev\SOFRA`) | clean |
| `npm run lint` (`C:\dev\SOFRA`) | `0 errors`, `4 warnings` in pre-existing `docs/audit/browser-audit.mjs` |
| `npm run build` (`C:\dev\SOFRA`) | successful, Next.js `16.4.5`, postbuild CSP hashes updated |
| `npx tsc --noEmit` (`C:\dev\SOFRA-admin-dashboard`) | clean |
| `npm run lint` (`C:\dev\SOFRA-admin-dashboard`) | clean |
| `npm run build` (`C:\dev\SOFRA-admin-dashboard`) | successful, Next.js `16.4.5` |
| Admin backend integration-lineage suite (prior run) | `79 passed, 1 failed` in pre-existing JWT expiry/tampering test |
| `npm run test:e2e:isolated` default harness (prior run) | `35 passed, 4 failed` (harness mismatch plus three sign-in timeouts) |

Warnings are pre-existing `pytest-asyncio` configuration and third-party deprecation warnings. All backend gates used `backend/.venv/Scripts/python.exe`.

## 6. Complete gap register

| ID | Gap | Classification | Final evidence / disposition |
|---|---|---|---|
| D-01 | Earn gated on `delivered` only, not trusted payment | `CLOSED` | Loyalty service checks delivered + local paid; tests cover both event orders. |
| D-02 | Unconditional loyalty/promotion reversal on cancellation | `CLOSED` | Customer paths suppress loyalty withdrawal; store paths reverse pre-award benefits only; an earn blocks reversal. |
| D-04 | No dedicated loyalty-ledger suite | `CLOSED` | `tests/test_loyalty_ledger.py` covers idempotency, caps, negative balance, append-only, concurrency and explicit decisions. |
| D-05 | Expiry ledger entries lack an audit event | `NOT APPLICABLE` | No approved requirement in this decision set; existing expiry behavior unchanged. |
| D-06 | Concurrent duplicate-key race may surface as conflict | `CLOSED` | Two-session disposable PostgreSQL test asserts one earn row; replay paths return existing rows. |
| D-07 | Full reversal after points are spent is not performed | `NOT APPLICABLE` | Approved policy preserves awarded points; no clawback policy was invented. |
| D-12 | Loyalty-review final decision and points withdrawal | `CLOSED` | `KEEP_POINTS`/`REVERSE_POINTS` endpoint with designation gate, immutable audit, replay/conflict safety and one linked reversal; no financial movement. |
| D-12a | Justification classification or penalty for customer cancellation | `CLOSED` | No inference added; original text preserved and only explicit authorized decisions close the case. |
| D-12b | Operational reviewer designation | `CLOSED` | Authorization table is intentionally seeded empty; the owner must name decision reviewers before operational use. |
| D-29 | Stale loyalty decision/closure wording | `CLOSED` | Decision, plan, historical reports and final report reconciled. |
| D-03 | Delivery-discount funder/source metadata absent | `CLOSED` | Funding fields, validation, constraints and snapshots implemented. |
| D-03a | Earlier creator-based cost wording | `CLOSED` | Superseded by per-campaign source selection in decision, plan and final report. |
| D-30 | Non-delivery promotions must not carry funding | `CLOSED` | Schema, service, engine and DB constraint reject metadata. |
| D-31 | Legacy unfunded campaigns not backfilled or activated | `CLOSED` | Nullable fields retained; activation and evaluation fail closed; no rewrite executed. |
| D-32 | Deterministic split with integer fils | `CLOSED` | Restaurant floored first, SOFRA residual; 1-fil 50/50 test passes. |
| D-33 | Funding snapshot in order and redemption | `CLOSED` | `promotion_snapshot` and redemption snapshot tests pass. |
| D-34 | Use `created_by_user_id` as funder mapping | `NOT APPLICABLE` | Explicitly rejected; creator ID remains audit metadata only. |
| D-35 | Finance ledger posting, journal accounts, settlement and tax | `OUT OF OWNERSHIP` | Freebuff/finance-owned; no account, entry or tax treatment was assumed. |
| D-36 | Freebuff consumption of funding metadata | `OUT OF OWNERSHIP` | Snapshot available for handoff; no integration gate or worker activated. |
| D-37 | Refund execution, PayTabs and settlement | `OUT OF OWNERSHIP` | No provider, refund or settlement code touched. |
| D-08 | `discount_total` excludes `delivery_discount` | `NOT APPLICABLE` | Separate fields remain authoritative; no approved aggregate change. |
| D-09 | Promotion reversal rewording after cancellation | `NOT APPLICABLE` | Redemption status reversal is idempotent; stored order amounts stay immutable. |
| D-10 | Owned Admin shell/staff/settings displayed raw phones | `CLOSED` | Boundary and render masking added and tested. |
| D-38 | Server HTTP response bodies exposed raw phones | `CLOSED` | `/auth/me`, staff list and invitation/user create/list masked; 10 HTTP tests pass. |
| D-39 | Malformed/non-string phone values could echo | `CLOSED` | Both helpers return `?` and never echo raw input. |
| D-40 | Phone reveal for any role | `CLOSED` | Exact zero-grant key, explicit grant/revoke, live check, specific reason, masked audit and immediate revocation implemented; owner must name grantees before operational use. |
| D-40a | Protected key attached to a role or auto-granted | `CLOSED` | Store-role assignment rejected; no role or invitation path receives grants automatically. |
| D-41 | Canonical backend auth/admin/invitations/memberships/orders/courier summaries | `OUT OF OWNERSHIP` | Different owner; documented handoff only. |
| D-42 | Canonical `app/manage/admin-console*.tsx` surfaces | `OUT OF OWNERSHIP` | Not edited; handoff only. |
| D-43 | Login phone input masked | `NOT APPLICABLE` | Intentional credential identifier, deliberately unchanged. |
| D-16 | Migration applied to shared/production database | `NOT APPLICABLE` | Additive revisions applied only to ephemeral PostgreSQL clusters. |
| D-17 | Default E2E harness uses integration backend, not Admin Dashboard backend | `BLOCKED` | Harness owner must align the backend; owned network tests already prove masking. |
| D-18 | `••••••01 must not be rendered` E2E failure | `BLOCKED` | Same harness mismatch; masked integration value becomes its own canary. |
| D-19 | Three E2E sign-in timeouts | `BLOCKED` | Pre-existing timing failures; no sign-in/harness source changed. |
| D-20 | Canonical Admin backend schema mismatch (`brands.source_key`, permissions) | `OUT OF OWNERSHIP` | Pre-existing canonical lineage defect, not caused by owned changes. |
| D-21 | Admin integration-lineage JWT expiry test failure | `OUT OF OWNERSHIP` | Pre-existing unrelated failure; `79 passed, 1 failed`. |
| D-22 | Global Python missing `prometheus_client` | `NOT APPLICABLE` | Backend gates use `backend/.venv/Scripts/python.exe`. |
| D-23 | Backend MFA/Auth/RBAC basics or automatic catalog grants | `NOT APPLICABLE` | Enforcement basics untouched; only the approved phone key was seeded additively with zero grants. |
| D-24 | Bot/assistant implementation, prompts, models or tests | `NOT APPLICABLE` | Explicitly out of scope; untouched. |
| D-25 | Four pending COD owner items | `OUT OF OWNERSHIP` | Freebuff COD execution; no account, proof, cadence or difference rule invented. |
| D-26 | Deploy, activation, provider calls, production secrets | `NOT APPLICABLE` | Not authorized in this round. |
| D-11 | Missing Admin `/orders` and `/reports` pages | `NOT APPLICABLE` | No approved requirement in this decision set. |
| D-27 | Flutter app changes or gates | `NOT APPLICABLE` | Baseline unchanged; no Flutter work in this round. |

## 7. Owner actions still required

1. Designate the administrators allowed to decide loyalty reviews in `loyalty_review_decision_authorizations`; the migration seeds zero rows.
2. Name the administrators who may receive `admin.users.phone.reveal`; the migration seeds zero grants and phones stay masked until an explicit grant exists.
3. Assign the Freebuff/finance owner to consume `orders.promotion_snapshot.delivery_funding` and redemption snapshots, and to decide journal accounts, posting, settlement and tax treatment.
4. Align the default E2E harness with the Admin Dashboard backend and resolve the three pre-existing sign-in timeouts.
5. Assign the canonical backend owner to resolve the schema/permission-catalog mismatch and the JWT expiry/tampering test failure.
6. Give separate explicit approval before any shared-database migration application, provider contact, activation, deploy or production secret use.

## 8. Safety confirmation

This closure did **not**:

- modify bot/Qoder/assistant implementation, prompts, models, orchestration, memory, chat ordering, bot tests or bot contracts;
- modify Freebuff-owned PayTabs, payment execution, refund execution, settlement, financial ledger or COD execution;
- modify backend MFA/Auth basics, canonical RBAC enforcement or apply migrations to any shared database;
- invent a loyalty permission/role or automatically grant the phone-reveal key;
- use `sofra_dev`, shared, staging-with-real-data or production databases;
- use Docker volumes, shared services, production settings or production credentials;
- deploy, activate, contact a provider, or execute a real payment, refund, payout or message;
- change Flutter files or rerun Flutter gates.

**Final status: the owned code closures are `CLOSED`; external harness/canonical defects remain `BLOCKED`; finance/canonical ownership remains `OUT OF OWNERSHIP`; production readiness remains `NO`.**
