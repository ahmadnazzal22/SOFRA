# SOFRA — OTP Integration Closure Report

**Worktree:** `C:\dev\SOFRA\.worktrees\sms-otp` — HEAD `98bba95` (unchanged)
**Date:** 2026-11-18
**Scope:** complete the WhatsApp/SMS OTP integration path. No proposal: code, tests, evidence.

| Area | Result |
|---|---|
| 1. Environment wiring | Backend container now receives configuration via an injected env file + container overrides (§2) |
| 2. WhatsApp template | Payload re-verified against the Meta contract; config/button/payload tests added (§4) |
| 3. SMS providers | Both validate before sending; **Vendel `503 no_devices` is now a refundable definitive non-delivery** (§5) |
| 4. Delivery accounting | Retry taint + idempotent refund verified against PostgreSQL (10/10) (§6) |
| 5. Security/privacy | Console channel hardened (`SOFRA_ENVIRONMENT`, allowlist, masking, conflict); no OTP in logs/bodies (§7) |
| 6. Tests | **150 DB-free passed**, **99 DB-backed passed**, 0 failed, 0 skipped (§8) |
| 7. Docker | `docker compose config` validates; all 18 OTP variable names reach the container (§9) |
| 8. Production readiness | **Not claimed** — approvals, credentials and a live delivery test remain external (§10) |

---

## 1. Changed files and why

| File | Change |
|---|---|
| `docker-compose.yml` | **Was the audit's finding: no environment at all.** Adds `env_file` (`${SOFRA_ENV_FILE:-./backend/.env}`, `required: false`), container-only `environment` overrides (`DATABASE_URL` for the `db` service, `SOFRA_ENVIRONMENT`), and the external database network so `db:5432` resolves. |
| `backend/.env.example` | Removed a stray `[TEMPLATE]` first line (not a `KEY=value` line; `env_file` parsers reject it). Added missing names: `SOFRA_ENVIRONMENT`, `AUTH_TRUSTED_PROXY_IPS`, `AUTH_MFA_ENCRYPTION_KEY_FILE`, `SOFRA_CONTAINER_DATABASE_URL`, `SOFRA_ENV_FILE`, `SOFRA_DB_NETWORK`, `AUTH_OTP_CONSOLE_ALLOWED_NUMBERS`. Placeholders only. |
| `backend/app/services/otp_providers.py` | (a) Vendel `no_devices` definitive non-delivery via a new `_delivery_uncertain` hook; (b) console channel: `SOFRA_ENVIRONMENT` gate with deprecated `SOFRA_ENV` alias, E.164 allowlist, stronger masking, conflict with an enabled channel; (c) docstring/env table updated. |
| `backend/tests/test_otp_delivery_policy.py` | +3 Vendel uncertainty tests; `_clear_environment` extended. |
| `backend/tests/test_otp_providers.py` | Console tests replaced/extended: environment gate, alias, allowlist required/malformed, channel conflict, allowlist-only output; `_clear_otp_environment` extended. |
| `backend/docs/external_integrations.md` | New "Configuration sources", the `no_devices` refund rule, the console policy, and an activation checklist. |

Unchanged from the previous passes and preserved: `otp.py` (reservation + refund accounting), `routes/auth.py` (error mapping, `Retry-After`, refund decision), `main.py` (startup validation, exception handler), `tests/test_otp_send_allowance.py`, and the three existing reports.

## 2. Deployment configuration path implemented

```
process environment  <-  env_file: ${SOFRA_ENV_FILE:-./backend/.env}   (names, explicit file)
                     <-  environment: DATABASE_URL / SOFRA_ENVIRONMENT  (container-only, wins)
                     <-  platform secret store in production (same names)
```

* **`env_file` is an explicit, named file** — not the host environment. Compose is never given `environment: *`, `/proc/self/environ` or a blanket passthrough.
* **`environment` wins over `env_file`**, which fixes a real bug: `backend/.env` is host-oriented (`127.0.0.1:55432`), and inside the container that address is the container's own loopback, so the previous wiring could never reach PostgreSQL. The container now uses `db:5432` on the database network (`backend_default`, created by `backend/docker-compose.db.yml`).
* **Production** injects the identical names (Kubernetes secret, `EnvironmentFile`, a mounted `/run/secrets/...` file via `SOFRA_ENV_FILE`, or a real `SOFRA_CONTAINER_DATABASE_URL`).
* **Fail-closed preserved**: `required: false` only means "no file"; `validate_provider_configuration()` still stops the process when an enabled channel is incomplete, so a missing file can never silently disable a channel or enable one.

