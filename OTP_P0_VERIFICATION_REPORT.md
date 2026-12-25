# SOFRA — OTP P0 Verification & Remediation Pass

**Worktree:** `C:\dev\SOFRA\.worktrees\sms-otp` @ `98bba95` (no Git mutations)
**Date:** 2026-11-18
**Scope:** focused follow-up to `OTP_P0_REMEDIATION_REPORT.md`. No audit re-run, no P0 redesign.

| Item | Result |
|---|---|
| 1. Execute `tests/test_otp_send_allowance.py` on `sofra_test` | **Executed: 10 passed** (isolation verified first) |
| 2. Review every refund-determining classification | **1 defect found and fixed** (uncertainty lost across retries) |
| 3. Verify Meta template payload against the real contract | **Matches field-for-field** (template approval still external) |
| 4. Document missing OTP deployment wiring | Documented (§5) — compose supplies **no** env at all |
| 5. DB-free regression after changes | **143 passed** |
| DB-backed OTP/auth regression (bonus) | **89 passed** |

No provider was contacted, no message sent, no secret read, no migration created, no package installed.

---

## 1. Database execution on `sofra_test`

### 1.1 Authorization and isolation evidence (all checked before any test ran)

| Check | Evidence |
|---|---|
| Test URL cannot point at `sofra_dev` | `app/core/config.py:26-38` — `get_test_database_url()` refuses any database not prefixed `sofra_test` |
| Second, independent guard at connect | `app/db/session.py:27-45` — `create_test_database_engine()` reads `SELECT current_database()` and refuses anything other than exactly `sofra_test` |
| The only engine the suite uses | `tests/conftest.py` `test_engine` → `create_test_database_engine()`; no other engine is built |
| Connected identity | `current_database = sofra_test`, `current_user = sofra`, PostgreSQL 16.4 (postgis 16-3.4 container) |
| Schema present, no drift on the tables under test | `alembic_version = d20261119confirm`; `phone_verification_codes` / `phone_verification_limits` exist with exactly the modeled columns, defaults and the 9 expected constraints; both tables were **empty** before the run |
| Isolation style | sequential tests use a rolled-back savepoint transaction; the two concurrency tests commit real rows and delete exactly the phones they created (`SendAllowanceEnvironment.cleanup`) |

The database container (`backend-db-1`) was found **stopped** (exit 0), so it was started for the run and **stopped again afterwards** to restore the observed state.

### 1.2 Command and result

```
docker start backend-db-1
export TEST_DATABASE_URL=postgresql+psycopg://sofra:<compose placeholder>@127.0.0.1:55432/sofra_test
python -m pytest tests/test_otp_send_allowance.py -q
```

```
..........                                                               [100%]
10 passed in 0.59s        (exit 0)
```

This closes the largest residual risk from the previous report: the refund SQL now actually runs.

### 1.3 Post-run state

`phone_verification_codes = 0`, `phone_verification_limits = 0`; `docker stop backend-db-1` → `Exited (0)`.
Only `sofra_test` was contacted; `sofra_dev` was never used. No schema/data change was made beyond what the tests themselves create and delete.

---

## 2. Refund-determining classification review

Every path that decides `delivery_uncertain` (which decides `refund_allowance`) was re-read:

| # | Path | Category | Uncertain | Refund | Correct? |
|---|---|---|---|---|---|
| 1 | Provider disabled / nothing configured | `NOT_CONFIGURED` | no | yes | yes — nothing was sent |
| 2 | Malformed destination (`_require_e164`) | `DESTINATION_UNAVAILABLE` | no | yes | yes — rejected before any HTTP request |
| 3 | Transport error / timeout (final attempt) | `TRANSIENT_OUTAGE` | **yes** | no | yes — response lost after possible acceptance |
| 4 | 4xx rejection | `MISCONFIGURED` / `TEMPLATE_INVALID` / `DESTINATION_UNAVAILABLE` | no | yes | yes — provider created no message |
| 5 | 429 throttling | `TRANSIENT_OUTAGE` | no | yes | yes — rejected, not queued |
| 6 | 5xx | `TRANSIENT_OUTAGE` | **yes** | no | yes |
| 7 | Meta 2xx | success | — | counted | yes — HTTP acceptance is Meta's success contract |
| 8 | Twilio 2xx, unreadable body | success | — | counted | yes — 201 Created already created the resource |
| 9 | Twilio 2xx `failed`/`undelivered` | `MISCONFIGURED` / `DESTINATION_UNAVAILABLE` | no | yes | yes — provider states it did not deliver |
| 10 | Vendel 2xx unreadable / missing / unrecognised status | `TRANSIENT_OUTAGE` | **yes** | no | yes — gateway probably accepted |
| 11 | Vendel 2xx `failed` | `MISCONFIGURED` | no | yes | yes |
| 12 | Dispatcher: permanent primary | raised as-is, no fallback | preserved | yes | yes |
| 13 | Dispatcher: transient primary + SMS failure | `FALLBACK_FAILED` | `primary OR sms` | no if either uncertain | yes |
| 14 | Route: `OtpConfigurationError` during send | `MISCONFIGURED` | no | yes | yes |

