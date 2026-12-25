# SOFRA Targeted Verification of Unused-File Candidates
Date: 2026-12-12
Constraint: read-only verification. No file was deleted, moved, or modified.

## Classifications used
- `SAFE_TO_DELETE_PENDING_OWNER_APPROVAL`
- `KEEP`
- `NEEDS_MORE_EVIDENCE`

## 1. Root loose files

KEEP (historical/test evidence; no deletion recommended):
- backend_full_run.log — full backend test run output.
- backend_full_run2.log — second full backend test run output.
- backend_targeted.log — targeted test run output.
- finance_exit.txt — finance test exit marker.
- finance_run.log — finance run log.
- finance_run2.log — second finance run log.
- main_backend_exit.txt — backend exit marker.
- main_backend_exit2.txt — second backend exit marker.
- main_backend_final.log — final backend run log.
- main_backend_final2.log — second final backend run log.
- main_backend_final_exit.txt — final backend exit marker.
- main_backend_final2_exit.txt — second final backend exit marker.
- main_backend_run.log — backend run log.
- main_backend_run2.log — second backend run log.
- mfa_backend.log — MFA backend evidence.
- mfa_frontend.log — MFA frontend evidence.
- playwright_exit.txt — playwright exit marker.
- playwright_google_fix.txt — playwright run after google fix.
- playwright_midnight.txt — playwright run from midnight.
- playwright_redesign_final_subset.txt — subset of redesign playwright run.
- playwright_redesign_final_subset2.txt — second subset of redesign playwright run.
- playwright_redesign_rerun.txt — redesign playwright rerun.
- playwright_run.log — playwright run log.
- pw_run.log — playwright run log.
- synthetic_exit2.txt — synthetic exit marker 2.
- synthetic_exit3.txt — synthetic exit marker 3.
- synthetic_exit4.txt — synthetic exit marker 4.
- synthetic_exit5.txt — synthetic exit marker 5.
- synthetic_finance.log — synthetic finance run log.
- synthetic_finance2.log — second synthetic finance run log.
- synthetic_finance3.log — third synthetic finance run log.
- synthetic_finance4.log — fourth synthetic finance run log.
- synthetic_finance5.log — fifth synthetic finance run log.
- signin_after.png — sign-in UI screenshot.
- signin_preview.png — sign-in preview screenshot.
- signin_preview2.png — second sign-in preview screenshot.
- signin_preview3.png — third sign-in preview screenshot.
- signin_preview4.png — fourth sign-in preview screenshot.

SAFE_TO_DELETE_PENDING_OWNER_APPROVAL (ordinary transient logs, no references found):
- a11y_fail.txt — binary a11y test output.
- a11y_fail2.txt — binary a11y test output.
- admin_build_final.log — admin next build log.
- admin_lint_final.log — admin eslint log.
- backend_8010.log — backend run log for port 8010.
- backend_google.log — backend run log from google.
- build.log — next build log.
- build_3001.log — next build log for port 3001.
- eslint_full_google_fix.txt — eslint output.
- frontend_3000.log — frontend run log for port 3000.
- frontend_dev.log — frontend dev server log.
- frontend_google.log — frontend run log from google.
- frontend_kilo.log — frontend run log from kilo.
- frontend_linked.log — frontend linked run log.
- linked_backend.log — backend run log for linked run.
- next_3001.log — next start log for port 3001.
- next_start.log — next start log.
- run2.log — exit marker.
- runacc.log — exit marker.
- runbe.log — exit marker (exit code 1).
- programs.txt — program list (PowerShell).
- ps_dump.txt — process dump.
- pwsh_prog.txt — PowerShell program marker.
- sim2_frontend.log — simulation frontend log.
- sim_frontend.log — simulation frontend log.

NEEDS_MORE_EVIDENCE:
- conversation_after.png — binary; no reference found; visual content not inspected.

## 2. PNG files (6)
- signin_after.png, signin_preview.png, signin_preview2.png, signin_preview3.png, signin_preview4.png — dimensions 1280x720 (first three) or 575x620 (last two); no direct text references found; names suggest sign-in UI evidence. Recommendation: `KEEP` (treat as UI evidence, confirm with owner).
- conversation_after.png — 1280x720; no references. Recommendation: `NEEDS_MORE_EVIDENCE` (inspect content).

## 3. scripts/
- find-preview-server.mjs — documented purpose in header comment: prints first URL that answers a URL (manual preview helper). Invocation: `node scripts/find-preview-server.mjs <url>`. No direct references found. Recommendation: `NEEDS_MORE_EVIDENCE`.
- patch-csp-hashes.mjs — documented purpose: postbuild step that reads generated HTML and injects exact CSP hashes into frozen CSP. No direct references found. Recommendation: `NEEDS_MORE_EVIDENCE`.
- test-conversation-intent.mjs — documented purpose: deterministic conversation NLU tests; invocation: `node --test scripts/test-conversation-intent.mjs`. Recommendation: `NEEDS_MORE_EVIDENCE`.

## 4. app/preview/
- page.tsx — Next.js route page (`app/preview/page.tsx`), imports `./preview.css`. Next.js routing makes it a live route. Recommendation: `KEEP` (required for /preview route).
- preview.css — imported by app/preview/page.tsx. Recommendation: `KEEP`.

## 5. e2e/helpers/
- lifecycle_e2e.py — self-contained E2E order lifecycle script against disposable Postgres; docstring says no project DB touched. No direct references found. Recommendation: `NEEDS_MORE_EVIDENCE`.
- start_backend.py — manual helper to start uvicorn on port 8010 with disposable DB. No direct references found. Recommendation: `NEEDS_MORE_EVIDENCE`.

## 6. scratch_canary/
- a.txt, b.txt, c.txt, c3.txt — content is "init"/"edit" text lines; no references found. Recommendation: `NEEDS_MORE_EVIDENCE`.

## 7. Empty directories
- .kombai/canvas, .kombai/design-systems, .deepeval — empty. No tooling references found. Recommendation: `NEEDS_MORE_EVIDENCE`.

## Counts
KEEP: 38 files
SAFE_TO_DELETE_PENDING_OWNER_APPROVAL: 23 files
NEEDS_MORE_EVIDENCE: 1 png (conversation_after.png) + 4 scratch + 3 scripts + 2 preview + 2 e2e helpers + 3 empty dirs = 15 items
Total candidates: 76 items

## Notes
- Binary files (a11y_fail.txt, a11y_fail2.txt, pngs) were not searched line by line.
- No file was deleted, moved, or modified. Only this report was updated.

## Deletion outcome (executed)

Note: the audit listed 25 files as SAFE_TO_DELETE_PENDING_OWNER_APPROVAL, not 23.

Deleted files (25, all verified to exist and to have no project references):
a11y_fail.txt
a11y_fail2.txt
admin_build_final.log
admin_lint_final.log
backend_8010.log
backend_google.log
build.log
build_3001.log
eslint_full_google_fix.txt
frontend_3000.log
frontend_dev.log
frontend_google.log
frontend_kilo.log
frontend_linked.log
linked_backend.log
next_3001.log
next_start.log
run2.log
runacc.log
runbe.log
programs.txt
ps_dump.txt
pwsh_prog.txt
sim2_frontend.log
sim_frontend.log

All 38 KEEP items remain present.
All 15 NEEDS_MORE_EVIDENCE items remain present.
No directories were deleted.
No other file was modified.
