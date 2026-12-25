# SOFRA — Project Context, Architecture Recovery & Safe Handover

**Report type:** read-only discovery / handover
**Date:** 2026-11-14
**Repository:** `https://github.com/ahmadnazzal22/SOFRA` (local `C:\dev\SOFRA`, branch `master`)
**HEAD at inspection:** `2c893c0` — *"chore: establish backend phase B and C baseline"* (2026-11-10, Ahmad Nazzal)
**Database touched:** none. No connection, query, migration or test-run against any database was performed in this task.
**Files written by this task:** this report only.

---

## 0. How to read this report

Every claim is tagged:

| Tag | Meaning |
|---|---|
| **[VERIFIED]** | Read directly in the source code during this inspection. |
| **[REPORTED]** | Stated by a previous completion report; not independently re-verified here (would need a DB run or a full test run). |
| **[GAP]** | Confirmed missing, broken, or inconsistent in the current tree. |
| **[APPROVAL]** | Requires explicit user approval before any action. |

A short executive answer to "where did development actually stop":

> The last **approved, completed and self-consistent** piece of work is the Branch Creation API plus the Store→Branch 1:N migration. The **next approved task** (real HTTP authentication tests for that endpoint) has been **started but is broken in the working tree**: the test file exists with all six required scenarios, but it cannot run — it has 3 hard blockers and 19 lint errors, and the required report `SOFRA_BRANCH_CREATION_HTTP_AUTH_REPORT.md` has **not** been produced.

---

## 1. Product purpose and architecture

SOFRA is an AI-powered food marketplace for a controlled pilot in Zarqa, Jordan. The central experience is a conversational assistant that helps a customer discover restaurants, search menus, compare options and place orders in natural Arabic chat.

**[VERIFIED] Stack as it exists on disk:**

| Layer | Technology | Location |
|---|---|---|
| Mobile client | Flutter (Dart SDK ^3.13.7), `http`, `provider`, `speech_to_text`, `flutter_tts` | `mobile/` |
| Backend API | FastAPI + SQLAlchemy 2 (typed `Mapped`) + Alembic, Python | `backend/` |
| Database | PostgreSQL + PostGIS (geoalchemy2 `Geometry(POINT, 4326)`), pgvector reserved | Supabase (external) |
| Admin console | Next.js 16 App Router + React + TypeScript, same-origin proxy routes | repo root `app/` |
| Packaging | `Dockerfile`, `docker-compose.yml`, `docker-compose.prod.yml`, `backend/docker-compose.db.yml` | root + `backend/` |

**[VERIFIED] Approved decisions that the code respects:**

- Authentication is built **inside FastAPI**; Supabase Auth is not used (`app/models/identity.py`, `app/services/tokens.py`, `app/api/deps.py`).
- The backend recomputes all money server-side; the LLM is never a source of truth (`app/services/orders.py` prices items from `BranchItem`).
- No order is confirmed without explicit customer confirmation; order create/quote routes require authenticated customers.
- The assistant is **intentionally paused** (see §7). `app/api/routes/assistant.py` and the Ollama adapter exist, but the assistant is not part of the current task stream.

**Layering convention [VERIFIED]:** `app/api/routes/*` (HTTP) → `app/services/*` (rules) → `app/models/*` (ORM) → `app/schemas/*` (Pydantic I/O). `app/api/deps.py` holds auth dependencies.

---

## 2. Repository structure and technology stack

```
C:\dev\SOFRA
├── AGENTS.md                     # only the generated "nextjs-agent-rules" block
├── PROJECT_ROADMAP.md            # Arabic roadmap, phases A–L
├── README.md                     # create-next-app default + a short Arabic backend run note
├── app/                          # Next.js admin console + public shell  [UNTRACKED]
│   ├── api/catalog/search/route.ts        # same-origin proxy to FastAPI search
│   ├── api/console/[...path]/route.ts     # admin console proxy
│   ├── api/session/{login,logout,mfa}/route.ts
│   ├── components/{home-page.tsx,home-page.css,customer-orders.tsx}
│   ├── manage/{page.tsx,admin-console.tsx,admin-console.module.css}
│   └── layout.tsx, page.tsx, globals.css
├── backend/
│   ├── app/{api,core,db,models,schemas,services,scripts}/
│   ├── migrations/versions/      # 10 revisions
│   ├── tests/                    # 53 test modules
│   ├── docs/                     # 7 design/ops docs
│   ├── evals/, scripts/, docker/
│   ├── pyproject.toml, uv.lock, alembic.ini, Dockerfile
├── mobile/
│   ├── lib/features/chat/{data,models,presentation,view_models}
│   ├── lib/{main.dart,app.dart}
│   └── android/, ios/, test/widget_test.dart
├── DATA/                         # source import file (Arabic markdown, ~211 KB)  [UNTRACKED]
├── docs/architecture/            # EMPTY directory
├── scratch_canary/               # UNTRACKED scratch area
└── SOFRA_*.md                    # 12 prior phase/audit reports (UNTRACKED)
```

