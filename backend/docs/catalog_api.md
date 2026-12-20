# Phase D — Catalog and branch API

## Data model

- A brand owns branches; each branch is linked to its existing store authorization
  scope.
- Each branch has menus, categories and items. A branch-item row stores the
  authoritative price, ISO currency code and availability for that branch.
- Branch locations are PostGIS `POINT` values in SRID 4326. Coordinates are
  supplied as latitude/longitude by the API and written as longitude/latitude to
  the point.
- Opening-hour intervals use the branch's IANA timezone. Multiple intervals on
  one weekday, including overnight intervals, are supported; an inactive
  interval is retained rather than deleted. Hours have a source and a
  `proposed`/`confirmed`/`rejected` verification state. New intervals default to
  `proposed`; public hours and branch approval require an active, confirmed
  interval.
- Brand and branch review states are `draft`, `pending_review`, `approved` and
  `rejected`. Public branch and menu endpoints expose only approved, active
  brands and branches. Branch approval requires a location and at least one
  active opening-hours interval.
- Catalog records are deactivated through `is_active`; there are no hard-delete
  endpoints, and catalog foreign keys use `RESTRICT` to prevent cascade deletion.
- The Phase D catalog migration branches from `c20261111invotp`, seeds the
  approved store permission catalog idempotently, and does not include deferred
  audit or admin-MFA migrations. The intentional C/D fork is preserved and is
  joined only by the later merge revision `d20261120pyld`; the current single
  head is `g20261124scope` (see *Phase D completion* below).
- The existing admin dependency requires MFA. Therefore admin brand/branch
  creation and review cannot be exercised against the current
  `c20261111invotp` database until the existing Phase C admin-MFA prerequisite
  is approved and applied; the API does not bypass that control.
- Existing stores and memberships are not backfilled into brands or branches.
  Existing store-role rows receive only missing grants from the approved matrix.
- The source-staging revision is a child of the D catalog revision and leaves
  the C/D split intact. It adds review-only source tables and opening-hours
  provenance. Existing opening-hours rows receive `proposed` status so a legacy
  interval is not treated as verified automatically. Its downgrade refuses to
  remove source rows or opening-hour metadata while data exists.

## Phase D completion (brand scope, hours exceptions, closure)

- `brand_memberships` is an **explicit** SOFRA grant. Holding a store role never
  creates one, and a store owner is never promoted to brand owner automatically.
  `role_key` is limited to the approved `owner`/`manager` store-role keys, and the
  permission set is resolved through `app.services.store_permissions` — no new
  permission key was invented. An empty branch scope covers every branch of the
  brand; a non-empty scope limits the grant to those branches. Composite foreign
  keys make a scope row for a branch of another brand impossible.
- Branch authorization now evaluates **per branch**: a store membership for the
  branch's store, or an explicit brand membership for the branch's brand. This
  prevents a brand grant from spilling into another brand's branch of the same
  store. `memberships.manage` remains a SOFRA-only permission; brand memberships
  are granted only through admin routes.
- `branch_opening_hour_exceptions` adds dated overrides. A closed exception
  closes the branch for that local date; an open exception replaces the weekly
  intervals with one interval (overnight supported). Only active, `confirmed`
  weekly intervals count.
- `branches.temporarily_closed_until` / `temporary_closure_reason` implement an
  operator closure independent of catalogue review. A closure in the future
  makes the branch closed but never changes `branch_items.is_available`:
  availability is stock truth, while `is_orderable` combines availability with
  the branch's order-acceptance state. Clearing the end time restores
  orderability without touching stock.
- Open-state priority is fixed and evaluated in this order: an active temporary
  closure, then a dated exception for the branch-local date, then active
  `confirmed` weekly intervals, then no schedule (closed). The first matching
  layer wins; lower layers are not consulted. A dated open exception replaces the
  weekly intervals for that date, including overnight intervals crossing
  midnight in the branch timezone.
- `branches.delivery_enabled` sits next to the existing radius/fee columns and is
  editable through the branch settings endpoint; delivery pricing itself remains
  out of Phase D scope.
- `GET /branches/{branch_id}/status` reports the timezone-aware open state
  (weekly, exception, temporary closure or no schedule) and `accepts_orders`.
  Public menu items expose `is_available` (stock) and `is_orderable`
  (availability **and** `accepts_orders`); search rows expose both too. Order
  quoting/creation rejects a closed branch with `409` even when the item is
  still available.

## API surface

Administrative routes require the existing SOFRA admin dependency:

- `POST/GET /admin/brands`
- `PATCH /admin/brands/{brand_id}`
- `PATCH /admin/brands/{brand_id}/review`
- `GET/POST /admin/brands/{brand_id}/memberships` and
  `PATCH /admin/brands/{brand_id}/memberships/{membership_id}` (SOFRA-only
  brand-scope grants; scoped branches must belong to the brand)