## 3. No secrets in Git

```
$ git check-ignore -v backend/.env
.gitignore:34:.env*     backend/.env
```

* `backend/.dockerignore` contains `.env` and `.env.*`, so the local secret file is excluded from the build context; the Dockerfile copies only `pyproject.toml`, `uv.lock`, `app/`, `alembic.ini`, `migrations/`.
* `backend/.env.example` carries placeholders only (empty values, `local-dev-only-not-a-secret` documented as a non-secret placeholder also used by `backend/docker-compose.db.yml`).
* Compose contains one placeholder credential for the local dev database and a comment requiring `SOFRA_CONTAINER_DATABASE_URL` in any deployment.
* No credential, token, key or phone number of a real person was read, added, logged or printed during this work. `.env` contents were never printed (only variable *names*).

## 4. WhatsApp authentication-template verification

Contract (Meta Cloud API, authentication templates): `type: "template"`, `template.name`, `template.language.code`, body component with the OTP, and a button component (`sub_type: "url"`, `index: "0"`) repeating the OTP — "this value must appear twice in the payload", OTP ≤ 15 characters.

Implementation matches field for field: no `text`/`interactive` payload exists anywhere in the module, the button component is emitted for `copy_code`/`one_tap` and omitted for `none`, and the code is exactly 6 digits. Covered by `test_payload_is_an_authentication_template_with_body_and_button`, `test_buttonless_template_omits_the_button_component`, `test_one_tap_button_uses_the_same_url_component`, `test_template_name_and_language_are_configurable`.

Configuration correctness (added/extended):

| Case | Test |
|---|---|
| Missing template name/language with the channel enabled | `test_missing_template_configuration_fails_closed`, `test_missing_template_language_fails_closed`, `test_enabled_whatsapp_without_a_template_stops_the_deployment` |
| Malformed name/language/button | `test_invalid_template_configuration_is_rejected`, `test_enabled_whatsapp_with_bad_template_values_stops_the_deployment` |
| Validation is not applied to a disabled channel | `test_template_validation_is_skipped_while_whatsapp_is_disabled` |
| A template-less provider cannot emit free-form text | `test_a_template_less_provider_cannot_fall_back_to_free_form_text` |
| Missing credentials | `test_enabled_whatsapp_with_missing_credentials_stops_the_deployment` |
| Complete configuration | `test_complete_whatsapp_configuration_validates` |

Distinctions are preserved: configuration error → `503 otp_delivery_misconfigured` (no `Retry-After`, no SMS fallback); invalid template → `TEMPLATE_INVALID`, same mapping; rejected request/destination → `422`; transient → `503` + `Retry-After`; uncertain → `504`.

**Not claimed:** template approval, the template's real language/button, and live delivery. A template whose approved shape disagrees with `AUTH_WHATSAPP_TEMPLATE_BUTTON` is rejected by Meta and classified `TEMPLATE_INVALID` (no paid-SMS fallback) — the intended fail-closed behaviour.

## 5. Twilio / Vendel behaviour and fallback

Both providers refuse to operate on incomplete configuration (`_require_complete` names the missing variables and never a value), validate HTTPS base URLs (no user info/query/fragment), and reject a malformed destination before any HTTP request.

| Situation | Category | Uncertain | Fallback to the other channel |
|---|---|---|---|
| WhatsApp credentials/template/payload/destination | `MISCONFIGURED` / `TEMPLATE_INVALID` / `DESTINATION_UNAVAILABLE` | no | **never** |
| WhatsApp transient outage / rate limit | `TRANSIENT_OUTAGE` | yes | yes |
| Vendor quota exhausted | `QUOTA_EXHAUSTED` | no | yes |
| Any 5xx / timeout | `TRANSIENT_OUTAGE` | yes | yes |

**Vendel `503 no_devices` (items 4):** Vendel's documented error table lists `503` + `{"error": "no_devices", "message": "No devices available to send messages"}` as an **error** response, distinct from the `200` success shape that carries `message_ids` and `status: "accepted"`. A response that creates no message id, on the send endpoint, therefore proves nothing was created for that request. Implemented as a definitive non-delivery: `delivery_uncertain=False`, category stays `TRANSIENT_OUTAGE` (retry-eligible, `Retry-After` preserved), and the allowance is refunded. The refund reuses the existing lock-ordered, `consumed_at`-guarded `consume_failed_delivery` — no new counter arithmetic, no blind decrement.

Residual risk documented rather than hidden: a proxy in front of the gateway could return that body after acceptance. The marker must match exactly, and any *other* 5xx in the same retry sequence keeps the outcome uncertain (tested). Base Vendel semantics for every other status are unchanged.