**[VERIFIED]** `mobile/` contains **only** the chat feature (catalog repository, speech adapters, chat screen/view model). There is no login, no cart, no order submission, no tracking UI.

**[VERIFIED]** The Next.js side contains a public Arabic RTL shell, a customer-orders component, a `/manage` admin console, and four API route groups. Session routes and the console proxy exist; live backend integration was not exercised in this task.

**[VERIFIED]** Root `package.json` scripts: `dev`, `build`, `start`, `lint` (ESLint). No test script.

---

## 3. Actual Store / Branch / catalog architecture

### 3.1 Store and Branch — [VERIFIED] matches the approved decision

`backend/app/models/stores.py`:

- `Store` = account/ownership/permission container. Columns: `id`, `name`, `is_active`, `test_data_key`, `created_at`.
- `Store.branches: Mapped[list[Branch]] = relationship(back_populates="store")` — **one-to-many, list-typed**.
- No unique constraint on `branches.store_id` any more.
- `StoreRole`, `StoreRolePermission`, `StoreMembership` live here (see §5).

`backend/app/models/catalog.py`:

- `Branch.store_id` FK → `stores.id` (`RESTRICT`), `Branch.store` relationship with `back_populates="branches"`.
- `Branch` is the physical location: `brand_id`, `name`, `address`, `timezone_name`, `location` (PostGIS POINT 4326, GiST index `ix_branches_location_gist`), `city`, `district`, `contact_label`, `delivery_radius_m`, `delivery_fee`, `delivery_policy_source`, `review_status`, plus test-data governance columns (`is_test_data`, `test_data_retired`, `test_data_key`, `data_verification_status`, `location_source`, `test_service_status`).
- Table args contain exactly one store index: `Index("ix_branches_store_id", "store_id")` — **non-unique [VERIFIED]**.

### 3.2 Migration `d20261116_store_branch_one_to_many` — [VERIFIED]

`backend/migrations/versions/d20261116_store_branch_one_to_many.py`

- `revision = "d20261116storebranch"`, `down_revision = "d20261115ord"` → this is the **current single head** of the Alembic chain.
- `upgrade()`: guard (refuse if any `store_id` already has >1 branch) → `drop_constraint("uq_branches_store_id")` → `create_index("ix_branches_store_id")`.
- `downgrade()`: guard (refuse if multiple branches per store exist) → drop index → recreate the unique constraint.
- Additive and data-preserving; no rows touched.

**[REPORTED]** It was applied to `sofra_test` only, preserving 22 stores / 22 branches. **[GAP]** Not independently verifiable without a DB connection, which this task prohibited.

### 3.3 Catalog chain — [VERIFIED] branch-scoped

```
Brand (global product brand, has review_status/is_active)
  └── Branch (brand_id + store_id; the physical location)
        ├── BranchOpeningHour
        ├── Menu        (branch_id FK, UNIQUE(branch_id, name))
        │     └── Category (menu_id FK)
        │           └── Item (category_id FK)
        │                 └── BranchItem (branch_id + item_id, UNIQUE pair)
        │                        price Numeric(10,3), currency char(3), is_available
```

Key facts:

- **Prices and availability are per branch**: `BranchItem` is keyed by `(branch_id, item_id)`; `price > 0`, `currency ~ '^[A-Z]{3}$'`.
- `Menu`, `Category`, `Item` are reached **only** through a branch (`Menu.branch_id`), so two branches of one store have fully independent menus.
- `Item` has **no** store/branch column of its own — ownership is derived through `Category → Menu → Branch`.
- **Store and Branch were not merged; no second branch table exists.** No global shared catalog was introduced.

**[GAP / design observation]** There is **no** `brand_id` on `Store` and no store↔brand join table. A `Branch` independently references both a `Brand` and a `Store`. Consequence: the new store-scoped branch endpoint can attach **any** existing brand to a store, because nothing in the schema scopes a brand to a store. This is not a bug in the approved model, but it is the one place where "store owns the brand" is implicit rather than enforced.

---

## 4. Actual order architecture and lifecycle — [VERIFIED]

### 4.1 Models (`backend/app/models/orders.py`)

