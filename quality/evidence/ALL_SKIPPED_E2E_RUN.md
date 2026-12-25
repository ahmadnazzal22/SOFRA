# All previously skipped Playwright tests — orchestrated local run

**Result:** FAIL  
**Run id:** `f2c4872cd70a`  
**Recorded:** 2026-12-25T02:32:41.047832+00:00

## Scope and safety

- Full suite discovery (read-only `npx playwright test --list`): 43 tests in 13 files.
- Orchestrated selection: 7 Phase A spec files (24 tests) + 1 Phase B test + 1 Phase C test = 26 discovered/executed.
- Baseline-skipped tests verified passed: 17/20; no test assertion, skip condition or authentication logic was edited.
- Identities, passwords, TOTP secrets/codes, JWT/OTP/MFA keys and tokens were generated in memory for this run only. No value is written to evidence.
- No real customer/payment credential, real card, real money, external provider account, shared database, Docker volume or reserved port was used. No Git write operation was performed.

## Exact counts

| Phase | Scope | Discovered | Executed | Passed | Skipped | Failed |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A | 7 credential-gated spec files | 24 | 24 | 21 | 0 | 3 |
| B | finance-dashboard-synthetic.spec.ts | 1 | 1 | 1 | 0 | 0 |
| C | linked-order-journey.harness.py | 1 | 1 | 1 | 0 | 0 |
| **Total** | orchestrated phases | 26 | 26 | 23 | 0 | 3 |

Baseline previously skipped: **20**; verified passed: **17**; unverified: **3**.

## Commands (secret values represented by placeholders)

### phase-A/B backend

```text
C:\dev\SOFRA\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 65260
```

### phase-A/B Next

```text
C:\Program Files\nodejs\node.EXE C:\dev\SOFRA\node_modules\next\dist\bin\next start --hostname 127.0.0.1 --port 65261
```

### phase-A Playwright

```text
C:\Program Files\nodejs\npm.CMD exec playwright -- test tests/e2e/a11y.spec.ts tests/e2e/auth.spec.ts tests/e2e/conversation.spec.ts tests/e2e/customer-order-lifecycle.spec.ts tests/e2e/mfa-expiry.spec.ts tests/e2e/navigation.spec.ts tests/e2e/responsive.spec.ts --reporter=json --output quality/evidence/all-skipped-artifacts/A
```

### phase-B Playwright

```text
C:\Program Files\nodejs\npm.CMD exec playwright -- test tests/e2e/finance-dashboard-synthetic.spec.ts --reporter=json --output quality/evidence/all-skipped-artifacts/B
```

### phase-C harness

```text
C:\dev\SOFRA\backend\.venv\Scripts\python.exe C:\dev\SOFRA\backend\tests\linked_order_journey_harness.py
```

Phase A environment: `SOFRA_BASE_URL`, `SOFRA_BACKEND_URL`, `SOFRA_TEST_PHONE=<generated>`, `SOFRA_TEST_PASSWORD=<generated>`; no MFA or linked variables.

Phase B environment: `SOFRA_BASE_URL`, `SOFRA_BACKEND_URL`, `SOFRA_TEST_PHONE=<generated-admin>`, `SOFRA_TEST_PASSWORD=<generated>`, `SOFRA_TEST_MFA_CODE=<fresh-totp>`; no linked variables.

Phase C environment: clean process environment with no `SOFRA_BASE_URL` and no `SOFRA_TESTING`; the unchanged harness created its own ephemeral cluster and tokens.

## Evidence artifacts

- `quality/evidence/all-skipped-orchestrator-console.log`
- `quality/evidence/all-skipped-B-playwright.json`
- `quality/evidence/all-skipped-A-playwright.json`
- `quality/evidence/all-skipped-A-backend.log`
- `quality/evidence/all-skipped-next.log`
- `quality/evidence/ALL_SKIPPED_E2E_RESULTS.json`
- `quality/evidence/all-skipped-C-harness.log`

## Linked order

Order printed by the harness: `f0316021-555a-4e0a-a8c2-1f0b25fb9fb4`  
Harness detail: status=accepted, total=1.250, events=2

## External prerequisites remaining

- 3 baseline-skipped tests were not verified as passed

## Error

```text
3 baseline-skipped tests were not verified as passed
```