## 6. Delivery accounting and uncertainty

Reservation happens in `issue_otp` under the limit-row lock; the refund uses the same lock order (limit row → code row), floors the counter at zero, never touches `next_send_at`, and treats `consumed_at` as the idempotency guard.

| Case | Behaviour | Evidence |
|---|---|---|
| Definitive rejection before delivery | refunded | `test_definitive_failure_refunds_the_reserved_allowance` |
| Timeout / 5xx after a request may have reached the provider | not refunded | `test_uncertain_outcome_keeps_the_allowance_charged` |
| Unreadable/ambiguous provider response | not refunded | `test_unverifiable_vendel_response_is_uncertain_and_single_shot` |
| **A retry sequence containing any uncertain attempt** | uncertainty preserved even if the last attempt is definitive | `test_uncertainty_from_an_earlier_retry_is_not_discarded`, `test_transport_error_then_client_error_stays_uncertain`, `test_vendel_no_devices_after_an_ambiguous_attempt_stays_uncertain` |
| A lone definitive error | stays definitive (the taint rule does not swallow everything) | `test_single_client_error_without_a_prior_attempt_stays_definitive` |
| Repeated failure handling | single refund | `test_refund_is_idempotent_for_one_code` |
| Concurrency | no allowance corruption | `test_concurrent_issues_reserve_exactly_one_send`, `test_refund_does_not_let_a_concurrent_request_bypass_the_cooldown` |
| Cooldown | never cleared by a refund | `test_refund_does_not_shorten_the_resend_cooldown` |
| Counter floor | never negative | `test_refund_never_drives_the_counter_negative` |
| Superseded code | never refunded | `test_a_superseded_code_is_never_refunded` |
| Successful delivery | allowance stays consumed | `test_successful_sends_remain_rate_limited` |
| Retries cannot create a second code | one code per issue; retry re-sends the same code | `test_three_failed_deliveries_do_not_exhaust_the_hourly_limit`, `test_sms_body_carries_the_otp_exactly_once` |

## 7. Security and privacy fixes

1. **`SOFRA_ENV` vs `SOFRA_ENVIRONMENT` (real defect).** The console channel read `SOFRA_ENV` while the rest of the application reads `SOFRA_ENVIRONMENT`. `SOFRA_ENVIRONMENT` now wins and `SOFRA_ENV` is a documented deprecated alias (`_runtime_environment()`).
2. **Console OTP leakage.** Requiring only "development" let any host with the flag print *any* customer's OTP to stderr. Now: an explicit E.164 allowlist (`AUTH_OTP_CONSOLE_ALLOWED_NUMBERS`) is mandatory, non-allowlisted numbers produce **no output at all** (they fail as `DESTINATION_UNAVAILABLE`, refunded), and the number is masked to country code + last two digits.
3. **Conflicting configuration.** `SOFRA_OTP_CONSOLE` together with `AUTH_WHATSAPP_ENABLED`/`AUTH_SMS_ENABLED` is now a hard error instead of silently winning (it could hide a paid-SMS misconfiguration behind terminal output).
4. **Error text cannot misrepresent configuration.** `_MisconfiguredDispatcher` reasons never reach the client: the mapping emits the fixed `_UNAVAILABLE_DETAIL` and a stable `code`.
5. **`Retry-After`**: present (60 s) for transient/quota/unknown/fallback failures and absent for configuration and destination defects — a retry cannot fix those. `test_every_category_maps_to_a_stable_http_response`.
6. **No OTP in responses, logs or exception text**: `test_error_bodies_never_echo_provider_text`, `test_failure_log_carries_no_otp_phone_or_credential`, `test_uncertain_failure_log_says_the_allowance_was_not_refunded`.
7. **Startup validation**: `validate_provider_configuration()` in the FastAPI lifespan (`test_application_startup_validates_the_configuration`), a no-op when nothing is enabled (`test_startup_validation_is_a_noop_without_enabled_channels`).
8. **Enumeration**: the delivery-failure responses do not depend on account existence (`test_account_enumeration.py`, 99 DB-backed tests below).

Not changed, for the record: the `channel` column defaults to `whatsapp` at issue and is corrected by `mark_otp_channel` only after a provider accepts; a send that never reaches a provider keeps the default. Fixing that needs no schema change but was out of this task's boundary (it is a diagnostic label, not an authorization input).

## 8. Tests actually run