### 2.1 Defect found and fixed — uncertainty was dropped across retries

`_HttpOtpProvider.send` retries 5xx/429 (Twilio, Vendel) and transport errors. It raised the **last** attempt's uncertainty. So `503 → retry → 400` produced a *definitive* classification and refunded the allowance, although the 503 attempt may already have created the message. Same for `timeout → retry → 400`.

Fix (`backend/app/services/otp_providers.py`, `_HttpOtpProvider.send`): uncertainty is now accumulated across attempts (`uncertain_attempts`), tainted by any transport error, and used for the final raise; only the *category* comes from the last response. A tainted failure therefore reports `504 otp_delivery_outcome_unknown` instead of `503 otp_delivery_misconfigured`, and is not refunded.

Deliberately **not** changed (documented, safe direction): Vendel `503 no_devices` is documented as "nothing sent", but the generic 5xx rule marks it uncertain, so that send is charged without a delivery. This over-charges rather than over-refunds; flipping it would be a one-line override in `VendelSmsProvider` if the owner wants exact accounting for that case.

### 2.2 New tests

`backend/tests/test_otp_delivery_policy.py` (+4, now 52):

* `test_uncertainty_from_an_earlier_retry_is_not_discarded` — `503` then `400` → category destination, **uncertain**, mapped to 504, two requests.
* `test_transport_error_then_client_error_stays_uncertain` — `URLError` then `400` → uncertain.
* `test_single_client_error_without_a_prior_attempt_stays_definitive` — `400` alone stays certain and maps to 503 (the taint rule must not swallow every rejection).
* `test_exhausted_server_error_retries_stay_uncertain` — `500, 500` → uncertain after retries.

---

## 3. Meta authentication-template payload vs. the documented contract

Checked against Meta's *Copy code authentication templates* page (send section). The documented body:

```json
{"messaging_product": "whatsapp", "recipient_type": "individual", "to": "<number>",
 "type": "template",
 "template": {"name": "<TEMPLATE_NAME>", "language": {"code": "<LANGUAGE>"},
  "components": [
    {"type": "body", "parameters": [{"type": "text", "text": "<OTP>"}]},
    {"type": "button", "sub_type": "url", "index": "0",
     "parameters": [{"type": "text", "text": "<OTP>"}]}]}}
```

Field-by-field against `MetaCloudWhatsAppProvider._build_request`:

| Contract element | Implementation | Match |
|---|---|---|
| `type: "template"` (never free-form `text`) | `"type": "template"`; no `text` payload exists in the module | yes |
| `template.name` | `AUTH_WHATSAPP_TEMPLATE_NAME`, validated `^[a-z0-9_]{1,512}$` (doc: max 512, lowercase/underscores) | yes |
| `template.language.code` (object, not string, at send time) | `{"code": AUTH_WHATSAPP_TEMPLATE_LANGUAGE}`, validated `^[a-z]{2}(_[A-Z]{2})?$` | yes |
| Body component with the OTP | `{"type": "body", "parameters": [{"type": "text", "text": code}]}` | yes |
| Button component for an OTP template | `{"type": "button", "sub_type": "url", "index": "0", "parameters": [...]}`, emitted for `copy_code`/`one_tap`, omitted for `none` | yes |
| "This value must appear twice in the payload" | asserted by `test_payload_is_an_authentication_template_with_body_and_button` (`count(code) == 2`) | yes |
| OTP max 15 characters | generated codes are exactly 6 digits | yes |

Not claimed and not verifiable here: template **approval**, the template's actual button type/language, and live acceptance. If the approved template has no button while `AUTH_WHATSAPP_TEMPLATE_BUTTON=copy_code` (or vice versa), Meta answers a template error (`132000`), which is classified `TEMPLATE_INVALID` → `503 otp_delivery_misconfigured`, **no SMS fallback**. That is the intended fail-closed behaviour, not a delivery.

---

## 4. Deployment configuration — exact missing OTP wiring

Evidence:

* `docker-compose.yml` `backend` service has only `build`, `ports`, `volumes`, `command` — **no `environment:` and no `env_file:`** (grep for `environment|env_file|DATABASE_URL|AUTH_` returns nothing). Not one auth or OTP variable reaches the container.
* `backend/Dockerfile` copies only `pyproject.toml`, `uv.lock`, `app/`, `alembic.ini`, `migrations/` — `.env` is **not** in the image, so `app/core/env_loader.py` finds nothing and is a no-op.
* `backend/.env` (names inspected, no values) contains `DATABASE_URL`, `AUTH_JWT_*`, `AUTH_OTP_HMAC_SECRET`, `AUTH_MFA_ENCRYPTION_KEY`, `AUTH_TRUSTED_PROXY_IPS` — **no** `TEST_DATABASE_URL` and **no** provider variables.

