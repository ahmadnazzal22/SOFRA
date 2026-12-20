# OpenCode Owner-Decisions Implementation Report

**Date:** 2026-11-27; final closure addendum 2026-11-27  
**Purpose:** historical evidence-based classification report, superseded for the final review-decision and phone-reveal closures by `OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md`. The rows below are retained as the earlier decision history and updated where the owner approved a final decision.  
**Scope:** OpenCode-owned backend, Admin Dashboard backend/frontend and the SOFRA pricing console only. Freebuff/finance, canonical backend Auth/Admin surfaces and bot/assistant work are handoff only.  
**Evidence rule:** a gap is `CLOSED` only with direct source, migration or test evidence in the named scope. `Integration Verified` means isolated local cross-component evidence only; it never means provider, device, shared database, production data or activation.

**Baseline and final HEADs**

| Repository | Baseline HEAD | Final HEAD |
|---|---|---|
| `C:\dev\SOFRA` | `2c893c071228bc9effe8c988757d7cab1f0e11d3` | unchanged |
| `C:\dev\SOFRA-admin-dashboard` | `1617fe5589cf243cf052e1ca7aafa8f41b312a00` | unchanged |
| `C:\dev\SOFRA-flutter-app` | `13a553378d0cc4dab8b93f07c8a4c1bd94d2a959` | unchanged |

---

## 1. Document purpose and closure level

This report closes the implementation and verification round recorded in:

- `backend/docs/OPENCODE_OWNED_WORKSTREAMS_FINAL_AUDIT_REPORT.md`
- `backend/docs/OPENCODE_LOYALTY_ADMIN_PRIVACY_GAP_CLOSURE_REPORT.md`
- `backend/docs/SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md`
- `backend/docs/SOFRA_PAYMENT_LOYALTY_IMPLEMENTATION_MASTER_PLAN.md`

The later owner-approved closure for `KEEP_POINTS`/`REVERSE_POINTS` and
`admin.users.phone.reveal` is recorded in
`backend/docs/OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md`.

It does **not** claim production readiness. Every gap is classified with exactly one of these labels: `CLOSED`, `BLOCKED`, `OUT OF OWNERSHIP`, or `NOT APPLICABLE`.

---

## 2. Decision register and supersessions

| Owner decision | Implemented interpretation | Classification |
|---|---|---|
| Trusted payment fact is local `orders.payment_status == "paid"` written only by finance capture/COD | Loyalty service reads persisted order state; raw provider/client response insufficient | `CLOSED` |
| Award requires `delivered` **and** trusted `paid`; once per order regardless of event order | Order-scoped `order:{id}:earn` key plus `before_commit` reconciliation | `CLOSED` |
| Awarded points remain after partial/full refund | No reverse-on-refund; `reverse_for_order` returns `0` when an earn exists | `CLOSED` |
| Pre-award cancellation/rejection may reverse pre-award benefits only | Reversal is gated by absence of an earn entry; append-only reverse rows | `CLOSED` |
| Customer/restaurant-caused refund does not withdraw points | Refund lifecycle stays independent from loyalty lifecycle | `CLOSED` |
| Unjustified customer cancellation enters documented admin review | Pending, append-only review case opened; no justification inferred; only explicit `KEEP_POINTS`/`REVERSE_POINTS` decisions close it | `CLOSED` |
| No invented loyalty-review permission/role | Existing admin + admin MFA boundary plus owner-designation table; no new loyalty permission or role | `CLOSED` |
| Funding source chosen per campaign at creation | `SOFRA` 100/0, `Restaurant` 0/100, `Shared` explicit positive percentages summing to 100; no default | `CLOSED` |
| Earlier creator-based cost wording superseded | Funding metadata is campaign-selected, not derived from creator identity | `CLOSED` |
| Funding applies only to `free_delivery`, `delivery_percent`, `delivery_fixed` | Service/schema/engine and DB constraint reject metadata on other types | `CLOSED` |
| Legacy unfunded campaigns not backfilled, activated or used | Nullable fields retained; service and engine fail closed | `CLOSED` |
| Funding snapshot in `orders.promotion_snapshot` plus mirrored redemption snapshot | Both paths implemented and tested | `CLOSED` |
| Deterministic integer-fil split | Restaurant floored first; SOFRA receives residual | `CLOSED` |
| Phone masked by default at API/UI boundary | Server-side response masking plus owned render masking | `CLOSED` |
| Login phone input remains a credential field | Deliberately unchanged | `NOT APPLICABLE` |
| Exact `admin.users.phone.reveal` permission | Seeded with zero grants; explicit grant/revoke/reveal with reason and masked audit | `CLOSED` |