- `Order`: `customer_id`, `branch_id`, **`store_id`** (an order belongs to exactly one Store), `status`, `payment_status`, `currency`, `subtotal`, `delivery_fee`, `total`, `delivery_address`, `latitude`/`longitude` (`Numeric(10,7)`), `delivery_location` (PostGIS point), `delivery_fee_source`, `is_test_order`, `idempotency_key`, `request_hash`, cancel-request fields.
- `OrderItem`: **snapshot columns** `item_name`, `item_description`, `quantity`, `unit_price`, `currency`, `line_total`. Prices are copied at order time, so catalog price changes never rewrite history.
- `OrderEvent`: append-style timeline — `actor_user_id`, `actor_type` (`customer|store|admin`), `event_type` (`status_transition|cancellation_requested|cancellation_decision`), `previous_status`, `new_status`, `reason`, `created_at`.
- Constraint `ck_orders_test_only`: `is_test_order IS TRUE` — the schema currently permits **test orders only**.
- Idempotency: `UNIQUE(customer_id, idempotency_key)`.
- Status CHECK: `pending, accepted, preparing, ready, out_for_delivery, delivered, rejected, cancelled`.

### 4.2 Lifecycle enforcement (`backend/app/services/orders.py`)

```python
_STATUS_TRANSITIONS = {
  "pending": {"accepted", "rejected"},
  "accepted": {"preparing"},
  "preparing": {"ready"},
  "ready": {"out_for_delivery"},
  "out_for_delivery": {"delivered"},
  "delivered": set(), "rejected": set(), "cancelled": set(),
}
_CANCELLABLE_AFTER_ACCEPTANCE = {"accepted", "preparing", "ready", "out_for_delivery"}
```

- This **exactly matches** the approved lifecycle and terminal states.
- Cancellation rules implemented as constants + handlers: direct customer cancel while `pending`; request after acceptance; store reject only while `pending`; post-acceptance store cancellation with reason backing `cancellation_decision`.
- Order creation is gated by `_require_test_database(session)` (`current_database() == 'sofra_test'`) and `require_customer(user)`.
- The service recomputes every line from `BranchItem` (server-side price authority); `_MAX_MONEY`, strict `_IDEMPOTENCY_KEY` regex, and `request_hash` are present.

### 4.3 Orders API (`backend/app/api/routes/orders.py`) — [VERIFIED] routes

`POST /orders/quote`, `POST /orders`, `GET /orders`, `GET /orders/{order_id}`, `GET /stores/{store_id}/orders`, `PATCH /orders/{order_id}/status`, `POST /orders/{order_id}/cancel`, plus two further POST routes (cancellation request/decision).

**[GAP]** There is no server-side cart table/API; the web cart is local UI state. There is no payment provider; all orders remain `unpaid`.

---

## 5. Authentication, membership and permission architecture — [VERIFIED]

### 5.1 Identity

- `User.phone_e164` (E.164 CHECK), `password_hash`, `role_id` → `Role`.
- `Role.key ∈ ('customer','courier','admin')` — these are **global** roles, separate from store roles.
- `AdminMfaCredential` in `app/models/authentication.py`; `RefreshSession` backs access-token session validation.

### 5.2 Request authentication (`backend/app/api/deps.py`)

`get_current_user` requires a Bearer token, decodes it, and then **re-joins `RefreshSession`** so a token is valid only while its session row exists and is not revoked:

```python
User.status == "active" AND User.phone_verified_at IS NOT NULL
AND RefreshSession.id == sid AND RefreshSession.revoked_at IS NULL
```

For admins it additionally requires `RefreshSession.mfa_verified` and an existing `AdminMfaCredential`, otherwise `401 "Administrative MFA is required."`. Failures are `401` with `WWW-Authenticate: Bearer`. `get_optional_session` is the lenient variant used by logout.

### 5.3 Store authorization (`backend/app/services/authorization.py`)

```python
def require_store_permission(session, user, store_id, permission_key):
    if user.global_role is not None and user.global_role.key == "admin":
        return                      # global SOFRA-admin bypass (by design)
    if not has_store_permission(...):
        raise AuthorizationDenied("Insufficient permissions.")
```

`has_store_permission` joins `StoreMembership → Store → StoreRole → StoreRolePermission → Permission` and requires **all** of:

`membership.user_id == user`, `membership.store_id == store_id`, `membership.status == 'active'`, `Store.is_active`, `StoreRole.is_active`, `Permission.is_active`, `Permission.key == permission_key`.

This is why cross-store isolation holds: the store id is always the path/derived value, never client-supplied, and the membership join is exact-match.

### 5.4 Permission catalog — [VERIFIED] 10 keys, unchanged

`backend/app/services/store_permissions.py` is the single in-code source of truth (the seed migration holds a literal snapshot; tests assert they agree):

