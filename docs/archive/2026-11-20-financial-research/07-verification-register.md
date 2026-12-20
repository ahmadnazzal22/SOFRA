# SOFRA / KORSERA Financial Infrastructure — Verification Register

Purpose: one authoritative register of implementation status, changed files, DB/API changes, tests, **actual** results, dependencies and limitations. No row may be marked complete without an executed test result.

Current phase status: **Phase 1/2/3/5 and read-only component verification complete; approval stop before integration**. No financial implementation has been applied to any worktree by this work.

## Register

| # | Requirement | Implementation status | Changed files | DB changes | API changes | Tests | Actual test results | Remaining dependencies | External requirements | Known limitations |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Phase 1 existing-system audit | Complete (read-only) | `docs/archive/2026-11-20-financial-research/00-phase1-audit.md`, `04-worktree-audit.md` | None | None | N/A | N/A | None | None | Secondary worktrees inspected read-only only |
| 2 | GitHub OSS research | Complete | `docs/archive/2026-11-20-financial-research/01-github-research.md` | None | None | N/A | N/A | None | None | Star/activity figures are snapshots |
| 3 | Architecture | Complete (draft reconciled with audit) | `docs/archive/2026-11-20-financial-research/02-architecture.md` | None | None | N/A | N/A | Owner approval of integration plan | None | Dashboard intentionally deferred |
| 4 | Security threat assessment | Complete (design level) | `docs/archive/2026-11-20-financial-research/03-security.md` | None | None | N/A | N/A | Least-privileged DB roles in production | None | Controls not yet implemented |
| 5 | Read-only verification of 3 protected components | Complete | `docs/archive/2026-11-20-financial-research/05-component-assessment.md` | None | None | Source/constraint/test files read; no tests executed | N/A — recorded logs not reproduced; no claim of pass | Owner approval of KORSERA worktree | None | No source worktree altered; PayTabs/COD decisions are ADAPT |
| 6 | Precision policy assessment + migration plan | Complete | `docs/archive/2026-11-20-financial-research/06-precision-policy.md` | None | None | Source/constraint/test files read; no tests executed | N/A — catalog `811 passed, 4 skipped` is recorded evidence only | **Owner approval required** | Isolated `sofra_test` DB for future verification | Main remains Numeric(10,3); proposed canonical is Numeric(12,3) |
| 7 | Double-entry ledger | Not started | — | — | — | — | Not executed | Approval of integration plan | — | — |
| 8 | Payment orchestration | Not started | — | — | — | — | Not executed | Approval + provider onboarding | PayTabs/APS/Tap eligibility | Adapters fail closed |
| 9 | COD lifecycle | Not started | — | — | — | — | Not executed | COD component reuse decision | None | — |
| 10 | Commissions | Not started | — | — | — | — | Not executed | — | — | — |
| 11 | Refunds | Not started | — | — | — | — | Not executed | — | — | — |
| 12 | Restaurant settlements | Not started | — | — | — | — | Not executed | — | — | — |
| 13 | Courier settlements | Not started | — | — | — | — | Not executed | — | — | — |
| 14 | Financial controls/permissions | Not started | — | — | — | — | Not executed | — | — | — |
| 15 | Migrations/constraints/indexes | Not started | — | — | — | — | Not executed | Approval of precision migration | — | — |
| 16 | Comprehensive tests | Not started | — | — | — | — | **No tests executed yet** | Isolated `sofra_test` DB | — | Never use production/shared DB |
| 17 | Financial Command Center dashboard | Deliberately deferred | — | — | — | — | N/A | Final stage, after all infrastructure | — | Explicit owner instruction |
| 18 | Final end-to-end verification | Not started | — | — | — | — | Not executed | All above complete | — | — |

## Test execution rules

- Tests run only against an isolated PostgreSQL+PostGIS database named exactly `sofra_test`.
- `SOFRA_TESTING=1` disables the application DB engine and migrations; `SOFRA_ENVIRONMENT=test` routes API sessions to the test engine.
- Provider tests use mocks/fakes only; no credentials, merchant accounts or live provider calls.
- Results recorded here must be the actual command output, not claims from reports.
