# SOFRA Admin / Operational Backend — Final Completion Report

Date: 2026-11-27  
Repository: `C:\dev\SOFRA` (backend only)  
Scope: Freebuff-owned non-bot backend admin and operational endpoints: catalog search/review, admin audit reading, finance report pagination, and the existing courier COD due-list contract. No Flutter, Next.js admin UI, bot/assistant, order, discount, loyalty, or final-amount contract was changed.

## Readiness labels (kept separate)

| Gate | State | Basis |
| --- | --- | --- |
| Admin Backend Engineering Complete | **YES** | All evidenced defects fixed with targeted regressions; full local backend suite clean on final run |
| Local HTTP / Authorization Verified | **YES** | Ephemeral PostgreSQL HTTP suites cover admin-only audit access, invalid pagination, catalog limits, branch approval, and COD filtering |
| Browser / Flutter / Admin UI Re-run | **NO** | Prior 2026-11-25 artifacts remain authoritative; UI work was explicitly out of scope here |
| PayTabs Sandbox / Operational Activation | **NO** | Covered separately in `FREEBUFF_REFUND_FINAL_VERIFICATION_REPORT.md`; unchanged here |
| Production Ready | **NO** | External sandbox, credential, scheduler/owner, and versioning decisions remain |

## 1. Audit findings and disposition

| # | Finding | Evidence | Fix |
| --- | --- | --- | --- |
| 1 | `GET /catalog/search` honored `limit` only when `q` was non-empty | `search_public_catalog()` fetched up to 200 candidates but sliced to `limit` only inside the `if normalized_query:` block | Moved `result_rows[:limit]` after the branch so browse-only and location-only searches also honor `1..50` |
| 2 | Branch approval did not require an approved, active parent brand | `review_branch()` checked location/hours but not `Brand.review_status` or `Brand.is_active` | Added a `409` guard requiring both before a branch can be approved |
| 3 | No admin-readable audit log endpoint existed for operational review | Admin router exposed users/orders/RBAC but no `GET /admin/audit-log` | Added bounded, filtered, admin-only endpoint with an explicit detail allowlist |
| 4 | Audit detail projection could expose credential-bearing or personal fields if raw details were returned | `AuthAuditLog.details` is JSON and writers reject known keys, but no reader projection existed | Added `_AUDIT_DETAIL_ALLOWLIST`; only operational identifiers/status fields are returned; `reason` is passed through `redact_text` |
| 5 | Finance journal and audit pagination counted via `len(list(session.scalars(...)))`, loading every row | `FinanceReports.journal()` and `audit_log()` | Replaced with `select(func.count()).select_from(statement.subquery())`; page rows still use `limit`/`offset` |
| 6 | COD due list filtered non-COD and collected rows **after** `LIMIT` | `list_due_cod()` selected 50 delivered rows, then filtered in Python | Moved `method == "cod"` and `notin_(FinanceCodCollection.order_id)` into SQL before `LIMIT`; response still reports `collected: False` for due rows only |
| 7 | Four finance webhook tests aged out during the long suite | Module-level `NOW` was used for request timestamps | Test-only request-time `_fresh_now()`; production signature/timestamp enforcement unchanged |

## 2. Changed files

All paths are relative to `C:\dev\SOFRA\backend`.

