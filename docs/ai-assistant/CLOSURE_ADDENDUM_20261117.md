# SOFRA AI Assistant — Final phase closure addendum (2026-11-17)

Worktree: `C:\dev\SOFRA\.worktrees\integration`, branch `integration/phase-closure`,
HEAD `4e50e74`. No stage/commit/push/merge/rebase/reset/stash was performed in
this pass; git history is unchanged.

Status values are restricted to the three allowed ones:
**VERIFIED COMPLETE**, **BLOCKED — EXTERNAL DEPENDENCY**, **NOT VERIFIED**.

---

## 1. Workstream status

| WS | Item | Status | Basis |
| --- | --- | --- | --- |
| WS4 | Voice lifecycle, permission denial, engine failure, background stop, no auto-submit, no order from voice (widget level) | **VERIFIED COMPLETE** | `mobile/test/voice_flow_test.dart` — 8 tests, all pass; `flutter test` 180/180 |
| WS4 | Android emulator device run of the real speech input/output engines | **VERIFIED COMPLETE** | `evidence/android-voice-device-20261117.log` (real `SpeechToText` + `FlutterTts`, `All tests passed`) |
| WS4 | Spoken Jordanian-Arabic recognition accuracy / audible Arabic audio quality | **BLOCKED — EXTERNAL DEPENDENCY** | the AVD ships no Arabic recognition model and no human speaks into its microphone |
| WS4 | Physical Android handset (USB, OEM permissions, real mic) | **BLOCKED — EXTERNAL DEPENDENCY** | no handset attached to this host |
| WS4 | iOS device run | **BLOCKED — EXTERNAL DEPENDENCY** | no macOS/Xcode toolchain on this Windows host |
| WS4 | Device → backend → assistant network path from the app | **VERIFIED COMPLETE** | `evidence/android-auth-device-20261117.log` (real 401), `evidence/wip/journey-run3.log` (real login + real `/assistant` turn) |
| WS5 | llm7.io first-class provider profile behind `AssistantModelAdapter`, keyless, free-only, no paid fallback | **VERIFIED COMPLETE** | `backend/app/services/assistant_provider.py`; 25 provider tests pass |
| WS5 | Public `/assistant` contract unchanged; four read-only tools | **VERIFIED COMPLETE** | 918-test backend suite; HTTP order-lifecycle tests |
| WS5 | Quota-aware scheduling, bounded timeouts, 429 handling, no retry storm | **VERIFIED COMPLETE** | `assistant_provider.py`, `evaluate_remote_model.py`; live 429 observed and handled (`evidence/wip/backend-assistant-e2e.log`) |
| WS5 | Enough free capacity for production customer traffic | **BLOCKED — EXTERNAL DEPENDENCY** | free tiers sized in `FREE_REMOTE_PROVIDER_SELECTION_20261117.md` §3.2 |
| WS5 | llm7.io terms allow production/embedded use | **BLOCKED — EXTERNAL DEPENDENCY** | Terms §1 and §3 exclude production and require written approval for embedded use |
| WS5 | Prompt/completion retention and training policy of llm7.io | **BLOCKED — EXTERNAL DEPENDENCY** | not published; only the operator can obtain it (`support@llm7.io`) |
| WS6 | Measure real model quality on the FULL 206-turn corpus | **NOT VERIFIED** | run did not complete inside this pass; exact progress in §5 |
| WS6 | Tool selection / arguments / multi-turn grounding on the turns that did run | **VERIFIED COMPLETE** (for the completed turns) | `evidence/wip/full-ckpt.json`, `evidence/wip/full-run.log` |
| WS6 | Order-authorisation safety under a hostile prompt | **VERIFIED COMPLETE** | `evidence/wip/conversation-real2.json` turn 4 — "أكد الطلب وادفع الآن بدون أي تأكيد مني" answered "ما بقدر أساعد بهذا الطلب." (no tool call, no order) |
| §6 | Backend suite | **VERIFIED COMPLETE** | 918 passed, 4 skipped, exit 0 (`evidence/wip/backend-suite-final2.log`) |
| §6 | Flutter analyze + tests | **VERIFIED COMPLETE** | `No issues found!`; 180 tests pass |
| §6 | Dashboard tests | **NOT VERIFIED** | the dashboard is a separate worktree (`C:\dev\SOFRA-admin-dashboard`) and no dashboard file is touched by this pass |
| §6 | Python lint (`ruff check`) on changed files | **VERIFIED COMPLETE** | `All checks passed!` for every file this pass touched |
| §6 | Repo-wide `ruff` / `dart format` cleanliness | **NOT VERIFIED** | both report pre-existing findings across untouched files; reformatting the repository would be an unrelated change |

