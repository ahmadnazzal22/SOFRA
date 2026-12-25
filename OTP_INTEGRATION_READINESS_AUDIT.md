# SOFRA WhatsApp & SMS OTP — Production Readiness Audit

**Worktree:** `C:\dev\SOFRA\.worktrees\sms-otp`
**Branch:** `feature/otp-sms-providers` @ `98bba9531fa1146567ff2b65b8f325b4067d1ecd`
**Date:** 2026-11-18
**Mode:** read-only audit. No source, test, config, doc, migration, database, Docker or Git state was changed; no provider was contacted and no message was sent. The only file written is this report.

---

## 0. Verdict

**NOT PRODUCTION-READY.**

The OTP *state machine* (issue, expire, single-use, replay, attempt caps, backoff, rate limits) is implemented and is the strongest part of this integration. The *delivery layer* is well-structured, credential-gated, default-off, and free of the usual secret-leak bugs — but it cannot legally or functionally deliver an OTP over its own primary channel as written, and the failure paths actively harm users and operators.

Three findings alone block a live send:

| # | Finding | Evidence |
|---|---|---|
| B1 | WhatsApp payload is a free-form `text` message. Meta requires an **approved authentication template** for OTP and rejects business-initiated free-form messages outside a 24-hour customer-service window (error `131047`). | `backend/app/services/otp_providers.py:296-312` |
| B2 | A delivery failure consumes the user's send allowance (60 s window and 1 of 3 hourly sends) while burning the code, so a provider outage locks the user out for an hour with no code. | `backend/app/services/otp.py:146-181`, `backend/app/api/routes/auth.py:96-104` |
| B3 | Every provider rejection — expired token, unapproved template, invalid recipient, exhausted quota, 4xx — is reported as `503 "No phone verification provider is configured."` | `backend/app/api/routes/auth.py:99-104` |

B1 means the primary channel will fail in production; B2 + B3 mean the fallback then costs money, fails opaquely, and degrades the user's ability to retry. In that state the system is "working" only in the sense that it returns HTTP responses.

Readiness by area:

| Area | State |
|---|---|
| OTP generation, storage, expiry | Ready (HMAC at rest, 2-minute TTL, no plaintext) |
| Verification / replay / attempt controls | Ready in code; DB-backed tests collected but not executed in this audit (see §7) |
| Send-side rate limits | Implemented per phone+purpose; **no IP, global or cost limits** |
| WhatsApp primary | **Not deliverable** (free-form text, no template support) |
| SMS fallback (Twilio, Vendel) | Structurally ready; contracts unvalidated against live APIs; no credentials |
| Delivery confirmation | **Absent** (no message ids, no webhooks, no status polling) |
| Error semantics / observability | **Weak** (single generic 503, one warning log line, static `/health`) |
| Config validation | Deferred to first request instead of startup |
| Documentation | Good and largely accurate (`backend/docs/external_integrations.md:16-110`) |
| Live verification | **None** — no credentials, no approved destination |

---

## 1. Implemented and verified

"Verified" here means either (a) I executed the covering test in this audit, or (b) I read the implementation and confirmed the invariant directly in code. It never means a real message was delivered.

### 1.1 OTP generation and storage

* Six-digit code from `secrets.randbelow(1_000_000)`, zero-padded to exactly 6 characters — `backend/app/services/otp.py:169-170`.
* Only an HMAC-SHA256 of `phone:purpose:code` is stored, keyed by `AUTH_OTP_HMAC_SECRET` — `backend/app/services/otp.py:110-112`, `:172-174`. No plaintext OTP exists at rest; `phone_verification_codes.code_hmac` is the only secret-derived column (`backend/app/models/authentication.py:150-160`).
* Constant-time comparison via `hmac.compare_digest` — `backend/app/services/otp.py:203-209`.
* TTL is exactly 2 minutes and is enforced twice: in code (`otp.py:175`, `:206`) and by a DB check constraint (`expires_at <= created_at + INTERVAL '2 minutes'`, `backend/app/models/authentication.py:135-139`).
* Purpose allowlist is enforced in the service and by DB check constraints: `registration`, `password_reset`, `phone_change`, `invitation_acceptance` (`otp.py:127-135`, `models/authentication.py:117-121`).

### 1.2 Replay and attempt controls

* New issuance consumes all prior unconsumed codes for the same `(phone, purpose)` under `FOR UPDATE` — `otp.py:156-166`. A partial unique index `uq_phone_verification_codes_unconsumed` enforces at most one live code per pair (`models/authentication.py:144-150`).
* Successful verification sets `consumed_at`; a second attempt with the same code fails — `otp.py:236-240`; covered by `tests/test_otp_verification_protection.py:175-199` ("reused OTP is rejected").
* Hard cap of 5 wrong guesses per issued code, after which the code is burned — `otp.py:39`, `:222-231`; test `tests/test_otp_verification_protection.py:358-406`.
* Exponential verification backoff `2^n` seconds capped at 3600, stored in `phone_verification_limits.blocked_until` — `otp.py:232-235`; test `tests/test_otp_verification_protection.py:201-247`.
* Backoff is deliberately isolated from sends so a failed guess cannot block a fresh code — documented at `otp.py:138-145`; test `tests/test_otp_verification_protection.py:78-115`.
* Send-side limits: 60-second resend delay and 3 sends per rolling hour — `otp.py:146-154`, `:178`; DB constraint `sends_in_window BETWEEN 0 AND 3` (`models/authentication.py:191-193`).
* Limit rows are created race-safely (`ON CONFLICT DO NOTHING`) and re-read with `populate_existing=True` to defeat identity-map staleness — `otp.py:95-108`.
* Cross-transaction concurrency (two connections, real commits) is covered for single-use verification, single-winner sends and consistent backoff growth — `tests/test_otp_verification_protection.py:447-621`.

