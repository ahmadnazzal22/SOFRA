# SOFRA — Phase 3 Planning Final Report

**Date:** 2026-11-26; implementation-status addendum 2026-11-27  
**Scope:** historical planning round for `C:\dev\SOFRA` only  
**Result:** `PHASE 3 PLANNING COMPLETE — AWAITING OWNER APPROVAL`  
**Implementation status:** The OpenCode-owned subset is now implemented and
locally verified, including explicit `KEEP_POINTS`/`REVERSE_POINTS` review
decisions and the zero-grant `admin.users.phone.reveal` workflow. This historical
planning report is superseded by
`OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md`.
Payment/refund/settlement execution, finance posting and activation remain out of
ownership and unauthorized.

---

## 1. Final verdict

The owner's five financial decisions were documented, the existing
Phase 1/Phase 2 closure evidence was reviewed, and an executable Phase 3
engineering plan was prepared without changing code, data, configuration,
migrations, runtime state or ownership.

Phase 1 remains `PHASE 1 CLOSED`. Phase 2 remains `Engineering Complete` +
`Integration Tested with Mocks` only. Both remain mock-tested and
**operationally disabled**. This planning round did not reopen either phase and
found no clear direct conflict requiring a change to a closed module.

The plan stops at the approval boundary. The four COD items explicitly left
open by the owner, plus all operational activation items, remain pending.

---

## 2. Files reviewed

### Phase closure and ownership reports — OpenCode

- `backend/docs/SOFRA_PHASE1_FINAL_RECONCILIATION_REPORT.md`
- `backend/docs/SOFRA_PHASE1_FINAL_INDEPENDENT_REVIEW.md`
- `backend/docs/SOFRA_PHASE1_CRITICAL_FIXES_FINAL_REPORT.md` (referenced by the
  reconciliation report; not modified)
- `backend/docs/SOFRA_PHASE2_IMPLEMENTATION_FINAL_REPORT.md`
- `docs/archive/2026-11-20-financial-research/08-freebuff-handoff.md`
- `docs/opencode-az/api-ownership-matrix.md`

### Integration contracts, runbooks and tests — both repos

- `backend/app/integration/contract.py`
- `backend/app/integration/security.py`
- `backend/app/integration/models.py`
- `backend/app/integration/outbox.py`
- `backend/app/integration/inbox.py`
- `backend/app/integration/transport.py`
- `backend/app/integration/__init__.py`
- `backend/app/integration/financial_gates.py`
- `backend/app/integration/runtime_config.py`
- `backend/app/integration/key_management.py`
- `backend/app/integration/observability.py`
- `backend/app/integration/resilience.py`
- `backend/app/integration/receiver.py`
- `backend/app/integration/worker.py`
- `backend/tests/test_phase1_integration.py`
- `backend/tests/test_phase2_integration.py`
- `backend/docs/phase1_integration_contract.md`
- `backend/docs/phase2_integration_runbook.md`
- `backend/docs/phase1_future_migrations.md`

### Current-domain read-only inspection

- OpenCode: `app/services/orders.py`, `app/services/promotions/**`,
  `app/services/loyalty/service.py`, `app/services/payments.py`,
  `app/models/loyalty.py`, `app/models/payments.py`, and related payment /
  loyalty tests.
- Freebuff: `app/models/finance.py`, `app/services/finance/service.py`,
  `app/services/finance/ledger/**`, `app/services/finance/webhooks.py`,
  `app/services/payments.py`, `app/services/delivery_tracking.py`,
  `app/api/routes/finance.py`, `app/schemas/finance.py`, and finance / PayTabs /
  webhook tests.
- Freebuff: `backend/docs/SOFRA_COURIER_AND_COD_CONTRACT_REPORT.md`.
- Alembic head introspection from the closed Phase 1/Phase 2 reports: OpenCode
  `i20261122tariffrouting`, Freebuff `j20261126inbox`.

The historical master plan referenced by the Phase 1 independent review was
outside the two authorized repositories. It was **not read, copied or modified**
in this round; this planning round establishes the authorized repository-local
baseline instead.

---

## 3. Documents created

Identical synchronized copies were created in both repositories under
`backend/docs/`:

| Document | Purpose |
|---|---|
| `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md` | Authoritative record of the five approved decisions, precision rules, and four pending COD items |
| `SOFRA_PAYMENT_LOYALTY_IMPLEMENTATION_MASTER_PLAN.md` | Authorized Phase 3 baseline: ownership, contract/system/test impact of each approved decision |
| `SOFRA_PHASE3_IMPLEMENTATION_PLAN.md` | Executable but not-authorized Phase 3 architecture, flows, states, tests, sandbox/rollout, risks and acceptance criteria |
| `SOFRA_PHASE3_PLANNING_FINAL_REPORT.md` | This report |

No conflicting alternate version was created inside the authorized repos.

---

## 4. Decisions documented

### Approved

