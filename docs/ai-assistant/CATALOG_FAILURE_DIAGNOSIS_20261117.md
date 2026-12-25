# Catalog failure diagnosis — 2026-11-17

> **Correction (2026-11-17, later the same day).** The claim below that the 2270
> applied plan records "became" 1028 branch items is wrong: 2270 counts *all*
> entities (22 brands + 22 branches + 22 menus + 160 categories + 1022 items +
> 1022 prices), and the 1028 rows are the 1022 imported items plus 6 pre-existing
> E2E artifacts without a `source_key`. No data was lost. See
> [`docs/catalog/CATALOG_CLOSURE_20261117.md`](../catalog/CATALOG_CLOSURE_20261117.md)
> for the corrected accounting, the code fixes and what still blocks publication.

Read-only investigation of the live "empty catalog" reports. **No file was
modified** to produce this document, and no row was written to any database.
All queries below were `SELECT`s; all HTTP calls were `GET`s.

---

## 1. What is actually running

| Item | Value | How it was established |
| --- | --- | --- |
| Worktree | `C:\dev\SOFRA\.worktrees\integration` | `git rev-parse --show-toplevel` |
| Branch / commit | `integration/phase-closure` @ `4e50e74` | `git rev-parse --abbrev-ref HEAD` / `--short HEAD` |
| Backend process | PID 13412, `127.0.0.1:8000`, started 2026-11-17 23:18:45 | `netstat -ano`, `Get-CimInstance Win32_Process` |
| Backend API surface | 68 routes incl. `/catalog/search`, `/branches`, `/assistant/chat`, `/assistant/tools` | `GET /openapi.json` |
| Database server | Docker `backend-db-1`, `127.0.0.1:55432` → Postgres | `docker ps` |
| **Database in use** | **`sofra_e2e`** | `pg_stat_activity`: the only host connections are two idle sessions on `sofra_e2e`, opened 20:20:12 and 20:24:04 |
| Other catalog DBs | `sofra_dev` = **0 rows in every catalog table**; `sofra_test` = 1152 items / 22 branches / 0 approved | per-database counts (§4) |
| Mobile client | debug default `http://10.0.2.2:8000` (`mobile/lib/core/config/api_config.dart:11`) → **the same server** | source read |
| Emulator/device | none running (`adb` absent from PATH, no `flutter`/`dart` process) | process + tooling check |

Caveat: the Windows process command line for PID 13412 is not readable with the
current permissions, so the backend's own environment variables could not be
dumped. The database binding is established from the live Postgres session
table, and the API surface matches this worktree's code.

**Answer to "is it connected to the correct database?" — No.** It serves
`sofra_e2e`, the disposable Playwright/E2E fixture database
(`backend/app/db/migration_target.py:40` calls it *isolated and disposable by
design*). The dev database `sofra_dev` is entirely empty, so there is no
published, real catalog anywhere on this machine to serve from.

---

## 2. Reproduction of the four customer reports (live API)

These are the exact endpoints the assistant's tools call:
`search_catalog` → `search_public_catalog` → `GET /catalog/search`;
`search_restaurants` → `list_public_branches` → `GET /branches`
(`backend/app/services/assistant_tools.py:48-82`).

| Customer request | Call made | Live result |
| --- | --- | --- |
| "Find a meal under 3 JOD" | `GET /catalog/search?browse=true&max_price=3&limit=5` | `{"query":"","results":[]}` — **0 results** |
| chicken search | `GET /catalog/search?q=دجاج` / `q=chicken` | **0 results** each |
| dessert search | `GET /catalog/search?q=حلوى` / `q=dessert` | **0 results** each |
| "open SOFRA branches" | `GET /branches?limit=3` and `GET /branches?city=عمّان` | `[]` — **0 branches** |

So the assistant is not hallucinating and its prompt is not at fault: the tool
results it is given are empty, and the system prompt
(`backend/app/services/assistant_runtime.py:259`) explicitly says *"Rely only on
tool results; never invent items, prices, availability"*. Empty catalog →
"no published branches" phrasing is a faithful report of an empty tool result.

---

## 3. Where the rows are dropped — code path

`GET /catalog/search` (`app/api/routes/catalog.py:643`) applies, in order:

1. `_public_catalog_conditions(...)` (line 700 → 237-279):
   `Branch.review_status == 'approved'` **AND** `Brand.review_status ==
   'approved'` **AND** `Brand.is_active` **AND** `Branch.is_test_data = false`
   **AND** `Brand.is_test_data = false` **AND** `Store.is_active`.
2. `Menu.is_active = true`, `Category.is_active = true`, `Item.is_active = true`
   (lines 701-703).
3. Optional city/district `ILIKE` on `Branch.city` / `Branch.district`
   (705-710) and `BranchItem.price <= max_price` + currency (711-713).
4. For a browse request with no text match: `BranchItem.is_available = true`
   (727).

`GET /branches` uses the same gate (lines 618-619) plus `open_now` hour
filtering.

Every one of those predicates fails for the real data in `sofra_e2e`.

---

## 4. What the database actually contains

### 4.1 The imported real dataset is there — but fully unpublished

| Table | Rows | State |
| --- | --- | --- |
| `brands` | 23 | 22 × `pending_review`, `is_active=false`; 1 test brand |
| `branches` | 28 | 27 × `draft`; 1 approved **but `is_test_data=true`** (marker branch `فرع الاختبار الآلي`, brand `علامة الاختبار`) |
| `menus` | 29 | **22 inactive**, 7 active — and all 7 active ones belong to the test branch or to QA-generated menus (`قائمة 1794872048199`, …). The real menu `قائمة الطعام` is **inactive** for every branch. |
| `items` / `branch_items` | 1028 / 1028 | 1028 items, **only 6 available**; all 1028 `is_active` but only **6 sit in an active menu chain** |
| `categories` | 167 | all active |
| `branch_opening_hours` | 5 | test branch only |
| `stores` | 1 | active |
| `catalog_import_runs` | 4 | all `succeeded`, real applied runs |

Real brands present: أصحاب السعادة, ابناء ابو وجيه, برجر ميكرز, بلانيت دونتس,
دوناتري, كلاج عمر, مطاعم نبع النور, أفران تفاحة, فايرفلاي زرقاء, مطعم المحيط …
plus E2E artefacts (`فرع اختبار 1794872252543`, `طبق 1794872048199 معدّل`) mixed
into the same store.

Public visibility calculation:

| Predicate | Passing rows |
| --- | --- |
| branch approved & non-test | 0 (the only approved branch is test data) |
| brand approved & active & non-test | 0 |
| items in an active menu chain | 6 / 1028 |
| branch with coordinates | 2 / 28 |
| branch with a city | 1 / 28 |

### 4.2 The data is good enough to answer the questions — if published

| Query | Rows in `sofra_e2e` | Rows reaching the public gate |
| --- | --- | --- |
| items priced ≤ 3 JOD | **564** | 0 |
| chicken / دجاج items | 96 (1.500 – 26.500 JOD, 17 ≤ 3 JOD) | 0 (0 are in an active menu) |
| dessert / حلويات / دونات / كيك items | 41 (34 ≤ 3 JOD) | 0 (0 are in an active menu) |
| real cheap examples | فلافل محشي 0.100, الخبز 0.150, خبز بيقله صغير 0.150 | none |

Source of that data: `C:\dev\SOFRA-restaurant-data\data\source\menus_ar_2026.md`
(210 KB, real Jordanian menus with prices in JOD), imported by
`catalog_import_runs` run `3045948b…` (2270 created) and `cc79b194…` (1022
updated).

---

## 5. Root causes, in order of impact

**R1 — Nothing is published, and publication is structurally unreachable for
imported branches.** The importer deliberately writes an unpublished draft:
brands `pending_review` + `is_active=false`, branches `draft`, menus
`is_active=false`, `branch_items.is_available=false`
(`app/services/catalog_ingestion/dataset.py:125-126,159-160,191,247-248`,
`app/services/catalog_import/writer.py:209-210,226,244,285`). Approval then
requires a location **and** a confirmed active opening-hours interval
(`catalog.py:638-655`). Imported branches have neither, by construction: the
dataset record itself documents *"The source carries no branch identity,
address or coordinates"* (`dataset.py:139-141`). So the approval endpoint
returns `409 A branch location is required before approval` for every imported
branch, and the publication loop can never close without operator-supplied,
verified location data.

