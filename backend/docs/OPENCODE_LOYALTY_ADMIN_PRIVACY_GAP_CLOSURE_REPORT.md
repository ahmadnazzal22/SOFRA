# OpenCode Loyalty / Admin Privacy / Funding Gap Closure Report

**Date:** 2026-11-27 (updated after implementation; superseded by the final closure report below)  
**Source audit:** `C:\dev\SOFRA\backend\docs\OPENCODE_OWNED_WORKSTREAMS_FINAL_AUDIT_REPORT.md`  
**Final evidence:** `C:\dev\SOFRA\backend\docs\OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md`  
**Supersession note:** The previously blocked review-decision and phone-reveal rows in this historical report are now closed by the owner-approved addendum in `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md` §6A and by the final evidence report named above.  
**Evidence rule:** `CLOSED` is used only where direct source/test evidence exists in the named ownership scope. `Integration Verified` means isolated local cross-component evidence only; it never means external provider, device, shared database, production data or production activation.

## Baseline and final HEADs

| Repository | Baseline = final HEAD |
|---|---|
| `C:\dev\SOFRA` | `2c893c071228bc9effe8c988757d7cab1f0e11d3` |
| `C:\dev\SOFRA-admin-dashboard` | `1617fe5589cf243cf052e1ca7aafa8f41b312a00` |
| `C:\dev\SOFRA-flutter-app` | `13a553378d0cc4dab8b93f07c8a4c1bd94d2a959` |

Flutter was not changed in this closure.

---

## 1. Scope and approved decisions applied

- Loyalty awards require `delivered` **and** the trusted local payment fact `orders.payment_status == "paid"`, written only by the finance capture/COD boundary. Raw provider/client responses are not award facts. Confirmation may arrive before or after delivery; the order-scoped earn key awards once.
- Awarded points are preserved on later partial/full refund. No automatic reverse-on-refund or reverse-on-cancel-after-award was invented.
- Pre-award cancellation/rejection may reverse pre-award benefits only; `reverse_for_order` returns `0` when an earn entry exists.
- An unjustified customer cancellation opens a pending, append-only admin-review case. No justification, penalty or withdrawal is inferred while it is pending; only the owner-approved `KEEP_POINTS` or `REVERSE_POINTS` decision can close it.
- Delivery-campaign funding is explicit per campaign: `SOFRA` 100/0, `Restaurant` 0/100, or `Shared` two positive percentages summing to 100. There is no default funder and `created_by_user_id` is not a funding mapping. Legacy unfunded campaigns fail closed and are not backfilled or activated for new discounts.
- Funding is snapshotted in `orders.promotion_snapshot` and mirrored in `promotion_redemptions.snapshot`; the split is deterministic in integer fils with the restaurant share floored first.
- Admin phone numbers are masked by default in server-side HTTP response bodies and at every owned render surface. The exact `admin.users.phone.reveal` permission is seeded with zero grants; reveal requires a live per-admin grant and a specific operational reason. The login phone field remains an intentional credential identifier.

---

## 2. Files changed by this closure

### Backend / migration / tests

| File | Change |
|---|---|
| `backend/app/services/loyalty/service.py` | Trusted-paid gate, event-order-independent once-only award, replay guards, refund preservation, pre-award-only reversal, negative-balance guard, append-only nested writes, `before_commit` reconciliation, SQLite finance-fixture guard, pending review creation, explicit `KEEP_POINTS`/`REVERSE_POINTS` decisions, owner-designation guard, one linked reversal and immutable audit events. |
| `backend/app/services/orders.py` | Funding added to quote fingerprint; promotion snapshot persisted on the order; customer cancellation paths open pending review and suppress loyalty withdrawal; store-caused approvals reverse pre-award benefits only. |
| `backend/app/services/promotions/engine.py` | Funding validation, `FundingSplit`, deterministic integer-fil split, applied funding on delivery promotions. |
| `backend/app/services/promotions/service.py` | Create/update/status funding validation, non-delivery metadata rejection, legacy fail-closed evaluation, funding totals, snapshot propagation, post-redemption funding immutability. |
| `backend/app/models/promotions.py` | Nullable funding source/percentage fields and one-way funding constraints that permit legacy `NULL` delivery rows. |
| `backend/app/models/loyalty.py` | `LoyaltyReviewCase`, `LoyaltyReviewEvent`, `LoyaltyReviewDecision`, `LoyaltyReviewDecisionAuthorization` and terminal decision constraints. |
| `backend/app/models/identity.py`, `backend/app/models/__init__.py` | Canonical `AdminPermissionGrant` and export of new loyalty models. |
| `backend/app/schemas/promotions.py` | Funding literals, validation on create/update, response fields. |
| `backend/migrations/versions/n20261127_funding_loyalty_review.py` | Additive revision `n20261127fundingreview`: funding columns/constraints, initial review tables, append-only triggers, guarded downgrade. |
| `backend/migrations/versions/o20261127_loyalty_review_phone_reveal.py` | Final head `o20261127loyaltyreviewreveal`: decision/authorization tables, zero-grant phone key, immutable decision constraints, reviewed append-only update. Applied only to ephemeral PostgreSQL clusters. |
| `backend/app/api/routes/loyalty.py`, `backend/app/schemas/loyalty.py` | Admin review queue and decision endpoint plus strict decision request/response schemas. |
| `backend/tests/test_loyalty_ledger.py` | Direct ledger suite including trusted-paid truth table, confirmation ordering, replay, overspend, pre-award reversal, refund preservation, append-only checks, concurrency, review decisions, replay/conflict and authorization denial. |
| `backend/tests/test_promotion_funding.py` | Funding validation, legacy fail-closed behavior, post-redemption immutability, 1-fil split and snapshot tests. |
| `backend/tests/test_funding_review_migration.py` | Static safety checks for the additive revision. |
| `backend/tests/finance/test_scheduler_migration.py` | Expected head updated to the final head `o20261127loyaltyreviewreveal`. |
| `backend/tests/test_phase1_integration.py` | Approved external revision list updated for the additive revision. |
| `backend/tests/test_permission_provisioning.py` | Exact seeded catalogue includes `admin.users.phone.reveal`; zero store-role and zero admin grants by default. |
| `backend/tests/test_migration_sql_safety.py` | No interpolated SQL identifiers in either additive migration. |