So the wiring is missing entirely, not partially: a container built from this compose file cannot boot (no `DATABASE_URL`, no JWT/OTP/MFA secrets), and even a booted container would start with both OTP channels disabled.

Variables the OTP layer reads (15, from `getenv` in `otp_providers.py`) and that must be wired for a WhatsApp-primary setup:

| Group | Variables |
|---|---|
| Channel switches | `AUTH_WHATSAPP_ENABLED`, `AUTH_SMS_ENABLED` |
| WhatsApp credentials | `AUTH_WHATSAPP_API_URL`, `AUTH_WHATSAPP_ACCESS_TOKEN`, `AUTH_WHATSAPP_PHONE_NUMBER_ID` |
| WhatsApp template (new, required when enabled) | `AUTH_WHATSAPP_TEMPLATE_NAME`, `AUTH_WHATSAPP_TEMPLATE_LANGUAGE`, `AUTH_WHATSAPP_TEMPLATE_BUTTON` |
| SMS selection | `AUTH_SMS_PROVIDER` (`vendel` \| `twilio`) |
| Twilio | `AUTH_TWILIO_ACCOUNT_SID`, `AUTH_TWILIO_AUTH_TOKEN`, `AUTH_TWILIO_FROM_NUMBER`, optional `AUTH_SMS_API_URL` |
| Vendel | `AUTH_VENDEL_BASE_URL`, `AUTH_VENDEL_API_KEY`, optional `AUTH_VENDEL_DEVICE_ID` |
| Retry policy (optional, defaults 5 s / 2) | `AUTH_OTP_PROVIDER_TIMEOUT_SECONDS`, `AUTH_OTP_PROVIDER_MAX_ATTEMPTS` |
| Dev-only | `SOFRA_ENV`, `SOFRA_OTP_CONSOLE` |
| Also required for any boot | `DATABASE_URL`, `AUTH_JWT_SIGNING_SECRET`, `AUTH_OTP_HMAC_SECRET`, `AUTH_MFA_ENCRYPTION_KEY` (+ optional `AUTH_JWT_ISSUER`/`_AUDIENCE`, `AUTH_TRUSTED_PROXY_IPS`) |

Required compose change (documented, not applied — no config edits in this pass): add an `environment:`/`env_file:` block to the `backend` service covering the rows above, with secret values supplied from the deployment secret store rather than committed. Because startup validation now fails closed, an enabled channel with any of these missing stops the process at boot instead of silently degrading to SMS.

---

## 5. Tests run

All commands were run in `backend/` with `PYTHONDONTWRITEBYTECODE=1`; no package was installed.

### 5.1 Database-backed (authorized `sofra_test` only)

```
pytest tests/test_otp_send_allowance.py -q
-> 10 passed in 0.59s                                   (exit 0)

pytest tests/test_otp_verification_protection.py tests/test_http_auth.py \
       tests/test_account_enumeration.py tests/test_auth_services.py \
       tests/test_audit_security.py -q
-> 89 passed in 11.34s                                  (exit 0)
```

### 5.2 DB-free regression (after the classification change)

```
pytest tests/test_otp_providers.py tests/test_otp_delivery_policy.py \
       tests/test_mfa_crypto.py tests/test_migration_graph.py -q
-> 143 passed in 0.65s                                  (exit 0)
```

Breakdown: `test_otp_providers.py` 81, `test_otp_delivery_policy.py` **52** (was 48), `test_mfa_crypto.py` 5, `test_migration_graph.py` 5. Style check: no new line exceeds the project's 88-column limit.

### 5.3 Still not verified

* Real Meta/Twilio/Vendel acceptance and delivery (no credentials, no messages sent).
* Template approval and the template's real button/language (owner-side).
* `ruff` lint (`ruff` is not installed in this environment).
* Vendor status callbacks/webhooks (not implemented — no message ids, no delivery confirmation).

---

## 6. Files changed in this pass

| File | Change |
|---|---|
| `backend/app/services/otp_providers.py` | `_HttpOtpProvider.send` now accumulates `delivery_uncertain` across retries (and taints it on transport errors) instead of using the last response only. |
| `backend/tests/test_otp_delivery_policy.py` | +4 retry-uncertainty tests, `_twilio` helper, `TwilioSmsProvider` import. |
| `OTP_P0_VERIFICATION_REPORT.md` | This report. |

Everything else in the worktree is the previous P0 pass, unchanged.

## 7. Remaining external prerequisites (unchanged)

1. Approved Meta **authentication template** whose name/language/button match `AUTH_WHATSAPP_TEMPLATE_*`, plus WABA, verified business, display name, number and permanent token.
2. Twilio (SID/token/sender/Jordan/billing) **or** a deployed Vendel gateway (HTTPS endpoint, device + SIM, API key).
3. A real secret-injection path for the backend service (compose currently supplies nothing).
4. One authorised E.164 test destination, approval for a bounded live send, a cost ceiling and a test window.
5. A public HTTPS origin if delivery webhooks/status are wanted later.