**R2 — Menus were imported inactive and never activated.** 22 of 29 menus are
inactive, and **0 of the 96 chicken rows and 0 of the 41 dessert rows are in an
active menu**. Even with perfect branch approval, keyword search would still
return nothing, because `Menu.is_active` is a hard predicate.

**R3 — Availability and city/location data are missing.** `BranchItem.is_available`
is false on 1022 of 1028 rows (browse queries filter on it); 26 of 28 branches
have no coordinates and 27 of 28 have no city/district, so the city filter
(`city=عمّان`), the district filter and the radius filter can never match. This is
why "open branches in Amman" is doubly impossible.

**R4 — The running app uses the disposable E2E fixture database.** `sofra_e2e` is
a test sandbox whose contents mix real imported brands with E2E artifacts and
whose item count (1028) no longer matches the last import's own accounting
(2270 applied; the following run reported `1022 updated + 1248 unchanged` =
2270). The rows the import recorded are therefore no longer all present, which
is consistent with an E2E/sandbox reset between runs — the exact cause cannot be
proven from the current data. `sofra_dev`, the non-fixture database, has
**zero** catalog rows. Whatever "the real catalog" is meant to be, it is not
loaded anywhere.

**R5 — No publication step in the import tooling.** `scripts/import_restaurant_data.py`
offers only `plan` and `apply`; nothing publishes, activates, or verifies. The
pipeline docs put approval in a human reviewer's hands, and that review never
ran for this dataset.

### What is *not* broken

* The catalog SQL, Arabic normalisation/no-diacritics matching, price filter and
  currency filter are correct — the 564/96/41 rows prove the data matches the
  search predicates once the gates pass.
* `max_price` is wired end to end: tool schema → `search_public_catalog` →
  `BranchItem.price <= max_price`.
* The assistant system prompt forbids inventing catalog facts, which is why the
  user sees an honest "nothing published" answer instead of fake restaurants.
* Ingestion itself works: real brands, categories, 1028 items and JOD prices
  landed in the database.

---

## 6. Recommended remediation (needs approval before any change)

Ordered so each step is verifiable on its own. None of it touches
`C:\dev\SOFRA`, `sofra_dev`, volumes, or production data.

1. **Decide the target database.** Load the catalog into a non-disposable
   database (a fresh `sofra_catalog_dev`, or `sofra_dev` after backup) instead of
   `sofra_e2e`, so E2E reseeds cannot delete the catalog mid-demo.
2. **Supply branch identity for the real brands.** Either a verified branch file
   (address, city, district, lat/lng, hours) or a manual/partner pass through
   `PUT /branches/{id}/location`, `POST /branches/{id}/opening-hours` (confirmed)
   and `PATCH /branches/{id}/profile`. Without real coordinates the approval
   rule cannot and should not be satisfied.
3. **Publish:** `PATCH /admin/brands/{id}/review` → `approved` (sets
   `is_active=true`), `PATCH /admin/branches/{id}/review` → `approved`,
   `PATCH /branches/{id}/menus/{menu_id}` → `is_active=true`, and set
   `is_available=true` on the branch items that are genuinely sellable.
4. **Re-verify** `GET /catalog/search?q=دجاج`, `?q=حلوى`,
   `?browse=true&max_price=3`, `GET /branches` and then the assistant turns.
5. **Optional, after approval:** give the importer/pipeline a documented
   publication stage, and let `catalog_import_runs` report how many branches are
   approvable versus blocked on missing location — so this failure is visible
   instead of silent.

---

## 7. Reproduction commands used

```bash
# which database the running app uses
docker exec backend-db-1 psql -U sofra -d postgres \
  -c "select datname, backend_start, state from pg_stat_activity where datname like 'sofra%';"

# publication state of the real data
docker exec backend-db-1 psql -U sofra -d sofra_e2e -c "
select is_test_data, review_status, count(*) from branches group by 1,2;
select is_test_data, review_status, is_active, count(*) from brands group by 1,2,3;
select is_active, count(*) from menus group by 1;
select count(*) filter (where is_available), count(*) from branch_items;"

# live tool endpoints
curl -s -G http://127.0.0.1:8000/catalog/search --data-urlencode 'q=دجاج'
curl -s -G http://127.0.0.1:8000/catalog/search --data-urlencode 'browse=true' --data-urlencode 'max_price=3'
curl -s http://127.0.0.1:8000/branches
```