- `GET /brands/{brand_id}/manage/branches` (brand-scoped branch listing)
- `POST/GET /admin/brands/{brand_id}/branches`
- `PATCH /admin/branches/{branch_id}/review`
- `PATCH /admin/branches/{branch_id}/brand` moves a branch to another brand as
  an explicit SOFRA admin action. It removes that branch's rows from
  `brand_membership_branches` in the same transaction, so the previous brand's
  scoped members lose access immediately and the new brand's members gain it;
  the move is recorded in the audit event log.

Public routes:

- `GET /brands` lists approved, active brands with their published branch count
- `GET /branches` (optional `brand_id`, `city`, `district` filters)
- `GET /branches/{branch_id}/status` returns the timezone-aware open state
- `GET /catalog/search?q=...` searches approved branch catalog text, including
  item names/descriptions, categories, menus, brands, branches, city and
  district. Both endpoints accept optional literal, partial `city` and
  `district` filters. Search returns branch-specific prices and availability,
  and can restrict/sort results by distance when latitude and longitude are
  supplied. Search is literal text matching, not fuzzy matching, an LLM or
  semantic interpretation; it normalizes common Arabic letter variants but
  does not correct arbitrary misspellings, and never invents catalog items or
  prices. With both coordinates and no `q`, it returns available catalog items
  within the default 10 km radius, ordered by proximity; a queryless request
  without coordinates is rejected.
- `GET /branches/{branch_id}/menu`
- `GET /branches/{branch_id}/opening-hours`

Store-member routes require the existing store permission mechanism, scoped to
the branch's store:

- `GET /branches/{branch_id}/profile` (authenticated, `store.profile.read` for
  non-public branches)
- `PATCH /branches/{branch_id}/profile` (`store.profile.manage`)
- `PUT /branches/{branch_id}/location` (`store.profile.manage`)
- `PATCH /branches/{branch_id}/settings` (`store.settings.manage`; timezone,
  delivery switch/radius/fee/policy source)
- `PATCH /branches/{branch_id}/closure` (`store.settings.manage`; set or clear
  the temporary closure)
- `GET/POST /branches/{branch_id}/opening-hours/exceptions` and
  `PATCH /branches/{branch_id}/opening-hours/exceptions/{exception_id}`
  (`store.settings.manage`)
- `GET /branches/{branch_id}/manage/opening-hours` and
  `POST /branches/{branch_id}/opening-hours` and
  `PATCH /branches/{branch_id}/opening-hours/{hour_id}`
  (`store.profile.read` for reads; `store.settings.manage` for writes)
- Menu, category, item and branch-price endpoints under
  `/branches/{branch_id}` (`menu.read` for reads; `menu.manage` for writes)

Brand and branch records are not populated from `DATA/` by the source-staging
migration or the review-only importer. The
restaurant document contains 22 restaurant sections and menu descriptions with
1,152 item records with parseable JOD prices, but no independently identified
branches, structured categories, branch coordinates, contact details, verified
hours or branch availability. All names, menus, descriptions, prices, line
references and original source text are retained in non-public review staging.
Restaurants are not converted into production brands/branches because doing so
would require inventing branch identity and location data. Every staged
restaurant remains `needs_review`; parsed prices are not considered approved
prices. Heuristic schedules, when available, are saved as unconfirmed
proposals, not as branch opening hours.

### Zarqa test catalog

The separate `import_zarqa_test_catalog` script can create one explicitly
tagged test branch per source restaurant in Zarqa and connect its source menu
and items to the existing Phase D catalog. The menu gets a clearly identified
unclassified test category because the source has no structured categories.
Source rows remain immutable and linked by foreign keys; an item with a
missing/invalid price is retained as an item but gets no branch-price row.
Branch prices and availability live only in `branch_items`.

All generated addresses, coordinate points, delivery radius/fees, and fallback
hours are test fixtures, not real business claims. Branches remain draft,
brands remain inactive/draft, hours remain `proposed`, and no user membership
is created. Store roles are provisioned only through the existing approved
`provision_store_roles()` matrix. The catalog is excluded from all public
routes unless `SOFRA_ENVIRONMENT=test`, `SOFRA_ENABLE_TEST_CATALOG=1`, and the
request's database returns `current_database() = sofra_test`. In test
environment mode the API selects `TEST_DATABASE_URL` (never `DATABASE_URL`)
and validates the connected database before serving requests. The gate is
checked at runtime;
test-tagged rows are excluded from normal approved-catalog visibility even if
someone later changes their review fields. The customer search labels test
results and displays delivery fees only when the supplied location is inside
the fixture radius. A test-only order API and internal assistant tool registry
are present in code; the required order tables are defined by migration
`d20261115ord`. Verify the live Alembic revision in `sofra_test` before
expecting database-backed order operations; this document does not assert the
current database state. No migration may be applied without explicit approval.
There is no payment provider or charge operation. See
[order_and_assistant_tools.md](./order_and_assistant_tools.md).

