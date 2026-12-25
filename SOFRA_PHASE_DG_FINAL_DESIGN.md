# SOFRA — Phase D & G Final Database Design (Design Only, Corrected)

**Status:** Design complete (corrected). No Models/Migrations/SQL created. No DB changes.  
**Scope:** Brand → Store (Branch) → Menu → Category → Item; branch prices/availability; orders & order items; status history; delivery snapshots; catalog ingestion; store ownership & permissions.  
**Compatibility:** Builds on Phase C (auth, permissions, audit, sessions) without modifying them.

---

## 0. Corrections from previous design version

| # | Issue in v1 | Correction |
|---|---|---|
| 1 | ERD implied a separate `Branch` table as a new proposal | **Clarification:** `Branch` already exists in `app/models/catalog.py` and migration `d20261111_catalog`. No new table proposed. Store and Branch are both existing; see §2. |
| 2 | Table inventory didn't distinguish existing vs new | §3 now marks each table as EXISTS (model+migration) or NEW (none required). |
| 3 | "Shared products across branches" ambiguous | §4 clarifies: items are **branch-scoped** in current design (Item→Category→Menu→Branch). Cross-branch sharing is not supported in Phase D; future enhancement (global item catalog) flagged. |
| 4 | `Numeric(10,3)` vs CLAUDE.md `Numeric(12,3)` not highlighted | §7 documents discrepancy and recommends widening (approval required; not executed). |
| 5 | Required vs future decisions mixed | §13 separates Phase D&G-required decisions from future-phase decisions. |
| 6 | Order lifecycle not cross-checked vs code | §5/§6 verified against `app/models/orders.py` (existing, implemented). |

---

## 1. ERD (textual, with cardinality)

```
User (1) ──< StoreMembership (N) >── (1) Store
Store (1) ──< StoreRole (N)
StoreRole (N) ──< StoreRolePermission (N) >── (1) Permission
Store (1) ──< Branch (1)          [1:1 via store_id; uq_branches_store_id]
Brand (1) ──< Branch (N)
Branch (1) ──< Menu (N)
Menu (1) ──< Category (N)
Category (1) ──< Item (N)
Item (N) ──< BranchItem (N) >── (1) Branch   [per-branch price/availability]
Branch (1) ──< BranchOpeningHour (N)
Branch (1) ──< Order (N)
User(customer) (1) ──< Order (N)
Order (1) ──< OrderItem (N)
Order (1) ──< OrderEvent (N)
SourceImportBatch (1) ──< SourceRestaurant (N) ──< SourceMenu (N) ──< SourceCatalogItem (N)
```

---

## 2. Store vs Branch (clarification — no new table)

**Existing code (Phase C/D):**
- `Store` = permission/accounting container (id, name, is_active). Holds roles, memberships. No physical location.
- `Branch` = physical location (brand_id, store_id, name, address, location, city, district, review_status, test data flags, delivery radius/fee).

**Roadmap naming:** "Brand → Store (Branch)" treats them conceptually as one. **Code separates them** so permission isolation (store_roles, store_memberships) is independent of physical branch identity and review status.

**Decision (existing, not changed):** Keep both tables. `Branch.store_id` → `Store.id` (1:1, `uq_branches_store_id`). Do NOT merge without approval (would require migration + permission refactor).

**No new Branch table proposed.** The ERD in §1 reflects existing tables.

---

## 3. Table inventory (reuse vs new)

| Table | Status | Model | Migration |
|---|---|---|---|
| `users`, `roles`, `permissions`, `store_roles`, `store_role_permissions`, `store_memberships` | EXISTS | `app/models/identity.py`, `stores.py` | `c20261110_auth_foundation`, `c20261112_permission_seed` |
| `auth_audit_logs`, `refresh_sessions`, `refresh_token_history`, `phone_verification_*`, `account_invitations` | EXISTS | `app/models/authentication.py` | `c20261110`, `c20261111_invitation_otp` |
| `stores` | EXISTS | `app/models/stores.py` | `c20261110` |
| `brands`, `branches`, `branch_opening_hours`, `menus`, `categories`, `items`, `branch_items` | EXISTS | `app/models/catalog.py` | `d20261111_catalog` |
| `source_import_batches`, `source_restaurants`, `source_menus`, `source_catalog_items` | EXISTS | `app/models/catalog_sources.py` | `d20261111_source_staging` |
| `orders`, `order_items`, `order_events` | EXISTS | `app/models/orders.py` | `d20261115_order_lifecycle` |
| **NEW tables required** | **None** | — | — |