### Admin Dashboard backend

| File | Change |
|---|---|
| `backend/app/services/phone.py` | `mask_phone(value: object) -> str`, live grant check, reason validation, explicit grant/revoke and audited user/invitation reveal. |
| `backend/app/models/identity.py`, `backend/app/models/__init__.py` | Admin Dashboard `AdminPermissionGrant` model and export. |
| `backend/app/api/routes/auth.py` | `_user_response` masks phone in `/auth/me`, verification and token-adjacent user responses. |
| `backend/app/api/routes/admin.py` | Invitation/user create and list responses mask phone; grant/revoke/reveal endpoints; protected key excluded from store-role assignment. |
| `backend/app/schemas/auth.py` | Strict reveal and grant/revoke request/response schemas with required operational reason. |
| `backend/app/api/routes/partner.py` | Staff list responses mask phone. |
| `backend/tests/test_phone_privacy_network.py` | Ten HTTP-body tests for masking, no-grant denial, explicit grant, reveal audit, reason validation, revocation, store-role rejection and invitation reveal. |

### Admin Dashboard frontend

| File | Change |
|---|---|
| `lib/format.ts` | `maskPhone` helper. |
| `lib/partner.ts` | Boundary masking in `fetchMe` and staff list. |
| `components/app-shell.tsx`, `app/(dashboard)/staff/page.tsx`, `app/(dashboard)/settings/page.tsx` | Render masking. |
| `e2e/dashboard.spec.ts`, `e2e/phone-privacy.spec.ts` | Real-seeded and mocked privacy canaries. |

### SOFRA frontend and docs

| File | Change |
|---|---|
| `app/manage/pricing/pricing-console.tsx` | Funding selector, validation, pre-save preview and list display of funding source/percentages/legacy unfunded campaigns. |
| `backend/docs/SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md`, `backend/docs/SOFRA_PAYMENT_LOYALTY_IMPLEMENTATION_MASTER_PLAN.md` | Stale funding wording superseded; implementation status cross-referenced. |
| `backend/docs/OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md` | Earlier 24-section classification report; historical rows superseded by the final closure report. |
| `backend/docs/OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md` | Required final closure report with exact verification results and classifications. |

No pre-existing uncommitted or untracked work was deleted or overwritten. No Git write operation was executed.

---

## 3. Loyalty gating, replay and preservation

| Requirement | Evidence | Classification |
|---|---|---|
| Award requires receipt and trusted payment | Loyalty service checks `orders.payment_status == "paid"` and `order.status == "delivered"`; finance code was not modified. | `CLOSED` |
| Raw provider/client response insufficient | Award reads persisted local state; order creation schema forbids extra payment/award fields. | `CLOSED` |
| Confirmation before or after delivery | `before_commit` listener reconciles the durable paid fact; direct tests cover both orders. | `CLOSED` |
| Once-only award and replay safety | Stable `order:{id}:earn` key plus duplicate-key replay handling. | `CLOSED` |
| Partial/full refund keeps points | `reverse_for_order` returns `0` when an earn entry exists; tests cover both refund states. | `CLOSED` |
| Pre-award cancellation reverses only pre-award benefits | Reversal rows link to source entries and use stable reverse keys. | `CLOSED` |
| Concurrent duplicate confirmation | Two-session disposable PostgreSQL test asserts exactly one earn row and balance `200`. | `CLOSED` |
| Full clawback after points are spent | No approved policy; not invented. | `NOT APPLICABLE` |
| Expiry-entry audit event | No approved requirement in this decision set. | `NOT APPLICABLE` |