| File | Change |
| --- | --- |
| `app/api/routes/catalog.py` | `search_public_catalog()` applies `limit` to every query shape; `review_branch()` requires approved + active parent brand |
| `app/api/routes/admin.py` | Added `GET /admin/audit-log`, filters, count query, UTC normalization, detail allowlist, and free-text redaction for `reason` |
| `app/schemas/admin_dashboard.py` | Added `AdminAuditLogItem` and `AdminAuditLogPage` response models |
| `app/services/finance/reports.py` | Journal and audit-log totals use SQL `count()` instead of loading all rows |
| `app/services/courier_ops.py` | `list_due_cod()` filters COD/uncollected rows in SQL before `LIMIT` |
| `app/services/finance/webhooks.py` | Formatting-only wrap required by full Ruff; no behavior change |
| `tests/test_catalog_search_ranking.py` | Browse-only, location-only, and query search limit regressions |
| `tests/test_catalog_crud_integration.py` | Branch approval requires approved parent brand regression |
| `tests/test_admin_management_endpoints.py` | Admin audit-log auth, count pagination, allowlist/redaction, and invalid pagination regressions |
| `tests/test_courier_contracts.py` | COD due-list pre-limit filter and collected-row exclusion regression |
| `tests/finance/test_finance_service_sql.py` | Unbounded-scalar guards for journal and finance audit pagination |
| `tests/finance/test_rbac_idor_postgres.py` | Fresh request-time webhook test timestamps; stale-signature rejection preserved |

Refund-hardening files are documented separately in `FREEBUFF_REFUND_FINAL_VERIFICATION_REPORT.md`; the two workstreams share the finance suite and lint/compile evidence.

## 3. API changes

### New: admin audit reader

`GET /admin/audit-log`

Query parameters:

- `event_type` (optional, max 100)
- `actor_user_id` (optional UUID)
- `subject_user_id` (optional UUID)
- `from_date` / `to_date` (optional ISO datetimes; `to_date` is exclusive)
- `limit` (1..100, default 50)
- `offset` (0..10000, default 0)

Response:

```json
{
  "items": [
    {
      "id": "...",
      "event_type": "...",
      "actor_user_id": "...",
      "subject_user_id": null,
      "created_at": "...",
      "details": {"store_id": "...", "status": "..."}
    }
  ],
  "total": 3,
  "offset": 0,
  "limit": 2
}
```

Security behavior:

- Requires `get_admin_user`; non-admin and anonymous callers receive `403`.
- Only `_AUDIT_DETAIL_ALLOWLIST` keys are projected. `client_ip`, arbitrary sequence numbers, and non-allowlisted details are omitted.
- `reason` is passed through `redact_text`; structured identifiers are not run through the generic phone redactor, avoiding UUID mangling.
- Invalid pagination returns `422`; `total` comes from a SQL count query.

### Behavior corrections without new routes

- `GET /catalog/search`: `limit` now applies to browse-only, location-only, and text-ranked searches. Candidate over-fetch remains internal for ranking only.
- `PATCH /admin/branches/{id}/review`: approval returns `409` when the parent brand is missing, not approved, or inactive.
- Finance journal/audit report responses keep their existing shapes; only the total-count implementation changed.
- `GET /courier/cod/due`: response shape unchanged; non-COD and already-collected deliveries no longer consume page slots.

## 4. Authorization and security evidence

- `test_admin_audit_log_reader_denies_non_admins` confirms a verified customer session receives `403`.
- `test_admin_audit_log_reader_is_paginated_and_allowlisted` confirms `total=3`, first-page limit `2`, second page `1`, `store_id` retained, and `client_ip`/`sequence` omitted.
- `test_admin_audit_log_reader_rejects_invalid_pagination` confirms `limit=0`, `limit=101`, and negative offsets return `422`.
- `test_branch_approval_requires_approved_parent_brand` confirms `409` before brand approval and success after approval.
- Catalog limit tests confirm browse-only, location-only, and text searches never exceed the requested page size.
- COD test confirms that a non-COD delivery with a newer timestamp and an already-collected COD delivery do not displace the due COD row under `limit=1`.
- Finance pagination guards fail if the paginated read calls `session.scalars()` without a `LIMIT`.
- All HTTP tests use the ephemeral `sofra_test` cluster and rolled-back transactions; no shared database is contacted.

## 5. Verification results

All commands were run from `C:\dev\SOFRA\backend` with `C:\dev\SOFRA\backend\.venv\Scripts\python.exe`. The global interpreter lacks `prometheus_client`, which `app.main` imports.

