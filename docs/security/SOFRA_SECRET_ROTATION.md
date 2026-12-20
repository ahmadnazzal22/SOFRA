# SOFRA secrets: inventory, startup validation and rotation

Phase 4 security review companion. It describes where every secret comes from,
what happens when one is missing, and how to replace one without breaking
sessions or losing data. No value appears in this document, and no key was
generated or rotated for any shared environment.

The authoritative, per-variable inventory (issuer, environment, generation
method) is `quality/evidence/PROVIDER_SECRET_INVENTORY.md`. This page adds the
rotation procedure that was missing.

## 1. Where secrets live

| Store | Path | Protection |
| --- | --- | --- |
| Local/dev environment | `.env`, `backend/.env` | `.gitignore` ignores `.env*` (only `.env.example` is tracked) |
| Database passwords | `infrastructure/database/secrets/*.txt` | the folder contains its own `.gitignore` with `*`; verified with `git check-ignore` |
| Deployment | host secret store / orchestrator secret | never in the repository, never in a compose file |
| CI | repository secrets | not read by this project's local scripts |

Rules that the code enforces:

- A missing or partial configuration never prints a value. Startup validation
  reports **variable names** only (`backend/app/core/security_settings.py`).
- The logging formatter redacts any environment value whose name contains
  `SECRET`, `KEY`, `TOKEN`, `PASSWORD` or `PASSWD`, plus `password=`, `token:`
  and `api_key=` patterns (`backend/app/core/logging.py`).
- `GET /ready` never returns the driver error text; it answers
  `{"status":"not_ready","database":"unreachable"}` and logs the cause through
  the redacting formatter (`backend/app/main.py`).
- Provider integrations that need credentials stay disabled unless both the
  feature flag and its credentials are present (`_REQUIRED_WHEN_ENABLED`).

## 2. Startup validation

`validate_security_settings()` always reports what is missing.
`enforce_security_settings()` applies the policy:

| Environment | Behaviour when a required secret is missing |
| --- | --- |
| `SOFRA_ENV=production` (or `prod`) | raises `SecurityConfigurationError`, the process fails to start |
| `SOFRA_SECURITY_STRICT=1` | same, in any environment |
| anything else, `SOFRA_TESTING=1` | logs a warning naming the variable, keeps serving |

Required: `AUTH_JWT_SIGNING_SECRET`, `AUTH_OTP_HMAC_SECRET`, one of
`AUTH_MFA_ENCRYPTION_KEY` / `AUTH_MFA_ENCRYPTION_KEY_FILE`, `DATABASE_URL`,
`TEST_DATABASE_URL`. Conditional: the PayTabs and OTP provider blocks, only when
their flags are enabled.

Evidence: `backend/tests/test_phase4_startup_security.py` (strict mode raises,
development warns, production is strict, the test suite is never blocked, and
the exception text never contains a configured value).

## 3. Rotation procedures

Rotate one secret at a time, verify, then rotate the next. Every procedure below
requires the owner to have access to the target environment; nothing here was
executed.

### 3.1 `AUTH_JWT_SIGNING_SECRET`

Effect: every existing access token becomes invalid immediately (there is a
single signing key, not a key set).

1. Generate a new value: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
2. Set it in the host secret store, not in a file that is committed.
3. Restart the API, confirm `/health` and `/ready` are green.
4. Expect all clients to re-authenticate. Announce a maintenance window if
   forcing sign-out is disruptive.
5. Confirm the old value no longer validates: sign in again and check that a
   token minted before the change is rejected with 401.

### 3.2 `AUTH_OTP_HMAC_SECRET`

Effect: OTP codes issued before the change no longer verify.

1. Rotate during low traffic so few customers are mid-verification.
2. Set the new value and restart the API.
3. Request a fresh OTP and verify it end to end.
4. Confirm the previous secret was removed from the environment (not just
   overwritten in one place).

Constraints: at least 32 bytes and different from `AUTH_JWT_SIGNING_SECRET`;
`auth_settings.py` rejects both violations.

### 3.3 `AUTH_MFA_ENCRYPTION_KEY` / `AUTH_MFA_ENCRYPTION_KEY_FILE`

This key encrypts stored MFA material, so rotation is a data operation, not only
a configuration change.

1. Choose the file source for production (`AUTH_MFA_ENCRYPTION_KEY_FILE`) and
   configure exactly one source; two sources produce a startup warning.
2. Generate a URL-safe base64 value of exactly 32 bytes.
3. Re-encrypt stored MFA secrets with the new key while both keys are available,
   then remove the old key. A key rotation without re-encryption makes existing
   MFA enrolments unreadable.
4. Verify: an account with MFA enabled can still complete an MFA challenge.
5. Never delete the old key until step 3 has been verified and backed up.

Because re-encryption touches data, it is an owner-approved maintenance task; it
was not performed or scripted in this phase.

### 3.4 Database passwords

1. Change the role password via `ALTER ROLE ... PASSWORD` on the database host.
2. Update the matching file in `infrastructure/database/secrets/` (or the host
   secret), then restart the API and the migration job together.
3. Verify `/ready` and one authenticated request.
4. Keep the old password valid until every consumer has been restarted.

### 3.5 Provider credentials (PayTabs, WhatsApp, Twilio, maps, AI)

1. Issue the new credential at the provider.
2. Set it in the secret store while the feature flag stays as it is.
3. Restart, then run one real request through the integration in a test order.
4. Revoke the old credential at the provider.
5. If the provider is not in use, leave its flag disabled; a disabled flag
   ignores the credentials entirely.

### 3.6 Finance webhook secrets (`FINANCE_WEBHOOK_SECRET[_<PROVIDER>]`)

1. Configure the new secret at the provider and in the host secret store in the
   same window; an unconfigured provider fails closed with HTTP 503.
2. Send a signed test webhook and confirm it is accepted and deduplicated.
3. Remove the previous secret.

## 4. Assistant tool and API authority

- The conversational client can read offers and the signed-in customer's
  loyalty balance only through server endpoints scoped to that customer
  (`backend/app/services/assistant_tools.py`,
  `backend/tests/test_phase4_offers_loyalty_tools.py`).
- Prices, discounts and points are computed on the server:
  `OrderCreateRequest` uses `extra="forbid"`, so a client cannot send a total,
  discount or fee; the quote fingerprint covers coupon codes and redeemed
  points, so a quote cannot be reused for a different combination
  (`backend/tests/test_phase4_client_pricing_bypass.py`).
- The client never decides whether a coupon applies. It shows what SOFRA's quote
  returned, including "the code did not apply"
  (`tests/unit/conversation-offers.spec.ts` in the assistant).
- Assistant tool arguments are validated before execution and authorisation is
  checked per tool (`backend/tests/test_order_assistant_tools.py`,
  `backend/tests/test_api_authorization_surface.py`).

## 5. What remains owner-only

- Choosing and provisioning a notification channel for alerts.
- Supplying real provider credentials and the production `DATABASE_URL`.
- Approving any MFA re-encryption or restore against real data.
- Deciding retention length and off-site storage for backups.

None of these can be completed with a local test, and none of them blocked the
work completed in this phase.