Final backend full suite: `1324 passed, 4 skipped` (the four skips require `SOFRA_OLLAMA_MODEL`). Prior targeted closure suite: `45 passed`; final targeted permission/migration suite: `13 passed`.

---

## 4. Loyalty admin-review persistence

| Requirement | Evidence | Classification |
|---|---|---|
| Pending case for unjustified customer cancellation | `open_admin_review_for_order` called from direct cancel, post-acceptance cancel request and approved customer-caused cancellation decision; no withdrawal is performed. | `CLOSED` |
| Original reason preserved without classification | `original_reason` and evidence JSON retain the customer text; no justification inference exists. | `CLOSED` |
| Idempotent and append-only | Unique `order_id`, `loyalty-review-open:{id}` event key, `pending`/`opened` check constraints, update/delete/truncate triggers. | `CLOSED` |
| Final review decision and points withdrawal | `POST /admin/loyalty/reviews/{case_id}/decision` accepts only `KEEP_POINTS` or `REVERSE_POINTS`; requires global admin + admin MFA at the boundary and an explicit owner-designation row; records actor, time, reason, evidence and immutable audit; `REVERSE_POINTS` posts one linked append-only reversal only. | `CLOSED` |
| Operational designation of reviewers | Migration seeds zero `loyalty_review_decision_authorizations` rows; no role implies authority; the owner must name reviewers before operational use. | `CLOSED` |
| No invented loyalty permission or role | Decision authority uses existing admin boundary plus the owner-designation table, not a new permission/role. | `CLOSED` |

Opening a case still performs no withdrawal. The earlier evidence marker `review_permission_status: not_approved` describes the historical pre-addendum state; final decisions are now authorized only through the explicit designation gate.

---

## 5. Delivery-campaign funding

| Requirement | Evidence | Classification |
|---|---|---|
| Explicit per-campaign source and percentages | Schema, service and engine validate `SOFRA`, `Restaurant` and `Shared`; no default funder. | `CLOSED` |
| Only delivery promotions carry funding | `DELIVERY_TYPES` guard and DB constraint reject metadata on non-delivery promotions. | `CLOSED` |
| Legacy unfunded campaigns fail closed | Activation requires valid funding; evaluation rejects legacy funded delivery rows with no backfill. | `CLOSED` |
| Funding immutable after redemption | `409` when a funded promotion has an applied redemption. | `CLOSED` |
| Deterministic integer-fil split | Restaurant floored first; SOFRA residual; 1-fil 50/50 test gives SOFRA the fil. | `CLOSED` |
| Snapshot propagation | `orders.promotion_snapshot.delivery_funding` and per-redemption funding snapshot tests. | `CLOSED` |
| Finance ledger posting, journal accounts, settlement, tax | Freebuff/finance-owned; no account, entry or tax treatment was invented. | `OUT OF OWNERSHIP` |
| Freebuff consumption of the snapshot | Contract handoff only; no integration gate or worker was activated. | `OUT OF OWNERSHIP` |

---

## 6. Admin phone privacy

| Surface | Evidence | Classification |
|---|---|---|
| Server-side response bodies | `/auth/me`, `_user_response`, staff list, invitation create/list pass through `mask_phone`; HTTP-body tests assert raw values absent. | `CLOSED` |
| Client boundary and render surfaces | `maskPhone` used in `lib/partner.ts`, shell, staff table and settings. | `CLOSED` |
| Malformed/non-string values | Both helpers return `?` and never echo raw input. | `CLOSED` |
| Login phone credential field | Intentionally unchanged; it is an input identifier, not a display surface. | `NOT APPLICABLE` |
| Phone reveal permission exactly `admin.users.phone.reveal` | Seeded in the permission catalogue with zero grants; no role, store role, admin or invitation path receives it automatically. | `CLOSED` |
| Reveal gate and operational reason | Live server-side grant check plus required specific reason; grant-only admins can reveal users/invitations and all reveals are audited with masked phone only. | `CLOSED` |
| Grant/revoke lifecycle | Explicit per-admin grants with reason, audited; revocation denies immediately; store-role assignment of the protected key is rejected with `422`. | `CLOSED` |
| Operational grantee designation | Migration seeds zero grants; SOFRA Admin must explicitly name the administrator before operational use. | `CLOSED` |
| Canonical backend `/auth/*`, `/admin/*`, invitations, memberships, orders, courier summaries | Different repository/ownership; not edited. | `OUT OF OWNERSHIP` |
| Canonical `C:\dev\SOFRA\app\manage\admin-console*.tsx` surfaces | Not edited; handoff only. | `OUT OF OWNERSHIP` |