The test-catalog migration `d20261114zrq` is a child of the D staging head. It
adds nullable provenance/location/delivery fields, false/unknown defaults for
test markers, uniqueness constraints for idempotent fixture keys, and
`RESTRICT` source foreign keys. It creates no brands, branches, stores,
catalog records, permissions, memberships, or PostGIS objects, and does not
alter existing business data. Its downgrade refuses to remove tagged data.
Review the migration before applying it; do not advance all Alembic heads while
Phase C remains deferred.

Dry-run parsing does not connect to a database:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m app.scripts.import_zarqa_test_catalog --dry-run
```

Applying uses only `TEST_DATABASE_URL`, verifies the actual database name
before writes, and wraps source staging plus catalog creation in one
transaction. Re-running without replacement preserves existing fixture rows
and does not duplicate them. `--replace-test-data` is an explicit opt-in to
update this importer's tagged rows; it never deletes rows and soft-retires
obsolete fixture records. Confirmed opening hours and production records are
not modified.

```powershell
.\.venv\Scripts\python.exe -m app.scripts.import_zarqa_test_catalog --apply
.\.venv\Scripts\python.exe -m app.scripts.import_zarqa_test_catalog --apply --replace-test-data
```

The importer defaults to dry-run and never uses `DATABASE_URL`:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m app.scripts.import_catalog_source --dry-run
```

Applying requires `TEST_DATABASE_URL` and the engine factory verifies
`current_database() = sofra_test` before the import transaction:

```powershell
.\.venv\Scripts\python.exe -m app.scripts.import_catalog_source --apply
```

The importer keeps a source checksum, parser version, source line ranges,
per-record hashes and duplicate/review flags. Re-running the same parser and
source version is a no-op; a changed source or parser creates a separate
immutable review snapshot. No staging endpoint publishes or edits catalog data.
Authenticated admins can inspect batches and source records through
`GET /admin/source-imports`,
`GET /admin/source-imports/{batch_id}/restaurants`,
`GET /admin/source-imports/{batch_id}/menus`, and
`GET /admin/source-imports/{batch_id}/items`. Staging is not joined by public
search and cannot make an item visible to customers.

## Partner management console

The separate Next.js console is available at `/manage`. Set
`SOFRA_BACKEND_URL` in the Next.js server environment to the backend origin
(defaults to `http://127.0.0.1:8000`). The browser never receives backend access
or refresh tokens: the console's same-origin route handlers store them in
HttpOnly, Secure-in-production, SameSite=Strict cookies and rotate the session
through `/auth/refresh`. Admin sign-in completes the backend MFA challenge
before the console receives an authenticated session.

The console currently manages brands, branches, review state, menus,
categories, items, branch-specific price/availability, branch location,
timezone and opening-hour intervals, including explicit confirmation/rejection
of proposed hours. Its source-review section shows import provenance, missing
branch data, candidate hours and raw item records without publishing them. It
does not create orders. Brand
administration continues to require the existing admin role and MFA; the
console does not bypass Phase C or make the deferred admin-MFA migration
available on its own.

## Customer conversation

The Next.js customer home page sends search requests to the same-origin
`GET /api/catalog/search` route. The route proxies to
`GET /catalog/search` using the server-side `SOFRA_BACKEND_URL`; `q` searches
the requested dish, while a request with only `latitude` and `longitude`
returns nearby available catalog items. Coordinates are forwarded together
for a 15 km nearby search. Only returned catalog items, branch-specific prices,
and availability are shown. An empty catalog response stays empty rather than
being filled with sample restaurants.

The current conversation parses a small set of Arabic food/location/serving
phrases and then uses the literal catalog search endpoint; it is not connected
to an LLM. A microphone control reports that voice input is disabled; no
microphone permission is requested and no audio is sent until a speech provider
and its privacy handling are approved. The browser-local cart can add, change
quantities, and remove items. For explicitly tagged test catalog rows only,
the customer can sign in, request a server-calculated quote, confirm a
test-only order, view order status/timeline and request cancellation through
the authenticated backend API. The quote is revalidated at creation; no
payment is available and fixture fees are not real delivery offers. Real-data
checkout remains disabled.

The delivery point is chosen through browser geolocation or manually entered
coordinates and saved in the browser's SOFRA local storage. Nearby catalog
search sends the coordinates only to the configured SOFRA backend. No external
map provider is enabled; a map layer can be added after a provider and privacy
policy are approved.