### 1.3 Channel selection and fallback logic

* `OtpDispatcher` tries WhatsApp first, then SMS, and returns the channel actually used — `otp.py:67-83`. A WhatsApp success suppresses SMS (`tests/test_otp_providers.py:208-216`).
* Fallback reuses the **same** code; no second code is ever generated — `tests/test_otp_providers.py:243-254`.
* With both providers disabled the dispatcher raises `OtpDeliveryError` (`otp.py:81-83`; test `tests/test_otp_providers.py:174-178`), which the route converts to 503.

### 1.4 Provider layer

Executed in this audit:

```
cd backend
.venv-sim/Scripts/python.exe -m pytest tests/test_otp_providers.py -q -p no:cacheprovider
-> 81 passed in 0.12s   (exit 0)
```

Environment: `backend/.venv-sim` (CPython 3.12.14, pytest 9.2.0, FastAPI 0.162.7, SQLAlchemy 2.1.8). This suite is DB-free and contacts nothing: every transport is an injected fake (`tests/test_otp_providers.py:24-40`). What that 81-test run actually proves:

* Request shapes: WhatsApp `POST {api_url}/{phone_number_id}/messages` with bearer auth and `to` without `+` (`otp_providers.py:288-312`; test `:107-118`); Twilio `POST {api_url}/Accounts/{sid}/Messages.json` with Basic auth and form encoding (`otp_providers.py:414-437`; test `:273-286`); Vendel `POST {base_url}/api/sms/send` with `X-API-Key` and JSON (`otp_providers.py:538-551`; tests `:408-440`).
* Retry policy: transport errors and timeouts retried up to `AUTH_OTP_PROVIDER_MAX_ATTEMPTS`; WhatsApp and Vendel/Twilio 429/5xx retried only where configured; other 4xx never retried (`otp_providers.py:155-258`, `_retry_statuses` at `:162`, `:320`, `:458`; tests `:154-167`, `:365-406`, `:507-524`).
* Redaction: no OTP, phone number, token or account SID in exception text or log records (`otp_providers.py:213-219`, `:236-242`, `:405-412`; tests `:582-651`).
* Configuration factory: absent flags/credentials yield `DisabledOtpProvider`; incomplete configuration logs missing *variable names* only (`otp_providers.py:607-614`, `:617-675`; tests `:653-717`).
* `AUTH_SMS_PROVIDER` typo or `AUTH_OTP_PROVIDER_*` out-of-range values raise instead of silently not delivering (`otp_providers.py:636-641`, `:577-599`; tests `:662-684`, `:754-772`).
* URL hardening: HTTPS only, no userinfo, no query, no fragment (`otp_providers.py:571-584`; tests `:199-206`, `:542-545`).

### 1.5 Route wiring and the existing customer contract

* `_send_otp` (`backend/app/api/routes/auth.py:88-107`) is used by `/auth/register` (`:126`), `/auth/resend-otp` (`:183`), `/auth/forgot-password` (`:462`), `/auth/invitations/otp` (`:500`) — no OTP endpoint bypasses the dispatcher.
* Commit ordering is deliberate: the code is committed **before** the provider call (so a delivered code is always persisted), and a failed delivery burns it via `consume_failed_delivery` (`otp.py:243-256`).
* The public contract is unchanged by this workstream: `/auth/register`, `/auth/resend-otp`, `/auth/forgot-password` and `/auth/invitations/otp` still return the generic 202 bodies, and `/auth/verify-phone` still returns `UserResponse` (`routes/auth.py:110-176`; response models in `app/schemas/auth.py:73-82`). No OTP or channel field is added to any response — asserted at `tests/test_http_auth.py:297-316` (`"code" not in body and "otp" not in body`).
* Account enumeration is intentionally flattened: unknown, duplicate-active and ineligible phones all get the same 202 (`app/services/auth.py:94-124`; `tests/test_http_auth.py:316-330`, `:487-499`).
* `phone_change` has no public flow and cannot be requested — `app/services/auth.py:112-114` raises for any purpose outside `registration`/`password_reset`; pinned by `tests/test_auth_edge_cases.py:228-250`.
* E.164 normalisation at the boundary (`app/services/phone.py:11-24`) plus a second validation immediately before any HTTP request (`otp_providers.py:145-152`).
* Default posture is off: no `AUTH_WHATSAPP_*`, `AUTH_TWILIO_*`, `AUTH_VENDEL_*` or `AUTH_SMS_*` key is present in `backend/.env` (I listed variable **names** only: `AUTH_JWT_*`, `AUTH_MFA_ENCRYPTION_KEY`, `AUTH_OTP_HMAC_SECRET`, `AUTH_TRUSTED_PROXY_IPS`, `DATABASE_URL`). No credential values were read or printed.

