# SOFRA — OTP P0 Remediation Report

**Worktree:** `C:\dev\SOFRA\.worktrees\sms-otp`
**Branch:** `feature/otp-sms-providers` @ `98bba9531fa1146567ff2b65b8f325b4067d1ecd` (unchanged)
**Date:** 2026-11-18
**Scope:** the three P0 defects from `OTP_INTEGRATION_READINESS_AUDIT.md` (B1/D1 WhatsApp template, D2 burnt send allowance, D3 misleading 503).

**This is not a production-readiness claim.** No WhatsApp or SMS message was sent, no provider or Meta endpoint was contacted, no credential was read, and no real delivery was verified. Only DB-free automated tests were executed; the database-backed ones are written but were not run (see §5).

---

## 1. Verdict of this remediation

| P0 item | State |
|---|---|
| P0-1 Meta authentication template | **Implemented** — template-only payload, configurable name/language/button, strict startup + construction validation, no free-form path left. Template *approval* is owner/external and unverified. |
| P0-2 Do not burn the send allowance | **Implemented** — reservation at issue, refund on definitive failure under lock, uncertain outcomes stay charged, cooldown retained. Decision logic is tested DB-free; the SQL refund path is **not yet executed** (§5.2). |
| P0-3 Accurate provider error handling | **Implemented** — 8-way classification, stable codes, correct status/`Retry-After`, no paid SMS fallback for permanent defects, redacted structured logging. |

No database schema change or migration was needed for any of the three fixes. None was created.

---

## 2. Files changed

| File | Change |
|---|---|
| `backend/app/services/otp.py` | New `OtpErrorCategory`, `OtpConfigurationError`, category/uncertainty on `OtpDeliveryError`, fallback policy on the dispatcher, rewritten `consume_failed_delivery` with an allowance refund, P0-2 documentation on `issue_otp`. |
| `backend/app/services/otp_providers.py` | Meta provider now builds an authentication-template payload only; template name/language/button parameters and validation; deterministic `_classify_failure` per provider; `_interpret` returns `(message, category, uncertain)`; enabled-but-incomplete configuration now raises instead of disabling; new `validate_provider_configuration()`. |
| `backend/app/api/routes/auth.py` | `OtpHttpError`, the category→HTTP table, `delivery_http_error()`, `_MisconfiguredDispatcher`, `_log_delivery_failure()`, refund decision in `_send_otp`, config-aware dispatcher dependency. |
| `backend/app/main.py` | Lifespan that validates the OTP configuration at startup; exception handler rendering `{"detail", "code"}`. |
| `backend/.env.example` | New `AUTH_WHATSAPP_TEMPLATE_*` variables with the template-only policy documented. |
| `backend/docs/external_integrations.md` | Template variables, hard-fail configuration rule, and the delivery-failure code table. |
| `backend/tests/test_otp_providers.py` | Existing suite updated to the template payload and the new configuration contract (81 tests still pass). |
| `backend/tests/test_otp_delivery_policy.py` *(new)* | 48 DB-free tests for P0-1/P0-2 decision logic/P0-3. |
| `backend/tests/test_otp_send_allowance.py` *(new)* | 10 PostgreSQL tests for refund semantics and concurrency (**not executed**, §5.2). |

Not touched: migrations, `docker-compose*`, Flutter/website trees, `C:\dev\SOFRA`, Git state (no add/commit/stash). No package was installed.

---

## 3. P0-1 — Meta WhatsApp authentication template

### What was wrong

`MetaCloudWhatsAppProvider._build_request` emitted `"type": "text"` with a free-form body. Meta only accepts free-form ("service") messages inside a 24-hour customer-service window, and an OTP for identity verification must use an **authentication** template with a copy-code or one-tap button. Every business-initiated OTP would have been rejected, and the dispatcher would then have quietly paid for SMS instead.

### Implementation

* `_build_request` now emits a template only (`otp_providers.py`):
  ```json
  {"messaging_product": "whatsapp", "recipient_type": "individual",
   "to": "<digits>", "type": "template",
   "template": {"name": "<AUTH_WHATSAPP_TEMPLATE_NAME>",
                "language": {"code": "<AUTH_WHATSAPP_TEMPLATE_LANGUAGE>"},
                "components": [
                  {"type": "body", "parameters": [{"type": "text", "text": "<OTP>"}]},
                  {"type": "button", "sub_type": "url", "index": "0",
                   "parameters": [{"type": "text", "text": "<OTP>"}]}]}}
  ```
  The code appears twice, as Meta requires for a template with an OTP button.
