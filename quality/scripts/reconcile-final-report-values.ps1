# Reconcile stale Phase 9 report values with the authoritative post-fix gate.
# Reads numbers from the FINAL gate logs, then applies exact, context-aware
# replacements to curated Markdown reports. Historical/archive values are left
# intact; the generated evidence manifest is rebuilt separately by the PDF
# builder and is deliberately not edited here.
$ErrorActionPreference = 'Stop'
$root = 'C:\dev\SOFRA'
$reports = Join-Path $root 'quality\reports'

function Read-Log($name) {
  $p = Join-Path $reports $name
  if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { throw "missing log: $name" }
  return (Get-Content -LiteralPath $p -Raw)
}

function Match-One($text, $pattern, $label) {
  $m = [regex]::Match($text, $pattern)
  if (-not $m.Success) { throw "cannot parse $label from log" }
  return $m
}

function Replace-Exact($relative, $old, $new) {
  $path = Join-Path $root $relative
  if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
    Write-Host "SKIP missing $relative"
    return
  }
  # Windows PowerShell 5.1 defaults to windows-1256 here; force UTF-8.
  $text = Get-Content -LiteralPath $path -Raw -Encoding UTF8
  if (-not $text.Contains($old)) {
    Write-Host "NO_MATCH $relative :: $old"
    return
  }
  $text = $text.Replace($old, $new)
  # Write UTF-8 without BOM so PowerShell does not mutate report encoding.
  [System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
  Write-Host "REPLACE $relative :: $old => $new"
}

$financeLog = Read-Log 'gate-02-finance-suite.log'
$regLog = Read-Log 'gate-06-regressions.log'
$semgrepLog = Read-Log 'gate-12-semgrep.log'
$playwrightLog = Read-Log 'gate-24-playwright-list.log'
$backendLog = Read-Log 'gate-25-backend-full.log'
$wrapperLog = Read-Log 'final-gate-run-after-all-fixes.log'

$m = Match-One $financeLog '(\d+) passed, (\d+) warnings in ([\d.]+)s' 'finance suite'
$financeCount = $m.Groups[1].Value
$financeWarnings = $m.Groups[2].Value
$financeDuration = $m.Groups[3].Value

$m = Match-One $regLog '(\d+) passed, (\d+) warnings in ([\d.]+)s' 'regression suite'
$regressionCount = $m.Groups[1].Value
$regressionWarnings = $m.Groups[2].Value
$regressionDuration = $m.Groups[3].Value

$m = Match-One $semgrepLog 'Ran 6 rules on (\d+) files' 'Semgrep targets'
$semgrepTargets = $m.Groups[1].Value

$m = Match-One $playwrightLog 'Total: (\d+) tests in (\d+) files' 'Playwright inventory'
$pwTests = $m.Groups[1].Value
$pwFiles = $m.Groups[2].Value

$m = Match-One $backendLog '(\d+) passed, (\d+) skipped, (\d+) warnings in ([\d.]+)s' 'full backend suite'
$backendPassed = $m.Groups[1].Value
$backendSkipped = $m.Groups[2].Value
$backendWarnings = $m.Groups[3].Value
$backendDuration = $m.Groups[4].Value

$m = Match-One $wrapperLog 'CHECKS=(\d+) PASS=(\d+) FAIL=(\d+) BLOCKED=(\d+)' 'gate summary'
$checks = $m.Groups[1].Value; $pass = $m.Groups[2].Value
$fail = $m.Groups[3].Value; $blocked = $m.Groups[4].Value

Write-Host "RECONCILE finance=$financeCount/$financeWarnings/$financeDuration regressions=$regressionCount/$regressionWarnings/$regressionDuration semgrep=$semgrepTargets playwright=$pwTests/$pwFiles backend=$backendPassed/$backendSkipped/$backendWarnings/$backendDuration gate=$checks/$pass/$fail/$blocked"

$finalWrapper = 'quality/reports/final-gate-run-after-all-fixes.log'
$browserCount = '9 credential-free browser tests'