| Permission | owner | manager | order_staff | menu_staff |
|---|:-:|:-:|:-:|:-:|
| `orders.read` | ✓ | ✓ | ✓ | |
| `orders.manage` | ✓ | ✓ | ✓ | |
| `menu.read` | ✓ | ✓ | ✓ | ✓ |
| `menu.manage` | ✓ | ✓ | ✓ | ✓ |
| `store.profile.read` | ✓ | ✓ | ✓ | ✓ |
| `store.profile.manage` | ✓ | ✓ | | |
| `staff.read` | ✓ | ✓ | | |
| `reports.read` | ✓ | ✓ | | |
| `store.settings.manage` | ✓ | | | |
| `memberships.manage` | — | — | — | — (SOFRA administration only) |

`validate_matrix()` runs at import time and fails fast on unknown keys or on any attempt to grant a SOFRA-only permission to a store role.

`provision_store_roles(session, store_id)` (`app/services/store_provisioning.py`) is idempotent: `ON CONFLICT DO NOTHING` for the four roles and for **missing** grants only; it never deletes or replaces grants, and raises `ProvisioningError` if the permission catalogue is not seeded.

### 5.5 Audit logging

`app/services/audit.py::record_event(session, event_type, actor_user_id=..., details=...)` writes `auth_audit_logs`, which is append-only via migration `c20261112_audit_append_only` (tests clean up through `auth_audit_log_purge_ids(ids)` — see `tests/conftest.py`). **[VERIFIED]** that this is the only sanctioned deletion path, and tests use it.

**Security foundations (auth, MFA, audit, tokens, session handling) are established infrastructure and out of scope for changes.**

---

## 6. Completed phases and evidence

| Phase / workstream | State | Evidence in tree | Independent verification |
|---|---|---|---|
| **A** Foundation | Done | FastAPI app, `/health`, Docker, `.env.example` | Code read; commit `5b2c8ea` |
| **B** Database | Done | 5 catalog/order/auth migration files, typed models | Code read |
| **C** Auth, MFA, RBAC, audit | Done | `services/{auth,tokens,sessions,refresh,otp,mfa*,invitations,audit}.py`, `c2026111*`–`c20261113*` migrations, docs | Code read. **[REPORTED]** 209 passed / 0 failed / 0 skipped, reproduced twice (see `SOFRA_PHASE_C_FINAL_REPORT.md`) |
| **Arabic catalog search** | Closed | normalization + synonyms + relevance re-rank in `routes/catalog.py`, 15 dedicated tests | Code read. **[REPORTED]** 424 passed / 4 skipped; Gold Labels human review still pending |
| **D & G readiness audit** | Done (read-only) | `SOFRA_PHASE_DG_READINESS_REPORT.md` | **[REPORTED]** DB snapshot values (see §9) |
| **Store → multiple Branches** | Done | `models/stores.py`, `models/catalog.py`, migration `d20261116…`, 3 tests | **[VERIFIED]** in code. **[REPORTED]** 427 passed / 4 skipped, DB applied to `sofra_test` |
| **Branch Creation API** | Done | `POST /stores/{store_id}/branches`, `StoreBranchCreateRequest`, 7 tests | **[VERIFIED]** endpoint + schema + permission reuse. **[REPORTED]** 434 passed / 4 skipped |
| **HTTP auth tests for branch creation** | **INCOMPLETE / BROKEN** | `tests/test_store_branch_http_auth.py` (6 tests, untracked) | **[GAP]** cannot run — see §10 |
| **Multi-branch catalog ingestion tests** | **Not started** | — | — |
| **Assistant** | **Paused by user decision** | `routes/assistant.py`, `services/assistant_*`, Ollama adapter, evals | Out of scope unless requested |

---

## 7. Current implementation status

**Working and internally consistent [VERIFIED by reading]:**
Auth/session/MFA dependencies, permission catalog + matrix validation, store provisioning, Store/Branch 1:N model and migration, the branch-creation endpoint, the order lifecycle map, order snapshots, and the test-environment database guard (`create_test_database_engine()` refuses any database whose `current_database()` is not `sofra_test`).

**Implemented but not currently exercised:**
The Next.js console and its proxy routes; the Flutter chat client (no auth/order flow); the assistant tool registry and Ollama adapter (paused).

**Known-broken in the current working tree:**
`backend/tests/test_store_branch_http_auth.py` — the exact file the next approved task is supposed to deliver.

