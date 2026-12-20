# SOFRA / KORSERA Financial Security Threat Assessment — Phase 5

Status: design-level assessment; controls are mapped to mechanisms that exist in the current tree or will be added by the finance migration. Verification status is tracked in `07-verification-register.md`; no test result is recorded there without executed output.

## 1. Trust boundaries

1. Customer/courier/store actors → FastAPI routes (JWT access token + refresh session).
2. Payment provider → `POST /finance/webhooks/{provider}` (only HMAC signature + timestamp prove identity).
3. Admin/finance operators → same API with elevated role + admin MFA (existing `get_current_user` requires MFA for admins).
4. Background dispatcher/jobs → in-process services using the same DB session guards.
5. Database → authoritative ledger with append-only triggers; DB superusers/table owners remain a residual risk (see §7).

## 2. Threat → control matrix

| Threat | Control | Existing mechanism to reuse | New mechanism |
|---|---|---|---|
| Stolen/expired JWT used for refund or payout | 120-second access-token TTL; refresh session checked on every request; admin MFA enforced | `AuthSettings.access_token_ttl_seconds = 120` (`auth_settings.py:54-57`); `get_current_user` (`deps.py:45-107`) | Finance routes additionally require explicit finance permission + purpose-specific reason |
| Privilege escalation to finance actions | Role/permission checks in services, not only routes | `require_global_role`, `require_store_permission`, admin bypass rules (`authorization.py:16-53`) | New finance permission keys with deterministic UUID5 seeding; separation-of-duties checks (requester ≠ approver, poster ≠ reverser) |
| Unauthorized refund | Refund requires permission, approval policy, amount limit, order/payment ownership check, and audit record | Audit `record_event` (`audit.py:47-66`) | `refund_requests` state machine + `approval_decisions` + per-role limits |
| Webhook replay / forged event | HMAC-SHA256 over raw bytes with constant-time compare; timestamp freshness window; unique `(provider, event_id)`; payload hash | Existing HMAC practices in OTP/auth code | `webhook_events` unique constraint + signature verification in adapter; no state change before verification |
| Duplicate/delayed webhook creates double posting | Idempotent processing keyed by event id; journal entries unique by `(source_event_type, source_event_id, entry_type)`; outbox idempotent by row id | Order idempotency pattern (`uq_orders_customer_idempotency_key`) | `webhook_events` + `idempotency_keys` + journal source-event uniqueness |
| Race conditions / double spending | Single DB transaction per command; row locks on state rows; optimistic version columns; unique constraints as final guard | Orders service transactions and `current_database()` guard (`orders.py:49-54`) | `SELECT FOR UPDATE` on intents/statements/custody; version columns; unique payout per statement |
| Duplicate payout | One active payout per statement (unique index), state machine, dual approval, payout executor distinct from approver | — | `payout_requests` unique active index + approval records |
| Ledger tampering | Append-only DB triggers on journal rows; hash chain; integrity verification run | Append-only audit trigger pattern (`c20261112_audit_append_only.py:39-79`) | `finance_journal_append_only` trigger + `journal_entry_hashes` + `verify_ledger()` |
| Mutable balances replacing entries | No stored balance columns for accounts/couriers; balances derived from lines | — | Balance queries via `SUM(debit)-SUM(credit)`; any cache is rebuildable and never authoritative |
| Sensitive data exposure (PAN, provider secrets) | No PAN/CVV storage; only opaque tokens and last4; audit details reject credential-like keys | `_FORBIDDEN_KEYS` in `audit.py:11-30` | Adapter config read from env/secret store at runtime; sanitized error mapping; no secrets in responses/logs |
| Provider response trusted without verification | Adapters return typed results; amounts compared in minor units; status only accepted from verified webhook or direct provider read | Fail-closed `get_payment_provider()` (`payments.py:34-37`) | Adapter verification + `ProviderErrorCode` normalisation |
| Config/provider secret committed | Runtime env injection; `.env` ignored; Docker secrets not baked | `Dockerfile:8`, `docker-compose.prod.yml:23-26`, `.env.example:4-6` | New `SOFRA_FINANCE_*` variables documented with no real values; fail closed when absent |
| Migration against production/shared DB | Migration allowlist `{sofra_test, sofra_dev}`, `SOFRA_TESTING` hard block, live `current_database()` check, confirmation for dev | `migration_target.py:49-85`, `migrations/env.py:48-104` | Finance migration follows the same guards; never run against any other database |
| Financial records lost | Postgres transactional durability; append-only history; integrity checks | Existing backup/retention practice (documented in `docs/audit_log_retention.md`) | Retention policy for finance tables + export of journal entries; no destructive cleanup function for finance audit |
| Denial of service via expensive reports | Pagination, bounded date ranges, permission-gated report routes | Existing query limits in catalog/orders | Report limits + read-only replicas later; no unbounded scans |

## 3. Required operational controls (not yet implemented)

- Least-privileged DB roles: `sofra_app` (no superuser/createdb/createrole) and a separate finance-audit maintainer, per `docs/audit_log_retention.md:39-56`. The local `sofra` role is currently superuser/owner, which weakens append-only guarantees.
- Webhook secrets must be stored outside the repository, rotated, and scoped per provider/environment.
- Approval thresholds and transaction limits must be configuration, not code constants; changes require finance-admin approval and audit.
- Every provider onboarding (APS/PayTabs, Tap, PayPal) requires written confirmation of Jordan eligibility, JOD settlement, fees and webhook secrets before any adapter is enabled.

## 4. Residual risks

- A DB superuser can bypass triggers and alter ledger rows. Mitigation: least-privileged runtime role, hash-chain verification, external backups.
- Provider webhook authenticity depends on provider-side secret hygiene and signature algorithm strength; unknown providers remain disabled.
- Fraud/AML detection in this phase is deterministic rule-based flagging only; it is not a substitute for a compliance programme.
- The Financial Command Center dashboard is deferred; until it exists, financial operations are API/admin-script driven and must be audited.

## 5. Explicit non-goals for this phase

- No real payment credentials, merchant accounts, or live provider activation.
- No production data access; all verification uses `sofra_test` only.
- No blockchain/distributed ledger; internal append-only Postgres ledger is authoritative.