---

## 2. Implemented but not verified

| # | Item | Why unverified | What would verify it |
|---|---|---|---|
| V1 | Any real HTTP delivery (WhatsApp, Twilio, Vendel) | No credentials configured; the audit was forbidden from calling providers | One approved message per channel to one approved destination (§8) |
| V2 | WhatsApp request acceptance by Meta | No live call; and B1 predicts rejection outside a 24 h window regardless | Approved authentication template + live send |
| V3 | Twilio/Vendel response contracts (status strings, error codes) | The transport fixtures are hand-written from documentation, not recorded from the providers (`tests/test_otp_providers.py:24-40`) | Record one real response per provider, assert against it |
| V4 | End-to-end identity flow over HTTP with a real database | `tests/test_http_auth.py` (30 tests) plus the OTP protection suite (13), auth services and enumeration (69 collected total) were **collected but not executed** — they require `TEST_DATABASE_URL` and write rows, which this read-only audit must not do (`app/core/config.py:28-38`) | Run the suite against a disposable `sofra_test` database |
| V5 | The WS_F claim "full backend suite 634 passed, 4 skipped" (`docs/phase-closure/SOFRA_WS_F_OTP_PROVIDERS.md:33`) | Not reproducible here: the suite needs a database; also no venv is checked in and `ruff` is absent from `.venv-sim` (lint therefore also unverified) | CI run with a provisioned test database |
| V6 | 2-minute TTL vs real delivery latency | No measured delivery times | Instrument send→verify latency during the live test |
| V7 | Fallback behaviour during a real provider outage | Only simulated with fake transports | Staged outage test (disable WhatsApp) |
| V8 | Migration `c20261111invotp` applied to a fresh database | No DB access permitted | `alembic upgrade head` on an empty database + `tests/test_migration_graph.py` |
| V9 | Console dev provider behaviour in a real dev run | Only unit-tested with monkeypatched env (`tests/test_otp_providers.py:773-795`) | Manual dev-machine run |
| V10 | Behaviour under concurrent HTTP requests (not just concurrent sessions) | Concurrency tests use threads on separate DB connections, not ASGI concurrency (`tests/test_otp_verification_protection.py:447-495`) | Load test of `/auth/register` + `/auth/verify-phone` |

---

## 3. Missing implementation

### M1 — WhatsApp authentication templates (blocking)

`MetaCloudWhatsAppProvider._build_request` sends a service-style free-form message:

```python
"type": "text",
"text": {"body": f"Your SOFRA verification code is {code}."},
```
`backend/app/services/otp_providers.py:296-312`

Meta's rules, which the code does not accommodate:

* Free-form ("service") messages are only accepted inside a 24-hour customer-service window opened by the *user* messaging the business; outside it only pre-approved templates may be sent, and a free-form send fails (error `131047`).
* An OTP for identity verification must use an **authentication-category template**, with fixed preset copy, an optional security disclaimer, an optional expiry warning, and a copy-code / one-tap / zero-tap button. Marketing and utility templates may not carry passcodes.

Sources: <https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages>, <https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/authentication-templates/authentication-templates>, <https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-categorization>.

The word "template" appears nowhere in `backend/app`, `backend/tests` or `backend/docs` (grep: no matches). The WS_F checklist asks the owner for "an approved OTP template" (`docs/phase-closure/SOFRA_WS_F_OTP_PROVIDERS.md:73`) but there is no code path that could use one, no template-name/language/button configuration variables, and no test. A new customer who has never messaged SOFRA will therefore receive nothing over WhatsApp, and every OTP will silently roll onto paid SMS.

### M2 — No delivery evidence or correlation

* The provider response body is parsed only for accept/reject classification (`otp_providers.py:221-258`); the Meta `messages[0].id` (`wamid...`), Twilio `sid`/`status`, and Vendel message id are all discarded.
* `phone_verification_codes` has no `provider_message_id`, `delivery_status`, `delivered_at` or `failure_reason` column (`models/authentication.py:110-163`), and no attempt/outcome table exists.
* Consequence: no support trail ("the code never arrived"), no way to reconcile provider billing with sends, no dedupe, no way to detect "accepted but never delivered".

### M3 — No webhooks or status polling

`grep -rni "webhook|status_callback|delivery_status" backend/app` returns only docstrings saying it is absent (`otp_providers.py:38-41`, `:449-453`). There is no inbound route, no signature verification (`X-Hub-Signature-256` for Meta, `X-Twilio-Signature`, Vendel HMAC), and no reconciler. `backend/docs/external_integrations.md:52-56` states this honestly, and the WS_F live-test step 2 asks the tester to "confirm delivery status via the provider … if supported" (`docs/phase-closure/SOFRA_WS_F_OTP_PROVIDERS.md:69`), which no code supports.