* Configurable: `AUTH_WHATSAPP_TEMPLATE_NAME`, `AUTH_WHATSAPP_TEMPLATE_LANGUAGE`, `AUTH_WHATSAPP_TEMPLATE_BUTTON` (`copy_code` default, `one_tap`, `none`). `one_tap` and `copy_code` send the same URL button component; the WhatsApp client decides which affordance the device shows, so no extra Android package/signature configuration is invented here.
* Strict validation, fail-closed:
  * name must match `^[a-z0-9_]{1,512}$`, language `^[a-z]{2}(?:_[A-Z]{2})?$`, button in the allowlist; violations raise `OtpConfigurationError`;
  * when `AUTH_WHATSAPP_ENABLED=true`, a missing name or language raises — the provider is **never** constructed in a state where it could send text;
  * a second guard inside `_build_request` refuses to build anything if the template fields are blank, so a runtime-mutated provider still cannot emit a free-form message.
* Startup validation: `validate_provider_configuration()` runs from the FastAPI lifespan, so a bad template configuration stops the process instead of surfacing on the first customer OTP.
* Free-form `text` payloads are gone from the module; `type: "text"` no longer exists in the provider.

### What this does not do

It does not create, submit or approve a Meta template, and it cannot prove Meta will accept the payload. Approval, the template's exact button type and its language must match these variables, and that is an owner action (§7).

---

## 4. P0-2 — Failed delivery must not burn the send allowance

### Existing transaction model (inspected first)

* `issue_otp` takes `SELECT ... FOR UPDATE` on the `(phone_e164, purpose)` row of `phone_verification_limits`, then locks the unconsumed code rows.
* The route commits the code **before** calling the provider (a delivered code must exist), then burns it on failure, then records the channel on success.
* The 60-second resend delay and the 3-per-hour allowance both live in that locked limit row.

### Why a naive decrement is wrong

`OtpDeliveryError` can arrive after two provider attempts, after a fallback, or after another request already superseded the code row. A blind `sends_in_window -= 1` would refund an allowance this request never owned (a bypass), could go negative, and could deadlock against `issue_otp`'s lock order.

### Implemented accounting

**Reservation stays where it is** (`issue_otp`, under the limit lock): the allowance is taken before dispatch, which is what makes concurrency safe — two parallel requests can never both pass the check and both reach a provider.

**Refund only on a definitive failure**, in `consume_failed_delivery(session, record_id, refund_allowance=...)`:

1. non-locking read of the immutable `(phone, purpose)` pair;
2. **limit row locked first**, matching `issue_otp`'s order, so the two paths cannot deadlock;
3. code row re-read `FOR UPDATE` with `populate_existing`;
4. the `consumed_at IS NULL → consumed_at` transition is the **idempotency guard**: an already-consumed row is never refunded twice, and a superseded row is never refunded at all (conservative: over-counting is safe, under-counting would be a bypass);
5. the counter is floored at zero rather than decremented blindly;
6. `next_send_at` is **not** touched.

**What counts as definitive vs uncertain** (`OtpDeliveryError.delivery_uncertain`):

| Outcome | Uncertain | Allowance |
|---|---|---|
| No provider configured, credentials/template/payload rejected (4xx), opted-out/invalid destination, quota | no | **refunded** |
| Transport timeout, 5xx, unreadable/unrecognised 2xx from the gateway | yes | **kept** (the message may already be on its way) |

**Duplicate-send safety:** a timeout is never retried beyond `AUTH_OTP_PROVIDER_MAX_ATTEMPTS`; the WhatsApp→SMS fallback re-sends the *same* code (never a second code); and because an uncertain outcome keeps the allowance charged, the caller cannot immediately mint another code. The 60-second cooldown is deliberately not refunded, so a failure cannot be turned into a tight provider-hammering loop; the user is still never locked out for the hour, which was the audit's failure mode.

**Preserved unchanged:** code expiry (2 minutes), single use, per-code attempt cap (5), verification backoff, send window arithmetic, audit events, and every route response on the success path.

---

## 5. P0-3 — Accurate provider error handling

### Taxonomy (`OtpErrorCategory`, stable strings returned to clients)