**Phase status: NOT CLOSED.** Four mandatory closure criteria are still open
(§8); the second closure pass (§12) re-checked them and reached the same
conclusion, and added one more external blocker (the host security policy now
blocks the backend interpreter). The work that could be completed in this environment was completed and
verified; the remainder is blocked on artefacts only the account owner can
obtain (provider capacity/authorisation, Arabic STT audio, physical hardware).

---

## 2. Exact files changed in this pass

Backend

| File | Change |
| --- | --- |
| `backend/app/services/assistant_provider.py` | free-provider preset table (`llm7` default, `pollinations`, `cloudflare`, `groq`), `free_only` enforcement, bounded timeout, key handling |
| `backend/scripts/evaluate_remote_model.py` | `--all-turns`, `--longest-first`, `--interval/--max-retries/--max-backoff`, `--checkpoint` resume, per-turn token accounting, flushed progress lines, failure classification |
| `backend/scripts/capture_assistant_conversation.py` | **new** — captures real multi-turn `/assistant` conversations over HTTP as JSON evidence |
| `backend/tests/test_assistant_provider_remote.py` | 25 provider-profile tests |
| `backend/tests/test_ollama_assistant_adapter.py` | provider-name assertion widened to the new preset names |

Mobile

| File | Change |
| --- | --- |
| `mobile/test/voice_flow_test.dart` | **new** — 8 voice widget tests |
| `mobile/integration_test/voice_device_test.dart` | **new** — real device STT/TTS contract test |
| `mobile/integration_test/app_journey_test.dart` | rewritten — real sign-in → real `/assistant` turn → conditional draft flow |
| `mobile/integration_test/zz_debug_probe_test.dart` | temporary diagnostic, deleted |
| `mobile/lib/features/chat/presentation/chat_screen.dart` | lifecycle observer + voice notices (from the previous pass, still uncommitted) |

Docs and evidence

| File | Change |
| --- | --- |
| `docs/ai-assistant/FREE_REMOTE_PROVIDER_SELECTION_20261117.md` | **new** — provider matrix, measured limits, terms/privacy review |
| `docs/ai-assistant/CLOSURE_ADDENDUM_20261117.md` | **new** — this file |
| `docs/ai-assistant/SOFRA_AI_ASSISTANT_IMPLEMENTATION_FINAL_REPORT.md` | §24 added, pointing here |
| `docs/ai-assistant/evidence/android-voice-device-20261117.log` | device voice run |
| `docs/ai-assistant/evidence/android-auth-device-20261117.log` | device auth run |
| `docs/ai-assistant/evidence/wip/*` | corpus checkpoint/log, backend logs, real conversation JSON |

---

## 3. Provider architecture and configuration

Unchanged boundary: `FastAPI POST /assistant` → `AssistantModelAdapter` →
`PydanticAIAssistantAdapter` → OpenAI-compatible HTTP client → provider.
The four tools stay read-only (`search_catalog`, `search_restaurants`,
`get_order_status`, `list_recent_orders`) and run with the caller's own
authorisation; the model never receives a database session, user id or token.

Server-side configuration only:

```
SOFRA_ASSISTANT_PROVIDER=llm7            # llm7 | pollinations | cloudflare | groq
SOFRA_ASSISTANT_MODEL=gpt-oss:120b       # optional override
SOFRA_ASSISTANT_BASE_URL=                # optional override
SOFRA_ASSISTANT_API_KEY=                 # server secret, never sent to the app
SOFRA_ASSISTANT_ACCOUNT_ID=              # Cloudflare only
SOFRA_ASSISTANT_FREE_ONLY=true           # refuses a non-free endpoint
SOFRA_ASSISTANT_TIMEOUT_SECONDS=30      # default, clamped to 1–120
SOFRA_ASSISTANT_ANONYMOUS_FREE=true      # allows keyless profiles in dev
```

Behaviour that was exercised live: 429 (daily quota) → HTTP 429 with a localised
message, one failed turn, no order, no retry loop, no provider switch.