### M4 — No IP, global or cost limits on OTP sends

The only limits are `(phone_e164, purpose)` counters (`otp.py:95-154`). `/auth/register`, `/auth/resend-otp`, `/auth/forgot-password` and `/auth/invitations/otp` do **not** take `get_client_ip` (signatures at `routes/auth.py:126-133`, `:183-190`, `:462-469`, `:500-507`), unlike `/auth/login` (`:207-216`) and `/auth/refresh`. There is no per-IP budget, no per-destination-country budget, no per-provider daily cap, no CAPTCHA/bot signal, and no spend ceiling.

### M5 — No retention or purge

`phone_verification_codes` and `phone_verification_limits` are written forever and never deleted. Grep shows no purge script, task, or maintenance function referencing either table outside the services that read/write them. Historical phone numbers and issuance metadata accumulate indefinitely; limit rows persist per phone number ever used (also a cheap storage-growth vector, see D4).

### M6 — No operational surface

* `/health` is a static `{"status": "ok"}` (`backend/app/main.py:46-48`) — it does not report whether any OTP channel is configured, so a deployment whose provider variables are missing looks healthy while every OTP returns 503.
* No metrics or counters for sends, failures, fallback rate or per-channel success.
* No startup validation (see D7).

### M7 — No `Retry-After` on OTP rate limits

Every OTP 429 is a bare `{"detail": "Please try again later."}` (`routes/auth.py:177`, `:195`, `:474`, `:496`, `:517`, `:542`) while login and refresh do return `Retry-After` (`:224-233`, `:407`). Clients (and the Next.js app) cannot tell whether to wait 20 seconds or an hour — relevant because the hourly cap is 3600 s.

### M8 — No SMS opt-out / inbound handling

No inbound webhook means no STOP/opt-out processing, no delivery-receipt handling, and no reply path. Required for some destination countries and for Twilio compliance on long-code senders.

### M9 — No expiry information in the message

The template body would have to state the 2-minute validity; the current free-form text does not ("Your SOFRA verification code is {code}."), so a user has no idea the code dies in 120 seconds (see D8).

### M10 — `phone_change` flow absent

Accepted (there is no public flow and requesting it is rejected): `tests/test_auth_edge_cases.py:228-250`. Not a defect for this audit, but the purpose exists in the schema and cannot be exercised.

---

## 4. Blocked by external provider credentials or account requirements

Nothing in this section can be completed from the repository.

### 4.1 Meta / WhatsApp Cloud API (primary)

| Requirement | Detail |
|---|---|
| Business Portfolio + WhatsApp Business Account | Verified business, accepted WhatsApp Business terms |
| Display name | Submitted and approved for the sender number |
| Dedicated phone number | Not currently registered on WhatsApp; linked to the WABA; yields `AUTH_WHATSAPP_PHONE_NUMBER_ID` |
| Permanent credential | System-user token with `whatsapp_business_messaging`, stored in a secret store → `AUTH_WHATSAPP_ACCESS_TOKEN` |
| **Authentication template** | Created in Template Library, category `authentication`, with a copy-code (or one-tap) button; name + language are needed for M1's code path; must pass Meta review |
| Opt-in | Recorded consent from each recipient to receive WhatsApp messages from SOFRA |
| Messaging limits | Confirm the portfolio's tier (new portfolios start low) |
| Test recipient | One authorised E.164 number, added as a test recipient if a test number is used |

### 4.2 Twilio (SMS fallback option A)

| Requirement | Detail |
|---|---|
| Account | SID + auth token → `AUTH_TWILIO_ACCOUNT_SID`, `AUTH_TWILIO_AUTH_TOKEN` |
| Sender | An E.164 long code or a Messaging Service SID → `AUTH_TWILIO_FROM_NUMBER`; sender registration if required for Jordan |
| Destination permission | Jordan (`+962`) enabled on the account; trial accounts may only message verified numbers |
| Billing | Positive balance and an accepted per-message price for `+962` |
| Compliance | Opt-out handling expectations for the chosen sender type |

### 4.3 Vendel (SMS fallback option B, self-hosted)

| Requirement | Detail |
|---|---|
| Gateway deployment | HTTPS endpoint reachable from the backend → `AUTH_VENDEL_BASE_URL` |
| Device | Android phone or USB modem with an active JO SIM; device id → `AUTH_VENDEL_DEVICE_ID` (optional) |
| API key | Integration key `vk_...` → `AUTH_VENDEL_API_KEY` |
| Availability | Its own uptime/on-call expectation, since SOFRA would own the gateway |

### 4.4 Cross-cutting

* **A public HTTPS origin** for delivery webhooks (M3). Today no origin is fixed, so no callback can be registered with Meta/Twilio/Vendel.
* **Secret injection mechanism.** `docker-compose.yml:1-10` passes no `environment` and no `env_file` to the backend service; `backend/.env` contains only DB/JWT/MFA values. How production supplies `AUTH_*` provider secrets is undefined in the repository.
* **An approved test destination** and explicit approval to send 1–3 real messages (cost + consent).
* **A cost ceiling** for SMS fallback, since fallback is automatic and unbounded (D5).