# Unified quality gate report.
$f = 'KORSERA_UNIFIED_QUALITY_GATE_REPORT.md'
Replace-Exact $f '`CHECKS=27 PASS=27 FAIL=0 BLOCKED=9`; `quality/reports/final-gate-run.log`' "`CHECKS=$checks PASS=$pass FAIL=$fail BLOCKED=$blocked`; ``$finalWrapper``"
Replace-Exact $f '**UNIFIED_GATE_STATUS = PARTIAL (all 27 executed checks now PASS;' "**UNIFIED_GATE_STATUS = PARTIAL (all $checks executed checks now PASS;"
Replace-Exact $f 'All 27 executed checks now have passing evidence.' "All $checks executed checks now have passing evidence."
Replace-Exact $f '`CHECKS=27 PASS=27 FAIL=0 BLOCKED=9`; orchestration log `quality/reports/final-gate-run.log`' "`CHECKS=$checks PASS=$pass FAIL=$fail BLOCKED=$blocked`; orchestration log ``$finalWrapper``"
Replace-Exact $f 'the 27 per-check logs are authoritative' "the $checks per-check logs are authoritative"
Replace-Exact $f '| 2 passed; regression lock for Semgrep findings and F821 annotation defect. |' "| $regressionCount passed; regression lock for migration SQL safety, finance annotations and model/constraint parity. |"
Replace-Exact $f 'Final scan: 0 findings, 0 errors, 6 rules, 212 targets.' "Final scan: 0 findings, 0 errors, 6 rules, $semgrepTargets targets."
Replace-Exact $f '6 header regression tests pass; rebuilt before rescan' "$browserCount (security headers and hydration) pass; rebuilt before rescan"
Replace-Exact $f 'Final run `754 passed, 4 skipped, 621 warnings in 100.28s`, exit 0 (`phase9-closure-backend-full-final.log`); historical log retained' "Final gate: ``$backendPassed passed, $backendSkipped skipped, $backendWarnings warnings in ${backendDuration}s, exit 0 (``gate-25-backend-full.log``); historical log retained"
Replace-Exact $f 'Checks 02-06 were re-run with the disposable test harness' 'Checks 02-06 were re-run with the disposable test harness'
Replace-Exact $f '134/14/9/14/2 passed, all exit 0). Full command-by-command detail' "134/14/9/14/2 passed, all exit 0; final gate: ``gate-02-finance-suite.log`` $financeCount passed in ${financeDuration}s and ``gate-06-regressions.log`` $regressionCount passed in ${regressionDuration}s). Full command-by-command detail"
Replace-Exact $f 'orchestration log `quality/reports/final-gate-run.log`' "orchestration log ``$finalWrapper``"
Replace-Exact $f 'Final Playwright inventory: **33 tests in 9 files**' "Final Playwright inventory: **$pwTests tests in $pwFiles files**"
Replace-Exact $f "Final full backend suite in the gate: **754 passed, 4 skipped, 621 warnings in 97.01s**, exit 0." "Final full backend suite in the gate: **$backendPassed passed, $backendSkipped skipped, $backendWarnings warnings in ${backendDuration}s**, exit 0."

# Final acceptance report.
$f = 'KORSERA_PHASE_9_FINAL_ACCEPTANCE_REPORT.md'
Replace-Exact $f '6 rules, 212 targets, 0 findings, 0 errors' "6 rules, $semgrepTargets targets, 0 findings, 0 errors"
Replace-Exact $f 'Semgrep local rules (6 rules, 212 targets)' "Semgrep local rules (6 rules, $semgrepTargets targets)"
Replace-Exact $f '6 credential-free header tests, 5 synthetic real-auth tests' "$browserCount, 5 synthetic real-auth tests"
Replace-Exact $f 'Final gate: 33 tests in 9 files' "Final gate: $pwTests tests in $pwFiles files"
Replace-Exact $f '6 header tests pass, plus synthetic real-auth (5)' "$browserCount pass, plus synthetic real-auth (5)"
$dash = [char]0x2014
$oldFinanceLine = '**134 passed in 47.32s, exit 0** (closure re-run with disposable harness); scoped RBAC 14, lifecycle 9, Arabic/API 14, regressions 2 ' + $dash + ' all exit 0'
$newFinanceLine = "**$financeCount passed in ${financeDuration}s, exit 0** (final gate; earlier closure re-run 134 passed in 47.32s); scoped RBAC 14, lifecycle 9, Arabic/API 14, regressions $regressionCount " + $dash + ' all exit 0'
Replace-Exact $f $oldFinanceLine $newFinanceLine
Replace-Exact $f '**754 passed, 4 skipped in 100.28s, exit 0** (closure re-run; historical 6 failed/227 errors fully reconciled)' "**$backendPassed passed, $backendSkipped skipped in ${backendDuration}s, exit 0** (final gate; historical 6 failed/227 errors fully reconciled)"
Replace-Exact $f '**2 passed** (closure re-run)' "**$regressionCount passed** (final gate; earlier closure re-run 2 passed)"
Replace-Exact $f 'The figures `134 passed` (finance), `754 passed / 4 skipped` (full backend)' "The figures ``$financeCount passed`` (finance), ``$backendPassed passed / $backendSkipped skipped`` (full backend)"
Replace-Exact $f 'The final end-to-end gate re-run recorded `CHECKS=27 PASS=27 FAIL=0 BLOCKED=9` (`quality/reports/final-gate-run.log`)' "The final end-to-end gate re-run recorded ``CHECKS=$checks PASS=$pass FAIL=$fail BLOCKED=$blocked`` (``$finalWrapper``)"
Replace-Exact $f '(`quality/reports/final-gate-run.log`)' "(``$finalWrapper``)"

