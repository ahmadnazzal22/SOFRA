# SOFRA catalog closure — code fixes and publication readiness

Date: 2026-11-17
Worktree: `C:\dev\SOFRA\.worktrees\integration`
Branch: `integration/phase-closure`
Supersedes the root-cause section of
[`docs/ai-assistant/CATALOG_FAILURE_DIAGNOSIS_20261117.md`](../ai-assistant/CATALOG_FAILURE_DIAGNOSIS_20261117.md).

## Bottom line

The catalog is **not yet live**, and this document does not claim it is. What is
now true:

* The data was **never lost**. The "2270 applied records became 1028" reading
  compared different things (see [Corrected root cause](#corrected-root-cause)).
  All 1022 importable items from the authoritative source are present.
* The reason a customer search is empty is **publication state**, not search:
  every imported brand is `pending_review`/inactive, every branch is `draft`
  with no location or confirmed hours, every menu is inactive, and every price
  row is `is_available = false`.
* That state can no longer be silently reset by a re-import, and it is now
  diagnosable per branch with one read-only command.
* Publishing the catalog still requires verified business facts and an owner
  decision (licence, locations, hours, availability). Those cannot be invented,
  so they are listed in [Remaining approvals](#remaining-approvals).

## Corrected root cause

`DATA/reports/import_plan.json` reports `create: 2270` — but those are **all
entities**, not items:

| Entity | Planned creates |
|---|---|
| brands | 22 |
| branches | 22 |
| menus | 22 |
| categories | 160 |
| items | 1022 |
| prices | 1022 |
| **total** | **2270** |

The plan's 10 skipped actions are 5 items and 5 prices blocked as
`conflicting_duplicate_price` (source lines 886, 1638, 1643, 1646, 1655 — the
same label appears twice in one menu at two prices, so the importer refuses to
guess which is current).

The database then held 1028 item rows and 1028 price rows: the 1022 imported
items plus **6 pre-existing E2E test artifacts** that carry no `source_key`.
Nothing was lost; one row per entity was simply counted as if the plan were an
item-only plan.

## 1. Verified source-data inventory

Authoritative source: `DATA/source/menus_ar_2026.md` (213 KB, Arabic menu
export). Pipeline artifacts: `DATA/processed/*.json`,
`DATA/processed/manifest.json`, `DATA/reports/import_plan.json`.

`DATA/processed/manifest.json`:

| Metric | Value |
|---|---|
| brands | 22 |
| branches | 22 |
| menus | 22 |
| categories (all machine-classified) | 160 |
| items | 1027 |
| prices | 1027 |
| source items seen | 1152 |
| rejected source items | 125 |
| issues recorded | 457 |
| items without images | 1027 |
| duplicate labels | 122 |

By content (see the per-branch table below): 140 chicken items, 65 dessert
items, 560 items at or below 3 JOD. Price range spans 0.05–46.50 JOD.

Provenance limits that matter for publication:

* All 22 branches are **placeholder single "main" branches** inferred from the
  brand name (`identity_inferred: true`), with `address`, `city`, `district`,
  `latitude`, `longitude`, `location_source` all `null` and
  `data_verification_status: "unverified"`.
* All 1027 items are `availability_status: "unknown"`; all 1027 prices are
  `review_status: "needs_review"`.
* `backend/app/services/catalog_ingestion/licensing.py` classifies the Rank
  source as `unverified`, so items are **not publishable for commercial use**
  until the owner records a licence decision (see
  `docs/phase-closure/SOFRA_WS_B_RANK_LICENSING.md`).
* 125 source items were rejected by validation (missing price, unparseable
  line, etc.); they are listed with reasons in
  `DATA/processed/rejected.json` and are not recoverable without a corrected
  source line.

Machine-generated table: `DATA/reports/branch_review_20261117.md`.

## 2. Branches with verified locations/hours vs missing

**Verified and publishable: 0 of 22.** No branch in the dataset has a verified
street address, city, district, coordinate pair or confirmed opening hours, so
none can pass the existing review gate (`PATCH /admin/branches/{id}/review`
returns 409 without a location and at least one confirmed active hours
interval).

| # | Brand (source) | Items | Chicken | Dessert | ≤3 JOD | Price range (JOD) | Verified location + hours |
|---|---|---|---|---|---|---|---|
| 1 | برجر ميكرز | 110 | 19 | 3 | 29 | 0.32–21.34 | missing |
| 2 | مشهور | 20 | 8 | 0 | 9 | 0.40–17.85 | missing |
| 3 | مطاعم نبع النور | 57 | 8 | 0 | 22 | 0.30–30.80 | missing |
| 4 | أصحاب السعادة | 89 | 8 | 0 | 79 | 0.15–12.00 | missing |
| 5 | مطعم بسمة السعادة | 34 | 1 | 0 | 33 | 0.10–7.65 | missing |
| 6 | كرسبيز تشيكن | 34 | 11 | 0 | 15 | 0.67–24.84 | missing |
| 7 | ابناء ابو وجيه | 150 | 56 | 0 | 80 | 0.35–25.00 | missing |
| 8 | فايرفلاي زرقاء | 42 | 6 | 0 | 22 | 0.35–8.09 | missing |
| 9 | قصر الزرب | 21 | 12 | 0 | 8 | 0.25–26.50 | missing |
| 10 | قصر المشاوي | 20 | 4 | 0 | 6 | 0.60–13.00 | missing |
| 11 | ملحمة و مشاوى عصام المشاقبة المركزى | 35 | 2 | 0 | 16 | 0.22–24.57 | missing |
| 12 | مطعم شراك وسمن | 27 | 0 | 0 | 11 | 0.20–46.50 | missing |
| 13 | مطعم المحيط | 37 | 0 | 0 | 17 | 0.25–11.75 | missing |
| 14 | مطعم عمران عليمات | 8 | 0 | 0 | 3 | 0.55–15.15 | missing |
| 15 | كلاج عمر | 65 | 2 | 1 | 9 | 0.05–26.00 | missing |
| 16 | لا كاسا ايطاليانو | 19 | 2 | 0 | 0 | 3.25–4.75 | missing |
| 17 | أفران تفاحة | 50 | 0 | 5 | 49 | 0.15–4.00 | missing |
| 18 | نفيسة | 30 | 0 | 9 | 14 | 0.15–20.00 | missing |
| 19 | حلويات إبراهيم القاضي | 10 | 0 | 5 | 0 | 7.00–24.00 | missing |
| 20 | بلانيت دونتس | 87 | 1 | 18 | 82 | 0.96–10.40 | missing |
| 21 | دوناتري | 72 | 0 | 21 | 50 | 0.80–18.00 | missing |
| 22 | حلويات نورام | 10 | 0 | 3 | 6 | 1.00–10.00 | missing |

Official evidence found for three brands, and why it is still not enough:

| Brand | Official source | What it actually establishes |
|---|---|---|
| برجر ميكرز | <https://burgermakers.com/View_ArticleAr.aspx?ID=11&type=2> (official branch page, `ID=1&type=2` for the English list) | 8+ named branches with street addresses and cities. **No** opening hours, **no** coordinates, and no way to say which one a single "main" placeholder represents. |
| كلاج عمر | <https://www.facebook.com/kullajomar/mentions> (official page post) | Five branch areas (المدينة المنورة، الجبيهة، المقابلين، الحسين، الزرقاء). Names only: no street address, hours or coordinates. |
| بلانيت دونتس | <https://planetdonuts.com/> | A locations page exists; no per-branch address or hours were obtainable from its published content. |

Google Maps place pages do carry coordinates and hours for several of these
brands, but they are third-party user-generated data, not an official listing,
so they are recorded as unavailable rather than used to approve a branch.

What is needed per branch, from the owner or the restaurant itself: street
address, city, district, coordinate pair with a stated source, and confirmed
opening hours per weekday. Nothing in this repository contains those facts, so
none were written.

## 3. Permanent database target

Proposal (not executed, no database created):
**[`docs/catalog/CATALOG_DEV_DATABASE_PROPOSAL.md`](CATALOG_DEV_DATABASE_PROPOSAL.md)**.

Summary: a new `sofra_catalog_dev` database on the existing PostgreSQL server,
same role, migrated to the current head `d20261119confirm`, populated only by
re-running the source import — never by copying `sofra_e2e` (which contains the
6 test artifacts), never by touching `sofra_dev`. The migration allowlist now
accepts that exact name and still requires `SOFRA_MIGRATION_CONFIRM=sofra_catalog_dev`,
so it cannot be migrated by accident.

## 4. Code changes and checks

All changes are in the integration worktree only. No git operations, no database
writes, no migrations applied.

### Import safety — `backend/app/services/catalog_import/writer.py` and
`backend/app/services/catalog_ingestion/plan.py`

* The plan's `_COMPARED_FIELDS` now matches what the writer actually rewrites,
  so a refresh converges instead of planning the same refused updates forever;
  `NEVER_CLEAR_WHEN_NULL` is shared by planning and writing.
* Split `_OWNED_FIELDS` into `_SOURCE_OWNED_FIELDS` (descriptive content only)
  and `_CREATE_ONLY_FIELDS` (`brand.review_status/is_active`,
  `branch.review_status/data_verification_status`, `menu.is_active`). A refresh
  of the source can no longer revert an approval, deactivate a menu an operator
  turned on, or clear a verification decision — previously it did all three,
  which would unpublish a live catalog on the next data refresh.
* A `None` in the source no longer erases an operator-supplied `address`,
  `city` or `district`.
* Creating a brand whose name already exists under a different `source_key` now
  raises `CatalogImportError` instead of quietly creating a duplicate
  restaurant (the typical result of a re-parse that changes keys).

### Import guard — `backend/app/services/catalog_import/service.py`

* `ImportOutcome.previous_run_id` / `already_applied` expose whether this exact
  dataset hash was already applied, so a no-op refresh is reported as such.
* A before/after row-count invariant (`_assert_no_imported_rows_lost`) fails the
  import if any previously imported brand, branch, menu, category, item or price
  row disappears. It is an invariant around the apply, not a deletion path.

### Diagnostics — `backend/app/services/catalog_publication/`

* New `readiness.py`: a pure `evaluate_branch(facts) -> BranchReadiness` plus a
  read-only `collect_readiness(session)`. Blocker codes, in fixed order:
  `test_data`, `store_inactive`, `brand_not_approved`, `brand_inactive`,
  `branch_not_approved`, `location_missing`, `opening_hours_missing`,
  `no_active_menu`, `no_available_items`; warnings: `city_missing`,
  `district_missing`, `items_missing_price`, `items_unavailable`,
  `menu_chain_inactive`. It reports; it never approves anything.

### Operator CLI — `backend/scripts/import_restaurant_data.py`

* New read-only `readiness` command (`--store-id` optional, `--json-out`
  optional) that prints per-branch blockers and warnings.
* `--store-id` and `--source` are now required only for `plan`/`apply`.

### Publication target — `backend/app/db/migration_target.py`

* `sofra_catalog_dev` added to the allowlist and to the set that requires
  `SOFRA_MIGRATION_CONFIRM`, alongside `sofra_dev`.

### Customer search — `backend/app/api/routes/catalog.py`

* English dessert terms now map to the Arabic catalog vocabulary
  (`dessert(s) → حلويات/حلوى/كيك/دونات`), matching the existing
  `chicken → دجاج` behaviour. Without this, an English dessert request could
  never match the Arabic-only item and category names.

Customer visibility, unchanged on purpose: every public search requires an
approved brand and branch in an active store, an active menu and category, and
(by default through browse) an available price row. A *text* search still
returns a matching item whose `is_available` is false, with that flag set, so a
customer can see a sold-out item instead of it silently vanishing; nothing is
reported as available unless the partner set it. Order creation keeps its own
availability check. If the owner wants sold-out items hidden from text results
as well, that is a one-line additional condition and a product decision, not a
bug fixed here.

### Tests

Run (pure, no database):

```
cd backend
PYTHONPATH="$(pwd)/.venv/Lib/site-packages:$(pwd)" python -m pytest \
  tests/test_catalog_publication_readiness.py \
  tests/test_catalog_import_publication_state.py \
  tests/test_catalog_ingestion_pipeline.py -q
# 53 passed
```

* `tests/test_catalog_publication_readiness.py` (9 tests) — every blocker and
  warning, blocker order, serialization, summary counts.
* `tests/test_catalog_import_publication_state.py` (9 tests) — field ownership,
  approved brand/branch/menu preservation, null address preservation, plan
  convergence (an approval is not a pending update), duplicate brand refusal,
  no-loss guard both ways.
* `ruff check` and `ruff format --check` pass on all changed files.

Written but **not executed** (they write inside a rolled-back transaction, which
the current no-database-writes instruction forbids):

* `tests/test_catalog_customer_journey.py` — 7 tests, collected successfully:
  parses the real `DATA/source/menus_ar_2026.md` through the production
  pipeline, imports it, proves an imported catalog is invisible until published,
  then publishes two branches (test-only location and hours) and asserts:
  Arabic and English chicken searches, Arabic and English dessert searches,
  browse with `max_price=3 JOD`, branch discovery / city / open-now filters,
  branch-specific price and availability rows, and the assistant path
  (`execute_tool` plus `run_assistant_turn` with a scripted adapter that sees the
  real tool payload). Every result is checked back to an imported row with a
  non-null `source_key`, a real branch, and `currency == "JOD"`.
* The DB-backed import-preservation assertions in
  `tests/test_catalog_import_integration.py` (pre-existing suite) were not
  re-run for the same reason.

Command once writes are approved:

```
cd backend
TEST_DATABASE_URL=postgresql+psycopg://<role>:<password>@<host>:<port>/sofra_test \
  PYTHONPATH="$(pwd)/.venv/Lib/site-packages:$(pwd)" \
  python -m pytest tests/test_catalog_customer_journey.py tests/test_catalog_import_integration.py -q
```

## 5. Remaining approvals and missing information

1. **Create the catalog database.** Approval to create
   `sofra_catalog_dev`, run `alembic upgrade head` (`d20261119confirm`) and
   import the source into it — exact commands in the proposal document.
2. **Licence decision for the Rank dataset.** All 1027 items are `unverified`
   for commercial use; written permission or an explicit owner decision is
   required before any of them is published.
3. **Verified branch facts.** For each branch the owner wants live: street
   address, city, district, coordinates with source, and confirmed hours per
   weekday. Burger Makers' official page supplies addresses for 8 branches and
   Kullaj Omar's official page names 5 areas; neither supplies coordinates or
   hours, and neither maps onto the dataset's single placeholder branch per
   brand. Deciding how many real branches a brand has is a business decision.
4. **The 5 ambiguous prices** (source lines 886, 1638, 1643, 1646, 1655): say
   which of the two prices is current for each item.
5. **Brand approval** of each of the 22 brands (`pending_review` by design).
6. **Item availability** per branch: availability is `false` everywhere and only
   the partner/operator may set it; it must not be bulk-enabled.
7. **Permission to run the database-backed test suites** against `sofra_test`.

Until 1–3 are resolved, real customer searches will correctly return nothing,
and `readiness` will say exactly why.