**Environment note:** the `.env.example` files declare `DATABASE_URL`, `TEST_DATABASE_URL`, `AUTH_*` and OTP provider variables. Values were **not** read and are not reproduced in this report. **[REPORTED]** in `SOFRA_CURRENT_PHASE_CLOSURE_REPORT.md`: at that time `TEST_DATABASE_URL` was unset and Docker was unavailable, so DB-backed suites could not run at all. Whether that is still true today was **not** checked (that would require the database, which this task prohibits).

---

## 8. Pending tasks in dependency order

1. **Repair and finish** `backend/tests/test_store_branch_http_auth.py` so all six required HTTP-level scenarios genuinely run against `sofra_test` with real tokens and real `StoreMembership` rows, then run it and the affected suite. *(This is the approved current task.)*
2. **Produce** `SOFRA_BRANCH_CREATION_HTTP_AUTH_REPORT.md` with real results. *(Deliverable of task 1; explicitly not yet supplied.)*
3. **Test multi-branch catalog data ingestion** — importing data for one Store with multiple Branches must preserve independent menus, prices and item availability. Depends on 1–2 because it builds on the new branch path.
4. **[APPROVAL] Financial precision decision** — `Numeric(10,3)` in models vs the `Numeric(12,3)` recommendation. Do not change without explicit approval.
5. **[APPROVAL] Real operational data** — real addresses, coordinates, opening hours, delivery radius/fees to replace test fixtures; production ingestion approach.
6. **[APPROVAL] Payment provider** (Phase H) and **[APPROVAL] LLM provider** (Phase F, assistant paused).
7. **Deferred/blocked:** a server-side cart API; any migration against `sofra_dev` (that database reportedly has no schema yet).

---

## 9. Known gaps, risks and inconsistencies

**[GAP] 1 — The next task's test file is broken (three hard blockers).** Detail in §10.

**[GAP] 2 — Current lint state is not clean.** `ruff check tests/test_store_branch_http_auth.py` reports **19 errors** (see §10). Prior reports' "Ruff clean" statements describe earlier file sets, not the current tree.

**[GAP] 3 — No HTTP-level proof for branch creation.** Every existing branch-creation test calls `create_store_branch(...)` as a Python function. The seven tests in `test_store_branch_creation_api.py` pass a `User` object directly and never exercise `get_current_user`, the Bearer header, or `RefreshSession` validation. The permission path is asserted, but the *transport* is not.

**[GAP] 4 — `store_memberships` is reported empty.** **[REPORTED]** 0 rows in `sofra_test`. Consequence: no HTTP test can succeed until it provisions memberships itself (which the new test file attempts to do via `provision_store_roles` + `StoreMembership`). Also implies real store staff cannot use the store-scoped API yet.

**[GAP] 5 — `test_store_branch_http_auth.py` depends on a fixture it does not import.** `http_env` is defined in `tests/test_http_auth.py`; `tests/conftest.py` defines only `test_engine` and `purge_audit_rows`. Pytest fixtures are visible only within their defining module or a `conftest.py`, so these six tests will fail at setup unless `http_env` is imported/aliased or promoted into `conftest.py`.

**[GAP] 6 — Audit event naming inconsistency.** The store-scoped endpoint `POST /stores/{store_id}/branches` records `admin.catalog.branch_created` even though the actor may be a store owner, and the admin route uses the same event type for a different operation (create store + branch). Audit consumers cannot distinguish the two flows. (Reporting only — audit internals must not be changed without approval.)

**[GAP] 7 — Ordering of checks leaks a little information.** `create_store_branch` returns `404 Store not found` and `403 Store is not active` **before** the permission check, so an unauthenticated-in-store caller can distinguish "store missing" from "store inactive" from "no permission". Low severity; worth a decision, not a unilateral change.

**[GAP] 8 — No duplicate-branch guard.** Two identical branch names under one store are allowed (there is no unique constraint on `(store_id, name)`) and the endpoint is not idempotent. This is consistent with the migration but should be a conscious decision before multi-branch ingestion.

**[GAP] 9 — `docs/architecture/` is empty** and there is **no `CLAUDE.md`** anywhere in the repo. `SOFRA_PHASE_DG_READINESS_REPORT.md` repeatedly cites a "CLAUDE.md decision: `Numeric(12,3)`" — that file does not exist, so the only written record of that decision is the readiness report itself. Root `README.md` is still the create-next-app boilerplate plus a short Arabic backend run note.

**[GAP] 10 — Two heads historically.** **[REPORTED]** `sofra_test` had alembic heads `c20261113mfa` and `d20261115ord` (two parallel chains: `c…` auth, `d…` catalog/orders). The code now has a single head on the `d…` chain (`d20261116storebranch`), but the `c…` chain head (`c20261113mfa`) still exists as a separate head. Any future `alembic upgrade head` must reckon with a multi-head chain (`upgrade heads`), not a single head. **Live `alembic_version` state not verified (DB prohibited).**