---

## 3. Ownership boundary and forbidden actions

### Owned and changed

- Order quote fingerprint, promotion snapshot persistence and cancellation triggers in `backend/app/services/orders.py`.
- Loyalty award, reversal and review persistence in `backend/app/services/loyalty/service.py`.
- Promotion funding validation, splitting and snapshots in `backend/app/services/promotions/**`.
- Promotion/loyalty models and schemas in `backend/app/models/**` and `backend/app/schemas/**`.
- Additive Alembic revisions `n20261127fundingreview` and final head `o20261127loyaltyreviewreveal`.
- Explicit `KEEP_POINTS`/`REVERSE_POINTS` review decisions, owner-designation gate and linked append-only reversal.
- Admin Dashboard backend response masking, frontend render masking and the zero-grant `admin.users.phone.reveal` grant/revoke/reveal workflow.
- SOFRA pricing console funding selector/preview/list display.
- Targeted tests and stale documentation updates.

### Explicitly not changed

- Bot/Qoder/assistant implementation, prompts, models, orchestration, memory, chat ordering, bot tests or bot contracts.
- PayTabs, payment execution, refund execution, settlement, finance ledger posting, COD execution or journal accounts.
- Backend MFA/Auth/RBAC enforcement basics; canonical shared-DB migration application or automatic policy grants. The approved phone-reveal key was seeded additively with zero grants, and no existing role received it automatically.
- Canonical backend `/auth/*`, `/admin/*`, invitations, memberships, orders, courier summaries and `C:\dev\SOFRA\app\manage\admin-console*.tsx` phone exposure.
- `sofra_dev`, shared/staging/production databases, Docker volumes, shared services, production settings or secrets.
- Deploy, activation, provider contact, real payment/refund/message, or any Git write operation.

---

## 4. Full inventory of changed files

### Backend implementation

| File | Change summary |
|---|---|
| `backend/app/services/loyalty/service.py` | Trusted-paid gate, event-order-independent once-only award, replay guards, no withdrawal after award, pre-award-only reversal, SQLite finance-fixture guard, pending review creation, explicit decisions, authorization gate, linked reversal and audit. |
| `backend/app/services/orders.py` | Funding in quote fingerprint; promotion snapshot persisted; customer cancellations open review and suppress withdrawal; store-caused approvals reverse pre-award benefits only. |
| `backend/app/services/promotions/engine.py` | `validate_funding`, `FundingSplit`, `split_delivery_funding`, applied funding on delivery promotions. |
| `backend/app/services/promotions/service.py` | Create/update/status validation, non-delivery metadata rejection, legacy fail-closed evaluation, funding totals, snapshots, post-redemption immutability. |
| `backend/app/models/promotions.py` | Nullable funding fields and one-way funding constraints. |
| `backend/app/models/loyalty.py` | `LoyaltyReviewCase`, `LoyaltyReviewEvent`, `LoyaltyReviewDecision`, `LoyaltyReviewDecisionAuthorization`, pending and terminal decision constraints. |
| `backend/app/models/identity.py`, `backend/app/models/__init__.py` | Canonical `AdminPermissionGrant` and exports of new loyalty models. |
| `backend/app/schemas/promotions.py` | Funding literals, create/update validation and response fields. |
| `backend/app/schemas/loyalty.py` | Strict decision request/response schemas. |
| `backend/app/api/routes/loyalty.py` | Admin review queue and decision endpoint. |

### Migration and tests

| File | Change summary |
|---|---|
| `backend/migrations/versions/n20261127_funding_loyalty_review.py` | Additive funding/review revision with append-only triggers and guarded downgrade. |
| `backend/migrations/versions/o20261127_loyalty_review_phone_reveal.py` | Final head `o20261127loyaltyreviewreveal`: decision/authorization tables, zero-grant phone key and immutable decision constraints. |
| `backend/tests/test_loyalty_ledger.py` | Trusted-paid truth table, replay, overspend, pre-award reversal, refund preservation, append-only, concurrency, review decisions, replay/conflict and authorization denial. |
| `backend/tests/test_promotion_funding.py` | Funding validation, legacy fail-closed, post-redemption immutability, 1-fil split, snapshot propagation. |
| `backend/tests/test_funding_review_migration.py` | Static migration safety. |
| `backend/tests/finance/test_scheduler_migration.py` | Expected head updated to the final head `o20261127loyaltyreviewreveal`. |
| `backend/tests/test_phase1_integration.py` | Additive revision added to approved external revision list. |
| `backend/tests/test_permission_provisioning.py` | Exact seeded catalogue with `admin.users.phone.reveal` and zero grants. |
| `backend/tests/test_migration_sql_safety.py` | Guards against interpolated SQL identifiers in additive migrations. |

