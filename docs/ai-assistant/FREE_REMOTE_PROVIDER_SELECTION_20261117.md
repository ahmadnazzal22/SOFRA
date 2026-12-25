# Free remote provider selection and llm7.io review — 2026-11-17

Scope: pick and justify the remote model provider behind
`AssistantModelAdapter` for the SOFRA assistant, under a zero-payment
constraint, and record what the provider's terms actually allow.

Status vocabulary used here (same three values as the closure addendum):

* **VERIFIED COMPLETE** — the claim was proved by a run captured in
  `docs/ai-assistant/evidence/`.
* **BLOCKED — EXTERNAL DEPENDENCY** — cannot be proved from this environment;
  needs an action only the account owner can take.
* **NOT VERIFIED** — no evidence either way yet.

---

## 1. Decision summary

| Item | Result | Evidence |
| --- | --- | --- |
| llm7.io integrated as a first-class provider profile behind `AssistantModelAdapter` | **VERIFIED COMPLETE** | `backend/app/services/assistant_provider.py` (`llm7` preset: `https://api.llm7.io/v1`, default `gpt-oss:120b`, `supports_keyless=True`); 25 provider tests pass |
| llm7 anonymous keyless access works with no card / no subscription | **VERIFIED COMPLETE** | keyless request answered with `gpt-oss:120b`, tool calling and Arabic replies (see `evidence/ai-assistant-remote-provider-20261117.log`) |
| llm7 anonymous quota is enough for the 206-turn corpus and for production traffic | **BLOCKED — EXTERNAL DEPENDENCY** | quota exhaustion message quoted in §3; needs an owner-created token |
| llm7 may serve production customer traffic under its terms | **BLOCKED — EXTERNAL DEPENDENCY** | Terms §1 and §3, quoted in §5 |
| Keyless fallback provider (Pollinations) exists and is bounded | **VERIFIED COMPLETE** | `pollinations` preset + `402`/`429` handling with `Retry-After` (see §3) |

The integration is done and correct; what is blocked is *authorisation and
capacity*, not code. Nothing in this change requires a payment card, a
subscription, a local model, or a paid fallback.

---

## 2. Architecture and configuration

```
Flutter chat ──HTTP──> FastAPI POST /assistant
                         │
                         ├── AssistantModelAdapter (boundary, unchanged)
                         │      └── PydanticAIAssistantAdapter
                         │             └── OpenAI-compatible client ──> provider
                         │
                         └── four READ-ONLY tools (search_catalog,
                             search_restaurants, get_order_status,
                             list_recent_orders) with server-side authorisation
```

* The public API surface (`POST /assistant`, response schema, tool names) is
  unchanged; the provider is a deployment setting, not a client concern.
* Provider selection is server-side only:

  | Variable | Meaning |
  | --- | --- |
  | `SOFRA_ASSISTANT_PROVIDER` | `llm7` (default), `pollinations`, `cloudflare`, `groq` |
  | `SOFRA_ASSISTANT_MODEL` | overrides the preset model id |
  | `SOFRA_ASSISTANT_BASE_URL` | overrides the preset base URL |
  | `SOFRA_ASSISTANT_API_KEY` | token for providers that need one; never sent to the app |
  | `SOFRA_ASSISTANT_ACCOUNT_ID` | Cloudflare account id (Workers AI path) |
  | `SOFRA_ASSISTANT_FREE_ONLY` | refuses to boot with a paid base URL |
  | `SOFRA_ASSISTANT_TIMEOUT_SECONDS` | bounded per-request timeout |
  | `SOFRA_ASSISTANT_ANONYMOUS_FREE` | allows the keyless profiles |

* `free_only` is enforced in `assistant_provider.py`: a non-free base URL is
  rejected at startup, so a deployment cannot silently fall back to a paid
  endpoint.
* No credential is ever returned to the client; `/assistant` responses contain
  only the answer, tool names, blocks and conversation id.

---

## 3. Measured provider behaviour (not marketing copy)

Everything below was produced by this worktree's scripts; the raw logs are in
`docs/ai-assistant/evidence/`.

### 3.1 llm7.io

| Observation | Value | Source |
| --- | --- | --- |
| Base URL | `https://api.llm7.io/v1` | `assistant_provider.py` |
| Model used | `gpt-oss:120b` | same |
| Keyless request | accepted with a placeholder key, no account, no card | `evidence/ai-assistant-remote-provider-20261117.log` |
| Tool calling | `search_catalog` / `search_restaurants` returned with valid JSON arguments | same |
| Arabic reply latency (single turn) | ≈ 1.3 s | same |
| Quota exhaustion (observed) | HTTP 429, body `429 Daily token quota exceeded. Retry after 86894 seconds.` | same |