| # | Decision | Status |
|---:|---|---|
| 1 | COD cash collection is independent from delivery; courier cap `50.00 JOD`; stop new orders at `>=50.00`; do not cancel in-progress orders; lift only after trusted settlement and balance `<1.00 JOD`; zero not required; courier claim is not trusted settlement | **Approved** |
| 2 | Electronic payment validity is 15 minutes from creation; expiry is not provider failure; late provider success must be verified, processed and financially matched | **Approved** |
| 3 | A pending prior provider operation blocks a new intent; verify first; success updates state, verified failure/cancel allows retry; no conflicting operations or double deduction | **Approved** |
| 4 | Loyalty points require actual receipt **and** confirmed payment; no award on create/accept/delivery-start; points remain after award and are not withdrawn on partial/full refund | **Approved** |
| 5 | Delivery-discount cost is borne by its creator; SOFRA-created → SOFRA, restaurant-created → restaurant; creator and funding party must be recorded; no unfunded discount | **Superseded** by `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md` §5 (explicit per-campaign source) |

### Precision rules

- Base currency `JOD`.
- Normal amounts: three decimal places.
- Explicit exceptions: courier cap `50.00 JOD` and reactivation threshold
  `1.00 JOD`, two decimal places only.
- `Decimal`, never floating point.

### Pending owner decisions

| # | Pending item |
|---:|---|
| 1 | Beneficiary account for courier transfers |
| 2 | Method of proving transfer and confirming receipt |
| 3 | Transfer and settlement cadence |
| 4 | Handling cash shortages or differences |

No answer was invented for any pending item.

---

## 5. Ownership confirmation

| Area | Confirmed owner |
|---|---|
| Order final amount / due | OpenCode |
| Promotions, discounts, delivery-discount creator/funder metadata | OpenCode |
| Loyalty award, ledger, refund preservation | OpenCode |
| Payment execution, PayTabs, expiry and provider-conflict guard | Freebuff |
| COD collection, handover, settlement, reconciliation | Freebuff |
| Finance ledger, refund entries, cash movement records | Freebuff |

No component ownership was moved or reassigned in this round.

---

## 6. Known current-code conflicts recorded for Phase 3

These were observed read-only and are documented as Phase 3 work, not fixed
here:

- loyalty currently earns on `delivered` only in both repos, without a payment
  confirmation condition;
- current cancellation/refund paths can reverse loyalty benefits, which
  conflicts with the approved no-reversal-on-refund rule;
- no payment expiry field/TTL or 15-minute rule found in current payment
  models/services;
- current intent retry/create paths can start another pending intent with a new
  idempotency key;
- no courier wallet balance, `50.00 JOD` cap or `1.00 JOD` reactivation gate
  found;
- delivery discount is evaluated but not applied, and funding-party metadata is
  absent.

---

## 7. Safety verification

| Check | Result |
|---|---|
| Phase 3 implementation started | **No** |
| Worker / Receiver / Listener started | **No** |
| Any integration or runtime enabled | **No** |
| Real PayTabs/provider contact | **None** |
| Real payment / refund / settlement | **None** |
| Migration created or applied | **None** |
| Shared DB / `sofra_dev` touched | **None** |
| Docker / services / volumes changed | **None** |
| Production secrets or production config changed | **None** |
| Webhooks or external messages sent | **None** |
| Flutter / UI changed | **None** |
| Pricing / order / discount / loyalty logic changed | **None** |
| Prior work deleted or replaced | **None** |
| Git reset / clean / checkout / restore / commit / push / merge | **None** |
| Tests run in this planning round | None; no code changed, prior Phase 1/2 evidence stands |

---

## 8. Git and artifact preservation

| Repository | Branch | HEAD | Before: modified / deleted / untracked / total | After: modified / deleted / untracked / total |
|---|---|---|---|---|
| OpenCode | `opencode/customer-app-admin` | `2c893c071228bc9effe8c988757d7cab1f0e11d3` | 56 / 1 / 339 / 396 | 56 / 1 / 339 / 396 |
| Freebuff | `master` | `2c893c071228bc9effe8c988757d7cab1f0e11d3` | 37 / 1 / 358 / 396 | 37 / 1 / 358 / 396 |

`backend/docs/` is already represented as a collapsed untracked directory in
`git status --short`, so adding documents inside it does not change the entry
count. Modified and deleted counts are unchanged, proving no tracked file was
altered.

Hash checks before and after this planning round were identical for:

- both repositories' `test_phase1_integration.py`,
- both repositories' `test_phase2_integration.py`,
- both repositories' `phase1_integration_contract.md`,
- both repositories' `phase2_integration_runbook.md`,
- OpenCode Phase 1 and Phase 2 final reports,
- Freebuff notification revision
  `backend/migrations/versions/j20261126_customer_notifications.py`, SHA-256
  `88615D07251171516717BAB67FB2990915B32F8C3E519F0669D884F3BAE10D6F`.

No Alembic head changed: OpenCode `i20261122tariffrouting`, Freebuff
`j20261126inbox`.

---

## 9. Remaining approvals before implementation

| Gate | Status |
|---|---|
| Approval of this plan | **Pending** |
| COD beneficiary account | **Pending** |
| Transfer proof / trusted settlement confirmation | **Pending** |
| Transfer and settlement cadence | **Pending** |
| Shortage / cash-difference handling | **Pending** |
| Contract revision and migrations | Pending |
| Secret store, durable replay and monitoring | Pending |
| Production transport and authenticated receiver | Pending |
| PayTabs sandbox account and credentials | Pending |
| Phased rollout / production activation | Pending |

---

## 10. Final status

**`PHASE 3 PLANNING COMPLETE — AWAITING OWNER APPROVAL`**

Do not begin Phase 3 implementation until the owner explicitly approves this
plan and resolves the pending items that block the affected paths.