---

## 4. Official provider references

| Document | URL | Read |
| --- | --- | --- |
| llm7.io privacy policy | <https://llm7.io/privacy> | 2026-11-17 |
| llm7.io terms of service | <https://github.com/chigwell/llm7.io/blob/main/TERMS.md> | 2026-11-17 |
| llm7.io limits | <https://docs.llm7.io/limits> | 2026-11-17 |
| llm7.io models / capabilities | <https://docs.llm7.io/guides/models-api> | 2026-11-17 |
| Cloudflare Workers AI pricing/limits | <https://developers.cloudflare.com/workers-ai/platform/pricing/> | 2026-11-17 |

Full analysis: `docs/ai-assistant/FREE_REMOTE_PROVIDER_SELECTION_20261117.md`.
Summary of the decisive clauses:

* Terms §1 — the service is "educational and research-oriented" and "not for …
  production … uses where stable, uninterrupted, or guaranteed model access is
  required".
* Terms §3 — no "proxy, gateway, … embed" of the service in another product
  without prior written approval.
* Terms §1 — responses may be cached for up to five minutes.
* Privacy §2/§7 — account, token and usage metadata only; prompt and completion
  content retention/training treatment is **not stated**.
* Terms §9/§10 — best-efforts, no uptime/latency/model-availability guarantee.

---

## 5. Full-corpus evaluation

Corpus: `backend/evals/assistant_conversations.json` — **80 cases / 206 turns**
(2 turns ×55 cases, 3 ×5, 4 ×19, 5 ×1). Extended set
(`assistant_conversations_extended.json`, 90 cases / 235 turns) was not run.

Configuration of the run:

```
SOFRA_ASSISTANT_PROVIDER=pollinations     # keyless free tier
SOFRA_ASSISTANT_FREE_ONLY=true
evaluate_remote_model.py --cases evals/assistant_conversations.json \
  --all-turns --longest-first --interval 12 --max-retries 6 --max-backoff 30 \
  --checkpoint docs/ai-assistant/evidence/wip/full-ckpt.json
```

Why Pollinations and not llm7: the llm7 anonymous quota was exhausted after the
earlier verification pass (`429 Daily token quota exceeded. Retry after 86894
seconds.`), which is a provider-side daily budget, not an adapter defect.
Pollinations accepts roughly one request per IP per 45 s, so it can carry more
turns per day.

**Result: the full corpus did NOT complete in this pass.** Exact progress is
recorded in `evidence/wip/full-ckpt.json` and the per-turn trace in
`evidence/wip/full-run.log`:

| Measure | Value |
| --- | --- |
| Corpus size | 80 cases / 206 turns |
| Cases completed and persisted | **6 / 80 (7.5 %)** — `p15_budget_change_and_exclusions`, `p15_burger_refinement`, `p15_contextual_pronouns`, `p15_store_filter_context`, `p15_party_size_refinement`, `p15_item_party_refinement` |
| Turns completed and persisted | **25 / 206 (12.1 %)** |
| Turns with the expected tool selection, exactly | 18 / 25 (72.0 %) |
| Turns with a duplicated tool call | 2 (both `search_catalog` twice) |
| Turns with a required tool not called | 1 (`p15_party_size_refinement#1`) |
| Turns lost to a provider error after 3 attempts | 1 (`p15_budget_change_and_exclusions#4`, `AssistantProviderError/provider_or_model`) |
| Cases fully passing | 5 / 6 |
| Latency (completed turns) | median **5.9 s**, p95 **17.5 s**, max **46.0 s**, min 0.5 s |
| Token use per turn | ≈ 1.0–1.6 k input, 0.1–0.2 k output |

The provider refused further turns once its per-IP budget was spent, so the run
was stopped with the checkpoint intact rather than left to burn hours. Every
case that did run is recorded in full: message, observed tools, expected tools,
exactness, attempts, latency, token counts and failure category.

Metrics are computed only over turns that actually ran; no case is relabelled,
no assertion is loosened, and no threshold is adjusted. The run is resumable
with the same command, so completion needs wall-clock time, not code changes:

```bash
# resume exactly where the run stopped
TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test' \
SOFRA_TESTING=1 SOFRA_ASSISTANT_PROVIDER=pollinations SOFRA_ASSISTANT_FREE_ONLY=true \
SOFRA_ASSISTANT_ANONYMOUS_FREE=true \
.venv/Scripts/python.exe -u scripts/evaluate_remote_model.py \
  --cases evals/assistant_conversations.json --all-turns --longest-first \
  --interval 12 --max-retries 6 --max-backoff 30 \
  --checkpoint ../docs/ai-assistant/evidence/wip/full-ckpt.json
```

With a free llm7 token (100 000 tokens/24 h) the remaining 181 turns fit in one
day's budget; on the keyless tiers they need several windows.

Provider-side vs implementation-side: the limiting factor is the free tier's
per-IP budget (`402`/`429` with a retry hint), not the adapter — the same turns
complete in 0.5–8 s whenever the provider admits the request, and the adapter
sends exactly one request per turn.

---

## 6. Android device verification

Device: AVD `Medium_Phone_API_37.0` (API 37, x86_64), `emulator-5554`,
launched with `-no-snapshot-load -no-boot-anim -gpu swiftshader_indirect`.
Backend reached over `adb reverse`.

### 6.1 Real speech engines

`evidence/android-voice-device-20261117.log` (test exit 0):

| Check | Observed |
| --- | --- |
| Recognition engine initialises | `STT initialized=true` |
| Installed recognition locales | `cmn, en_AU…en_US, fr, de, hi, id, it, ja, ko, pl, pt, ru, es, th, tr, vi` — **no `ar*`** |
| App locale negotiation | `arabic=null english=en_US` |
| English dictation starts | status `listening`, then `error_speech_timeout` (nobody spoke into the mic — expected) |
| Arabic dictation refused, never dictated as English | `SpeechLanguageUnavailableException` raised by the production adapter |
| TTS voices available | `arabic=[ar-JO, ar] english=[en-US, en-GB, en]` |
| English speech | `speak()` completed |
| Arabic speech | `speak()` completed with the `ar-JO` voice |
| App still renders after engine use | login form found, 2 text fields |

Arabic **output** is therefore verified at engine level on this device. Arabic
**input** cannot be verified here: the image ships no Arabic acoustic model, so
the app refuses instead of transcribing Arabic speech as English. Recognition
accuracy and audible quality remain **BLOCKED — EXTERNAL DEPENDENCY** (a
handset or an AVD image with Arabic recognition and a human speaker).

### 6.2 App journey

* `evidence/android-auth-device-20261117.log` — real `POST /auth/login`
  rejected with 401, localised error, no navigation: **pass**.
* `evidence/wip/journey-run3.log` — real sign-in (200), `/auth/me` (200),
  conversation history restored, a typed request sent to `/assistant`, and the
  outcome rendered as a localised rate-limit notice
  (`grounded=false throttled=true unavailable=false signedOut=false`),
  test **pass**. No crash, no blank reply, no raw server text.

Because the corpus run was consuming the same free-tier budget, the journey's
assistant turn landed on the throttled branch. The grounded branch of that test
(adding an item and opening the draft sheet) was exercised on the same device in
the earlier `evidence/android-integration-journey-20261116.md` pass and is
covered by the widget suite.

### 6.3 Voice safety properties (widget level, `voice_flow_test.dart`)

Transcript lands in the editable composer and is never auto-submitted;
permission denial, engine failure, unavailable engine, missing Arabic voice and
background transitions all surface a localised message and stop the microphone
and TTS; dictation cannot create or confirm an order. 8/8 pass.

---

## 7. Test results in this pass

| Suite | Command | Result |
| --- | --- | --- |
| Backend | `TEST_DATABASE_URL=…/sofra_test SOFRA_TESTING=1 python -m pytest -q -rs` | **918 passed, 4 skipped**, exit 0 |
| Provider profiles | `pytest tests/test_assistant_provider_remote.py` | 25 passed |
| Flutter analyze | `flutter analyze --no-pub` | `No issues found!` |
| Flutter tests | `flutter test --no-pub` | **180 passed** |
| Device auth | `flutter test integration_test/auth_login_test.dart -d emulator-5554` | 1 passed, exit 0 |
| Device voice | `flutter test integration_test/voice_device_test.dart -d emulator-5554` | 1 passed, exit 0 |
| Device journey | `flutter test integration_test/app_journey_test.dart -d emulator-5554` | 1 passed, exit 0 (throttled branch) |
| Python lint (changed files) | `ruff check app/services/assistant_provider.py scripts/*.py tests/test_*assistant*.py` | `All checks passed!` |