### Admin Dashboard and SOFRA frontend

| File | Change summary |
|---|---|
| `backend/app/services/phone.py` | `mask_phone`, live grant check, reason validation, explicit grant/revoke and audited reveal. |
| `backend/app/models/identity.py`, `backend/app/models/__init__.py` | Admin Dashboard `AdminPermissionGrant` and export. |
| `backend/app/api/routes/auth.py`, `admin.py`, `partner.py` | Server-side masking, protected-key filter and grant/revoke/reveal endpoints. |
| `backend/app/schemas/auth.py` | Reveal and grant/revoke request/response schemas. |
| `backend/tests/test_phone_privacy_network.py` | Ten HTTP-body privacy, authorization, audit, revocation and reason tests. |
| `lib/format.ts`, `lib/partner.ts`, `components/app-shell.tsx`, `app/(dashboard)/staff/page.tsx`, `app/(dashboard)/settings/page.tsx` | Client boundary and render masking. |
| `e2e/dashboard.spec.ts`, `e2e/phone-privacy.spec.ts` | Real-seeded and mocked privacy canaries. |
| `app/manage/pricing/pricing-console.tsx` | Funding selector, validation, preview and list display. |

### Documentation

| File | Change summary |
|---|---|
| `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md` | Funding decision superseded; implementation status cross-referenced. |
| `SOFRA_PAYMENT_LOYALTY_IMPLEMENTATION_MASTER_PLAN.md` | Funding plan and status updated. |
| `OPENCODE_LOYALTY_ADMIN_PRIVACY_GAP_CLOSURE_REPORT.md` | Rewritten to reflect implemented state and superseded rows reconciled. |
| `OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md` | Historical classification report; final-decision rows reconciled. |
| `OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md` | Required final closure report. |

