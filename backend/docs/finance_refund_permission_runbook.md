# `finance.refund.approve` — Grant, Revoke, and Review Runbook

Date: 2026-11-27  
Scope: permission lifecycle only. Payment execution, refund submission, provider verification, reconciliation, and settlement remain Freebuff-owned; this runbook does not change that logic. No real users or shared databases are modified by this document.

## Permission definition and expected role matrix

- Catalog key: `finance.refund.approve` (`app/services/finance/permissions.py:22-38`).
- Store-role baseline (`app/services/finance/permissions.py:44-68` and `migrations/versions/e20261121_finance_core.py:37-56`):

| Store role | `finance.refund.approve` |
| --- | --- |
| `owner` | Granted |
| `manager` | Not granted |
| `order_staff` | Not granted |
| `menu_staff` | Not granted |
| Customer (no store role) | Denied |
| Global admin | Allowed only through central-admin bypass (`app/services/authorization.py:49-55`) |

A store owner may approve/process a refund **only for their own store** because the route derives the store from the refund’s order (`app/api/routes/finance.py:121-125`, `161-165`, `676-709`). Central operations (`reconcile`, `resolve`, settlement approval, COD approval, income/expense approval, admin audit log) require `get_admin_user` and are not assignable to store roles. `memberships.manage` is explicitly non-assignable (`app/api/routes/admin.py:50-53`).

## Grant

All admin calls below require a central admin bearer token.

1. Read the current roles and permission IDs for the store:

   ```http
   GET /admin/stores/{store_id}/roles
   GET /admin/permissions
   ```

   Confirm the target role is active and record **all** of its current permission keys.

2. Submit the **full desired replacement set**, including `finance.refund.approve`:

   ```http
   PUT /admin/store-roles/{role_id}/permissions
   Content-Type: application/json

   {"permission_ids": ["<id-of-every-kept-permission>", "<id-of-finance.refund.approve>"]}
   ```

   The endpoint replaces the role’s entire grant set (`app/api/routes/admin.py:761-810`); omitting an existing key revokes it. Omit `memberships.manage`; it is rejected with 422.

3. Verify:

   - `GET /admin/stores/{store_id}/roles` shows `finance.refund.approve` on the intended role only.
   - `GET /admin/audit-log?event_type=admin.store_role.permissions_changed` shows one audited change with the role id and permission count.

## Revoke

1. Read the current role grants as above.
2. Call the same `PUT /admin/store-roles/{role_id}/permissions` with the full desired set **without** `finance.refund.approve`.
3. Verify the role no longer lists the key, and confirm the new `admin.store_role.permissions_changed` audit event.
4. Treat any in-flight refund approvals as a manual handoff item; revocation does not rewrite historical decisions.

## Review checklist

Perform before any PayTabs activation and on every permission-change cycle:

1. For every active store, compare `GET /admin/stores/{store_id}/roles` against the matrix above.
2. Confirm no customer account has a store membership carrying this permission.
3. Confirm `reconcile`, `resolve`, settlement/COD/income-expense approval, and audit reading remain central-admin-only.
4. Review `GET /admin/audit-log?event_type=admin.store_role.permissions_changed` for unexpected actors, stores, or permission counts. Audit details are allowlisted and do not contain credentials.
5. Re-run the matrix parity and RBAC/IDOR regressions:

   ```powershell
   .\.venv\Scripts\python.exe -m pytest -q tests/finance/test_rbac_idor_postgres.py -p no:cacheprovider --disable-warnings
   ```

6. Record the reviewer, date, stores checked, and resulting deviations in the operational change record. Do not store secret values in that record.

## Operational safety

- Use only an isolated test environment for grant/revoke rehearsals; never modify real users or a shared database for verification.
- Migration-time grants are additive/idempotent (`ON CONFLICT DO NOTHING`); they do not override a deliberate admin revocation.
- Credential rotation/revocation is separate; see `docs/security/SOFRA_SECRET_ROTATION.md`.
