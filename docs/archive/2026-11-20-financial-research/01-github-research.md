# SOFRA Financial Infrastructure — Phase 2 Open-Source Research

Date: 2026-11-20. Research only; **no repository was copied, forked, vendored or added as a dependency**.
All findings are evidence-based (public repository pages, official vendor pages, ISO 4217 references).
Activity/star figures are approximate snapshots observed during this research and must be re-checked before any adoption decision.

## 1. Evaluation criteria applied

For every candidate: maintenance activity, release cadence, contributor base, license/commercial-use restrictions,
security history, architecture/stack, database and transaction model, idempotency/concurrency handling, tests,
documentation, production suitability, SOFRA integration complexity, and a final decision
(`reuse` / `adapt patterns only` / `own implementation` / `reject`).

Popularity was **not** used as a recommendation reason.

## 2. Structured comparison matrix

| Project | Activity / maintenance | License | Stack / DB | Relevant strength | Idempotency & concurrency | Tests / docs | Production suitability | SOFRA integration | Decision |
|---|---|---|---|---|---|---|---|---|---|
| `getlago/lago` (~10.8k★, active through Nov 2026; Lago-front updated Nov 15 2026) | Actively maintained; company-backed; 845+ commits | **AGPL-3.0** (network use triggers source-disclosure obligations; Premium features are separate) | Go/Ruby/Rails + TypeScript, Postgres + ClickHouse | Usage metering, invoicing, payment orchestration, event dedup by `transaction_id`, atomic event batches | Dedup by external event id; async workers | Good docs; broad test suite | Mature for **usage-based SaaS billing**, not marketplace COD/settlements | Wrong domain (metering/subscriptions); heavy multi-service deployment; AGPL friction | **Reject as dependency; adapt idempotent event-ingestion pattern only** |
| `killbill/killbill` (~5.9k★, 34 releases in 2026, active Nov 2026) | Very active since 2010; large contributor base | **Apache-2.0** (permissive) | Java + MySQL/MariaDB/Postgres, plugin architecture | Subscription/invoice/payment lifecycle, multi-gateway plugins, dunning | External keys are unique per tenant → safe retries; plugin-based payment state machine | Extensive docs and integration tests | Production-proven at large scale for subscription billing | Java service would duplicate SOFRA order domain; no COD/courier/marketplace settlement model | **Adapt patterns only** (external-key idempotency, payment state machine, plugin boundary) |
| `juspay/hyperswitch` (~42–45k★, ~546 PRs merged in 61 days to Nov 2026) | Extremely active; Juspay-backed; 150+ engineers | **Apache-2.0** | Rust, PCI-oriented, 90+ self-host connectors, vault, routing, reconciliation | Best-in-class payment orchestration reference: routing, retries, reconciliation, connector abstraction | Connector-level idempotency, webhook/event handling, PCI vault patterns | Strong docs; large test surface | Production-grade orchestrator, but a **separate platform**, not a library | Deployment footprint huge; Jordan connector/settlement eligibility unverified; would make SOFRA dependent on another service | **Adapt architecture only** (adapter boundary, retry/timeout policy, webhook normalization, reconciliation model); do not deploy |
| `formancehq/ledger` (~1.4k★, v3 RC releases through Nov 2026) | Active; company-backed | **MIT** | Go, Postgres historically; v3 adds Raft + Pebble deterministic FSM | Atomic multi-posting double-entry, immutable append-only log, tamper-evident chain, Numscript DSL, multi-asset | Raft consensus, deterministic FSM, atomic transactions | Good technical docs (`docs/technical/architecture/overview.md`) | Strong ledger engine, but v3 is RC and introduces an additional consensus/storage layer | Different language; would add a second source of truth alongside SOFRA Postgres | **Adapt invariants only** (balanced postings, append-only entries, reversal corrections, tamper-evident hashing) |
| `tigerbeetle/tigerbeetle` (~17.3k★, ~12.9k commits, active Nov 2026) | Very active; Zig; deterministic simulation testing | **Apache-2.0** | Purpose-built Zig financial DB, fixed 128-bit IDs, integer minor units | Double-entry enforced at storage layer; excellent safety literature | Batch transfers, strict idempotency IDs, deterministic simulation tests | Excellent docs and design articles | Excellent for high-throughput transfer hot path; **requires a sidecar DB** | New infrastructure, no relational joins with orders/settlements; overkill at SOFRA scale | **Study only; own ledger in Postgres** |
| `apache/fineract` (~1.16.1 docs build Oct 2026, ASF governance) | Long-lived ASF project, broad contributor base | **Apache-2.0** | Java/Spring Boot, MySQL/Postgres, Liquibase | Core banking: GL, journal entries, accounting periods, approvals, RBAC, scheduled jobs | Mature transactional model; auditor-friendly | Very extensive docs | Production core banking, but designed for loan/savings institutions | Massive domain mismatch; embedding it would dominate SOFRA architecture | **Adapt chart-of-accounts / period / approval patterns only** |
| `medusajs/medusa` (active Nov 2026; v2 modular) | Active; company-backed | **MIT** | Node/TypeScript, modular payment module + provider packages | Clean `AbstractPaymentProvider` concept, workflow retries/rollbacks, multi-provider config | Known concurrency caveat (open issue #17865 on provider-customer recovery) | Strong docs; issue history exposes real edge cases | Production e-commerce framework, but **Node** and cart-centric | Would duplicate SOFRA order domain and add JS runtime coupling | **Adapt provider-adapter interface and retry/workflow patterns only** |
| `solidusio/solidus` (~5.3k★, v4.8, Q3 2026 roundup, two coordinated security releases) | Mature, active, multiple maintainers | **BSD-3-Clause** | Ruby/Rails, ActiveMerchant-style gateway (`authorize/capture/void/credit`) | Payment method abstraction, payment state transitions, store credit/adjustments, security release process | ActiveRecord transactions; gateway patterns | Mature guides + security policy | Solid e-commerce framework, but Ruby and store-centric | Domain overlap with orders; no marketplace settlement/COD custody | **Adapt gateway method names/state-machine vocabulary only** |
| `actualbudget/actual` (~30k★, active Oct 2026) | Very active, but local-first personal budgeting | **MIT** | TypeScript/Node, local-first CRDT sync | Personal envelope budgeting UX | Not designed for multi-user atomic financial posting | Good docs | Not a backend financial system | No multi-tenant authorization/ledger APIs; wrong domain | **Reject** |
| `hyperledger/fabric` (Fabric-X SIGMOD 2026 work, Fabric v3 SmartBFT) | Highly active, enterprise blockchain | **Apache-2.0** | Go, permissioned blockchain, CouchDB/LevelDB | BFT settlement, external auditability across organizations | Execute-order-validate, endorsement policies | Extensive docs | Appropriate for **multi-organization settlement networks**, not internal books | Massive operational overhead; SOFRA is a single operator; no benefit over append-only Postgres ledger | **Reject for this phase** |
| `arrobalytics/django-ledger` (~1.4k★, ~1k commits) | Moderate maintenance | **GPL-3.0** (copyleft; distribution implications) | Django/Python, hierarchical CoA, journal entries, financial statements | Closest conceptual match to the needed double-entry model in Python | Django ORM transactions; not designed for high-concurrency marketplace posting | Docs + financial statement tests | Framework foundation, not an automation engine (maintainer's own description) | Would require Django alongside FastAPI; GPL friction | **Adapt CoA/journal concepts only; no code reuse** |
| `svix/svix-webhooks` (~3.5k★, active) | Active, company-backed | **MIT** | Rust dispatcher, multi-language SDKs | Signed webhooks, replay protection via timestamp freshness, retries, event catalog | Signature verification + replay-window guidance | Good docs | Production-grade **outbound** webhook delivery | SOFRA mainly needs **inbound provider webhook verification**, a much smaller problem | **Adapt signature/replay guidance only; implement inbound verification in-app** |
| `frain-dev/convoy` (~2.9k★, updated Nov 2026) | Effectively wound down per Svix's comparison; project now small side project | **Elastic License v2.0** (source-available, **not OSI**) | Go, Postgres + Redis | Inbound + outbound webhook gateway, HMAC, retries | Gateway-level dedup/retries | Docs available | Operational risk; license not OSI | Adds two services and a non-OSI license | **Reject** |
| `checkmarble/marble` (~618★, active) | Active, company-backed | License shown on repo page; must be verified before adoption | Go backend + decision engine | Rule-based fraud/AML, sanctions screening, case management | Decision-engine semantics | Docs available | Could be a future fraud module | Out of scope for core correctness; external service | **Defer; implement deterministic in-app risk flags now** |
| `hyperswitch-reconciliation` (~14★, active Nov 2026) | Niche, small contributor base | Apache-2.0 | Rust, PSP/bank reconciliation framework | 3-way matching reference | Not yet independently validated | Thin docs | Reference quality only | Wrong scale/complexity | **Adapt matching concepts only** |

Additional small repositories found in topic searches (`HelaLedger`, `ledger` event-sourcing examples, `multi-processor-reconciliation`, `bank-reconcile`, etc.) are portfolio/reference projects with 0–4 stars and no production evidence. They are **not** candidates for dependency or code reuse.

## 3. Jordan payment-provider reality check (verified before any design decision)

| Provider | Evidence observed | Eligibility conclusion |
|---|---|---|
| **Amazon Payment Services** (formerly PayFort) | Official `where-we-are` page lists **Jordan** among 9 MENA countries. Official pricing page shows Jordan-specific rates: **1.5% + JOD 0.10 per transaction**, **JOD 21** fixed monthly fee, **JOD 0.05** per attempted transaction for Protect Plus, **JOD 1.00** per installment transaction. | Viable *candidate* for JOD settlement. **Merchant onboarding, contract, settlement currency/timing and current ownership must be re-verified**: PayTabs announced acquisition of APS MENA on 2026-09-07 (The Paypers / FintechFutures); completion status not publicly confirmed in this research. |
| **Stripe** | Official `stripe.com/global` supported-country list contains no Jordan entry (checked 2026-11-20); third-party 2026 comparisons agree. | **Not available** for a Jordan-registered merchant account. Do not design a live Stripe dependency. |
| **PayPal** | Third-party Jordan guide states Jordanian accounts are **send-only** for receiving business payments. PayPal's official *payouts* feature table does list Jordan, but that is a payout-recipient capability, **not** merchant acceptance. Sources conflict. | **Unverified / do not assume**. Requires direct PayPal merchant-onboarding confirmation. |
| **Tap Payments** | Public pages show MENA coverage, PCI DSS Level 1, "6 GCC markets with regulatory approvals" and 20+ payment methods; Jordan-specific licensing, JOD settlement and fee schedule are not published on the pages reviewed. | **Unverified for Jordan**. Must obtain written confirmation before adapter work. |
| **COD (cash on delivery)** | No external provider required; cash custody and reconciliation are handled by SOFRA courier operations. | Available now; the only online-independent payment method that can be fully implemented and tested without external approval. |

**Currency policy fact:** ISO 4217 assigns JOD 3 minor decimal units (code 400). All money must be stored and calculated with exact decimal/integer minor-unit arithmetic; no floats. Provider amounts must be validated against the configured currency exponent (e.g. APS JOD 3dp) before acceptance.

## 4. Overall decision

1. **No new OSS dependency is justified.** The candidates are either wrong-domain, copyleft/non-OSI, a separate service/platform, or a ledger engine that would create a second source of truth. Adding them would increase integration and operational risk without solving SOFRA's COD, commission, settlement and custody requirements.
2. **Build the KORSERA financial core in SOFRA's existing FastAPI/SQLAlchemy/Postgres stack**, reusing the documented *patterns* above: adapter boundary and retry semantics (Hyperswitch/Medusa/Solidus), external-id idempotency (Kill Bill/Lago), immutable balanced postings and reversals (Formance/TigerBeetle/django-ledger), signed+timestamped webhook verification (Svix), period/approval concepts (Fineract).
3. **No code was copied.** All licenses permit studying architecture; where a license is restrictive (AGPL/GPL/ELv2) even code copying is avoided.
4. **Provider adapters remain fail-closed** until a human approves provider onboarding and credentials. COD and internal ledger/accounting work does not depend on any provider.

## 5. Sources consulted (representative)

- https://github.com/getlago/lago , https://github.com/getlago/lago-api
- https://github.com/killbill/killbill , https://killbill.io/about-open-source-software , https://killbill.github.io/slate
- https://github.com/juspay/hyperswitch , https://juspay.io/blog/what-is-juspay-hyperswitch-open-source-payment-orchestration
- https://github.com/formancehq/ledger , https://www.formance.com/platform/ledger , https://github.com/formancehq/ledger/blob/main/docs/technical/architecture/overview.md
- https://github.com/tigerbeetle/tigerbeetle , https://tigerbeetle.com
- https://github.com/apache/fineract , https://fineract.apache.org/docs/stable
- https://github.com/medusajs/medusa , https://github.com/medusajs/medusa/issues/17865
- https://github.com/solidusio/solidus , https://solidus.io/blog
- https://github.com/actualbudget/actual
- https://github.com/hyperledger/fabric , https://www.lfdecentralizedtrust.org/blog/the-hyperledger-fabric-x-roadmap
- https://github.com/arrobalytics/django-ledger
- https://github.com/svix/svix-webhooks , https://github.com/frain-dev/convoy
- https://github.com/checkmarble/marble
- https://www.iso.org/iso-4217-currency-codes.html , https://docs.payrails.com/docs/resources/currency-codes
- https://stripe.com/global
- https://paymentservices.amazon.com/where-we-are , https://paymentservices.amazon.com/pricing
- https://www.paypal.com/ (Jordan merchant guidance), https://startglobal.co/us/international/jordan/paypal
- https://www.tap.company/en-us
- https://thepaypers.com/mergers-aquisitions-and-investments/news/paytabs-group-acquires-amazon-payments-mena-for-over-usd-100-million
