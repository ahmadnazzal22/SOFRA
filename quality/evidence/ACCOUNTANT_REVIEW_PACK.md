# KORSERA Phase 9 — Accountant Review Pack (B9)

**Generated:** 2026-11-21  
**Repository:** `C:\dev\SOFRA` | **Branch:** `master`  
**Status:** PREPARED FOR REVIEW — **NOT APPROVED, NOT SIGNED**

This pack is a hand-off document. It does **not** contain an accountant approval. No business policy value has been invented, and no chart of accounts has been seeded into any shared/dev/prod database. The required human sign-off (B9) remains outstanding.

## 1. Required decision owner

| Field | Value |
|---|---|
| Required role | Independent accountant / finance owner with authority to approve the chart of accounts and business policy values |
| Named person | **TO BE SUPPLIED BY OWNER** |
| Decision scope | Chart of accounts, journal templates, commission/refund/discount/COD policy values, reconciliation treatment |
| Approval artifact | Completed signature block in §7, or an equivalent signed document attached to this pack |
| Gate effect | B9 can only close after that artifact exists; this pack does not close it |

## 2. Chart of accounts proposed for review (code only — not seeded)

Source: `backend/app/services/finance/policy.py:52-77` (`ACCOUNT_TEMPLATE`). Codes follow the ledger kernel lowercase dotted-code rules. The comment at `policy.py:52` states the template is "seeded only by explicit admin action after accountant review" — no such action was taken in this phase.

| Code | Description | Type |
|---|---|---|
| `cash.korsera` | KORSERA bank/cash | asset |
| `cash.psp` | Payment processor balance | asset |
| `cash.courier` | Cash held by couriers | asset |
| `clearing.psp` | Payment processor clearing | asset |
| `liability.customer_advance` | Customer prepayment / advance | liability |
| `receivable.customer` | Customer receivable | asset |
| `liability.restaurant_payable` | Restaurant payable | liability |
| `liability.courier_payable` | Courier payable | liability |
| `liability.gateway_fees` | Processor fees payable | liability |
| `revenue.commission` | Platform commission revenue | revenue |
| `revenue.delivery` | Delivery service revenue | revenue |
| `revenue.service_fee` | Service fee revenue | revenue |
| `revenue.cod_variance` | COD overage revenue | revenue |
| `revenue.other` | Other revenue | revenue |
| `expense.discount` | Discount expense | expense |
| `expense.delivery` | Delivery cost | expense |
| `expense.cod_shortage` | COD shortage expense | expense |
| `expense.gateway_fees` | Processor fees | expense |
| `expense.salaries` | Salaries and rewards | expense |
| `expense.marketing` | Marketing and advertising | expense |
| `expense.subscriptions` | Subscriptions and services | expense |
| `expense.operating` | Other operating expense | expense |

Category mapping (`policy.py:79-89`) is available for review but is not an approval.

## 3. Business policy values that require explicit approval (fail-closed today)

`policy.py:1-6` states that nothing in the library sets a commission rate, refund policy, discount bearer or COD variance treatment. Missing values raise `PolicyRequired` (`policy.py:20-21,43-49,100-115,127-140`).

| Decision | Constraint enforced in code | Value supplied? |
|---|---|---|
| Commission basis | `order_total` or `item_subtotal` | **NO — accountant input required** |
| Commission rate | Decimal in `[0, 1]` | **NO — accountant input required** |
| Refund policy (full reversal vs partial, commission treatment) | Must be explicit per operation | **NO — accountant input required** |
| Discount bearer | Must be explicit per operation | **NO — accountant input required** |
| COD variance treatment | `post_on_approval` or `investigate_only` | **NO — accountant input required** |
| Courier split / incentive / deduction | Non-negative, JOD only | **NO — accountant input required** |
| Manual journal approval threshold / maker-checker roster | Enforced by RBAC; roster not appointed | **NO — owner input required** |

Tests use synthetic policy objects only to prove the mechanics; they are explicitly not business approvals.

## 4. Journal and control evidence for review

| Control | Implementation / evidence |
|---|---|
| Double-entry kernel | `backend/app/services/finance/ledger/*`; balances reconstructed from immutable entries |
| Append-only | UPDATE/DELETE on journal lines and audit rejected; PostgreSQL lifecycle tests (`test_postgres_lifecycle.py:291-306`) |
| Trial balance | `trial_balance.balanced` and zero difference asserted (`test_finance_service_sql.py:46-49`); report shape `reports.py:111-127` |
| Reversal provenance | Regression test `test_report_integrity_regressions.py:67-86` |
| Period cut-off / date filter | `test_report_integrity_regressions.py:45-64` |
| Idempotency and concurrency | Unique-key posts create one journal; lifecycle concurrency tests (`test_postgres_lifecycle.py:364-396`) |
| Maker-checker (COD) | `post_on_approval` posts the exact stored variance journal; `investigate_only` posts none; fingerprint revalidation, duplicate/overlap and terminal-state protections |
| RBAC / IDOR | 14 tests with real JWT/session/user/role/store rows in random-port ephemeral PostgreSQL; finance endpoints admin/owner-scoped; cross-store 403 |
| Webhook authenticity | Raw-byte HMAC-SHA256, constant-time compare, replay window, event-ID dedupe, provider/intent binding, sequence ordering, redacted audit; unknown providers and missing secrets fail closed |
| Payment lifecycle | Payment intent → captured/failed/retry/reconcile; refunds, chargebacks, commissions, settlements, COD all balance-checked in tests |
| Exports | Ledger-derived UTF-8-BOM CSV and embedded-font searchable Arabic RTL PDF (local fallback only) |

