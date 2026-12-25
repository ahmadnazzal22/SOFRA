# KORSERA Phase 9 — Provider Secret & Credential Inventory (B7)

**Generated:** 2026-11-21  
**Repository:** `C:\dev\SOFRA` | **Branch:** `master`  
**Scope:** inventory only. No real secret value was read, printed, generated, committed or used. No provider account, webhook endpoint or shared/dev/prod environment was created or changed.

## Purpose

B7 (`B7-provider-secrets`) is blocked because the production payment providers, their adapters, their credentials and their webhook secrets are unspecified. This document converts that open item into an exact, actionable request. It deliberately contains **no values** — only variable names, sources, loading paths and verification methods.

## 1. Authoritative variable names (from code, not assumed)

| Domain | Variable | Authority in code | Current template state |
|---|---|---|---|
| Database | `DATABASE_URL` | `backend/.env.example:6`, root `.env.example:9` | `CHANGE_ME` placeholder — must be supplied by owner per environment |
| Database (tests) | `TEST_DATABASE_URL` | `backend/app/core/config.py` validation; must target `sofra_test` | `CHANGE_ME` placeholder — Phase 9 tests use random-port disposable clusters instead |
| Auth | `AUTH_JWT_SIGNING_SECRET` | `backend/app/core/auth_settings.py:63` (≥32 bytes) | blank in both templates |
| Auth | `AUTH_OTP_HMAC_SECRET` | `backend/app/core/auth_settings.py:64` (≥32 bytes, must differ from JWT secret) | blank in both templates |
| Auth | `AUTH_MFA_ENCRYPTION_KEY` **or** `AUTH_MFA_ENCRYPTION_KEY_FILE` | `backend/app/core/auth_settings.py:31-43` (exactly one source; key must be independent) | blank / absent |
| Auth (optional) | `AUTH_TRUSTED_PROXY_IPS` | `backend/app/core/auth_settings.py:14-27` | blank — correct unless a trusted proxy terminates TLS |
| OTP delivery | `AUTH_WHATSAPP_ENABLED`, `AUTH_WHATSAPP_API_URL`, `AUTH_WHATSAPP_ACCESS_TOKEN`, `AUTH_WHATSAPP_PHONE_NUMBER_ID` | `backend/app/services/otp_providers.py:14-17,290-295` | disabled by default; credentials blank |
| OTP delivery | `AUTH_SMS_ENABLED`, `AUTH_SMS_API_URL`, `AUTH_TWILIO_ACCOUNT_SID`, `AUTH_TWILIO_AUTH_TOKEN`, `AUTH_TWILIO_FROM_NUMBER` | `backend/app/services/otp_providers.py:20-24,302-307` | disabled by default; credentials blank |
| Finance webhooks | `FINANCE_WEBHOOK_SECRET_<PROVIDER_CODE>` or shared `FINANCE_WEBHOOK_SECRET` | `backend/app/services/finance/webhooks.py:91-97` | absent — webhook without secret fails closed with HTTP 503 |
| Bootstrap admin | `SOFRA_BOOTSTRAP_ADMIN`, `SOFRA_BOOTSTRAP_CONFIRM_DATABASE`, `SOFRA_BOOTSTRAP_ADMIN_PHONE`, `SOFRA_BOOTSTRAP_ADMIN_PASSWORD` | `root .env.example:45-49`; `backend/scripts/bootstrap_admin.py` | placeholders / absent; one-time admin only |

### Template inconsistency — RESOLVED in templates (no runtime change, no values)

The old `backend/.env.example` declared `AUTH_WHATSAPP_API_TOKEN` and `AUTH_SMS_API_TOKEN`, which **no code reads**. The runtime reads `AUTH_WHATSAPP_ACCESS_TOKEN`, `AUTH_WHATSAPP_PHONE_NUMBER_ID`, `AUTH_TWILIO_ACCOUNT_SID`, `AUTH_TWILIO_AUTH_TOKEN` and `AUTH_TWILIO_FROM_NUMBER` (`otp_providers.py:14-24,290-307`). The backend template was corrected to those exact runtime names and the Twilio default URL was restored; the root template already used the runtime names and now also documents `AUTH_MFA_ENCRYPTION_KEY` / `AUTH_MFA_ENCRYPTION_KEY_FILE`. No runtime code, no provider configuration and no secret value was changed. Verification: zero occurrences of the obsolete names remain in either template.

## 2. What is already proven (local, non-production)

- Unknown finance webhook providers fail closed; only the local `test` adapter is registered (`backend/app/services/finance/webhooks.py`, `backend/app/services/finance/service.py:511-560`).
- A webhook request without a configured secret returns HTTP 503 rather than accepting unverified data (`webhooks.py:95-96`).
- Raw-byte HMAC-SHA256, constant-time compare, replay window, event-ID dedupe, provider/intent binding and sequence ordering are implemented and tested (14 RBAC/webhook tests pass).
- Auth settings fail closed when JWT/OTP secrets are missing, shorter than 32 bytes, equal to each other, or when the MFA key is configured twice (`auth_settings.py:62-109`).
- All local test runs use ephemeral random-port PostgreSQL clusters; no shared/dev/prod database was contacted.

## 2.1 Exact hand-off classification — issuer, environment, generation

No value appears in this table. "Locally generated" means the owner/operator generates it with a CSPRNG in the target environment; this task generated none for any shared/dev/prod target.