**[RISK] 11 — Test-environment coupling.** `get_db` switches to the test engine purely on `SOFRA_ENVIRONMENT == "test"`, and order routes additionally hard-require `current_database() == 'sofra_test'`. Tests must therefore run with `SOFRA_ENVIRONMENT=test` **and** a `TEST_DATABASE_URL` pointing at `sofra_test`; otherwise the suite fails at setup, not at assertion. `tests/test_test_environment_database_routing.py` exists to guard this.

**[RISK] 12 — Financial precision.** All monetary columns are `Numeric(10,3)` (`branches.delivery_fee`, `branch_items.price`, `order_items.unit_price/line_total`, `orders.subtotal/delivery_fee/total`). Max representable value ≈ 9,999,999.999 JOD. **[APPROVAL]** required before touching.

**[RISK] 13 — Worktree entropy.** 146 uncommitted entries (30 modified tracked files, 116 untracked paths) and only 3 commits total. Nothing since 2026-11-10 is in version control. `git remote -v` printed **nothing** — no remote is configured locally, so "pushing" is not currently possible without adding one. This is the single biggest durability risk to the project.

---

## 10. Exact next task: real HTTP authentication integration tests for Branch Creation

### 10.1 What the endpoint actually does — [VERIFIED]

`backend/app/api/routes/catalog.py` (last route, registered on the **non-admin** `router`):

```python
@router.post("/stores/{store_id}/branches", response_model=BranchResponse, status_code=201)
def create_store_branch(store_id: uuid.UUID, body: StoreBranchCreateRequest,
                        user: User = Depends(get_current_user),
                        session: Session = Depends(get_db)) -> BranchResponse:
    store = ...  # 404 if missing
    if not store.is_active: 403 "Store is not active."
    require_store_permission(session, user, store_id, "store.settings.manage")  # 403
    brand = ...  # 404 if missing
    branch = Branch(brand_id=..., store_id=..., name=body.name.strip(),
                    address=..., timezone_name=...)
    if body.latitude is not None and body.longitude is not None:
        branch.location = WKTElement(f"POINT({longitude} {latitude})", srid=4326)
    session.add(branch); session.flush()
    record_event(session, "admin.catalog.branch_created", actor_user_id=user.id, ...)
    return _branch_response(session, branch)
```

- Permission: `store.settings.manage` → **owner role only** (plus the global admin bypass).
- Schema `StoreBranchCreateRequest` (in `app/schemas/catalog.py`): extends `BranchCreateRequest`, adds required `brand_id: UUID`, `model_config = ConfigDict(extra="forbid")`; `BranchCreateRequest` validates the lat/long pair and the IANA timezone via `zoneinfo`, so an invalid `timezone_name` or a lone latitude yields **422**.
- It does **not** create menus, items, prices, memberships or roles.
- Transaction: `get_db` commits on success and rolls back on exception.

### 10.2 The six required scenarios and their current test status

| # | Required scenario | Test present? | Runs today? |
|---|---|---|---|
| 1 | Authorized owner creates a branch with a genuine access token | yes | **No** |
| 2 | Unauthenticated request rejected (401) | yes | **No** |
| 3 | Authenticated user without the permission rejected (403) | yes | **No** |
| 4 | User from Store A cannot create under Store B (403) | yes | **No** |
| 5 | Inactive/revoked membership rejected (403) | yes | **No** |
| 6 | Invalid request → 422 with no partial records | yes | **No** |

`pytest --collect-only` does report **6 tests collected**, so the module imports — but collection alone does not validate fixtures or names resolved at runtime.

### 10.3 Concrete blockers to fix in that file — [VERIFIED]

`backend/tests/test_store_branch_http_auth.py`:

1. **Missing fixture visibility.** It imports `HttpAuthEnvironment, _auth, _login, _register_and_verify, _unique_phone` from `tests.test_http_auth` but **not `http_env`**. Since `http_env` lives in `test_http_auth.py` and not in `conftest.py`, the six tests will error with *fixture 'http_env' not found*. Fix options: import `http_env` explicitly, or move it to `conftest.py` (approved test-infrastructure change, no production code touched).
2. **`env.session_factory()` does not exist.** `HttpAuthEnvironment` exposes `_session_factory` (private) and `session()`. The test calls `env.session_factory()` at lines 82, 137, 170, 187, 202, 217, 256, 267, 284 → `AttributeError`. Fix: use `env.session()`, or add a public accessor (test-only).
3. **`Branch` is not imported.** Line 11 imports only `Brand` from `app.models.catalog`; `Branch` is used at lines 180–181, 188, 203, 268–269, 285–286 → `NameError` (ruff **F821**). 
4. **Detached-instance access.** `test_http_branch_create_invalid_data` uses `str(brand.id)` **after** `session.close()`; the session factory uses default `expire_on_commit=True` and the object is committed, so this raises `DetachedInstanceError`. Capture ids before closing (as the other tests already do).
5. **Dead/incorrect code.** `test_http_branch_create_cross_store` contains `... if False else 0` and a `before_count` that is never meaningfully computed; `verified = _register_and_verify(...)` results are discarded in five tests; `pytest`, `Engine` and `_unique_phone` are imported but unused (**F401** ×3).
6. **Lint baseline.** `ruff check tests/test_store_branch_http_auth.py` → **19 errors** (`Found 19 errors`, 3 auto-fixable). A "ruff clean" claim cannot be made until this is resolved.

### 10.4 What "correct" looks like for this task

- Drive the real ASGI app through `TestClient`; do **not** mock or bypass `require_store_permission`.
- Real access token from `POST /auth/login`; real `StoreMembership` row created through `provision_store_roles()` + `StoreRole('owner')`; real brand row.
- Assert `201` + `BranchResponse` fields for scenario 1; `401` for 2; `403` for 3, 4, 5; `422` for 6 **and** verify the branch count is unchanged afterwards.
- Everything inside the existing `http_env` outer-transaction/savepoint fixture so the run leaves `sofra_test` unchanged; `sofra_test` only; **`sofra_dev` never**.
- Then produce `SOFRA_BRANCH_CREATION_HTTP_AUTH_REPORT.md` with the actual command, actual pass/fail counts, and an honest statement of anything not verified.

---

## 11. Files likely relevant to the next task

| File | Why |
|---|---|
| `backend/tests/test_store_branch_http_auth.py` | **The file to repair.** 6 tests, 3 hard blockers, 19 lint errors. |
| `backend/tests/test_http_auth.py` | Source of `http_env` fixture, `HttpAuthEnvironment` (note `_session_factory` vs `session()`), `_register_and_verify`, `_login`, `_auth`, `_unique_phone`. 794 lines; the fixture is at line ~201. |
| `backend/tests/conftest.py` | Only `test_engine` + `purge_audit_rows`. Candidate home for a shared `http_env`. |
| `backend/app/api/routes/catalog.py` (end, ~line 1397) | `create_store_branch` under test. |
| `backend/app/schemas/catalog.py` | `StoreBranchCreateRequest` / `BranchCreateRequest` validation (422 behaviour). |
| `backend/app/api/deps.py` | `get_current_user` (token ↔ `RefreshSession` binding), `get_auth_settings`, `get_client_ip`. |
| `backend/app/services/authorization.py` | `require_store_permission`, `has_store_permission`, admin bypass. |
| `backend/app/services/store_provisioning.py` | `provision_store_roles` — needed to build owner memberships; raises if the permission catalogue is not seeded. |
| `backend/app/models/stores.py` | `Store`, `StoreRole`, `StoreMembership` (status `active/suspended/revoked`). |
| `backend/app/models/catalog.py` | `Brand`, `Branch` (must be imported by the test). |
| `backend/app/db/session.py` | `get_db` test-environment switch; `create_test_database_engine` refusing non-`sofra_test`. |
| `backend/app/main.py` | App assembly + custom 422 handler that strips `input` values. |
| `backend/tests/test_store_branch_creation_api.py` | Existing service-level tests; the route-registration test asserts the path exists. |
| `backend/app/services/audit.py` | `record_event` (the endpoint writes `admin.catalog.branch_created`). |

---

## 12. Current Git status and pre-existing user changes

**[VERIFIED]**

- Branch `master`; **3 commits**; HEAD `2c893c0` (2026-11-10 16:25 +0300).
- `git remote -v` → **no output** (no remote configured in this local clone).
- **146** uncommitted entries: **30** modified tracked files, **116** untracked paths.
- Nothing has been staged by this task. No `git add`, no commit, no push, no `reset`/`checkout`/`restore` was run.

**Modified tracked files (30)** — all pre-existing, none touched by this task:

`.env.example`, `app/layout.tsx`, `app/page.tsx`, `backend/.env.example`, `backend/Dockerfile`, `backend/app/api/deps.py`, `backend/app/api/routes/admin.py`, `backend/app/api/routes/auth.py`, `backend/app/core/auth_settings.py`, `backend/app/db/session.py`, `backend/app/main.py`, `backend/app/models/__init__.py`, `backend/app/models/authentication.py`, `backend/app/models/stores.py`, `backend/app/schemas/auth.py`, `backend/app/services/{audit,auth,invitations,otp,refresh,sessions,tokens}.py`, `backend/migrations/env.py`, `backend/pyproject.toml`, `backend/tests/{conftest.py,test_auth_models.py,test_auth_services.py}`, `docker-compose.yml`, `package-lock.json`, `package.json`.