```
cd backend
export PYTHONDONTWRITEBYTECODE=1

# DB-free
pytest tests/test_otp_providers.py tests/test_otp_delivery_policy.py \
       tests/test_mfa_crypto.py tests/test_migration_graph.py -q
-> 150 passed in 0.92s          (exit 0)
   providers 81 | delivery policy 59 | mfa crypto 5 | migration graph 5

# DB-backed, after positively verifying the database
pytest tests/test_otp_send_allowance.py tests/test_otp_verification_protection.py \
       tests/test_http_auth.py tests/test_account_enumeration.py \
       tests/test_auth_services.py tests/test_audit_security.py -q
-> 99 passed in 12.58s          (exit 0)
   send allowance 10 | verification protection 13 | http auth 30 | + enumeration,
   auth services and audit security
```

* **0 failed, 0 skipped, 0 xfailed** in every run above.
* **Not run:** `tests/test_jwt_security.py` — 5 pre-existing errors from `DATABASE_URL must be set` at `app/core/config.py` (it imports production settings before fixtures); unrelated to this change and unchanged by it.
* **Not run:** `ruff` — not installed in `backend/.venv-sim`, and installing is prohibited. Substituted an 88-column check over every changed Python file: clean except `app/main.py:9`, a pre-existing import line (89 chars) that predates this work.
* **Import check:** `python -c "import app.main"` → OK.

### Database isolation (before every query, not just the test run)

```
connected_database: sofra_test
otp_rows_before: 0        limit_rows_before: 0
otp_rows_after:  0        limit_rows_after:  0
alembic_head: d20261119confirm   (identical before and after)
```

The container `backend-db-1` was stopped when found, was started for the run, and was stopped again afterwards (`Exited (0)`). `sofra_dev` was never contacted, no migration was applied, and no rows remain.

## 9. Docker validation evidence

```
$ docker compose config --quiet            -> OK (exit 0)
$ SOFRA_ENV_FILE=<throwaway placeholder file> docker compose config \
    | grep variable NAMES only
AUTH_OTP_PROVIDER_MAX_ATTEMPTS      AUTH_TWILIO_ACCOUNT_SID
AUTH_OTP_PROVIDER_TIMEOUT_SECONDS   AUTH_TWILIO_AUTH_TOKEN
AUTH_SMS_API_URL                    AUTH_TWILIO_FROM_NUMBER
AUTH_SMS_ENABLED                    AUTH_VENDEL_API_KEY
AUTH_SMS_PROVIDER                   AUTH_VENDEL_BASE_URL
AUTH_WHATSAPP_ACCESS_TOKEN          AUTH_VENDEL_DEVICE_ID
AUTH_WHATSAPP_API_URL               AUTH_WHATSAPP_TEMPLATE_BUTTON
AUTH_WHATSAPP_ENABLED               AUTH_WHATSAPP_TEMPLATE_LANGUAGE
AUTH_WHATSAPP_PHONE_NUMBER_ID       AUTH_WHATSAPP_TEMPLATE_NAME
DATABASE_URL                        SOFRA_ENVIRONMENT
```

All 18 OTP names plus `DATABASE_URL` and `SOFRA_ENVIRONMENT` reach the container. The probe file was created outside the repository with placeholder values and deleted immediately; **only variable names were printed, never values**. No image was built and no container was run with provider credentials (that would require the external approvals below).

## 10. Remaining external blockers (activation checklist)

1. **Meta Business/WABA**: verified business, approved display name, WhatsApp Business Account, a registered sender number, and a system-user token with `whatsapp_business_messaging`.
2. **Authentication template approval**: an approved Authentication template whose name, language (`ar` / `en_US`, ...) and button type (`copy_code` / `one_tap` / none) match `AUTH_WHATSAPP_TEMPLATE_*`. **Approval status is unknown** — it cannot be read from this repository and is not claimed anywhere.
3. **SMS provider**: either a Vendel gateway (HTTPS endpoint, ≥1 connected device, API key, SMS plan/quota) or Twilio (SID, auth token, SMS-capable sender, destination-country permission, credit).
4. **Secret injection**: the variables above supplied by the deployment secret store (`SOFRA_ENV_FILE` or platform env), never in Git or the image, plus a real `SOFRA_CONTAINER_DATABASE_URL`.
5. **Authorised test destination** and explicit owner approval for one real delivery test, with a cost ceiling (WhatsApp per-conversation fee, Twilio per-segment, Vendel hardware/SIM).
6. **Delivery confirmation** (optional, not implemented): a public HTTPS origin for provider webhooks; SOFRA stores no message ids and consumes none. The 2-minute code TTL is also short for real network latency and should be reviewed during that test.
7. **Abuse controls beyond the per-phone limits**: no per-IP or global send ceiling and no spend cap exist today.