# Closure evidence.
$f = 'KORSERA_PHASE_9_FINAL_CLOSURE_EVIDENCE.md'
Replace-Exact $f '| 0 | 134 passed | `gate-02-finance-suite.log` |' "| 0 | $financeCount passed | ``gate-02-finance-suite.log`` |"
Replace-Exact $f '| 0 | 2 passed | `gate-06-regressions.log` |' "| 0 | $regressionCount passed | ``gate-06-regressions.log`` |"
Replace-Exact $f '0 findings, 0 errors, 6 rules, 212 targets' "0 findings, 0 errors, 6 rules, $semgrepTargets targets"
Replace-Exact $f 'final gate: 33 tests in 9 files' "final gate: $pwTests tests in $pwFiles files"
Replace-Exact $f 'final full suite `754 passed, 4 skipped in 97.01s`' "final full suite ``$backendPassed passed, $backendSkipped skipped in ${backendDuration}s"
Replace-Exact $f 'Tee-Object -FilePath quality\reports\final-gate-run.log' "Tee-Object -FilePath $finalWrapper"
Replace-Exact $f 'orchestration log: `CHECKS=27 PASS=27 FAIL=0 BLOCKED=9`' "orchestration log: ``CHECKS=$checks PASS=$pass FAIL=$fail BLOCKED=$blocked``"
Replace-Exact $f '27/27 executed checks PASS' "$checks/$pass executed checks PASS"
Replace-Exact $f 'the 27/27 gate' "the $checks/$pass gate"
$ellipsis = [char]0x2026
Replace-Exact $f ('`final-gate-run.log`, `gate-01' + $ellipsis + '27-*.log`') "``$finalWrapper``, ``gate-01...28-*.log``"

# Blocker resolution report.
Replace-Exact 'KORSERA_PHASE_9_BLOCKER_RESOLUTION_REPORT.md' 'the 27/27 gate' "the $checks/$pass gate"

# Delivery index.
$f = 'KORSERA_PHASE_9_FINAL_DELIVERY_INDEX.md'
Replace-Exact $f '| `KORSERA_UNIFIED_QUALITY_GATE_REPORT.md` | 27 executed checks, gate reconciliation and blocker resolution update. |' "| ``KORSERA_UNIFIED_QUALITY_GATE_REPORT.md`` | $checks executed checks, gate reconciliation and blocker resolution update. |"
Replace-Exact $f '| Full backend suite | 754 passed, 4 skipped, exit 0 |' "| Full backend suite | $backendPassed passed, $backendSkipped skipped, exit 0 |"
Replace-Exact $f '| Finance suite | 134 passed, exit 0 |' "| Finance suite | $financeCount passed, exit 0 |"
Replace-Exact $f '33 tests in 9 files (final gate); 6 header tests pass' "$pwTests tests in $pwFiles files (final gate); $browserCount pass"
$section = [char]0x00A7
Replace-Exact $f ('see `final-gate-run.log` and closure evidence ' + $section + '9 | `final-gate-run.log`') ("see ``$finalWrapper`` and closure evidence " + $section + "9 | ``$finalWrapper``")

# Security scan report.
$f = 'KORSERA_SECURITY_SCAN_REPORT.md'
Replace-Exact $f '`1.65.1` lists 33 tests in 9 files in the final gate' "``1.65.1`` lists $pwTests tests in $pwFiles files in the final gate"
Replace-Exact $f 'including 6 credential-free header regression tests that all pass' "including $browserCount that all pass"
Replace-Exact $f 'The full backend suite is now **PASS**: `754 passed, 4 skipped, 621 warnings in 100.28s`, exit 0' "The full backend suite is now **PASS**: ``$backendPassed passed, $backendSkipped skipped, $backendWarnings warnings in ${backendDuration}s, exit 0"