---

## 5. Security and correctness defects

Severity is judged by production impact, not by exploitability alone.

### D1 — WhatsApp free-form text instead of an authentication template (High, functional)

`otp_providers.py:296-312`. Business-initiated OTP outside a 24 h window is rejected by Meta (`131047` / template-required), and OTP content is only permitted in an `authentication` template. The primary channel is therefore non-functional for first-time users, which silently converts the design's "WhatsApp first, SMS fallback" into "SMS only, at SMS cost". Fixing this is code work (M1), not just configuration.

### D2 — A failed delivery consumes the user's send allowance (High, availability)

`issue_otp` increments `sends_in_window` and sets `next_send_at = now + 60s` (`otp.py:176-180`) and the route commits that *before* dispatch (`routes/auth.py:96-97`). On failure only the code row is consumed (`otp.py:243-256`); the counters are not compensated. During a provider outage each retry costs one of the three hourly sends and 60 seconds; after the third failed attempt the user is locked out for an hour without ever receiving a code, and the error told them only "no provider is configured".

### D3 — All provider failures collapse into one misleading 503 (High, diagnosability)

`routes/auth.py:99-104` maps every `OtpDeliveryError` to `503 "No phone verification provider is configured."` This is wrong for an expired Meta token, an unapproved template, `21610` opt-out, `21408` country not enabled, `402` quota exhausted, or a rejected destination. Operators see one log line (`otp_providers.py:236-242`); users get no distinction between "retry later" and "this will never work"; clients get no `Retry-After`.

### D4 — No IP or global limits: SMS pumping and storage growth (High, cost/abuse)

Only `(phone, purpose)` is limited (`otp.py:95-154`). An unauthenticated caller can drive `/auth/register` with distinct valid E.164 numbers, creating a `phone_verification_limits` row per number and three provider messages per number per hour. With SMS fallback enabled this is the classic toll-fraud / SMS-pumping shape, and with any channel it is unauthenticated database growth.

### D5 — Silent downgrade to paid SMS on permanent WhatsApp misconfiguration (Medium-High, cost)

`OtpDispatcher.send` falls back on **any** `OtpDeliveryError` (`otp.py:72-79`), including `401` (bad token), `403` (app not permitted), `404` (wrong phone number id) and payload rejection. A wrong `AUTH_WHATSAPP_*` value therefore routes 100 % of OTP traffic to SMS indefinitely, with one warning line per message and no circuit breaker or alert. Combined with D4 this is an unbounded spend path.

### D6 — `channel` is inaccurate and OTP sends emit two audit events (Medium, data integrity)

`issue_otp` hard-codes `channel="whatsapp"` at creation (`otp.py:172`) regardless of configuration; `mark_otp_channel` overwrites it after dispatch (`app/services/auth.py:126-145`). A failed delivery leaves a *consumed* row labelled `whatsapp` even when no provider existed, so historical channel data cannot be trusted for cost or reliability analysis. In addition every send writes two audit rows: `auth.otp.<purpose>.sent` with `details={"channel": "pending"}` (`auth.py:116-123`) and later `auth.otp.sent` with the real channel (`auth.py:138-144`); any consumer that counts sends without filtering will double-count.

### D7 — Provider configuration is validated per request, not at startup (Medium, operational)

`get_otp_dispatcher()` calls `default_otp_dispatcher()` on every OTP request (`routes/auth.py:84-86`), which re-reads the environment and can raise `RuntimeError` for a bad `AUTH_SMS_PROVIDER` or out-of-range retry settings (`otp_providers.py:636-641`, `:577-599`). Misconfiguration therefore surfaces as an HTTP 500 on the first customer OTP instead of a failed deployment, and there is no readiness signal (M6). Provider objects are also re-constructed per request.

### D8 — Two-minute TTL and one-hour lockout are hostile to slow delivery (Medium, availability/UX)

`expires_at = created_at + 2 minutes` (`otp.py:175`, DB constraint `models/authentication.py:135-139`), a 60-second resend delay, and a 3-per-hour cap (`otp.py:152`, `:178`). Realistic WhatsApp/SMS p95 latency plus user reading time can exceed 120 s; a user who misses two codes is then blocked for an hour. Nothing in the message states the validity window (M9).

### D9 — 429 vs 202 leaks "a code was just requested for this number" (Low-Medium, enumeration)

`/auth/register` returns 429 when a *pending* user re-registers inside the 60 s window (the rate limit is raised from `register_customer`, `routes/auth.py:136-141`) but 202 for an unknown phone, an active account, or any phone outside the window. `/auth/resend-otp` behaves the same (`:191-196`). The generic-body guarantee (`tests/test_http_auth.py:316-330`) is defeated by status code alone; what leaks is transient pending-registration state, not account existence.

### D10 — Dev console provider trusts a variable nothing else defines, and prints the whole code (Medium, secret-in-logs)