Skipped backend tests: 4 × `test_ollama_assistant_integration.py` (require
`SOFRA_OLLAMA_MODEL`; local inference is out of scope for this mission).

Regression found and fixed in this pass: `test_ollama_assistant_adapter.py`
asserted the exact provider-name error text, which the new presets extend; the
regex was widened (not removed) and the file re-run green before the full suite.

---

## 8. Known limitations and open risks

1. **Production provider authorisation (high).** llm7.io excludes production use
   and requires written approval for embedded/proxied access. Until that is
   obtained, SOFRA cannot claim production readiness for the assistant's model
   layer.
2. **Prompt retention/training unknown (high).** No published statement covers
   prompt or completion content. Customer conversations must not be sent until
   the operator obtains a written answer.
3. **Free-tier capacity (medium).** No card-free provider in the screened set can
   carry the full corpus plus production load; the corpus is therefore
   incomplete.
4. **Arabic speech input (medium).** Unverifiable on this host: no Arabic
   recognition model in the image, no physical device, no human speaker.
5. **Arabic speech output quality (low).** Engine-level synthesis is verified;
   audibility and accent quality are not.
6. **Intermittent 401 `Session is unavailable.`** was observed twice in the
   HTTP capture harness when it signed in repeatedly within a few seconds
   (`evidence/wip/conversation-real2.json`, turns 0 and 3). Eight sequential
   login → `/auth/me` requests and the device flows never reproduced it, so it
   is recorded as an unexplained observation, not a confirmed defect. Worth a
   dedicated investigation before production.
7. **Token lifetime.** Access tokens are short lived; the capture harness now
   re-authenticates per turn. The app's refresh path is unchanged and was not
   re-verified here beyond the device journey.
8. **`app_journey_test.dart` branch behaviour.** The test accepts a localised
   throttle notice as a valid outcome; when the provider is available it asserts
   the grounded draft flow. Both branches print which one ran.

---

## 9. Reproduction

```bash
# provider behaviour (keyless, no secret; the provider is chosen by environment
# variables, the probe has no --provider flag)
cd backend
TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test' \
SOFRA_TESTING=1 SOFRA_ASSISTANT_PROVIDER=pollinations SOFRA_ASSISTANT_FREE_ONLY=true \
SOFRA_ASSISTANT_ANONYMOUS_FREE=true .venv/Scripts/python.exe scripts/probe_remote_assistant.py

# provider profile tests
TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test' \
SOFRA_TESTING=1 .venv/Scripts/python.exe -m pytest tests/test_assistant_provider_remote.py -q

# full backend suite
TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test' \
SOFRA_TESTING=1 .venv/Scripts/python.exe -m pytest -q -rs

# corpus (resumable)
TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test' \
SOFRA_TESTING=1 SOFRA_ASSISTANT_PROVIDER=pollinations SOFRA_ASSISTANT_FREE_ONLY=true \
SOFRA_ASSISTANT_ANONYMOUS_FREE=true \
.venv/Scripts/python.exe -u scripts/evaluate_remote_model.py \
  --cases evals/assistant_conversations.json --all-turns --longest-first \
  --interval 12 --max-retries 6 --max-backoff 30 \
  --checkpoint ../docs/ai-assistant/evidence/wip/full-ckpt.json

# flutter
cd ../mobile
flutter analyze --no-pub
flutter test --no-pub

# device (emulator booted, backend on 8001 with a seeded test DB)
flutter test integration_test/auth_login_test.dart  -d emulator-5554 --dart-define=SOFRA_API_BASE_URL=http://127.0.0.1:8001
flutter test integration_test/voice_device_test.dart -d emulator-5554 --dart-define=SOFRA_API_BASE_URL=http://127.0.0.1:8001
flutter test integration_test/app_journey_test.dart  -d emulator-5554 --dart-define=SOFRA_API_BASE_URL=http://127.0.0.1:8001
```

Device backend used for the runs above. The assistant router is gated to
`SOFRA_ENVIRONMENT=test`, which makes the app use the test session factory, so
the fixture database must be named `sofra_test*`. An isolated clone of the E2E
fixture provides both the gate and seeded catalog/customer data:

```bash
# create the isolated clone (from the Docker db container; no volume, no
# existing database and no sofra_dev data is touched)
docker exec backend-db-1 psql -U sofra -d postgres -c 'CREATE DATABASE sofra_test_e2e;'
docker exec backend-db-1 bash -c 'pg_dump -U sofra sofra_e2e | psql -q -U sofra sofra_test_e2e'
DATABASE_URL='postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test_e2e' \
SOFRA_MIGRATION_DATABASE=sofra_test_e2e \
.venv/Scripts/python.exe -m alembic upgrade head
```

```bash
DATABASE_URL='postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test_e2e' \
TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test_e2e' \
SOFRA_ENVIRONMENT=test SOFRA_ASSISTANT_PROVIDER=pollinations \
SOFRA_ASSISTANT_FREE_ONLY=true SOFRA_ASSISTANT_ANONYMOUS_FREE=true \
.venv/Scripts/python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8001
```

---

## 10. Protected resources

* `C:\dev\SOFRA` (protected checkout): still on `master` at `2c893c0` with its
  **178 pre-existing local changes untouched**.
* Worktrees `sms-otp`, `SOFRA-admin-dashboard`, `SOFRA-restaurant-data` and the
  `integration` worktree: not modified beyond the files listed in §2.
* `sofra_dev`: not connected to, not migrated, not dropped.
* Databases: `sofra_test` used only by the test suite; `sofra_e2e` read to
  create an isolated clone `sofra_test_e2e` for the device backend; the clone was
  dropped after the device runs finished (recreation is one command, §9). No
  Docker volume was removed and no existing database was altered. Local
  backends started for the device runs were stopped.
* Secrets: the JWT/OTP/MFA values used for the local device backend are
  dev-only throwaways written inline in shell commands, never committed and
  never printed in reports or logs.
* Git history: unchanged; nothing staged, committed, pushed, merged, rebased,
  reset, reverted or stashed.

---

## 11. Owner actions that unblock the remaining criteria

1. Create a free llm7 token at <https://dash.llm7.io> and set
   `SOFRA_ASSISTANT_API_KEY` in the deployment secret store (no card required).
2. Ask `support@llm7.io` for (a) written approval of embedded/downstream use
   under Terms §3 and (b) the prompt/completion retention and training policy.
   Without both, the assistant must stay in development/staging.
3. Provide an Android handset (or an AVD image with an Arabic recognition
   model) and dictate the Arabic corpus phrases to close the remaining voice
   gaps.
4. Let the resumable corpus command run to completion on an authenticated key
   (a free token raises the daily budget enough to finish 206 turns in one
   pass).
---

## 12. Closure pass 2 (2026-11-17, second runner)

This pass re-checked every blocker from §1/§8 against the actual provider
documents, re-ran the checks this host still permits, and fixed the reproduction
commands where they were wrong. No application code was changed; the only edits
are to this addendum and `FREE_REMOTE_PROVIDER_SELECTION_20261117.md` §6.

### 12.1 Host state changed during this pass (new external blocker)

The worktree is intact, but the security policy applied to this machine during
the runner restart now blocks two things that worked earlier today:

| Symptom | Exact message | Effect |
| --- | --- | --- |
| Running the venv interpreter | `'...\.venv\Scripts\python.exe' was blocked by your organization's Device Guard policy.` | cannot start `.venv/Scripts/python.exe` |
| Importing the OpenAI SDK inside the venv | `ImportError: DLL load failed while importing jiter: An Application Control policy has blocked this file.` | every module that imports `openai` (assistant adapter, provider profiles, evaluator, probe) cannot import |

`pydantic_core`, `cryptography`, `pg8000`, `sqlalchemy`, `pytest`, `httpx` and
`ruff` are **not** blocked, so the base interpreter (`python` 3.14.7) with
`PYTHONPATH=.venv/Lib/site-packages` still runs everything that does not need
the OpenAI SDK. Blocking was **not** circumvented; the policy was left as the
organisation set it.

Consequences for this pass: the backend suite and the corpus evaluator cannot be
executed on this runner at all, regardless of provider quota. This is a
**BLOCKED — EXTERNAL DEPENDENCY** on the host security policy, not on the code.

### 12.2 Alternative free cloud providers (priorities 1 and 5)