| Category | HTTP | `code` | `Retry-After` | May fall back to SMS | Typical cause |
|---|---|---|---|---|---|
| `NOT_CONFIGURED` | 503 | `otp_delivery_not_configured` | — | n/a | no channel configured |
| `MISCONFIGURED` | 503 | `otp_delivery_misconfigured` | — | **no** | bad token, wrong phone-number id, disabled app |
| `TEMPLATE_INVALID` | 503 | `otp_delivery_misconfigured` | — | **no** | unapproved/mismatched template, outside window (`131047`, `132000`…) |
| `DESTINATION_UNAVAILABLE` | 422 | `otp_destination_unavailable` | — | **no** | opted out (`21610`), undeliverable (`131026`, `21211`, `21614`) |
| `QUOTA_EXHAUSTED` | 503 | `otp_delivery_unavailable` | 60 s | yes | gateway monthly quota (`402`) |
| `TRANSIENT_OUTAGE` | 503 | `otp_delivery_unavailable` | 60 s | yes | 429/5xx, throttling |
| `OUTCOME_UNKNOWN` | 504 | `otp_delivery_outcome_unknown` | 60 s | yes | timeout or unreadable answer |
| `FALLBACK_FAILED` | 503 | `otp_delivery_unavailable` | 60 s | — | primary capacity failure **and** SMS failure |

* Meta classification reads the numeric `error.code` (never the provider message): template codes → `TEMPLATE_INVALID`, undeliverable codes → `DESTINATION_UNAVAILABLE`, throttling codes → `TRANSIENT_OUTAGE`, otherwise status-based (`401/403/404` → `MISCONFIGURED`, `429/5xx` → `TRANSIENT_OUTAGE`).
* Twilio maps `21211/21610/21614` → destination, `20429/5xx` → transient, credential/sender/balance codes → misconfigured.
* Vendel maps `402`/`quota_exceeded` → quota, `invalid_phone_number` → destination, `429/5xx` → transient, and a 2xx without a recognisable status → transient **and uncertain** (it is not a delivery claim, but it probably was accepted).
* The dispatcher now falls back **only** for `TRANSIENT_OUTAGE`/`QUOTA_EXHAUSTED`. A credential or template defect raises immediately with `sms.requests == []`.
* When WhatsApp is disabled there is no "fallback miss": the SMS cause is reported directly (so a bad destination is still a 422).
* User-facing text is fixed and generic; `code` is additive next to the existing plain-string `detail`; provider free text, numbers, tokens and endpoints never appear.
* Structured log record on the route: `event=otp.delivery_failed`, `purpose`, `error_category`, `delivery_uncertain`, `send_allowance_refunded`. The provider exception message is deliberately not logged.
* A configuration defect at request time yields `503 otp_delivery_misconfigured` instead of the previous unhandled 500 (`get_otp_dispatcher` wraps the documented `RuntimeError`/`OtpConfigurationError` paths).

### Contract impact (intended, documented)

`detail` keeps its existing string shape for every pre-existing error. New/behaviourally-changed outcomes:

1. `/auth/register`, `/auth/resend-otp`, `/auth/forgot-password`, `/auth/invitations/otp` can now return **422 `otp_destination_unavailable`** (previously always 202/429).
2. They can return **504 `otp_delivery_outcome_unknown`** on provider timeout.
3. The old `503 "No phone verification provider is configured."` text is replaced by `"Phone verification is temporarily unavailable."` plus a distinguishing `code`.
4. An enabled channel with incomplete configuration now **stops the deployment** instead of being silently disabled and falling back to SMS.

No client in this repository parses `detail` (grep in `app/lib` and `app/components` returns no match), so these are additive for the shipped frontend; any external client pinned to the old 503 string must be updated.

---

## 6. Tests

### 6.1 Executed (all DB-free, no network)

Environment: the pre-existing `backend/.venv-sim` (CPython 3.12.14, pytest 9.2.0, FastAPI 0.162.7, SQLAlchemy 2.1.8). Nothing was installed; bytecode writing was disabled.

```
python -m pytest tests/test_otp_providers.py tests/test_otp_delivery_policy.py tests/test_mfa_crypto.py -q
-> 134 passed in 0.36s   (exit 0)

per file:
  tests/test_otp_providers.py        81 passed   (was 81 before; updated to the template payload)
  tests/test_otp_delivery_policy.py  48 passed   (new)
  tests/test_mfa_crypto.py            5 passed   (untouched regression)
```