**Published-vs-observed rate-limit discrepancy.** The provider publishes two
different tables, and neither matched what this deployment observed:

| Source | 1 s | 1 min | 1 hour | Tokens / 24 h |
| --- | --- | --- | --- | --- |
| `docs.llm7.io/limits` (current) — *Free token* row | 1 | 60 | 250 | 100,000 |
| Older docs mirror — *Anonymous* row | 1 | 10 | 60 | 500,000 |
| This deployment, keyless (anonymous) | — | — | — | exhausted at the 100,000-token shape, retry window ≈ 24 h |

Conclusion: the *anonymous* channel is not the "free token" channel, and its
numbers are not documented consistently. The 60/min figure in the mission
brief belongs to the free-token tier; the anonymous tier is 10/min at best and
is additionally capped by a daily token budget. The observed throttle therefore
is **provider-side and quota-shaped**, not a bug in the adapter: the adapter
sends one request per turn, honours `Retry-After`-style `retry after N seconds`
messages, and never retries more than the configured bound.

**The 45 s/IP throttle in the brief is Pollinations, not llm7.io.** Measured
here: `https://text.pollinations.ai/openai` accepts roughly one request per IP
per 45 s and answers `402`/`429` otherwise. This is why the full corpus is run
against Pollinations: it is slower but its per-request budget is not exhausted
after ~100 turns.

### 3.2 Other genuinely free, no-card options checked

| Provider | Free allowance (documented) | Card needed | Keyless | Verdict for a 206-turn corpus |
| --- | --- | --- | --- | --- |
| llm7.io | 100k tokens/24 h anonymous; 1/10/60 r (s/min/h) | No | Yes | ~100 turns/day — insufficient |
| Pollinations | ~1 request / 45 s / IP | No | Yes | sufficient but slow; used for the corpus |
| Cloudflare Workers AI | 10,000 neurons/day; `gpt-oss-120b` ≈ 102 calls/day | No | No (account id + token) | insufficient for 206 turns |
| Groq | documented free tier, `openai/gpt-oss-120b` | No | No | plausible, needs owner token |
| SambaNova | ~20 requests/day on the free tier | No | No | insufficient |
| Cerebras / Gemini / OpenRouter free tiers | request-per-day caps | No | No | insufficient for a 206-turn run in one pass |
| Hugging Face Inference / GitHub Models | small monthly quotas | No | No | insufficient |

None of these can absorb 206 turns *and* a production conversation load for
free. That is a structural property of free tiers, not an integration defect.

### 3.3 Failure handling that was verified

| Behaviour | Result |
| --- | --- |
| Provider `429` with retry hint | surfaced as HTTP 429 + localised Arabic/English message, no order created |
| Provider timeout | bounded by `SOFRA_ASSISTANT_TIMEOUT_SECONDS`; mapped to a timeout failure, no retry storm |
| Provider 4xx/5xx mid-conversation | turn fails, conversation row keeps prior turns; no partial order |
| Retry policy | `evaluate_remote_model.py`: bounded `--max-retries`, exponential `--max-backoff`, `--checkpoint` resume |
| Paid fallback | impossible: `free_only` refuses non-free endpoints and there is no secondary paid profile |

---

## 4. What SOFRA actually sends to a provider

Prompt assembly lives in `assistant_runtime.py` (`_state_prompt`) and
`pydantic_ai_assistant_adapter.py` (`_transcript`). A request contains:

* the fixed system prompt (tool contract, safety rules);
* the customer's own message text, verbatim;
* earlier turns of the same conversation (customer + assistant text);
* derived conversational state: intent, budget, city (only if the customer
  stated them);
* tool results: restaurant/branch names, item names and prices.

It does **not** contain: phone number, name, email, address coordinates, JWT or
session identifiers, OTPs, payment data, order ids belonging to other users, or
any admin/catalog draft data. The tool layer runs with the caller's own
authorisation, so tool results can only ever be the caller's own orders plus
public catalog data.

Residual risk: message text is free-form, so a customer can type personal data
into the chat. That text leaves the deployment. This is inherent to any remote
LLM and must be reflected in the privacy notice; nothing in the code prevents a
customer from typing an address.

**Logging.** Provider failures log a stable event name plus trace id
(`assistant_model_call_failed`, `assistant_provider_rate_limited`) without the
prompt body or the API key. Test and evidence logs in this worktree contain no
secret.

---

## 5. Terms and privacy review — llm7.io