(`git diff --stat` for these: **30 files, 1,473 insertions, 162 deletions**.)

**Untracked, grouped:**

- Backend app code: `app/api/routes/{assistant,catalog,orders}.py`, `app/core/client_ip.py`, `app/models/{catalog,catalog_sources,orders}.py`, `app/schemas/{assistant,catalog,catalog_source,orders}.py`, ~22 `app/services/*.py`, `app/scripts/*`, `backend/docs/`, `backend/evals/`, `backend/docker/`, `backend/uv.lock`, `backend/.dockerignore`.
- Migrations: all 10 revisions in `backend/migrations/versions/`.
- Tests: 48 untracked test modules (including `test_store_branch_http_auth.py`).
- Frontend: `app/api/`, `app/components/`, `app/manage/`.
- `mobile/` (entire Flutter app), `DATA/`, `scratch_canary/`, `docker-compose.prod.yml`.
- All 12 `SOFRA_*.md` reports.

**Implication:** the repository's version control does not reflect roughly a week of work. This is a pre-existing user condition and must be preserved as-is; committing is **[APPROVAL]**-gated.

---

## 13. Differences between previous reports and the actual code

| # | Previous report says | Actual code / tree | Verdict |
|---|---|---|---|
| 1 | `SOFRA_BRANCH_CREATION_API_REPORT.md`: "HTTP-level auth tests not added" | `tests/test_store_branch_http_auth.py` **now exists** (untracked) with 6 tests | Report is stale: the attempt exists, but it is broken |
| 2 | Branch work "Ruff clean" | `ruff check tests/test_store_branch_http_auth.py` → **19 errors** | True for the earlier 3-file set only; **not** true for the current tree |
| 3 | `SOFRA_PHASE_DG_READINESS_REPORT.md` cites "CLAUDE.md decision: Numeric(12,3)" | **No `CLAUDE.md` exists** anywhere in the repo | The cited authority is missing; the decision has no written home |
| 4 | DG report: "Branch ↔ Store (1:1) Complete; `uq_branches_store_id`" | Constraint **dropped**; `Store.branches` is a list; `ix_branches_store_id` non-unique | Report predates the 1:N work (it is dated earlier); current code is correct |
| 5 | DG report: alembic heads `c20261113mfa`, `d20261115ord` | Code head on the `d` chain is now `d20261116storebranch`; two parallel chains still exist | Expected drift; live DB `alembic_version` unverified |
| 6 | `SOFRA_CURRENT_PHASE_CLOSURE_REPORT.md`: no `TEST_DATABASE_URL`, Docker unavailable, DB tests impossible | `TEST_DATABASE_URL` is declared in `.env.example`; later reports claim full-suite runs against `sofra_test` | Environment has evidently changed since; **cannot confirm today without a DB (prohibited)** |
| 7 | Closure report vs `SOFRA_FULL_SYSTEM_COMPLETION_REPORT.md`: whether the orders migration was applied | Code: migration file exists, `down_revision` chain is sound | The conflict is about DB state only; unresolved and unverifiable here |
| 8 | Branch report: "Store with multiple branches verified" | The verification is a service-level function call, not an HTTP call | Endpoint works; transport unproven (see GAP 3) |
| 9 | Roadmap says Flutter is the client for the customer **and** courier | `mobile/` contains only the chat feature; no courier app | Courier client not started |
| 10 | `README.md` implies a plain Next.js starter | Repo now hosts a FastAPI backend, a Flutter app, and an admin console | README is outdated (documentation-only gap) |

---

## 14. Confirmations for this task

- Read-only discovery. The **only** file created is this report.
- **No** database connection, query, migration or DB-dependent test was executed.
- **No** source, test, config, Docker, dependency, migration or environment file was modified.
- `sofra_dev` not touched; Holdout not opened.
- **No** `git add`, stage, commit, push, reset, checkout or restore.
- No secrets inspected; no environment variable **values** printed or reproduced (only variable names from `.env.example`).
- No bug was fixed, no refactor performed, and the next implementation task was **not** started.

**Stop.** Awaiting explicit instruction to (a) repair `backend/tests/test_store_branch_http_auth.py`, run it against `sofra_test`, and write `SOFRA_BRANCH_CREATION_HTTP_AUTH_REPORT.md`; or (b) attend to a different approved item.