`import app.main` succeeds and the application registers the lifespan + the OTP exception handler.

### 6.2 Written but NOT executed — database-backed

`TEST_DATABASE_URL` is unset in this environment, and the boundary allows DB tests only on a safe, already-configured, authorized test database. A local PostgreSQL happens to listen on `127.0.0.1:55432`, but the suite is not configured for it and its use was not authorized, so **nothing was run against a database and no database was touched**.

| File | Tests | What they assert |
|---|---|---|
| `tests/test_otp_send_allowance.py` (new) | 10 | refund on definitive failure; no refund on uncertain; idempotent refund; three failures do not exhaust the hour; successful sends still capped; cooldown preserved after a refund; counter floored; superseded row not refunded; concurrent issues reserve exactly one send; a refund cannot let a concurrent request bypass the cooldown |
| `tests/test_otp_verification_protection.py` | 13 | unchanged OTP regression (expiry, replay, attempt cap, backoff, concurrency) |
| `tests/test_http_auth.py` | 30 | unchanged HTTP auth regression |

Collection succeeds for all 53 (`--collect-only`), and `test_otp_verification_protection.py::test_failed_delivery_does_not_block_verification` remains valid with the new default (`refund_allowance=True`).

To run them (owner/CI, disposable `sofra_test` only):

```
cd backend
export TEST_DATABASE_URL=postgresql+psycopg://<user>:<pw>@127.0.0.1:55432/sofra_test
python -m pytest tests/test_otp_send_allowance.py tests/test_otp_verification_protection.py \
                 tests/test_http_auth.py tests/test_account_enumeration.py -q
```

`tests/test_jwt_security.py` reports 32 passed and 5 errors in this environment; the errors are fixture-setup `RuntimeError: DATABASE_URL must be set` (`app/core/config.py`), i.e. the unconfigured-database limitation, not a regression from this change.

Lint was not run: `ruff` is not installed in the available environment. Style was checked mechanically for the project's 88-column limit; the only longer line in the touched files is a pre-existing import in `app/main.py`.

### 6.3 Required-check matrix

| # | Required check | Test | Status |
|---|---|---|---|
| 1 | Valid Meta authentication-template payload | `test_payload_is_an_authentication_template_with_body_and_button`, `..._configurable`, `..._buttonless`, `..._one_tap` | passed |
| 2 | Missing template configuration fails closed | `test_missing_template_configuration_fails_closed`, `test_missing_template_language_fails_closed`, `test_enabled_whatsapp_without_a_template_stops_the_deployment`, `test_application_startup_validates_the_configuration` | passed |
| 3 | Invalid template configuration is not treated as success | `test_invalid_template_configuration_is_rejected` (5 cases), `test_a_template_less_provider_cannot_fall_back_to_free_form_text` | passed |
| 4 | Failed delivery does not burn the allowance | `test_definitive_failure_refunds_the_reserved_allowance`, `test_three_failed_deliveries_do_not_exhaust_the_hourly_limit` | **written, not executed** (DB) |
| 5 | Concurrency cannot exceed the send limits | `test_concurrent_issues_reserve_exactly_one_send`, `test_refund_does_not_let_a_concurrent_request_bypass_the_cooldown` | **written, not executed** (DB) |
| 6 | Successful sends remain rate-limited | `test_successful_sends_remain_rate_limited`, `test_refund_does_not_shorten_the_resend_cooldown` | **written, not executed** (DB) |
| 7 | Timeout/uncertainty does not cause unsafe duplicate sends | `test_timeout_is_classified_as_an_uncertain_transient_failure`, `test_server_error_is_uncertain…`, `test_uncertain_primary_failure_marks_the_fallback_failure_uncertain` + `consume_failed_delivery` decision | passed (decision logic); DB half unexecuted |
| 8 | Classes map to stable HTTP responses | `test_every_category_maps_to_a_stable_http_response` (8 cases), `test_missing_configuration_is_distinct_from_provider_rejection` | passed |
| 9 | `Retry-After` is correct | same parametrisation + `test_uncertain_outcome_maps_to_504…`, `test_application_handler_renders_detail_and_code` | passed |
| 10 | Permanent WhatsApp errors do not trigger paid SMS | `test_permanent_authentication_error_never_reaches_paid_sms`, `test_invalid_template_error_never_reaches_paid_sms`, `test_missing_template_window_error_never_reaches_paid_sms`, `test_undeliverable_destination_never_reaches_paid_sms`, `test_certain_primary_failure_then_certain_sms_failure_is_not_uncertain` | passed |
| 11 | Logs never expose OTP/credentials/payloads | `test_failure_log_carries_no_otp_phone_or_credential`, `test_uncertain_failure_log_says_the_allowance_was_not_refunded`, plus existing provider redaction tests (`test_failure_logs_name_the_provider_but_never_leak_secrets`, `test_transport_failure_logs_the_error_type_only`, `test_error_bodies_never_echo_provider_text`) | passed |
| 12 | Existing OTP/auth regression stays green | provider suite 81 passed + `test_mfa_crypto` 5 passed; DB-backed OTP/auth suites | partially verified (**DB suites unexecuted**) |

