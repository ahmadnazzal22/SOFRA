# KORSERA Phase 9 — Live B3/B5 Verification Runbook

**Generated:** 2026-11-21  
**Status:** PREPARED — **NOT EXECUTED** (requires owner-provided authorized non-production environment and accounts)

This runbook makes the live variants of B3 (authenticated browser) and B5 (populated finance dashboard) a small, concrete hand-off. It does **not** use or assume any real/production account. The already-passing synthetic local runs remain valid as implementation evidence only; they do not close the live statuses.

---

## 1. Inputs that must be supplied by the owner (no values are stored here)

| Input name | Purpose | Source / constraints |
|---|---|---|
| `SOFRA_BASE_URL` | Frontend base URL of the authorized **non-production** environment | Owner-supplied staging URL; never a production URL |
| `SOFRA_BACKEND_URL` | Backend base URL for that same environment | Owner-supplied; must match `SOFRA_BASE_URL` environment |
| `SOFRA_TEST_PHONE` | Authorized test account phone | Dedicated test account created by owner; not a customer/admin production identity |
| `SOFRA_TEST_PASSWORD` | That account's password | Injected into process environment only; never printed or committed |
| `SOFRA_TEST_MFA_CODE` | One-time TOTP code for the admin account | Generated from the owner-managed authenticator at run time; single use |
| `SOFRA_TEST_PHONE` (second account) | Non-admin account for RBAC isolation check | Owner-supplied synthetic customer/owner account; must receive HTTP 403 on finance APIs |
| Ledger fixture | ≥12 balanced synthetic journals + approved chart in the target environment | Loaded by owner into the **authorized non-production** database; no production financial data |
| Global role catalogue | `customer`, `courier`, `admin` rows | Same catalogue as `backend/app/scripts/seed_global_roles.py`; owner confirms it exists on target |
| OTP channel decision | Console-only (local/dev) or provider-backed | Console-only is **not** acceptable for a live run; owner selects provider-backed OTP or authorizes a named test flow |

All values are injected at run time from the owner's secret manager. No value is written into this repository, any report, or any log.

---

## 2. Preflight (read-only, before any browser run)

```powershell
# Confirm the target is the authorized non-production environment.
curl.exe -sS "$env:SOFRA_BACKEND_URL/health"
curl.exe -sS "$env:SOFRA_BASE_URL/signin" -o NUL -w "%{http_code}`n"

# Confirm required variables are present without echoing values.
python -c "import os,sys; n=['SOFRA_BASE_URL','SOFRA_BACKEND_URL','SOFRA_TEST_PHONE','SOFRA_TEST_PASSWORD','SOFRA_TEST_MFA_CODE']; print({k:bool(os.getenv(k)) for k in n}); sys.exit(0 if all(os.getenv(k) for k in n) else 1)"
```

Stop if any check fails. Do not fall back to a production URL or a minted token.

---

## 3. B3 — live authenticated browser run

### 3.1 Steps

1. Sign in through the real UI at `/signin` using the owner-provided account; complete the OTP/MFA challenge exactly as a user would.
2. Confirm the redirect to the Arabic RTL conversation, `lang=ar`, `dir=rtl`.
3. Run the existing real-BFF spec unchanged:

```powershell
$env:SOFRA_BASE_URL = "<owner-supplied non-production URL>"
npm exec playwright -- test tests/e2e/auth.spec.ts --reporter=list 2>&1 |
  Tee-Object -FilePath quality\reports\live-auth-browser.log
```

4. Expected: **5 passed**, exit 0. No skip, no test edit, no credential in the command line.
5. Record the run URL, account identifier (not the secret), environment name and timestamp in `quality/reports/live-auth-summary.json`.

### 3.2 Evidence after completion

- `quality/reports/live-auth-browser.log` — Playwright output with 5 passed.
- `quality/reports/live-auth-summary.json` — environment, account label, timestamp, exit code, pass count.
- Owner-provided environment identifier and approval reference.

---

## 4. B5 — live populated finance dashboard run

### 4.1 Steps

1. Confirm the target environment contains the approved chart and at least **12 balanced synthetic journals**; verify with a read-only API call using the authorized admin session:

```powershell
curl.exe -sS -H "Authorization: Bearer <session token from the real login>" `
  "$env:SOFRA_BACKEND_URL/api/console/finance/reports/trial-balance"
# Expect balanced=true and a non-zero balanced journal count.
```

2. Run the existing spec unchanged:

```powershell
$env:SOFRA_BASE_URL = "<owner-supplied non-production URL>"
$env:SOFRA_BACKEND_URL = "<owner-supplied non-production URL>"
npm exec playwright -- test tests/e2e/finance-dashboard-synthetic.spec.ts --reporter=list 2>&1 |
  Tee-Object -FilePath quality\reports\live-finance-browser.log
```

3. Expected: **1 passed**, exit 0; all ten finance endpoints HTTP 200; search, sort, pagination and drill-down PASS.
4. With the owner-provided non-admin account, confirm a finance API request returns **HTTP 403** (RBAC isolation). Record the status only — no account secret.
5. Record environment, fixture identifier, timestamps and exit code in `quality/reports/live-finance-summary.json`.

### 4.2 Evidence after completion

- `quality/reports/live-finance-browser.log` — Playwright output with 1 passed.
- `quality/reports/live-finance-summary.json` — 10 endpoints 200, RBAC 403, fixture label, exit code.
- Trial-balance read-only response summary (balanced, journal count) with no customer data.

---

## 5. What I will do immediately after the inputs arrive

1. Verify presence/length/uniqueness of injected values without printing them.
2. Run **only** the approved item's commands above; no other blocker is touched.
3. Save the logs and JSON summaries under `quality/reports/`.
4. Re-run only the affected test spec(s); preserve all prior gate evidence.
5. Update the B1–B9 matrix, `KORSERA_PHASE_9_FINAL_CLOSURE_EVIDENCE.md`, the delivery index and the acceptance report.
6. Re-run the Unified Quality Gate once, then update the final reports. `PHASE 9: CLOSED` is still not claimed until every human approval (B6/B9) and remaining blocker is genuinely satisfied.

---

## 6. Safety statement

No production account, real customer data, shared/dev/prod database migration, container, volume, port or infrastructure change is performed by this runbook without explicit written approval. No secret value is printed, generated into a report or committed here.