## 5. Executed test evidence (exact logs)

| Check | Result | Log |
|---|---|---|
| Full finance suite | 141 passed, exit 0 (final gate) | `quality/reports/gate-02-finance-suite.log`; historical `phase9-closure-finance-suites.log` retained |
| RBAC/IDOR + webhook | 14 passed, exit 0 | `quality/reports/gate-03-rbac-webhook.log`, `phase9-closure-finance-suites.log` |
| PostgreSQL lifecycle/concurrency | 9 passed, exit 0 | `quality/reports/gate-04-postgres-lifecycle.log`, `phase9-closure-finance-suites.log` |
| Arabic PDF + finance API | 14 passed, exit 0 | `quality/reports/gate-05-arabic-pdf-api.log`, `phase9-closure-finance-suites.log` |
| Regressions | 5 passed, exit 0 (final gate) | `quality/reports/gate-06-regressions.log`; historical `phase9-closure-finance-suites.log` retained |
| Full backend suite | 765 passed, 4 skipped, exit 0 (final gate) | `quality/reports/gate-25-backend-full.log`; historical `phase9-closure-backend-full-final.log` retained |
| Static/type/lint/build | Ruff, TSC, ESLint, Next build all exit 0 | final gate `gate-08-ruff-full-baseline.log`, `gate-09-tsc.log`, `gate-10-eslint.log`, `gate-11-next-build.log`; historical `phase9-closure-*.log` retained |

No shared, dev or production database was migrated. All database work ran in disposable random-port PostgreSQL clusters (port `55620` never used).

## 6. Open notes for the reviewer

1. Chart of accounts is not seeded outside disposable test clusters.
2. Commission, refund, discount, COD and courier policy values are absent by design and fail closed.
3. Production payment providers/webhook secrets are unspecified (B7); only the local `test` adapter is registered.
4. Production PDF runtime packaging (Node + Chromium in the backend image) is not proven (B8); local embedded-font fallback only.
5. Real authenticated browser and populated live-ledger dashboard verification are synthetic/local at best in this phase (B3/B5); no production data was used.
6. This pack contains no real customer financial data and no secrets.

## 6.1 Accountant review checklist (to be ticked by the approver)

| # | Review point | Evidence in this pack | Reviewer decision (approver fills) |
|---:|---|---|---|
| 1 | Chart code format follows lowercase dotted ledger rules | §2, `policy.py:52-77` | [ ] Agree  [ ] Changes attached |
| 2 | Account types (asset/liability/revenue/expense) are correct for the Jordanian operating context | §2 table | [ ] Agree  [ ] Changes attached |
| 3 | Category-to-account mapping is acceptable | §2, `policy.py:79-89` | [ ] Agree  [ ] Changes attached |
| 4 | Journal templates (commission, refund, settlement, COD variance, manual) are structurally correct | §4, ledger/reversal/cut-off tests | [ ] Agree  [ ] Changes attached |
| 5 | Commission basis and rate supplied as a signed values schedule | §3 — currently `PolicyRequired` | [ ] Supplied in attachment A |
| 6 | Refund policy (full/partial, commission treatment) supplied | §3 — currently `PolicyRequired` | [ ] Supplied in attachment A |
| 7 | Discount bearer supplied | §3 — currently `PolicyRequired` | [ ] Supplied in attachment A |
| 8 | COD variance treatment selected (`post_on_approval` / `investigate_only`) | §3, `policy.py:40-49` | [ ] Selected in attachment A |
| 9 | Courier split / incentive / deduction rules and JOD rounding supplied | §3, `policy.py:118-140` | [ ] Supplied in attachment A |
| 10 | Manual-journal approval threshold and maker-checker roster appointed | §3 — RBAC enforced, roster absent | [ ] Supplied in attachment C |
| 11 | Period cut-off and reconciliation treatment accepted | §4, `test_report_integrity_regressions.py:45-64` | [ ] Agree  [ ] Changes attached |
| 12 | All open notes in §6 reviewed (B7/B8/B3-B5 boundaries understood) | §6 | [ ] Reviewed |

Approver initials / date for the checklist: ______________________________

## 6.2 Attachment register (approver completes — none attached yet)

| Attachment | Contents | Status |
|---|---|---|
| A | Signed business policy values schedule (commission, refund, discount, COD, courier, rounding) | **NOT ATTACHED** |
| B | Marked-up chart of accounts, if changes are required | **NOT ATTACHED** |
| C | Maker-checker roster and approval threshold | **NOT ATTACHED** |
| D | Professional licence / role evidence | **NOT ATTACHED** |
| E | Period cut-off and reconciliation policy | **NOT ATTACHED** |

No value has been invented to fill these slots. The pack remains **NOT APPROVED, NOT SIGNED** until §7 and the attachments are completed by the named approver.

## 7. Accountant decision block (to be completed by the approver)

```
Decision on chart of accounts (ACCOUNT_TEMPLATE):
  [ ] Approved as listed   [ ] Approved with changes (attach marked-up copy)
  [ ] Rejected — reasons: ______________________________________________

Decision on business policy values (attach a signed values schedule):
  Commission basis: ____________________   Commission rate: ______________
  Refund policy: _______________________   Discount bearer: ______________
  COD variance treatment (post_on_approval / investigate_only): ___________
  Courier split/incentive/deduction rules: _______________________________

Open observations requiring follow-up (attach if needed):
  ______________________________________________________________________

Approver name: __________________________________________________________
Professional role / licence: ____________________________________________
Signature: __________________________   Date: ___________________________
```

**Until this block is completed and attached, B9 remains BLOCKED and `PRODUCTION_ACTIVATION_GATE = BLOCKED`.**