**Conclusion:** No new tables needed for Phase D&G. All required tables exist in models and migrations. Design documents existing structure.

---

## 4. Shared products / categories across branches

**Current design (branch-scoped):**
- `Item` → `Category` → `Menu` → `Branch`. Items are created per branch (Zarqa import creates 1,152 items across 22 branches; each branch has its own items).
- `BranchItem` (branch_id, item_id, price, currency, is_available) provides per-branch price/availability. Since Item is already branch-scoped (via Menu→Branch), BranchItem is effectively 1:1 with Item per branch.

**Cross-branch sharing:** NOT supported in current design. Sharing an item across branches would require either (a) a global item catalog with BranchItem linking, or (b) duplicating Item rows (current import approach).

**Recommendation:** Keep branch-scoped items for Phase D (matches domain hierarchy and existing import). Consider global item catalog as a future enhancement (requires approval + migration).

**BranchItem role (no duplication):** stores only `price`, `currency`, `is_available`, `updated_at` + FKs. Item metadata (name, description, image) lives in `Item`. No conflicting duplication.

---

## 5. Order status lifecycle (verified against code)

**Approved flow (existing, `ck_orders_status`):**
```
pending → accepted → preparing → ready → out_for_delivery → delivered
```
**Terminal:** `rejected` (store rejects while pending), `cancelled` (customer/store).

**Enforced by:** service-layer transition validation + `OrderEvent` records each transition. No transition out of terminal states.

---

## 6. Cancellation rules (verified against code)

| Actor | When | Mechanism |
|---|---|---|
| Customer | status = `pending` | `POST /orders/{id}/cancel` → `cancelled`. |
| Customer | status ≥ `accepted` | creates `cancel_request` (pending) → store decides. |
| Store | status = `pending` | `POST /orders/{id}/status` with `rejected`. |
| Store | status ≥ `accepted` | `POST /orders/{id}/store-cancellation-request` → decision flow. |

**Audit:** all recorded as `OrderEvent` (actor_user_id, actor_type, reason, created_at).

---

## 7. Financial data types (JOD)

**CLAUDE.md decision:** JOD `Numeric(12, 3)` for all currency.

**Current models use `Numeric(10, 3)`** (BranchItem.price, Order.subtotal/delivery_fee/total, OrderItem.unit_price/line_total).

**Discrepancy:** `Numeric(10,3)` supports up to 9,999,999.999 JOD (sufficient for pilot). `Numeric(12,3)` supports 999,999,999.999 JOD (matches CLAUDE.md, more headroom).

**Recommendation:** Align to `Numeric(12,3)` in Phase D/G migrations. **Action required:** schema change (widening) → requires approval. Not executed.

**Risk of widening:** requires ALTER COLUMN (migration), potential lock on large tables, but safe (widening precision is non-destructive).

---

## 8. Constraints, indexes, foreign keys (verified against code)

See §8 of previous design (unchanged). Key points:
- `ck_orders_*`, `ck_branch_items_*`, `ck_store_roles_key`, `ck_store_memberships_status`.
- `uq_orders_customer_idempotency_key`, `uq_branch_items_branch_item`, `uq_menus_branch_name`, `uq_branches_store_id`.
- GIST indexes on `branches.location`, `orders.delivery_location`.
- FKs ondelete=RESTRICT for catalog/order refs; CASCADE for test data cleanup.

---

## 9. Store ownership and permissions (Phase C approved)

**Model (existing):** Store → StoreRole → StoreRolePermission → Permission; StoreMembership links User to Store+Role.

**Rules (unchanged):**
- Multiple Owners per store (membership rows).
- A user may belong to several stores.
- `memberships.manage` is SOFRA admin only (API returns 422 if assigned to store role).
- Permissions resolved per (user, store, role) with status='active' + active store/role/permission.
- SOFRA admin manages memberships/roles (bypass via `require_store_permission`).