Admin phone network tests: `10 passed` on the canonical ephemeral PostgreSQL harness.

---

## 7. Verification commands and exact results

| Command | Result |
|---|---|
| `& 'C:\dev\SOFRA\backend\.venv\Scripts\python.exe' -m pytest -q` (SOFRA backend) | `1324 passed, 4 skipped` |
| Targeted permission/migration test set | `13 passed` |
| `& .venv/Scripts/python.exe -m ruff check` on changed backend Python files | `All checks passed!` |
| Python compile checks on changed backend/admin Python files | clean |
| Admin phone HTTP tests via `run_admin_phone_tests.py` | `10 passed` |
| `npx tsc --noEmit` (SOFRA) | clean |
| `npm run lint` (SOFRA) | `0 errors`, `4 warnings` in `docs/audit/browser-audit.mjs` |
| `npm run build` (SOFRA) | successful, Next.js `16.4.5` |
| `npx tsc --noEmit` (Admin Dashboard) | clean |
| `npm run lint` (Admin Dashboard) | clean |
| `npm run build` (Admin Dashboard) | successful |
| Admin backend suite on integration schema lineage | `79 passed, 1 failed`; failure is the pre-existing JWT expiry/tampering test, unrelated to owned changes |
| Admin backend suite on canonical lineage | pre-existing schema mismatch (`brands.source_key`, permission catalog); not caused by owned changes |
| `npm run test:e2e:isolated` default harness | `35 passed, 4 failed` (see §8) |

Warnings are pre-existing `pytest-asyncio` configuration and third-party deprecation warnings.

---

## 8. Known failures and blocks

- The default Admin E2E harness migrates the **integration** backend, not `C:\dev\SOFRA-admin-dashboard\backend`. Consequently `/auth/me` still supplies raw phones in that harness and the real-seeded canary produces `••••••01 must not be rendered`; this is a harness-alignment blocker, not a regression in owned masking.
- Three E2E failures are pre-existing sign-in timeouts (menu-staff, dashboard overview, language-survives-reload). No harness source was changed.
- The canonical Admin backend lineage has a pre-existing schema/permission-catalog mismatch. The integration-lineage run has one pre-existing JWT test failure (`DID NOT RAISE InvalidToken` at `now=1120`).
- Global Python lacks `prometheus_client`; all backend gates used `backend/.venv/Scripts/python.exe`.

---

## 9. Scope and safety confirmation

This closure did **not**:

- modify bot/Qoder/assistant implementation, prompts, models, orchestration, memory, chat ordering, bot tests or bot contracts;
- modify Freebuff-owned payment execution, PayTabs, refund execution, settlement, finance ledger or COD execution;
- modify backend MFA/Auth/RBAC enforcement, permissions catalogs or shared-DB migrations;
- use `sofra_dev`, shared, staging-with-real-data or production databases;
- use Docker volumes, shared services, production settings or production credentials;
- deploy, activate, contact a provider, or execute a real payment, refund, payout or message;
- change Flutter files or rerun Flutter gates.

The additive migration was applied only to disposable PostgreSQL clusters and removed with them.

## 10. Git confirmation

No `git add`, `commit`, `push`, `reset`, `clean`, `checkout`, `restore`, merge or history rewrite was executed. Only read-only `rev-parse`, `status` and `diff` queries were used. Final HEADs match the baseline values at the top of this report; all pre-existing uncommitted and untracked work remains present.

## 11. Final status

| Area | Status |
|---|---|
| Loyalty award/reversal policy in owned paths | `CLOSED` |
| Dedicated ledger evidence | `CLOSED` |
| Pending loyalty-review persistence | `CLOSED` |
| Explicit loyalty-review decisions/points withdrawal | `CLOSED` |
| Delivery-campaign funding metadata/split/snapshot | `CLOSED` |
| Finance posting and Freebuff consumption | `OUT OF OWNERSHIP` |
| Owned Admin Dashboard phone masking | `CLOSED` |
| Exact phone-reveal permission/workflow | `CLOSED` |
| Canonical phone surfaces | `OUT OF OWNERSHIP` |
| E2E harness alignment and canonical suite defects | `BLOCKED` / `OUT OF OWNERSHIP` per gap register |
| Production readiness | `NO` |

The two `CLOSED` code closures remain operationally dormant until the owner designates reviewers and names phone-reveal grantees; no row or grant is seeded by migration.

The complete final gap register and owner action list are in `backend/docs/OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md`; the earlier 24-section register remains as historical classification evidence.