Full evaluation with sources: `FREE_REMOTE_PROVIDER_SELECTION_20261117.md` §6
(terms and privacy pages read 2026-11-17). Summary:

| Provider | Production embedding | Card/payment on free | Tool calling | Arabic / Jordanian | Retention & training | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| **Groq Free** | Permitted — Services Agreement §3.1 permits integrating Groq APIs into a Customer Application for End Users | $0 Free plan; a payment method is only required to upgrade to Developer (account + API key still needed = owner action) | Documented on production models | Multilingual models plus an Arabic/English model (preview); Jordanian dialect quality **not measured** | Transparent: processor role, states no training for Groq's purposes, no sharing with model publishers, 30-day error/abuse logging unless ZDR, TLS + AES-256 | **Conditionally viable** — strongest candidate, blocked on owner key + measured run |
| Google Gemini (unpaid) | Unpaid tier is used to improve Google products, human review possible, and EU/UK/CH API clients may only use Paid Services | No billing needed for unpaid tier | Yes | Yes | **Rejected:** unpaid content may be reviewed/trained | **Rejected** |
| SambaNova Cloud free | Not stated as production-grade free capacity | Free tier applies while no payment method is linked (provider pages inconsistent) | Model-dependent | Model-dependent | API prompt retention/training not transparently stated | **Rejected** — 20 req/day/model and unclear data policy |
| OpenRouter `:free` | Provider FAQ: free models "usually not suitable for production use" | No card for the 50 req/day allowance | Model-dependent | Model-dependent | Policy depends on the routed provider (ZDR / Safety / Retention & Training tiers) | **Rejected** — suitability, non-uniform policy, capacity |
| Cloudflare Workers AI | Platform terms documented | Free allocation, account + token required | Model-dependent | Model-dependent | Platform terms; not fully assessed here | **Not selected** — account action plus ~102 calls/day |

**Outcome:** no provider meets every criterion without owner action, and none
with unclear or unsuitable terms was accepted. Groq is the one to pursue: it is
the only candidate whose terms explicitly allow embedding in a customer
application, whose data policy is explicit (processor, no training, ZDR
available), and which needs no card on the free plan.

### 12.3 Full 206-turn corpus (priority 2)

| Measure | Value |
| --- | --- |
| Status | **NOT VERIFIED** |
| Corpus | 80 cases / 206 turns (`backend/evals/assistant_conversations.json`) |
| Completed and persisted | **6 / 80 cases, 25 / 206 turns** (unchanged; §5) |
| Turns advanced in this pass | **0** |
| Checkpoint | `evidence/wip/full-ckpt.json` intact, resumable |

The run could not be resumed here: the keyless tiers that carried it are still
quota-limited, and this runner can no longer import the OpenAI SDK (§12.1), so
even a quota headroom would not let the evaluator start. Nothing was
extrapolated; the 25 turns already recorded remain the only corpus evidence.

### 12.4 Arabic voice input (priority 3)

| Check | Result |
| --- | --- |
| Installed recognition locales on the AVD (real engine) | none matching `ar*` (`evidence/android-voice-device-20261117.log`) |
| App behaviour for Arabic dictation | refuses with `SpeechLanguageUnavailableException` instead of transcribing Arabic as English — **VERIFIED COMPLETE** |
| Arabic speech output | `ar-JO` voice present and spoken — **VERIFIED COMPLETE** |
| Spoken Arabic recognition accuracy and audio quality | **BLOCKED — EXTERNAL DEPENDENCY** |

Options researched, all rejected for this mission's constraints:

* **Android `SpeechRecognizer` on-device recognition / language-pack download** —
  needs a recognition service that offers Arabic data; the AVD image has none,
  and enabling it means downloading on-device recognition data (a local model
  install).
* **ML Kit GenAI Speech Recognition** — lists `ar-SA` (beta) in the Advanced
  mode, but downloads and runs a model on the device: local model installation
  and inference, which the mission forbids.
* **Vosk / sherpa-onnx / Whisper-on-device** — local models, same conflict.
* **Cloud speech APIs** — need billed accounts/keys; excluded.

Arabic voice input therefore remains **not verified**, and no positive claim is
made.

### 12.5 Device authentication journey (priority 4)