`ConsoleOtpProvider` writes the full OTP to stderr (`otp_providers.py:562-568`) and is gated on `SOFRA_ENV=development` (`:630-635`). `SOFRA_ENV` is referenced **nowhere else** in the repository: the rest of the app uses `SOFRA_ENVIRONMENT` (`api/deps.py:24`, `db/session.py:85`, `api/routes/catalog.py:137`). An operator following the app's own convention (`SOFRA_ENVIRONMENT=development`) gets a hard failure, while an operator who sets `SOFRA_ENV=development` on any shared host writes plaintext OTPs into that host's logs. The masked form `+96279***01` also reveals most of the number (`:566-567`).

### D11 — Provider hosts are not pinned (Low, defense in depth)

URL validation enforces HTTPS, no userinfo, no query and no fragment (`otp_providers.py:571-584`) but accepts any hostname. A tampered `AUTH_SMS_API_URL` / `AUTH_WHATSAPP_API_URL` exfiltrates every OTP to an attacker-controlled HTTPS endpoint. Pinning `graph.facebook.com`, `api.twilio.com` and the configured Vendel host (or requiring an allowlist) closes this cheaply.

### D12 — Provider-layer E.164 minimum is looser than the app's (Low, consistency)

`_E164_PATTERN = ^\+[1-9]\d{6,14}$` (`otp_providers.py:75`) accepts 7-digit national numbers that `normalize_phone` and the request schemas reject (minimum 8 characters, `app/schemas/auth.py:11`). Not exploitable through the HTTP flow (the route normalises first) but the two definitions should not diverge.

### D13 — `verify_otp` commits inside the service on failure (Informational)

`otp.py:233` commits the failed-attempt state before raising, which is necessary for the backoff to survive the route's 4xx. It also means a route-level rollback cannot undo an attempt. Correct as designed; documented here so a future refactor does not "fix" it into a bypass.

### D14 — Residual risks accepted by design (Informational)

* Duplicate delivery is possible: a timeout/5xx may follow a provider acceptance, and retry or fallback re-sends the same code (`otp_providers.py:36-44`, test `:218-241`). This repeats the current OTP only; it never issues a second code.
* SMS and WhatsApp are both interceptable channels (SIM swap, device compromise). This is an assurance ceiling of OTP-over-SMS/WhatsApp, not a code defect.
* WhatsApp 429/5xx are not retried at all (`_retry_statuses` empty for Meta, `otp_providers.py:162`) — deliberate, to reach the fallback fast, but it means a transient Meta blip immediately costs an SMS.

---

## 6. Test coverage assessment

Executed in this audit: `tests/test_otp_providers.py` — **81 passed** (62 test functions, parametrised). Collected but not executed (need a test database): 69 tests across `test_otp_verification_protection.py` (13), `test_http_auth.py` (30), `test_auth_services.py`, `test_account_enumeration.py`. Lint not run: `ruff` is not installed in `backend/.venv-sim`.

Strong existing coverage:

* Provider payloads, retry/fallback policy, redaction, configuration factory, console gate — `tests/test_otp_providers.py` (62 functions).
* Verification protection: expiry, replay, per-code cap, backoff, cross-purpose isolation, failed-delivery isolation, concurrency — `tests/test_otp_verification_protection.py:78-621`.
* Contract shape and generic responses over HTTP (with fake providers) — `tests/test_http_auth.py:297-372`, `:487-516`.
* No secret in audit rows even on failure — `tests/test_audit_security.py:320-335`.

Missing coverage (each maps to a defect or missing feature above):

| # | Missing test | Related |
|---|---|---|
| T1 | Route-level: provider failure → 503, code consumed, send counters compensate (or explicit policy), no code/token in body or logs | D2, D3 |
| T2 | Fallback records `channel == "sms"` on the verification code row (no flow test asserts this; only `tests/test_auth_models.py:195` sets the column by hand) | D6 |
| T3 | Exactly one audit row per successful send, with the real channel and no `"pending"` residue | D6 |
| T4 | WhatsApp authentication-template payload (name, language, body parameter, copy-code component) once M1 exists | M1 |
| T5 | Classification of recorded Meta error samples (`131047`, `131026`, `132000`, `470`) into distinct outcomes | D3 |
| T6 | Startup configuration failure (bad `AUTH_SMS_PROVIDER`, incomplete WhatsApp template config) instead of per-request 500 | D7 |
| T7 | Per-IP send limit and global/daily cap behaviour | M4, D4 |
| T8 | Expiry boundary exercised through the HTTP layer (currently service-only, `tests/test_otp_verification_protection.py:158-173`) | D8 |
| T9 | Console provider masked-log assertion and `SOFRA_ENVIRONMENT` gate behaviour | D10 |
| T10 | Webhook signature verification and status-transition idempotency, once M3 exists | M3 |
| T11 | Migrations applied to an empty database including the OTP constraints (`test_migration_graph.py` exists; needs a DB) | V8 |
| T12 | Concurrency for fallback (WhatsApp failure racing SMS) and for HTTP-level parallel register calls | V10 |
| T13 | Retention/purge job (M5) | M5 |