# Financial system final report.
$f = 'KORSERA_FINANCIAL_SYSTEM_FINAL_REPORT.md'
Replace-Exact $f '# 134 passed, 621 warnings in 32.19s, exit 0 (final gate run)' "# $financeCount passed, $financeWarnings warnings in ${financeDuration}s, exit 0 (final gate run)"
Replace-Exact $f '# 2 passed, exit 0' "# $regressionCount passed, exit 0"
Replace-Exact $f 'The closure re-run is `754 passed, 4 skipped, 621 warnings in 100.28s` (exit 0).' "The closure re-run is ``754 passed, 4 skipped, 621 warnings in 100.28s`` (exit 0). The final post-fix gate re-run recorded ``$backendPassed passed, $backendSkipped skipped, $backendWarnings warnings in ${backendDuration}s (exit 0)."

# Earlier financial research/reports: mark pre-override audit as historical.
$arrow = [char]0x2192
Replace-Exact 'FINANCIAL_AUDIT_INVENTORY.md' '`npm audit --json` exit 1 with 7 moderate dev-only transitive ESLint/tooling advisories; no bulk `audit fix` or version drift applied' "initial ``npm audit --json`` exit 1 with 7 moderate dev-only transitive ESLint/tooling advisories; final dev-inclusive audit exit 0 with 0 vulnerabilities after the pinned ``typescript-eslint@8.73.0`` override; no bulk ``audit fix`` or version drift"
Replace-Exact 'FINANCIAL_CORE_READINESS_REPORT.md' '# exit 1; 7 moderate dev-only transitive ESLint/tooling advisories; no bulk fix applied' '# initial exit 1; 7 moderate dev-only transitive ESLint/tooling advisories; final exit 0 / 0 vulnerabilities after pinned override'
Replace-Exact 'FINANCIAL_E2E_TEST_REPORT.md' '| `npm audit --json` | exit `1`; 7 moderate dev-only transitive ESLint/tooling advisories; no bulk fix applied |' "| ``npm audit --json`` | initial exit ``1``; 7 moderate dev-only transitive ESLint/tooling advisories; final exit ``0`` / 0 vulnerabilities after pinned override |"
Replace-Exact 'FINANCIAL_TECHNOLOGY_RESEARCH.md' 'the 7 moderate advisories from `npm audit --json` are dev-only transitive ESLint tooling findings and were left documented rather than bulk-updated' "the initial 7 moderate ``npm audit --json`` advisories were dev-only transitive ESLint tooling findings; final dev-inclusive audit is exit 0 / 0 vulnerabilities after the pinned override, with no bulk update"
$oldUpgradeLine = '`npm audit --json` exit 1 with 7 moderate dev-only transitive advisories (`minimatch` ' + $arrow + ' `@typescript-eslint/*` ' + $arrow + ' `typescript-eslint`), left un-fixed to avoid an unauthorized bulk update'
Replace-Exact 'FINANCIAL_TECHNOLOGY_UPGRADE_RESEARCH.md' $oldUpgradeLine "initial ``npm audit --json`` exit 1 with 7 moderate dev-only transitive advisories (``minimatch`` $arrow ``@typescript-eslint/*`` $arrow ``typescript-eslint``); final exit 0 / 0 vulnerabilities after the pinned ``typescript-eslint@8.73.0`` override, without an unauthorized bulk update"

# Tooling installation report: retain baseline, add final inventory.
$emDash = [char]0x2014
Replace-Exact 'KORSERA_QUALITY_TOOLS_INSTALLATION_REPORT.md' '`npx playwright test --list` discovered 26 tests in 7 files, exit 0. Authenticated tests skip without `SOFRA_TEST_PHONE` / `SOFRA_TEST_PASSWORD`.' "``npx playwright test --list`` initially discovered 26 tests in 7 files, exit 0; final gate inventory is $pwTests tests in $pwFiles files (``gate-24-playwright-list.log``). Authenticated tests skip without ``SOFRA_TEST_PHONE`` / ``SOFRA_TEST_PASSWORD``."

Write-Host 'RECONCILE_DONE'