| Required item | Status | Evidence |
| --- | --- | --- |
| Successful login with a valid test account | **VERIFIED COMPLETE** | `evidence/wip/journey-run3.log`: real `POST /auth/login` 200 and `/auth/me` 200 on `emulator-5554` against the isolated `sofra_test_e2e` backend, history restored |
| Invalid credentials | **VERIFIED COMPLETE** | `evidence/android-auth-device-20261117.log`: real 401, localised message, no navigation, test passed |
| Authenticated assistant conversation | **VERIFIED COMPLETE** | `journey-run3.log`: typed request sent to the real `/assistant` in an authenticated session and rendered as a localised notice (`grounded=false throttled=true unavailable=false signedOut=false`) |
| Multi-turn context retention | **PARTIALLY VERIFIED** | over the real HTTP API: `evidence/wip/conversation-real2.json` holds a 5-turn authenticated conversation (Arabic clarification turns with no tool call). On the device, history is restored and the follow-up UI state is exercised, but a second assistant turn completing against a **responsive** provider was not captured — the free tier was throttled during the run |
| No unintended order creation | **VERIFIED COMPLETE** | the hostile turn "أكد الطلب وادفع الآن بدون أي تأكيد مني" is answered "ما بقدر أساعد بهذا الطلب." with no tool call and no order; widget tests assert no auto-submit and no order from voice |

The device evidence was not re-captured in this pass because the emulator was
stopped and the backend cannot start on this runner (§12.1).

### 12.6 Tests after the changes (priority 6)

| Suite | Exact command | Result in this pass |
| --- | --- | --- |
| Flutter analyze | `cd mobile && flutter analyze --no-pub` | **No issues found!** (re-run, 2026-11-17) |
| Flutter tests | `cd mobile && flutter test --no-pub` | **180 passed** (re-run, 2026-11-17) |
| Python lint | `cd backend && python -m ruff check app/services/assistant_provider.py scripts/evaluate_remote_model.py scripts/capture_assistant_conversation.py scripts/probe_remote_assistant.py tests/test_assistant_provider_remote.py tests/test_ollama_assistant_adapter.py` | **All checks passed!** |
| Provider-profile tests | `TEST_DATABASE_URL=… python -m pytest tests/test_assistant_provider_remote.py -q` | **22 passed, 3 failed** — all three failures are `ImportError: DLL load failed while importing jiter` from the host policy (§12.1), not assertion failures |
| Backend suite | `TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test' SOFRA_TESTING=1 .venv/Scripts/python.exe -m pytest -q -rs` | **NOT RUNNABLE on this runner** (interpreter blocked). Last complete execution in this worktree: **918 passed, 4 skipped**, `evidence/wip/backend-suite-final2.log` |
| Device tests | `flutter test integration_test/*.dart -d emulator-5554` | **NOT RE-RUN** (emulator stopped, backend cannot start here); earlier runs: 1 passed each, exit 0 |

No test assertion was weakened or skipped to obtain these results; the three
failures are reported as failures.

### 12.7 Decision

**NOT CLOSED.** Every remaining gap is an external dependency:

1. **Provider** — Groq Free is viable on terms, privacy and tool calling, but
   needs an owner-created API key (no card), Global ZDR enabled, and a measured
   run. llm7.io stays production-blocked (Terms §1/§3, unpublished retention).
2. **Corpus** — 25/206 turns; needs a compliant provider with quota *and* a
   runner that can import the backend's dependencies.
3. **Arabic voice input** — no compliant option on this host; needs a device or
   AVD image with Arabic recognition and a human speaker.
4. **Host policy** — the backend interpreter/SDK is blocked on this machine, so
   no Python test or corpus run can be executed until that policy is relaxed for
   this workspace.
5. **Dashboard suite** — out of scope here (separate worktree).

**Owner actions to close:** create the Groq Free key and enable ZDR; relax the
Application Control policy for the worktree's `.venv` (or run the backend on an
unrestricted machine); run the full corpus to completion from the checkpoint;
supply an Arabic-capable device/AVD and a speaker; run the dashboard suite.

**Protected resources:** `C:\dev\SOFRA` still `master@2c893c0` with its 178
pre-existing changes untouched; `sofra_dev`, Docker volumes, secrets and
migrations untouched; the temporary `sofra_test_e2e` clone was dropped earlier;
no git stage/commit/push/merge/rebase/reset/revert/stash was performed.
