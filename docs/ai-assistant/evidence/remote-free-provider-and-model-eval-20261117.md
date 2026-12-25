# Remote free provider + real model evaluation — 2026-11-17

## Why this file exists

Workstream 5 requires remote inference with no local model, no paid subscription,
no credit card and no hidden billing. Earlier attempts only produced a
provider-neutral configuration with no eligible provider, because the well-known
free tiers (Groq, Gemini, Cerebras, OpenRouter, Cloudflare) all require an
account/API key that this session does not own. A keyless, cardless,
OpenAI-compatible endpoint was then located and probed directly, so this file
records what is genuinely verified versus what remains an external limit.

## Provider probed (anonymous free tier)

| Property | Observed value |
| --- | --- |
| Endpoint | `https://text.pollinations.ai/openai` (OpenAI-compatible `/chat/completions`) |
| Credential | none required (no signup, no card) — response reports `user_tier: "anonymous"` |
| Served model | `gpt-oss-20b` (requested alias `openai-fast`) |
| Inference location | remote; nothing installed or executed locally |
| Observed quota | **1 reply every 45 seconds per IP**; the provider answers HTTP 402 `{"code":"FREE_LIMIT", ...}` when exceeded |
| Paid fallback | not implemented; the code cannot route to a paid endpoint |
| Terms/privacy | provider-operated; only test-fixture catalog data and a customer-style Arabic question are sent — no PII, tokens, or credentials |

Direct probe evidence (first call, anonymous tier):

```
{"id":"pllns_67a1...","choices":[{"message":{"role":"assistant","content":"ok"}}],
 "model":"gpt-oss-20b","usage":{...},"user_tier":"anonymous"}
```

Quota-refusal evidence from the SOFRA adapter path:

```
AssistantProviderRateLimited
  cause: ModelQuotaExceededError status_code: 402
  body: {"code": "FREE_LIMIT",
         "message": "Free limit reached: 1 reply every 45 seconds per IP. Retry after 23s,
                     or get unlimited replies with a pollen key at https://enter.pollinations.ai/?ref=classic"}
```

The refusal is mapped to `AssistantProviderRateLimited`, is **not retried**, is
**not** re-routed to any other provider, and the HTTP route answers `429` with
`Retry-After: 60` (verified in `tests/test_assistant_order_http_lifecycle.py`).
That is fail-closed behaviour, not a fabricated success.

## SOFRA configuration used

```
SOFRA_ASSISTANT_PROVIDER=openai-compatible
SOFRA_ASSISTANT_FREE_ONLY=true
SOFRA_ASSISTANT_ANONYMOUS_FREE=true      # keyless anonymous tier; no credential exists
SOFRA_ASSISTANT_MODEL=openai-fast
SOFRA_ASSISTANT_BASE_URL=https://text.pollinations.ai/openai
SOFRA_ASSISTANT_TIMEOUT_SECONDS=45
```

Validation that is enforced before any request (`tests/test_assistant_provider_remote.py`,
18 tests): free-only flag required, model required, credential required unless the
anonymous-free profile is explicitly enabled, base URL must be non-loopback HTTPS
without embedded credentials or query strings, timeout must be 1–120 s, and the
local Ollama path still requires loopback. No credential ever leaves the server and
none appears in logs, responses or the Flutter app.

## Real model evaluation on the SOFRA Arabic corpus

Script: `backend/scripts/evaluate_remote_model.py` (reproducible; labels unchanged —
`label_changes: "none"`). Corpus: `backend/evals/assistant_conversations.json`,
first customer turn of the first 8 cases. Deterministic baseline for the same subset
is computed with `scripts.evaluate_assistant_nlu.build_observations`.

Raw evidence: `remote-model-eval-20261117.json`, console log
`remote-model-eval-20261117.log`.

| Metric | Real remote model (`gpt-oss-20b` via anonymous free tier) | Deterministic baseline |
| --- | --- | --- |
| Cases evaluated | 8 | 8 |
| Exact tool-set matches | 8 / 8 | 8 / 8 |
| Mean tool-selection precision | 1.0 | 1.0 |
| Mean tool-selection recall | 1.0 | 1.0 |
| Completed turns | 5 / 8 (62.5 %) | 8 / 8 (offline) |
| Failure category | `AssistantProviderRateLimited` (free tier 1 reply / 45 s) | none |
| Latency median (completed turns) | 6 225.9 ms | n/a |
| Latency p95 (completed turns) | 8 744.1 ms | n/a |

Per-case detail (expected vs emitted tools):

| Case | Expected | Emitted | Completed | Latency ms |
| --- | --- | --- | --- | --- |
| `recommendation_with_accumulating_preferences` | `search_catalog` | `search_catalog` | yes | 5 867.9 |
| `indirect_request_and_exclusion` | `search_catalog` | `search_catalog` | yes | 7 652.0 |
| `budget_then_filling_preference` | `search_catalog` | `search_catalog` | yes | 5 773.2 |
| `restaurant_search_then_comparison` | `search_restaurants` | `search_restaurants` | yes | 6 225.9 |
| `item_correction_preserves_request` | `search_catalog` | `search_catalog` | yes | 8 744.1 |
| `quantity_change_without_order_write` | `search_catalog` | `search_catalog` | no (rate limit) | 6 145.7 |
| `referential_followup_one_item` | `search_catalog` | `search_catalog` | no (rate limit) | 4 504.7 |
| `item_modifier_change` | `search_catalog` | `search_catalog` | no (rate limit) | 9 212.2 |

The five completed turns are the full production path: the remote model chose a
read-only SOFRA tool, `execute_tool` ran it against `sofra_test`, the model received
the real catalog output and produced an Arabic answer. So **remote tool calling is
verified with the real provider**, and **the model never had access to
`create_order`** (the typed tool set is fixed).

## What the 45-second limit means (honest limitation)

One tool-using turn needs at least two provider replies (tool call, then final
answer). At one reply per 45 seconds per IP, back-to-back tool turns intermittently
hit HTTP 402, which is why 3 of 8 cases did not complete. This is a provider-tier
limit, not a SOFRA defect, and it cannot be removed by code without violating the
no-paid rule. Consequences:

* Quality/performance numbers above are real but cover 8 single-turn cases, not the
  full 80-case / multi-turn corpus. Full-corpus tool-selection, context-retention and
  long-conversation metrics are **not measured** and must not be inferred from this.
* Sustained production use needs a higher free allowance. The provider offers a free
  account key (GitHub sign-in, no card) that removes the per-IP throttle. That is an
  **owner action**: create the key, then set `SOFRA_ASSISTANT_API_KEY` server-side and
  drop `SOFRA_ASSISTANT_ANONYMOUS_FREE`. No code change is needed, no payment is
  introduced and no paid endpoint exists to fall back to.

## Reproduction commands

```bash
# from backend/, with TEST_DATABASE_URL pointing at sofra_test
python scripts/probe_remote_assistant.py --message "بدي برغر من الكتالوج، شو عندكم؟"
python scripts/evaluate_remote_model.py --limit 8 --interval 46 \
  --output ../docs/ai-assistant/evidence/remote-model-eval-20261117.json
```