| Check | Command | Result |
| --- | --- | --- |
| Changed-suite regression | `python -m pytest tests/test_catalog_search_ranking.py tests/test_catalog_crud_integration.py tests/test_courier_contracts.py tests/finance/test_finance_service_sql.py tests/finance/test_paytabs_contract.py tests/test_admin_management_endpoints.py -q` | **126 passed, 621 warnings in 207.38s (0:03:27)** |
| Finance suite | `python -m pytest tests/finance -q` | **189 passed, 621 warnings in 419.44s (0:06:59)** |
| Full backend suite — first run | `python -m pytest -q` | 1 order-dependent flake: `1 failed, 1168 passed, 4 skipped, 621 warnings in 1078.56s` |
| Flaked test in isolation | `python -m pytest tests/test_order_lifecycle_e2e.py::test_full_order_cycle_over_http -q` | **1 passed, 621 warnings in 46.13s** |
| Full backend suite — clean rerun | `python -m pytest -q` | **1168 passed, 4 skipped, 621 warnings in 693.36s (0:11:33)** |
| Lint | `python -m ruff check app tests` | **All checks passed!** |
| Compile | `python -m compileall -q app tests` | Exit 0, no output |
| Alembic offline heads | `python -m alembic heads` | `l20261126financecustody (head)` |

The initial full-suite failure was `test_full_order_cycle_over_http`, where a seeded fixture item was absent from a `/catalog/search` result with `q`, latitude, longitude, and `limit=10`. That query shape already sorted and sliced before this work; the test passed in isolation and the complete suite passed on rerun. It is recorded as a non-reproducible observation, not a confirmed regression. Four skips are Ollama integration tests gated by `SOFRA_OLLAMA_MODEL`; the 621 warnings are dependency-level deprecations from `pytest-asyncio`, `deepeval`, and `langsmith`.

## 6. Migration and environment state

- Alembic inspection was offline. `heads` reported one head, `l20261126financecustody`; `history` showed the existing chain ending there.
- No migration was created or applied for these changes. All schema needs were already covered by existing tables (`auth_audit_logs`, catalog tables, finance tables, delivery/COD tables).
- No write was made to `sofra_dev`, shared, staging, or production databases. Only disposable PostgreSQL clusters and in-memory SQLite fixtures were used.
- No Docker volume/service, production secret, real payment, real refund, or real notification was touched.
- Git: HEAD remained `2c893c071228bc9effe8c988757d7cab1f0e11d3`. No add, commit, push, merge, reset, clean, checkout, restore, stash, or revert was performed. Pre-existing modified/untracked files were preserved.

## 7. Residual blockers and owner actions

1. **UI evidence not regenerated:** this pass did not rerun Flutter, Playwright, TypeScript, or production Admin build checks. The prior 2026-11-25 reports remain the evidence for those layers.
2. **Full-suite flake observation:** one initial full run failed in an order-lifecycle catalog assertion; isolation and clean rerun passed. No code contract was changed in response.
3. **Ollama integration skips:** four tests require `SOFRA_OLLAMA_MODEL` and a local model; they remain intentionally skipped.
4. **Refund operational gates:** PayTabs sandbox verification, legacy false-success audit, sweep scheduling, and credential/permission review are documented in the refund report and still block production readiness.
5. **Versioning:** all work remains uncommitted. Staging and committing the in-scope files is the repository owner's decision.

## 8. Exclusions

- No bot/assistant route, service, prompt, model, or test was changed.
- No Flutter, Qoder, Next.js admin UI, or browser spec was changed.
- No order, discount, loyalty, or final-amount contract was changed.
- Delivery/maps and the broader COD design were not reopened. The only COD change is the existing `list_due_cod()` page filter moving before `LIMIT`.

## 9. Acceptance

All evidenced admin/backend defects are fixed and locally verified, including authorization, IDOR-style denial, pagination, allowlisting, and regression coverage. The remaining items are external verification, UI re-run decisions, versioning, and an already-recorded non-reproducible full-suite observation.

Final status: **BACKEND COMPLETE — LOCAL VERIFIED; PRODUCTION GATES PENDING**.