Sources (read 2026-11-17):

* Privacy policy: <https://llm7.io/privacy> (last updated 9 October 2026)
* Terms of service: <https://github.com/chigwell/llm7.io/blob/main/TERMS.md>
  (last updated 15 October 2026)
* Limits: <https://docs.llm7.io/limits>
* Models / capabilities: <https://docs.llm7.io/guides/models-api>

### 5.1 Findings that matter for SOFRA

| Question | Answer in the provider's documents | Consequence for SOFRA |
| --- | --- | --- |
| Commercial / production use | Terms §1: the service is "educational and research-oriented"; "not offered as a managed production inference platform … or a guaranteed direct-access service"; "not for life-critical, safety-critical, emergency, production, or other uses where stable, uninterrupted, or guaranteed model access is required" | **Production customer traffic is outside the stated scope.** |
| Embedding in another product | Terms §3: must not "resell, redistribute, sublicense, broker, white-label, share, pool, proxy, gateway, embed, or otherwise make the Service available to third parties as part of another product … unless we have given prior written approval" | SOFRA acting as a server-side proxy for its customers is exactly this pattern; it needs written approval. |
| Prompt/completion retention | Not stated. The privacy policy covers account data, tokens, usage counters, security logs and optional analytics, and is silent on prompt and completion content | **Cannot be established from the published documents.** |
| Training on customer data | Not stated. Terms §6 grants a licence to process prompts/outputs "solely to operate, secure, troubleshoot, and improve the Service (including safety systems)" | "Improve the Service" is broad; no explicit no-training commitment. |
| Response caching | Terms §1: responses may be temporarily cached "for up to five (5) minutes" | A repeat question can return a cached completion; acceptable for catalog answers, must not be relied on for state. |
| Retention / deletion | Privacy §7: account data while the account exists; deletion within 30 days, backups up to 90 days | Applies to account data; content retention is undefined. |
| Subprocessors / location | Privacy §4: Cloudflare (hosting, storage, networking, security) under its DPA; international transfers under SCCs + UK Addendum. Controller is UK-based (UK GDPR) | Transfer story is documented at the edge; upstream model operators are only alluded to (Terms §8) without being named. |
| Security | Cloudflare edge, TLS in transit; no dedicated certification or encryption-at-rest statement for prompt content | Insufficient for a regulated data-processing claim. |
| Abuse monitoring | Privacy §10 and Terms §13: automated rate-limiting, fraud/abuse detection, discretionary suspension | Availability is discretionary; no SLA. |
| Availability | Terms §9/§10: best-efforts, "as is", no uptime, latency, throughput or model-availability guarantee | Cannot support a customer-facing promise. |
| Rate limits | §3 of this document | Free tier cannot carry production load. |
| Sanctions / end users | Terms §14: the operator must implement controls preventing access from restricted parties | SOFRA would carry that obligation itself. |

### 5.2 Verdict for this provider

* **As a development/experimental provider: acceptable.** No account, no card,
  no customer data beyond a developer's synthetic test corpus.
* **As the production provider for real customer conversations: not
  acceptable today.** Three independent reasons: (a) production use is excluded
  by the terms, (b) embedded/proxied downstream access needs prior written
  approval, (c) retention and training treatment of prompt content is
  unpublished.

**Required owner actions before any production use of llm7.io:**

1. Create a free token at `https://dash.llm7.io` and set
   `SOFRA_ASSISTANT_API_KEY` in the deployment secret store (lifts limits to the
   documented free-token tier; still no card).
2. Request written approval for downstream/embedded use (Terms §3) and ask, in
   the same message, for the prompt/completion retention and training policy.
3. Until (2) is answered, keep the provider in development/staging and keep
   `SOFRA_ASSISTANT_PROVIDER` pointed at whichever provider SOFRA is willing to
   sign terms with.

A cheaper, cleaner alternative that needs no third-party terms review is a
self-hosted open-weights model on infrastructure SOFRA already pays for — out of
scope here because the mission forbids local inference installations.

---

## 6. Alternative-provider evaluation (2026-11-17, closure pass 2)

This pass re-evaluated alternatives against the full closure criteria:
explicitly permitted production use and application embedding; no credit card,
subscription or payment; no local model installation or inference; tool/function
calling and Arabic/Jordanian Arabic; transparent privacy, retention and training
policies. Claims below come from the provider's own documents read on
2026-11-17 (URLs cited), not from marketing summaries.

### 6.1 Groq (GroqCloud)