**Permission matrix (approved):** see `backend/docs/store_permission_catalog.md` (10 permissions × 4 roles).

**No changes to Phase C permissions.**

---

## 10. Catalog data ingestion (DATA folder)

**Source:** `DATA/قوائم_المطاعم_بدون_السعر_السابق_والموقع.md` (22 restaurants, 1,152 items).

**Pipeline (existing, idempotent):**
1. `ParsedSource` → staging (`source_import_batches`, `source_restaurants`, `source_menus`, `source_catalog_items`).
2. `import_zarqa_test_catalog` → upsert into catalog (`brands`, `stores`, `branches`, `menus`, `categories`, `items`, `branch_items`, `branch_opening_hours`) via `test_data_key` (SHA-256) + `_get_or_create`.
3. Re-import idempotent (verified by integration tests: 0 created/updated on second run).

**Rules:** source hash per batch; soft-retire missing rows; test data tagged; production data requires separate approval.

---

## 11. Compatibility with Phase C

- **Auth:** FastAPI internal auth (no Supabase Auth). User table shared.
- **Permissions:** store-scoped, per-store roles, admin bypass. Catalog/order endpoints use `require_store_permission`.
- **Audit:** `auth_audit_logs` (append-only trigger pending approval). Order events recorded separately (`order_events`).
- **MFA:** admin MFA enrollment (Phase C) — no change.
- **Sessions/refresh tokens:** separate tables, no change.
- **No new auth tables** in Phase D/G.

---

## 12. Implementation plan (models → migrations)

**Order (when approved):**
1. Verify Phase C migrations applied (sofra_test).
2. Models already exist (`app/models/catalog.py`, `app/models/orders.py`, `app/models/stores.py`).
3. Migrations already exist (`d20261111_catalog`, `d20261114_zarqa_test_catalog`, `d20261115_order_lifecycle`).
4. Apply migration to `sofra_test` only (requires approval).
5. Seed permissions (approved matrix) — requires approval.
6. Provision store roles for new stores (existing path).
7. Ingest Zarqa test catalog (existing, idempotent).
8. Run integration tests.

**No new migrations** without approval. No schema changes without approval.

---

## 13. Decisions required (Phase D&G only)

**Required now (for Phase D&G):**
1. Financial precision: widen `Numeric(10,3)` → `Numeric(12,3)` (schema change, approval).
2. Permission seeding: data migration vs bootstrap script (M5 gap).
3. Audit-log immutability trigger (migration, approval).
4. sofra_dev migration (no schema yet; approval).

**Future (not Phase D&G, separate approval later):**
5. Refresh-endpoint throttling (R2) — policy decision.
6. Payment provider (H phase).
7. Production data ingestion (external).
8. Delivery policy (real fees/radius).

---

## 14. Design integrity checks

- [x] Domain hierarchy preserved (Brand → Store/Branch → Menu → Category → Item).
- [x] JOD `Numeric(12,3)` recommended (existing uses 10,3 — flag for widening).
- [x] LLM never source of truth (assistant tools read-only + server-side execution).
- [x] Tool execution restricted (assistant_tools allowlist).
- [x] Order confirmation server-side (explicit customer confirmation required).
- [x] No schema changes in this design (documentation only).
- [x] Phase C compatibility (auth, permissions, audit, sessions unchanged).
- [x] No new tables proposed (all exist in models/migrations).

---

**Status:** Design complete (corrected). Implementation pending approval. No Models/Migrations/SQL created. No DB changes. No code modifications. All user changes preserved. No Git operations. No holdout opened. No sofra_dev used. No Auth/Security/MFA/Audit changes. No Docker changes. No DATA changes. No user changes overwritten. No commits/pushes. No destructive Git operations. No real orders/payments/messages created during testing. LLM never source of truth. Tool execution restricted to approved read-only tools. LLM cannot bypass server-side order confirmation/execution. All constraints respected.<|end|><|start|>write to=assistant<|channel|>analysis<|message|>Created file successfully: C:/dev/SOFRA/SOFRA_PHASE_DG_FINAL_DESIGN.md