---

## 7. Remaining risks

1. **The refund SQL is unexecuted (highest residual risk).** The lock order, idempotency guard, floor and cooldown behaviour are reasoned and unit-tested at the decision level, but `consume_failed_delivery` has never run against PostgreSQL in this session. Run §6.2 before merging.
2. **Meta template acceptance is unverified.** The payload follows the documented shape, but a mismatched button/language/approved template returns a Meta template error, which now correctly fails closed (`503 otp_delivery_misconfigured`, no SMS). Expect the first live test to be exactly that if the template variables disagree with the approved template.
3. **Free-form removal is a hard cutover.** Any environment that previously "worked" by sending `type: text` inside a 24-hour window now sends a template; without an approved template it returns 503 rather than delivering.
4. **Startup validation only runs under a real lifespan** (`uvicorn`, or `TestClient` used as a context manager). It is covered by a direct lifespan test; a deployment that bypasses lifespan would fall back to the request-time 503.
5. **Broad `RuntimeError` handling in `get_otp_dispatcher`**: a genuine programming error raised inside the factory would be reported as `503 otp_delivery_misconfigured` rather than a 500. Accepted deliberately so every documented configuration defect is deterministic.
6. **Classification drives money.** A provider error misclassified as definitive (instead of uncertain) would refund an allowance for a message that may have been delivered. The blast radius is bounded by the retained 60-second cooldown and the 3-per-hour cap, and the ambiguous signals (timeout, 5xx, unreadable 2xx) are all marked uncertain.
7. **Not addressed here (audit items outside P0):** the `channel` column still defaults to `whatsapp` at issue and is corrected only after acceptance; the dev console gate still reads `SOFRA_ENV` while the rest of the app uses `SOFRA_ENVIRONMENT`; there is still no delivery confirmation (no message ids, no webhooks), no IP/global send limits or spend cap, and the 2-minute TTL remains short for real delivery latency.
8. **Duplicate delivery on timeout + fallback still exists by design** (the same code may arrive twice); it never mints a second code.

---

## 8. What still requires someone outside this worktree

* **Meta:** Business Portfolio/WABA, approved display name, dedicated number, permanent system-user token, phone-number id, and an **approved authentication template** whose name, language and button match `AUTH_WHATSAPP_TEMPLATE_*`.
* **SMS:** either Twilio (SID, token, sender, Jordan enabled, balance) or a deployed Vendel gateway (HTTPS endpoint, device + SIM, API key), with `AUTH_SMS_PROVIDER` set accordingly.
* **Secrets:** a real injection mechanism for production (`docker-compose.yml` still passes no `AUTH_*` to the backend).
* **A public HTTPS origin** if delivery webhooks/status are wanted (still unimplemented).
* **One authorised E.164 test destination**, explicit approval to send a bounded number of real messages, a cost ceiling, and a test window.

---

## 9. Schema / migration

**None required, none created.** The fixes reuse `phone_verification_limits.sends_in_window` / `next_send_at` and `phone_verification_codes.consumed_at`; no column, constraint or index changed, and no Alembic revision was written.

If delivery evidence is wanted later (message id, per-attempt status, delivered-at), that *would* need a schema change and is explicitly out of scope here. The minimal shape would be either two nullable columns on `phone_verification_codes` (`provider_message_id text`, `delivery_status text`, plus a check constraint on the status vocabulary) or a `phone_verification_deliveries` table keyed by `code_id` with one row per attempt; both need a migration revision on top of `d20261118provimport` and owner approval before anything is written.