| Criterion | Finding | Source |
| --- | --- | --- |
| No credit card / subscription / payment | **Likely satisfied for the Free plan, but account creation is required.** The console offers a $0 Free plan; the billing FAQ states a valid payment method is required only *to upgrade* from Free to Developer, and billing occurs only on the Developer tier. Groq does not explicitly state “no card required to use Free” in the same sentence, so a cautious reading is warranted, but no payment is charged and no subscription is required for Free. **Owner action:** create a Groq account and a Free-tier API key. | <https://console.groq.com/settings/billing/plans>, <https://console.groq.com/docs/billing-faqs> |
| Production use and application embedding | **Permitted.** Services Agreement (Last Modified 2026-06-22) governs GroqCloud for developers, businesses and enterprises; §3.1 grants a right to “use Groq’s APIs to integrate the Cloud Services and AI Model Services into your Customer Application and to make the Cloud Services and AI Model Services available to End Users through your Customer Applications”. The services are “not for consumer use” as an end-user product, but embedding in a customer application is the intended use. No clause equivalent to llm7 §1/§3 (production exclusion / written-approval proxy) was found. | <https://console.groq.com/docs/legal/services-agreement> §§1, 3.1, 3.2 |
| Local model installation / inference | **None.** Hosted API. | — |
| Tool/function calling | **Supported.** Production models document local tool calling and JSON mode; `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `llama-3.3-70b-versatile`, `llama-3.1-8b-instant` list tool-use support. | <https://console.groq.com/docs/tool-use/overview>, <https://console.groq.com/docs/models> |
| Arabic / Jordanian Arabic | **Partially evidenced.** Groq hosts multilingual models (GPT-OSS, Qwen, Llama families) and an Arabic/English model (`allam-2-7b`, preview). Modern Standard Arabic is within common multilingual capability; **Jordanian Arabic dialect quality is not guaranteed by documentation and would require corpus measurement on the actual model**. | <https://console.groq.com/docs/models>, model cards |
| Privacy, retention, training (transparency) | **Transparent and favourable, with opt-in controls.** Groq is processor of Customer Data (inputs/outputs) per the DPA; trust FAQ states “Groq does not use customer data to train any models for Groq’s own purposes” and “Groq does not share customer data with the model developers/providers/publishers of the supported models in GroqCloud”. Inputs/outputs may be stored up to 30 days for reliability/abuse logging unless Global ZDR is enabled in Data Controls (or other stated exceptions); ZDR and per-feature retention are documented. Data encrypted in transit (TLS 1.2+) and at rest (AES-256 GCM). The website Privacy Policy explicitly does not govern Customer Data (Cloud Services governed by Services Agreement/DPA). | <https://trust.groq.com/faq>, <https://console.groq.com/docs/legal/services-agreement> §3.4, <https://console.groq.com/docs/legal/customer-data-processing-addendum>, <https://groq.com/privacy-policy> |
| Capacity (free) | **Limited but potentially sufficient for one corpus pass.** Free plan: e.g. 30 RPM, 1,000 RPD, 8,000 TPM, 200,000 TPD per model (documented for `openai/gpt-oss-120b`). 206 turns fit within 1,000 requests/day, but the 8k TPM cap and per-minute pacing must be respected; production traffic would need a paid tier or careful budgeting. | <https://console.groq.com/docs/billing-faqs> |

**Assessment:** Groq is the strongest candidate found. It satisfies production
embedding permission, no-training/processor posture with ZDR, and tool calling,
without card payment for the Free plan. It does **not** fully satisfy the
closure criteria today because (a) an owner-created API key/account is required
(external dependency), (b) Jordanian-Arabic tool-use quality on a specific free
model is not measured, and (c) sustained production capacity on Free is limited.
It is **not rejected**; it is **conditionally viable pending owner key creation
and a measured corpus run**.

### 6.2 Google Gemini API (AI Studio / unpaid tier)

| Criterion | Finding | Source |
| --- | --- | --- |
| Production/embedding and data use (unpaid) | **Rejected for the unpaid tier.** Gemini API Additional Terms state that for Unpaid Services (unpaid quota / no active billing project for API access) Google uses submitted content and responses to provide, improve and develop Google products and services and machine-learning technologies, and human reviewers may read/annotate them; users must not submit sensitive/confidential/personal information. Terms also restrict: “You may use only Paid Services when making API Clients available to users in the European Economic Area, Switzerland, or the United Kingdom.” A billing-linked Paid Service changes data handling but introduces a payment/billing relationship. | <https://ai.google.dev/gemini-api/terms> |
| No credit card / payment | Unpaid access is possible without an active billing account for some use, but that tier is the one with training/review and regional client restrictions; the privacy-compliant production path requires billing. | same |

**Assessment: rejected** for this mission's combination of production embedding
and customer-conversation privacy on a no-payment tier.

### 6.3 SambaNova Cloud

| Criterion | Finding | Source |
| --- | --- | --- |
| No card (free tier) | Free tier applies when no payment method is linked (rate-limits docs), though plans/billing pages also describe adding a payment method for paid credits; official pages are not perfectly consistent. | <https://docs.sambanova.ai/docs/en/models/rate-limits>, <https://cloud.sambanova.ai/plans> |
| Capacity | **20 requests/min, 20 requests/day, 200,000 tokens/day per model** on the free tier — far below 206 turns in a day and unsuitable for production traffic. | rate-limits docs |
| Privacy/retention/training for API prompts | **Not transparently stated** in the sources reviewed (privacy/terms examined cover site/service in general; no clear no-training/retention statement for API prompt content comparable to Groq's). | <https://sambanova.ai/cloud-end-user-license-agreement>, privacy materials reviewed |

**Assessment: rejected** — insufficient capacity and insufficiently transparent
API data policy for the stated criteria.

### 6.4 OpenRouter (free `:free` models)

| Criterion | Finding | Source |
| --- | --- | --- |
| Production suitability | FAQ states free models “are usually not suitable for production use”. | <https://openrouter.ai/docs/faq> |
| Privacy/retention/training | **Provider- and model-dependent.** OpenRouter documents policy tiers (ZDR, Safety Retention, Retention and Training) and states some providers may train on inputs depending on model/policy; it does not use inputs/outputs for its own training. A single transparent, uniform guarantee for free routed models is not available. | <https://openrouter.ai/privacy>, <https://openrouter.ai/docs/guides/privacy/provider-logging>, <https://openrouter.ai/docs/guides/features/zdr> |
| Capacity | 20 RPM / 50 RPD (1,000 RPD only after a $10 purchase, which is a payment). | pricing/limits docs |

**Assessment: rejected** — not suitable for production per provider guidance,
policy not uniform/transparent across free models, and capacity too low without
payment.

### 6.5 Cloudflare Workers AI

Account and token required (owner action); 10,000 neurons/day free allocation
(~102 calls/day for `gpt-oss-120b` class models) is insufficient for 206 turns
in one pass and marginal for production. Tool calling and Arabic depend on model
choice. Data handling is documented under Cloudflare's platform terms but was
not fully evaluated to the same depth here because capacity and account
provisioning already block the no-owner-action path. **Not selected** for this
closure pass; remains a possible owner-provisioned option subject to separate
terms review.

### 6.6 Overall conclusion (alternatives)

No provider was found that satisfies **every** criterion simultaneously without
any owner action: the closest (Groq, Free plan) still requires an account/API
key and has unmeasured Jordanian-dialect quality and limited free capacity.
Providers that avoid account creation either prohibit production/embedded use,
train on or review unpaid data, lack transparent API data policies, or lack the
capacity to complete the corpus. Accordingly WS5/WS6 remain blocked on an
external dependency (owner-provisioned, policy-compliant free key and the time
quota to run the corpus) rather than on missing code.

## 7. Reproduction

Keyless provider behaviour (no secret in the command):

```bash
cd backend
.venv/Scripts/python.exe scripts/probe_remote_assistant.py --provider llm7
.venv/Scripts/python.exe scripts/probe_remote_assistant.py --provider pollinations
```

Provider profile tests:

```bash
cd backend
TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test' \
SOFRA_TESTING=1 .venv/Scripts/python.exe -m pytest tests/test_assistant_provider_remote.py -q
```

Full-corpus evaluation (resumable):

```bash
cd backend
TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test' \
SOFRA_TESTING=1 \
SOFRA_ASSISTANT_PROVIDER=pollinations SOFRA_ASSISTANT_FREE_ONLY=true \
SOFRA_ASSISTANT_ANONYMOUS_FREE=true \
.venv/Scripts/python.exe -u scripts/evaluate_remote_model.py \
  --cases evals/assistant_conversations.json --all-turns --longest-first \
  --interval 12 --max-retries 6 --max-backoff 30 \
  --checkpoint ../docs/ai-assistant/evidence/wip/full-ckpt.json
```

Real multi-turn conversation over the public API:

```bash
cd backend
.venv/Scripts/python.exe scripts/capture_assistant_conversation.py \
  --base-url http://127.0.0.1:8001 --phone <seeded-customer> --password <seeded-password> \
  --interval 48 --output ../docs/ai-assistant/evidence/wip/conversation-real.json
```