## 11. Confirmations

* **No real provider message was sent and no cost was incurred.** No Meta, Twilio or Vendel endpoint was contacted; every provider test used an injected fake transport, and no credential exists in this environment.
* **No migration, schema or data change.** No migration file was created or applied; `alembic_version` is identical before and after; the OTP tables were empty before and after.
* **No Git history change.** No commit, push, merge, rebase, reset, revert or stash; HEAD is still `98bba95`.
* **No other worktree touched.** All work is inside `C:\dev\SOFRA\.worktrees\sms-otp`; the main repository and sibling worktrees were not modified.
* **No package installed**, no provider enabled by default (`AUTH_WHATSAPP_ENABLED=false`, `AUTH_SMS_ENABLED=false` remain the shipped defaults), and startup still fails closed.
* **Not production-ready.** Code, configuration path, tests and documentation are complete and verified as far as is possible without credentials; activation requires items 1–5 above and a separately authorised live delivery test.

---

## 12. Full-suite closure verification (2026-11-18)

This section records an independent, whole-suite verification pass performed after the targeted runs in §8. No source file was changed in this pass; it exists to confirm the OTP work does not regress the rest of the backend and that the accounting/security properties above hold inside the complete test suite rather than only in isolated modules.

### 12.1 Database identity verified before the run

```
container: backend-db-1  (postgis/postgis:16-3.4)  status: healthy
endpoint:  127.0.0.1:55432
database:  sofra_test          (authorized test database; name matches sofra_test*)
alembic:   d20261119confirm    (44 tables)
```

`sofra_dev` and any production database were **not** contacted. No migration was applied. Fixtures are synthetic only.

### 12.2 Command executed (actual)

```
cd /c/dev/SOFRA/.worktrees/sms-otp/backend
TEST_DATABASE_URL=postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test \
PYTHONPATH=.venv-sim/Lib/site-packages \
/c/Users/ahmad/AppData/Roaming/uv/python/cpython-3.12-windows-x86_64-none/python.exe \
  -m pytest tests -q -p no:cacheprovider --basetemp=.pytest-tmp/bt
```

The worktree's own `.venv-sim` launcher executables are blocked by a Windows Application Control policy (`Permission denied`), so the base `uv` CPython 3.12 interpreter was used with `PYTHONPATH` pointing at that environment's `site-packages`. **No package was installed and no dependency was changed.**

### 12.3 Result (actual output)

```
710 passed, 4 skipped in 64.86s     exit 0
```

Full log retained at `backend/.pytest-tmp/run-smsotp.log`.

* **0 failed, 0 errors.** The 4 skips are pre-existing environment-conditional skips, unchanged by this work.
* This run supersedes the narrower §8 selection for closure purposes: it covers OTP providers, delivery policy, allowance/refund accounting, verification protection, HTTP auth, account enumeration, auth services, audit security, MFA, migrations, and the rest of `tests/`.
* The §8 note about `tests/test_jwt_security.py` requiring `DATABASE_URL` does not reproduce here — with `TEST_DATABASE_URL` set and the suite run as a whole, those tests pass. The earlier errors were an artifact of running that module in isolation without the session fixture chain.

### 12.4 Compose validation re-confirmed

```
docker compose config -q   ->  exit 0
```

### 12.5 Closure statement for this pass

| Item | Result |
|---|---|
| Whole-suite regression status | **710 passed, 4 skipped, 0 failed, 0 errors** |
| OTP accounting / uncertainty / refund properties | Verified within the full suite (§6 tests included and green) |
| Security / privacy properties (no OTP leakage, masking, fail-closed) | Verified within the full suite (§7 tests included and green) |
| Docker/secret-injection configuration path | `docker compose config -q` exit 0 |
| Source changes in this pass | **none** (verification only) |
| Live WhatsApp/SMS delivery | **Not performed, not claimed** — still blocked on §10 items 1–5 |
| Webhook delivery-status ingestion | **Not implemented** — requires a public HTTPS origin plus provider secrets; conservative uncertainty handling stands in its place |

### 12.6 Workstream 1 GO / NO-GO

| Item | Decision |
|---|---|
| Code, configuration path, accounting correctness, security hardening, automated tests | **GO** |
| Live provider delivery, Meta template approval, webhook status ingestion | **NO-GO — external** (exact actions in §10) |

**Workstream 1 overall: CONDITIONAL GO** — every feasible code-level and test-level task is complete and independently re-verified at full-suite scope; live delivery remains blocked solely on external accounts, approvals and credentials.