| Variable(s) | Issuer / source to obtain it | Environment(s) | Generated where | Handling / constraint |
|---|---|---|---|---|
| `DATABASE_URL` | DBA / owner-managed secret manager | `local-test`, `staging`, `production` as designated | Issued by DBA, never generated here | Inject at run time; no shared/prod migration without B6 approval; never log the value |
| `TEST_DATABASE_URL` | Disposable harness (`tests/ephemeral_postgres.py`) | local isolated tests only | Generated per run (random port, `sofra_test`) | Auto-torn down; not a shared secret |
| `AUTH_JWT_SIGNING_SECRET` | Owner/operator CSPRNG (`secrets.token_urlsafe(48)`) | every environment that issues JWTs | Locally generated | ≥32 bytes; must differ from OTP secret; inject only |
| `AUTH_OTP_HMAC_SECRET` | Owner/operator CSPRNG | every environment that issues OTPs | Locally generated | ≥32 bytes; distinct from JWT secret; inject only |
| `AUTH_MFA_ENCRYPTION_KEY` **or** `AUTH_MFA_ENCRYPTION_KEY_FILE` | Owner/operator CSPRNG / mounted secret file | environments with administrative MFA | Locally generated | URL-safe base64 of exactly 32 bytes; exactly one source; rotation requires re-encryption |
| `AUTH_WHATSAPP_ACCESS_TOKEN`, `AUTH_WHATSAPP_PHONE_NUMBER_ID`, `AUTH_WHATSAPP_API_URL` | Meta Cloud API app dashboard | only if the owner selects the WhatsApp OTP channel | Provider-issued | Leave disabled unless flag **and** all credentials are set |
| `AUTH_TWILIO_ACCOUNT_SID`, `AUTH_TWILIO_AUTH_TOKEN`, `AUTH_TWILIO_FROM_NUMBER` | Twilio Console | only if the owner selects the SMS OTP channel | Provider-issued | Leave disabled unless flag **and** all credentials are set |
| `AUTH_TRUSTED_PROXY_IPS` | Infrastructure owner | only where a trusted proxy terminates TLS | Not a secret; configured value | Leave empty otherwise; controls forwarded-header trust |
| `FINANCE_WEBHOOK_SECRET_<PROVIDER_CODE>` (preferred) or `FINANCE_WEBHOOK_SECRET` | Owner CSPRNG, or the payment provider if it mandates a fixed secret | every environment receiving that provider's webhooks | Locally generated or provider-issued (owner decides) | Never committed; missing secret → HTTP 503 fail-closed; per-provider preferred |
| Payment-provider API credentials + adapter module | Provider console + approved adapter implementation | production only after codes/adapters are supplied | Provider-issued | Unknown providers and secretless webhooks are rejected |
| `SOFRA_BOOTSTRAP_ADMIN_*` | Owner decision; one-time bootstrap only | one named target database, confirmed in writing | Password generated locally if approved | Script never run in this task; target DB name must be confirmed first |
| `SOFRA_OTP_CONSOLE=true`, `SOFRA_ENV=development` | Local orchestrators only | local isolated runs only | Not a secret | Must **not** be used for a live B3/B5 run |
| `AUTH_WHATSAPP_API_TOKEN`, `AUTH_SMS_API_TOKEN` | **None — obsolete names** | none | N/A | Removed from `backend/.env.example`; no runtime code reads them; ignore any stale deployment copy |

## 3. Exact inputs needed from the owner (no values requested here)

1. **Environment target** for each secret: `local-test`, `staging` or `production`. This inventory does not assume one.
2. **Payment provider codes** that must be supported in production, and the adapter implementation for each. Unregistered providers remain rejected.
3. **Webhook secret source** per provider: `FINANCE_WEBHOOK_SECRET_<PROVIDER_CODE>` (preferred, per-provider) or a shared `FINANCE_WEBHOOK_SECRET`, supplied through the approved secret manager / environment injection — never committed.
4. **OTP delivery decision**: WhatsApp (`AUTH_WHATSAPP_*`), SMS/Twilio (`AUTH_SMS_*` / `AUTH_TWILIO_*`), or console-only for local development (`SOFRA_ENV=development` + `SOFRA_OTP_CONSOLE=true`, local isolated runs only).
5. **Auth secret material**: independently generated JWT signing secret, OTP HMAC secret and MFA encryption key (or a mounted key file), each ≥32 bytes and distinct, supplied out of band.
6. **Database credentials** for each authorized environment, with confirmations that no migration is to be applied to shared/prod during this phase.
7. **Bootstrap admin** decision: whether a one-time admin is required, and confirmation of the single target database name before the script is ever run.

## 4. Verification method once values are supplied (does not print secrets)

For each environment, the owner/operator should inject values into the process environment from the approved secret manager and run presence/length/uniqueness checks without echoing values, for example:

```powershell
# Presence/validity only — values are never printed.
python -c "import os,sys; names=['AUTH_JWT_SIGNING_SECRET','AUTH_OTP_HMAC_SECRET']; v=[os.getenv(n,'') for n in names]; print({n:(bool(x),len(x)) for n,x in zip(names,v)}); sys.exit(0 if all(len(x)>=32 for x in v) and len(set(v))==len(v) else 1)"
```

Webhook readiness is proven by sending a signed test event through the existing adapter test path with the injected secret; the response and audit redaction are recorded. No real customer or provider traffic is used.

## 5. Status

**B7 remains BLOCKED** because no owner-supplied value, provider code/adapter, webhook secret source or environment designation has been provided. The template/name mismatch is **resolved locally** (§1) and the exact issuer/environment/generation split is in §2.1, which reduces the remaining hand-off to a single decision batch. This inventory does not create, guess or verify any credential, and it does not change any provider, webhook or infrastructure configuration.
