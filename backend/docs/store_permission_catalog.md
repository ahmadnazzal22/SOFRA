# M5 — Store Permission Catalog

Status: **APPROVED**. The permission keys and role matrix below were approved
by the project owner. The Phase D catalog migration contains an idempotent
seed; it has not been applied to any database.

## 1. Current mechanism (verified in code)

- Permissions live in `permissions(key unique, description, is_active)`.
- Roles are per-store: `store_roles(store_id, key IN owner|manager|order_staff|menu_staff, is_active)` — DB check constraint `ck_store_roles_key`.
- Grants: `store_role_permissions(store_role_id, permission_id)` — per store-role, NOT global.
- Membership: `store_memberships(user, store, store_role)` with composite FK `(store_id, store_role_id)` → a role can only be used inside its own store (DB-enforced).
- `has_store_permission` (app/services/authorization.py:25-44) requires: membership **status = active**, store **is_active**, role **is_active**, permission **is_active**, exact store + user + permission key. Cross-store leakage is impossible through this query.
- `require_store_permission` lets global admins bypass (documented decision: SOFRA administration manages stores).

## 2. Approved permission catalog (keys)

| Key | Description |
|---|---|
| `orders.read` | View store orders |
| `orders.manage` | Create/update store orders |
| `menu.read` | View the store menu |
| `menu.manage` | Create/update/remove menu items |
| `store.profile.read` | View store profile data |
| `store.profile.manage` | Edit store profile data |
| `staff.read` | View store staff (memberships list) |
| `reports.read` | View store reports |
| `store.settings.manage` | Manage store-level settings |
| `memberships.manage` | Manage store memberships/roles — **SOFRA administration only**, never granted to any store role |

Notes:
- The list follows the milestone's minimum set; `memberships.manage` is
  intentionally NOT assignable to store roles (approved decision: only SOFRA
  admin manages memberships/roles; Owner and Manager do not).
- Roles themselves are NOT permissions: role keys stay constrained to
  `owner | manager | order_staff | menu_staff` (DB constraint).

## 3. Approved matrix

| Permission | Owner | Manager | Order Staff | Menu Staff |
|---|:--:|:--:|:--:|:--:|
| orders.read | ✅ | ✅ | ✅ | ❌ |
| orders.manage | ✅ | ✅ | ✅ | ❌ |
| menu.read | ✅ | ✅ | ❌ | ✅ |
| menu.manage | ✅ | ✅ | ❌ | ✅ |
| store.profile.read | ✅ | ✅ | ✅ | ✅ |
| store.profile.manage | ✅ | ✅ | ❌ | ❌ |
| staff.read | ✅ | ✅ | ❌ | ❌ |
| reports.read | ✅ | ✅ | ❌ | ❌ |
| store.settings.manage | ✅ | ❌ | ❌ | ❌ |
| memberships.manage | ❌ | ❌ | ❌ | ❌ |

Rationale:
- Owner: full store scope except membership/role administration (SOFRA-only).
- Manager: operational scope, no store-level settings, no memberships.
- Order Staff / Menu Staff: narrow operational scopes, mutually exclusive.
- Multiple Owners per store are allowed (membership rows, not role rows).
- Suspending a membership never touches the user account (separate tables).

## 4. Gaps found (mechanism-level, verified)

1. The deployment state of the `permissions` table has not been verified.
   The Phase D migration seeds the approved catalog and existing store-role
   grants idempotently; new stores receive roles through the provisioning
   path.
2. Phase D catalog endpoints now use the store-scoped authorization service.
   Order endpoints remain future work; no order operation is exposed yet.
3. `require_store_permission` admin bypass exists by design (SOFRA admin).
4. `list_user_memberships` / admin store endpoints correctly require
   `get_admin_user`; store members cannot reach them.

## 5. Deployment gate

- Do not apply the Phase D migration to a database until the project owner
  has reviewed its impact and explicitly approved the target. Phase C
  migrations remain out of scope.