Temporary harness scripts used for isolated verification live outside the repositories under `C:\Users\ahmad\AppData\Local\Temp\opencode\` and are not part of the deliverable.

---

## 5. Loyalty award gate: delivered plus trusted paid

`_payment_is_confirmed()` in `backend/app/services/loyalty/service.py` accepts only `order.payment_status == "paid"`. That value is written by the finance capture/COD boundary after a verified movement; it is not accepted from an order-create schema or a raw provider response. `earn_for_order()` additionally requires `order.status == "delivered"`.

The `Order.payment_status` attribute listener records a trusted-confirmation flag, and the global `Session.before_commit` listener calls `earn_for_order()` just before commit so a confirmation arriving after delivery is awarded in the same durable transaction. The listener is guarded for SQLite finance fixtures, which intentionally create only finance tables; PostgreSQL deployments with migrated loyalty tables retain normal behavior.

Direct tests cover:

- paid but not delivered → no award;
- delivered but unpaid → no award;
- paid → delivered → one award;
- delivered → paid → one award;
- repeated confirmation → same ledger row.

**Classification for this mechanism:** `CLOSED`.

---

## 6. Loyalty replay, idempotency and preservation

The stable earn key is `order:{order_id}:earn`. `_existing_entry()` and duplicate-key replay handling make repeated delivery events, repeated confirmations and concurrent confirmations resolve to the same ledger row. Reversals use `order:{order_id}:reverse:{entry.id}` and link back with `source_entry_id`.

`reverse_for_order()` checks for an existing earn entry first and returns `0` without writing any movement. Tests assert that partial refund, full refund (`payment_status = "refunded"`) and a pending review leave the single earn row and the `200` JOD balance unchanged.

Redemption uses the same append-only/idempotent mechanics and rejects negative balances before appending. Two-session concurrency on a dedicated ephemeral PostgreSQL cluster produces exactly one earn row.

**Classification:** `CLOSED`.

---

## 7. Cancellation, rejection and refund behavior

| Path | Owned behavior |
|---|---|
| Store rejects an order | `_reverse_order_benefits()` reverses promotions and pre-award loyalty movements only; an existing earn blocks reversal. |
| Customer cancels before acceptance | Promotion reversal only; loyalty reversal suppressed; pending review opened. |
| Customer requests cancellation after acceptance | `cancel_request_by = "customer"`, reason required, pending review opened; no immediate withdrawal. |
| Customer-caused request approved | `reverse_loyalty=False`; points remain; order/cancellation events written idempotently. |
| Store-caused request approved by customer | `reverse_loyalty=True`; pre-award benefits only may reverse. |
| Refund execution | Not touched, executed or posted; remains Freebuff/finance-owned. |

Promotion reversals mark redemptions `reversed` idempotently and do not rewrite stored historical order amounts.

**Classification:** `CLOSED` for owned cancellation/rejection paths; refund execution is `OUT OF OWNERSHIP`.

---

## 8. Loyalty review persistence and final decision

`LoyaltyReviewCase` stores one case per order. `LoyaltyReviewEvent` records the append-only opened event with idempotency key `loyalty-review-open:{order_id}`; both tables have update/delete/truncate triggers. `open_admin_review_for_order()` returns an existing case on replay and handles concurrent unique-key races by re-reading the case.

The final head adds `LoyaltyReviewDecision` and `LoyaltyReviewDecisionAuthorization`. The only accepted decisions are `KEEP_POINTS` and `REVERSE_POINTS`; the decision row is unique per case and append-only. Each decision stores the actor, reason, evidence, decision time and resulting status, and emits an immutable audit event. Replays of the same case/decision return the stored result; conflicts are rejected with `409`.

Decision authority uses the existing global `admin` role and administrative MFA at the API boundary **plus** an explicit owner-designation row. No loyalty permission or role was invented, and the migration seeds zero designations. `KEEP_POINTS` performs no ledger movement. `REVERSE_POINTS` appends one linked ledger reversal keyed by `loyalty-review-reverse:{case_id}` and posts no financial movement.

**Classification:** pending case persistence and final decisions `CLOSED`; operational use requires the owner to designate reviewers.

---

## 9. Delivery funding validation and fail-closed legacy behavior

`validate_funding()` enforces:

- non-delivery promotions carry no funding metadata;
- delivery promotions require an explicit source and both percentages;
- `SOFRA` = 100/0, `Restaurant` = 0/100;
- `Shared` = two positive percentages summing to exactly 100;
- no default funder and no derivation from `created_by_user_id`.

`PromotionCreateRequest` and `PromotionUpdateRequest` validate at the schema layer; `create_promotion`, `update_promotion` and `set_promotion_status` translate engine errors to `422`. Funding updates must be complete and are forbidden after an applied redemption (`409`).

Legacy delivery rows may remain `NULL` because the migration uses one-way constraints; they cannot be activated for new discounts or applied by the engine, and evaluation records an explicit rejection reason. No backfill, assumption or activation was performed.

**Classification:** `CLOSED`.

---

## 10. Deterministic funding split and snapshot propagation

`split_delivery_funding()` converts the exact JOD amount to integer fils, floors the restaurant share first, and assigns the residual to SOFRA. A 50/50 split of one fil therefore gives the fil to SOFRA. Amounts are requantized to three decimals before snapshotting.

`promotion_snapshot()` records per-applied-discount `funding` and aggregate `delivery_funding` with `total_fils`, `sofra_fils`, `restaurant_fils` and amounts. `record_redemptions()` mirrors the per-discount funding into `promotion_redemptions.snapshot`. The quote fingerprint binds funding into the confirmed quote so a stale or modified quote cannot be reused.

No new order money table or money column was introduced; `orders.promotion_snapshot` JSONB is the owned persistence surface. The later additive revision introduced authorization/decision records and the zero-grant admin permission key, not any money column.

**Classification:** `CLOSED`.

---

## 11. Order, API and schema surface

- `backend/app/schemas/promotions.py` exposes `FundingSource`, funding fields, validation and responses.
- `backend/app/models/promotions.py` adds nullable fields with source, shape, pair, total and per-source constraints.
- `backend/app/services/orders.py` stores `promotion_snapshot` on the order and includes funding in the quote fingerprint.
- Existing client price fields remain forbidden; no client-supplied funder, total, discount or payment flag can enter the award/funding path.
- No new order monetary columns, ledger table or permission record was added.

**Classification:** `CLOSED`.

---

## 12. Migration, constraints, triggers and downgrade safety

Revision `n20261127fundingreview` down-revisions `m20261126schedulercontrol` and adds the funding columns, seven one-way funding constraints that still permit legacy `NULL` delivery rows, the initial review tables, pending/opened-only constraints, idempotency uniqueness, append-only/no-truncate triggers and a guarded downgrade. Final revision `o20261127loyaltyreviewreveal` now revises it and is the sole head in the ephemeral test lineage. It adds:

- `loyalty_review_decisions` and `loyalty_review_decision_authorizations`;
- immutable decision type, status, actor, reason, evidence and time constraints;
- `admin_permission_grants` and the exact `admin.users.phone.reveal` key with zero grants;
- a reviewed append-only trigger that permits a terminal decision but never edits or deletes history;
- a downgrade guard that refuses to drop authorization, decision or grant history.

Both revisions were applied only to disposable PostgreSQL clusters. `tests/test_funding_review_migration.py`, `tests/test_migration_sql_safety.py`, `tests/test_permission_provisioning.py` and `tests/finance/test_scheduler_migration.py` verify shape, head and zero-grant state without contacting shared databases.

**Classification:** `CLOSED` for the additive revision; shared/production application is `NOT APPLICABLE`.

---

## 13. Admin Dashboard server-side phone masking

`backend/app/services/phone.py::mask_phone()` returns `••••••` plus the last two digits for strings with at least two digits; non-strings and shorter values return `?` and never echo raw input.

Server-side masking is applied to:

- `_user_response()` and therefore `/auth/me` and verification/token-adjacent user responses;
- staff list responses in `backend/app/api/routes/partner.py`;
- invitation and user create/list responses in `backend/app/api/routes/admin.py`.

The exact key `admin.users.phone.reveal` is seeded with zero grants. `has_phone_reveal_permission()` performs a live server-side grant check for every reveal; `reveal_user_phone()` and `reveal_invitation_phone()` require a specific operational reason and audit only the masked phone, actor, target, time and reason. `grant_phone_reveal()` and `revoke_phone_reveal()` are explicit, reason-bearing and audited; the store-role assignment endpoint rejects the protected key.

`backend/tests/test_phone_privacy_network.py` asserts raw phone strings are absent from default HTTP response bodies, all returned values are masked, reveal is denied without a grant, granted reveal succeeds with masked audit, blank/missing reasons are rejected, revocation denies immediately, and the protected key cannot be attached to a store role.

**Classification:** `CLOSED` for owned Admin Dashboard backend routes; operational use requires an explicit owner-named grant.

---

## 14. Admin Dashboard client-side masking and E2E canaries

`lib/format.ts::maskPhone()` mirrors the server helper. `lib/partner.ts` masks the `/auth/me` and staff-list boundary values; `components/app-shell.tsx`, `app/(dashboard)/staff/page.tsx` and `app/(dashboard)/settings/page.tsx` mask rendered values.

`e2e/dashboard.spec.ts` reads real seeded phones from the API and asserts they are not rendered in English or Arabic. `e2e/phone-privacy.spec.ts` covers admin/null/empty/malformed/non-string values with mocked APIs. The sign-in phone input remains an intentional credential field.

**Classification:** `CLOSED` for owned client surfaces; login credential field `NOT APPLICABLE`.

---

## 15. Out-of-owner canonical phone surfaces

The following were read for handoff and were **not** edited:

- canonical `C:\dev\SOFRA\backend\app\api\routes\auth.py`, `admin.py`, `orders.py` and courier/delivery summary routes;
- canonical invitations, memberships and order response models that still expose raw `phone_e164`;
- canonical `C:\dev\SOFRA\app\manage\admin-console*.tsx` display surfaces.

These belong to the canonical backend/console owner and remain untouched. The approved permission/reveal workflow was added only inside the owned Admin Dashboard backend; no canonical contract was changed.

**Classification:** `OUT OF OWNERSHIP`.

---

## 16. Backend and migration test evidence

| Command / suite | Result |
|---|---|
| `& 'C:\dev\SOFRA\backend\.venv\Scripts\python.exe' -m pytest -q` | `1324 passed, 4 skipped` |
| Targeted permission/migration SQL-safety tests | `13 passed` |
| `& .venv/Scripts/python.exe -m ruff check` on all changed backend Python files | `All checks passed!` |
| Python compile checks on changed backend and admin Python files | clean |
| `tests/test_promotion_funding.py` | funding validation, legacy fail-closed, post-redemption immutability, 1-fil split and snapshot tests passed |
| `tests/test_loyalty_ledger.py` | expanded direct suite including decisions, replay/conflict, authorization denial and two-session concurrency passed |
| `tests/test_funding_review_migration.py`, `tests/test_migration_sql_safety.py` | additive/revision and SQL-identifier safety checks passed |
| `tests/test_permission_provisioning.py` | exact catalogue plus zero default admin grants passed |
| `tests/finance/test_scheduler_migration.py` | final head `o20261127loyaltyreviewreveal` verified on ephemeral PostgreSQL |
| `tests/test_phase1_integration.py::test_alembic_head_unchanged_and_no_integration_revision` | passed with approved additive revision |

The four skips are Ollama integration tests requiring `SOFRA_OLLAMA_MODEL`. The global Python interpreter lacks `prometheus_client`; all backend gates used `backend/.venv/Scripts/python.exe`.

---

## 17. Frontend, Admin backend and E2E evidence

| Gate | Result |
|---|---|
| `npx tsc --noEmit` (`C:\dev\SOFRA`) | clean |
| `npm run lint` (`C:\dev\SOFRA`) | `0 errors`, `4 warnings` in pre-existing `docs/audit/browser-audit.mjs` |
| `npm run build` (`C:\dev\SOFRA`) | successful, Next.js `16.4.5` |
| `npx tsc --noEmit` (Admin Dashboard) | clean |
| `npm run lint` (Admin Dashboard) | clean |
| `npm run build` (Admin Dashboard) | successful |
| Admin phone HTTP tests via `C:\Users\ahmad\AppData\Local\Temp\opencode\run_admin_phone_tests.py` | `10 passed` on canonical ephemeral PostgreSQL |
| Admin backend integration-lineage suite | `79 passed, 1 failed` |
| Admin backend canonical-lineage suite | pre-existing `brands.source_key` / permission-catalog schema mismatch |
| `npm run test:e2e:isolated` default harness | `35 passed, 4 failed` |

The single integration-lineage failure is `tests/test_auth_services.py::test_jwt_round_trip_and_rejects_tampering_expiry_and_wrong_audience` (`DID NOT RAISE InvalidToken` at `now=1120`), unrelated to owned changes.

The four default E2E failures are:

1. `••••••01 must not be rendered` in `e2e/dashboard.spec.ts:53`;
2. menu-staff sign-in timeout;
3. dashboard overview sign-in timeout;
4. language-survives-reload sign-in timeout.

The first is caused by the harness using the integration backend, where server-side masking is not deployed; the canary reads already-masked values and then finds them in the DOM. The other three are pre-existing timing failures. No harness or sign-in source was changed.

---

## 18. Gap classification method

| Label | Meaning |
|---|---|
| `CLOSED` | Implemented and test-verified within the stated ownership scope; no further action needed for that scope. |
| `BLOCKED` | Cannot be closed without an owner-approved permission, decision vocabulary, policy or external harness alignment. No behavior was invented. |
| `OUT OF OWNERSHIP` | Belongs to Freebuff/finance, canonical backend/console or another repository owner; documented handoff only. |
| `NOT APPLICABLE` | No approved requirement exists, the action is explicitly forbidden, or the item is an intentional non-surface such as a credential input. |

A gap can have multiple facets; each row below still carries exactly one label for the specific facet described.

---

## 19. Gap register — loyalty, cancellation and review

| ID | Gap | Classification | Evidence / disposition |
|---|---|---|---|
| D-01 | Earn gated on `delivered` only, not trusted payment | `CLOSED` | Loyalty service checks delivered + local paid; tests cover both event orders. |
| D-02 | Unconditional loyalty/promotion reversal on cancellation | `CLOSED` | Customer paths suppress loyalty withdrawal; store paths reverse pre-award benefits only; earn blocks reversal. |
| D-04 | No dedicated loyalty-ledger suite | `CLOSED` | `tests/test_loyalty_ledger.py` covers idempotency, caps, negative balance, append-only and concurrency. |
| D-05 | Expiry ledger entries lack an audit event | `NOT APPLICABLE` | No approved requirement in this decision set; existing expiry behavior unchanged. |
| D-06 | Concurrent duplicate-key race may surface as conflict | `CLOSED` | Two-session disposable PostgreSQL test asserts one earn row; replay paths return existing row. |
| D-07 | Full reversal after points are spent is not performed | `NOT APPLICABLE` | Approved policy preserves awarded points; no clawback policy was invented. |
| D-12 | Loyalty-review final decision and points withdrawal | `CLOSED` | `KEEP_POINTS`/`REVERSE_POINTS` endpoint with owner-designation gate, immutable audit, replay safety and one linked reversal; no financial movement. |
| D-12a | Justification classification or penalty for customer cancellation | `CLOSED` | No inference added; original text preserved and only explicit authorized decisions can close the case. |
| D-12b | Operational reviewer designation | `CLOSED` | Authorization table is intentionally seeded empty; the owner must name decision reviewers before operational use. |
| D-29 | Stale loyalty decision/closure wording | `CLOSED` | Decision, master plan and closure report updated with implemented status. |

---

## 20. Gap register — delivery funding and finance handoff

| ID | Gap | Classification | Evidence / disposition |
|---|---|---|---|
| D-03 | Delivery-discount funder/source metadata absent | `CLOSED` | Funding fields, validation, constraints and snapshots implemented. |
| D-03a | Earlier creator-based cost wording | `CLOSED` | Superseded by per-campaign source selection in decision, plan and final report. |
| D-30 | Non-delivery promotions must not carry funding | `CLOSED` | Schema, service, engine and DB constraint reject metadata. |
| D-31 | Legacy unfunded campaigns not backfilled or activated | `CLOSED` | Nullable fields retained; activation and evaluation fail closed; no rewrite executed. |
| D-32 | Deterministic split with integer fils | `CLOSED` | Restaurant floored first, SOFRA residual; 1-fil 50/50 test passes. |
| D-33 | Funding snapshot in order and redemption | `CLOSED` | `promotion_snapshot` and redemption snapshot tests pass. |
| D-34 | Use `created_by_user_id` as funder mapping | `NOT APPLICABLE` | Explicitly rejected; creator ID remains audit metadata only. |
| D-35 | Finance ledger posting, journal accounts, settlement and tax | `OUT OF OWNERSHIP` | Freebuff/finance-owned; no account, entry or treatment was assumed. |
| D-36 | Freebuff consumption of funding metadata | `OUT OF OWNERSHIP` | Snapshot is available for handoff; no integration gate/worker activated. |
| D-37 | Refund execution, PayTabs and settlement | `OUT OF OWNERSHIP` | No provider, refund or settlement code touched. |
| D-08 | `discount_total` excludes `delivery_discount` | `NOT APPLICABLE` | Separate fields remain authoritative; no approved aggregate change. |
| D-09 | Promotion reversal rewording after cancellation | `NOT APPLICABLE` | Redemption status reversal is idempotent; stored order amounts stay immutable. |

---

## 21. Gap register — phone privacy

| ID | Gap | Classification | Evidence / disposition |
|---|---|---|---|
| D-10 | Owned Admin shell/staff/settings displayed raw phones | `CLOSED` | Boundary and render masking added and tested. |
| D-38 | Server HTTP response bodies exposed raw phones | `CLOSED` | `/auth/me`, staff list and invitation/user create/list masked; 10 HTTP tests pass. |
| D-39 | Malformed/non-string phone values could echo | `CLOSED` | Both helpers return `?` and never echo raw input. |
| D-40 | Phone reveal for any role | `CLOSED` | Exact `admin.users.phone.reveal` key seeded with zero grants; explicit grant, reason, live check, masked audit and revocation implemented; owner must name grantees before operational use. |
| D-40a | Protected key attached to a role or auto-granted | `CLOSED` | Store-role assignment rejected; no role or invitation path receives grants automatically. |
| D-41 | Canonical backend auth/admin/invitations/memberships/orders/courier summaries | `OUT OF OWNERSHIP` | Different owner; documented handoff only. |
| D-42 | Canonical `app/manage/admin-console*.tsx` surfaces | `OUT OF OWNERSHIP` | Not edited; handoff only. |
| D-43 | Login phone input masked | `NOT APPLICABLE` | Intentional credential identifier, deliberately unchanged. |

---

## 22. Gap register — harness, suite lineage and non-applicable items

| ID | Gap | Classification | Evidence / disposition |
|---|---|---|---|
| D-16 | Migration applied to shared/production database | `NOT APPLICABLE` | Revision applied only to ephemeral PostgreSQL clusters. |
| D-17 | Default E2E harness uses integration backend, not Admin Dashboard backend | `BLOCKED` | Harness alignment required by harness owner; owned network tests already prove masking. |
| D-18 | `••••••01 must not be rendered` E2E failure | `BLOCKED` | Same harness mismatch; masked integration value becomes its own canary. |
| D-19 | Three E2E sign-in timeouts | `BLOCKED` | Pre-existing timing failures; no sign-in/harness source changed. |
| D-20 | Canonical Admin backend schema mismatch (`brands.source_key`, permissions) | `OUT OF OWNERSHIP` | Pre-existing canonical lineage defect, not caused by owned changes. |
| D-21 | Admin integration-lineage JWT expiry test failure | `OUT OF OWNERSHIP` | Pre-existing unrelated test failure; `79 passed, 1 failed`. |
| D-22 | Global Python missing `prometheus_client` | `NOT APPLICABLE` | Backend gates use `backend/.venv/Scripts/python.exe`. |
| D-23 | Backend MFA/Auth/RBAC basics or automatic catalog grants | `NOT APPLICABLE` | Enforcement basics untouched; only the approved phone key was seeded additively with zero grants. |
| D-24 | Bot/assistant implementation, prompts, models or tests | `NOT APPLICABLE` | Explicitly out of scope; untouched. |
| D-25 | Four pending COD owner items | `OUT OF OWNERSHIP` | Freebuff COD execution; no account, proof, cadence or difference rule invented. |
| D-26 | Deploy, activation, provider calls, production secrets | `NOT APPLICABLE` | Not authorized in this round. |
| D-11 | Missing Admin `/orders` and `/reports` pages | `NOT APPLICABLE` | No approved requirement in this decision set. |
| D-27 | Flutter app changes or gates | `NOT APPLICABLE` | Baseline unchanged; no Flutter work in this round. |

---

## 23. Safety, isolation and Git confirmation

- Backend tests rewrote `TEST_DATABASE_URL` to disposable PostgreSQL clusters; the migration head was verified only there.
- Admin phone tests used `run_admin_phone_tests.py` with an ephemeral cluster and explicit `PYTHONPATH`; canonical schema state was not contacted.
- No Docker volume, shared service, `sofra_dev`, staging-with-real-data or production database was used.
- No payment intent, capture, refund, settlement, payout, provider webhook or real message was executed.
- No deploy, activation, production setting or secret was applied.
- No `git add`, `commit`, `push`, `reset`, `clean`, `checkout`, `restore`, merge or history rewrite was executed.
- Only read-only `git rev-parse`, `git status` and `git diff` queries were used.
- Final HEADs match the baselines in this report; all pre-existing uncommitted and untracked work remains present.

---

## 24. Final status and owner actions

### Final classification summary

| Area | Status |
|---|---|
| Loyalty award gating, replay and no-withdrawal policy | `CLOSED` |
| Dedicated ledger and concurrency evidence | `CLOSED` |
| Pending loyalty-review persistence | `CLOSED` |
| Explicit loyalty-review decisions and points withdrawal | `CLOSED` |
| Delivery-campaign funding metadata, validation, split and snapshots | `CLOSED` |
| Finance posting, settlement and tax treatment | `OUT OF OWNERSHIP` |
| Owned Admin Dashboard server/client phone masking | `CLOSED` |
| Exact phone-reveal permission/workflow | `CLOSED` |
| Canonical backend/console phone surfaces | `OUT OF OWNERSHIP` |
| E2E harness alignment and canonical suite defects | `BLOCKED` / `OUT OF OWNERSHIP` per §22 |
| Stale policy/plan/report documentation | `CLOSED` |
| Production activation or deployment | `NOT APPLICABLE` |

### Owner actions still required

1. Designate the administrators allowed to decide loyalty reviews in `loyalty_review_decision_authorizations`; no row is seeded.
2. Name the administrators who may receive `admin.users.phone.reveal`; no grant is seeded and phones stay masked until then.
3. Assign the Freebuff/finance owner to consume `orders.promotion_snapshot.delivery_funding` and redemption snapshots, and to decide journal accounts, posting, settlement and tax treatment.
4. Align the default E2E harness with the Admin Dashboard backend, then resolve the three pre-existing sign-in timeouts.
5. Assign the canonical backend owner to resolve the schema/permission-catalog mismatch and the JWT expiry test failure.
6. Give separate explicit approval before any shared-DB migration application, provider contact, activation, deploy or production secret use.

**Production readiness: `NO`.** All owned decisions are implemented and locally verified, but the remaining blocked and out-of-ownership items prevent any claim of operational or production readiness.