---

## 7. Verification log (what was and was not run)

| Check | Result |
|---|---|
| `pytest tests/test_otp_providers.py -q -p no:cacheprovider` (CPython 3.12.14, `.venv-sim`) | **81 passed, 0 failed**, 0.12 s, exit 0 |
| `pytest … --collect-only` for the four DB-backed auth/OTP files | 69 tests collected, no import errors, exit 0 |
| DB-backed suite execution | **Not run** — needs `TEST_DATABASE_URL` and writes rows; read-only boundary |
| `ruff check` on the four OTP/auth modules | **Not run** — `ruff` absent from the available environment |
| Provider HTTP calls | **None** — no credentials, and explicitly forbidden |
| Messages sent | **None** |
| `.env` secrets | Variable **names** only inspected; no value read or printed |
| Source / tests / config / migrations / Docker / Git | Unmodified; `git status` shows only pre-existing `__pycache__` entries plus this report |
| Migration applied to a database | **No** |

Note: the pre-existing `backend/.venv-sim` virtual environment (CPython 3.12, FastAPI 0.162.7) was used to execute the DB-free unit tests with bytecode writing disabled. No dependency was installed.

---

## 8. Prioritised remediation plan

### P0 — required before any live message is sent

1. **Implement WhatsApp authentication templates (M1, D1).** Add a `type: "template"` payload builder: `template.name`, `template.language.code`, a body component carrying the code, and a copy-code (or one-tap) button component; keep the free-form body only behind an explicit dev flag so a mistaken production send is impossible. Add `AUTH_WHATSAPP_TEMPLATE_NAME`, `AUTH_WHATSAPP_TEMPLATE_LANGUAGE`, `AUTH_WHATSAPP_TEMPLATE_BUTTON` and fail startup when the channel is enabled without them. Add T4.
2. **Stop charging the send allowance for undelivered codes (D2).** Either dispatch before incrementing the counters, or roll the increment back when dispatch fails (keep the code consumed). Add T1.
3. **Separate the failure causes (D3).** `503` only for "no channel configured"; a distinct `502/503` (with a stable machine-readable `reason` code and `Retry-After` where meaningful) for provider rejection; log status + provider error code, never provider free text. Add T5.
4. **Persist delivery evidence (M2).** Store provider message id, channel, attempt count and status per send (columns or a `phone_verification_deliveries` table), so support and reconciliation exist before real users depend on it.
5. **Enforce a spend guard before enabling SMS (D4, D5).** Per-IP send limit, per-day global cap, and a documented kill switch (`AUTH_SMS_ENABLED=false` is not enough — add a breaker that opens on repeated WhatsApp config errors so a misconfiguration cannot silently bill SMS).

### P1 — required before production traffic

6. **Fail fast at startup (D7, M6).** Validate provider configuration once at boot; expose `/health/ready` reporting `whatsapp: configured|disabled`, `sms: configured|disabled` (no secrets, no hostnames).
7. **Delivery webhooks or reconciliation (M3).** Inbound status endpoints with signature verification (Meta `X-Hub-Signature-256`, Twilio `X-Twilio-Signature`, Vendel HMAC), idempotent status transitions, plus a polling fallback for providers that offer one. Blocked partly on the public origin (§4.4).
8. **Retention (M5).** Purge consumed/expired verification codes and stale limit rows on a schedule with an index-friendly query; document it next to `backend/docs/audit_log_retention.md`.
9. **Fix audit/channel integrity (D6).** Write the channel once, at dispatch; add a `pending` channel value (or nullable column) instead of lying with `whatsapp`; collapse the two send events into one. Add T2, T3.
10. **Remove the enumeration signal (D9).** Apply the send-window check uniformly (or answer 429 only after the same eligibility branch), so 429/202 never distinguishes pending-registration state.
11. **Fix the dev-console path (D10).** Gate on `SOFRA_ENVIRONMENT` (accept `SOFRA_ENV` as a deprecated alias), require an explicit dev-number allowlist, and mask more of the number.
12. **Revisit TTL and messaging copy (D8, M9).** Make TTL configurable (5–10 minutes is a common, safer default), keep the DB constraint in sync, and state validity plus "do not share" in the template.

### P2 — hardening

13. **Pin provider hosts (D11)** to `graph.facebook.com`, `api.twilio.com` and the configured Vendel base URL.
14. **Add the missing tests** T6–T13, including one recorded-response contract test per provider.
15. **Metrics and alerts**: sends by channel, fallback rate, provider 4xx/5xx, delivery failures, spend estimate.
16. **SMS opt-out handling (M8)** if any destination or sender type requires it.
17. **Align provider E.164 validation with `normalize_phone` (D12).**

---

## 9. What is required from the SOFRA owner

Decisions:

1. **Channel policy sign-off:** WhatsApp primary with automatic SMS fallback, including the accepted duplicate-delivery risk and the cost of fallback.
2. **Monthly SMS ceiling** (and per-day cap) that the implementation must enforce.
3. **Delivery-confirmation requirement:** is webhook/status confirmation in scope for launch, or is "provider accepted" acceptable for a first release? This decides whether a public HTTPS callback origin must be provided now.
4. **Retention policy** for phone numbers and OTP issuance history.
5. **Customer-contract confirmation:** the OTP work keeps the generic 202 responses and `UserProfile` on `/auth/verify-phone`; any change requires client sign-off.
6. **Template copy approval** (Arabic/English wording, disclaimer, expiry wording).

Accounts and credentials (values only through the deployment secret store, never in Git or chat):

7. **Meta:** Business Portfolio + WABA + verified business, approved display name, dedicated number, permanent system-user token (`AUTH_WHATSAPP_ACCESS_TOKEN`), phone number id (`AUTH_WHATSAPP_PHONE_NUMBER_ID`), **approved authentication template** (name, language, copy-code/one-tap button), opt-in records, and confirmation of the messaging tier.
8. **SMS provider choice:** Twilio (`AUTH_TWILIO_ACCOUNT_SID`, `AUTH_TWILIO_AUTH_TOKEN`, `AUTH_TWILIO_FROM_NUMBER`, Jordan enabled, billing) **or** Vendel (deployed HTTPS gateway, device + SIM, `AUTH_VENDEL_API_KEY`, optional `AUTH_VENDEL_DEVICE_ID`), with `AUTH_SMS_PROVIDER` set accordingly.
9. **Secret injection mechanism** for production: `docker-compose.yml` currently passes no `AUTH_*` variables to the backend, so state exactly how the runtime receives them.
10. **Public HTTPS origin** for webhooks, if item 3 requires it.
11. **One authorised E.164 test destination** per channel, plus explicit approval to send a small, bounded number of real messages and to incur their cost.
12. **A test window** in which the stage in §10 may be executed, and a named person to observe the handset.

---

## 10. Controlled live verification to run once §9 is satisfied

Each step records only redacted evidence (provider, channel, timestamp, outcome, provider message id truncated).

1. Boot with `AUTH_WHATSAPP_ENABLED=true` and a valid template configuration; confirm `/health/ready` reports WhatsApp configured and no provider is contacted at startup.
2. Register one approved destination; confirm a `202`, one provider request, one `auth.otp.sent` audit row with `channel=whatsapp`, and one stored message id.
3. Confirm the message arrives with the code and the stated validity window; verify the code succeeds exactly once and a replay returns 400.
4. Disable WhatsApp (or use a deliberately invalid token) and repeat: confirm SMS fallback delivers the *same* code, `channel=sms` is recorded, and the user's send allowance is not consumed by the earlier failure.
5. Force a permanent provider error (invalid token) with SMS disabled: confirm the response distinguishes "provider rejected" from "not configured" and that no code, token, phone number or provider text appears in logs.
6. Confirm `/auth/login` and `/auth/me` work unchanged for the verified user, and that the Next.js client needs no change.
7. Record the measured send→verify latency distribution for the approved destination and confirm it fits the chosen TTL.

---

## Appendix — evidence index

| Path | Relevant lines | Used for |
|---|---|---|
| `backend/app/services/otp.py` | 39, 67-83, 95-108, 110-112, 118-181, 184-240, 243-256 | issue/verify/dispatch/limits, D2, D6, D13 |
| `backend/app/services/otp_providers.py` | 36-44, 75, 145-152, 155-258, 260-312, 318-437, 440-551, 553-568, 571-584, 603-700 | providers, retry policy, M1, D1, D5, D10, D11, D12 |
| `backend/app/services/auth.py` | 60-145, 147-170, 275-303 | register/request/mark channel, verify, reset |
| `backend/app/services/phone.py` | 11-24 | E.164 normalisation |
| `backend/app/models/authentication.py` | 110-163, 166-207 | OTP schema, constraints, M2 |
| `backend/app/api/routes/auth.py` | 84-107, 110-176, 183-196, 207-233, 462-520 | route wiring, 503 mapping, 429 semantics |
| `backend/app/main.py` | 46-48 | static `/health` |
| `backend/app/core/config.py` | 1-38 | secret/database requirements |
| `backend/.env.example` | — | documented provider variables |
| `backend/docs/external_integrations.md` | 16-60, 60-110 | activation rules, delivery semantics, Vendel contract |
| `docs/phase-closure/SOFRA_WS_F_OTP_PROVIDERS.md` | 1-75 | WS_F claims, checklist, BLOCKED status |
| `docker-compose.yml` | 1-10 | no `environment`/`env_file` for the backend |
| `backend/tests/test_otp_providers.py` | 62 test functions | executed: 81 passed |
| `backend/tests/test_otp_verification_protection.py` | 13 test functions, 78-621 | replay/backoff/concurrency (collected only) |
| `backend/tests/test_http_auth.py` | 297-372, 487-516 | contract shape (collected only) |
| `backend/tests/test_audit_security.py` | 320-335 | no secret in audit rows |

External references for M1/D1: Meta WhatsApp Cloud API service messages (24-hour window, template requirement) and authentication templates (OTP must use an authentication template with a copy-code/one-tap button).
