# KORSERA Phase 9 — Quality Tools Installation Report

**Date:** 2026-11-21  
**Repository:** `C:\dev\SOFRA` | **Branch:** `master` | **HEAD:** `2c893c071228bc9effe8c988757d7cab1f0e11d3`  
**Working tree:** all changes remain uncommitted/untracked. No Git add/commit/push/reset/clean/stash/merge/cherry-pick, shared DB access, migration application, container/volume/port or infrastructure change was performed.

---

## 1. Initial inventory (before tool installation)

| Component | Initial state | Evidence |
|---|---|---|
| Worktree | `C:\dev\SOFRA`, branch `master`, HEAD `2c893c071228bc9effe8c988757d7cab1f0e11d3` | `Get-Location`, `git branch --show-current`, `git rev-parse HEAD` |
| Python | 3.14.7 | `python --version` |
| Node.js | v26.13.0 | `node --version` |
| npm | 11.20.0 | `npm --version` |
| Playwright | `@playwright/test` 1.65.1 already present | `npx playwright --version`; `package.json` |
| Next.js / React | 16.4.5 / 19.3.0 | `package.json` |
| Backend test suite | 133 finance tests passing | Baseline command below |
| CodeQL, Semgrep, Trivy, Betterleaks, OSV-Scanner, OWASP ZAP, Zizmor, Renovate executables | **not installed on PATH** | `Get-Command ...` produced no matches and exit `1` |

### Baseline before adding tools

```powershell
C:\dev\SOFRA\backend\.venv\Scripts\python.exe -m pytest -q tests/finance -p no:cacheprovider --disable-warnings
# 133 passed, 621 warnings in 32.08s, exit 0
```

`npx playwright test --list` initially discovered 26 tests in 7 files, exit 0; final gate inventory is 34 tests in 9 files (`gate-24-playwright-list.log`). Authenticated tests skip without `SOFRA_TEST_PHONE` / `SOFRA_TEST_PASSWORD`.

---

## 2. Installation decisions

All selection, version, licence and compatibility evidence is in `KORSERA_QUALITY_TOOLS_RESEARCH.md`. Only stable, official-source releases were installed. No prerelease, unauthorised credential, purchase or subscription was used. All tool artifacts live inside the gitignored `C:\dev\SOFRA\quality\` tree so the source tree and system PATH were not polluted.

| Tool | Version installed | Installation root | Install method |
|---|---:|---|---|
| CodeQL CLI + bundle | CLI `2.27.5`, bundle `codeql-bundle-v2.27.5` | `quality\tools\codeql\codeql\` | Official release archive from `github/codeql-action`, SHA-256 verified, extracted |
| Semgrep | `1.186.0` | `quality\.venv\Scripts\semgrep.exe` | Pinned pip install inside a dedicated quality venv |
| Trivy | `0.76.2` | `quality\tools\trivy\trivy.exe` | Official Windows zip, extracted |
| Betterleaks | `1.10.1` | `quality\tools\betterleaks\betterleaks.exe` | Official stable Windows x64 zip (rc rejected) |
| OSV-Scanner | `2.7.1` | `quality\tools\osv\osv-scanner.exe` | Official Windows amd64 binary |
| OWASP ZAP | `2.17.0` | `quality\tools\zap\Zed Attack Proxy\zap.bat` | Official Windows installer, copied into workspace; local `-dir` home |
| Zizmor | `1.32.0` | `quality\.venv\Scripts\zizmor.exe` | Pinned pip install inside the quality venv |
| Renovate | `44.257.5` | `quality\node_modules\.bin\renovate-config-validator.cmd` | Pinned npm install in `quality\` |
| Playwright | `1.65.1` | project `node_modules` | Already present; verified against pinned version |

### Checksums verified before extraction/use

| Artifact | Published SHA-256 | Verified |
|---|---|---|
| `codeql-bundle-win64.tar.gz` | `6d0befdb4a1d60906b05610e16ac9d00b3d083ab885bb005d934a3a43fae69b4` | yes |
| `ZAP_2_17_0_windows.exe` | `ebdaf6f00ffd9c21891d29360196e13a14091f84dde2bfa1e0b61213a93bc5ca` | yes |

Both checks were performed with `Get-FileHash -Algorithm SHA256` against the values published by the official release; a mismatch would have thrown before any extraction.

---

## 3. Version verification (recorded in `gate-01-tool-versions.log`)

Each executable was run with its version flag from its pinned local path. The gate script repeats this on every run.

```
Python 3.14.x / Node v26.13.0 / npm 11.20.0
Semgrep 1.186.0
Trivy 0.76.2
OSV-Scanner 2.7.1
Betterleaks 1.10.1
Zizmor 1.32.0
Renovate 44.257.5 (config validator)
CodeQL command-line toolchain release 2.27.5
Playwright 1.65.1
OWASP ZAP 2.17.0
```

CodeQL was additionally verified with `codeql resolve languages`, which listed the expected extractors including `javascript`, `python`, `actions`, `yaml` and `java`.

---

## 4. Tool-specific installation notes

### 4.1 CodeQL
- The bundle was downloaded to `quality\cache`, hashed, extracted to `quality\tools\codeql\codeql\`, and the large archive was **removed from the source tree** after extraction.
- The removal was necessary: while the archive was still present, Turbopack's glob tracking tried to read the locked `.tar.gz` and `npx next build` failed with an `os error 32` file-lock panic. After removal, `npx next build` completed successfully (compiled in 36.2s, TypeScript in 10.2s, 16/16 static pages, exit 0).
- Local database creation/analysis and SARIF upload are **BLOCKED** by the GitHub CodeQL Terms entitlement requirement (see research report and unified gate report). CLI, checksum, version and workflow preparation are the only claimed results.

### 4.2 Semgrep
- Pinned `1.186.0` in `quality\.venv`; `--metrics=off --disable-version-check` and a local rule file keep scans offline/account-free.
- Windows beta status and CE single-function limitation are documented in the research report; no Pro/registry feature was used.

### 4.3 Trivy / OSV-Scanner / Betterleaks
- Standalone binaries extracted to `quality\tools\...`; telemetry and version checks disabled where supported.
- Explicit `--skip-dirs` are used in the gate so scans never enumerate sibling worktrees or local tool caches.

### 4.4 OWASP ZAP
- The official Windows installer was verified by SHA-256 and run silently. It wrote a copy to `C:\Program Files\ZAP`; that copy was only an installation staging artifact.
- The working copy was placed at `quality\tools\zap\Zed Attack Proxy\zap.bat`. `zap.bat` requires `java` on `PATH` and must be launched from its own directory. Java 21 is available at `C:\Program Files\Eclipse Adoptium\jdk-21.0.13.10002-hotspot\bin`.
- The gate prepends that Java bin to `PATH`, `Push-Location`s into the ZAP directory, and passes `-dir C:\dev\SOFRA\quality\tools\zap\home` so configuration/session files stay inside the workspace. (`$home` is a read-only PowerShell automatic variable, so the script uses `$zapHome`.)
- Verified command result: `2.17.0`, exit 0. A real passive-only verification driver (`quality/run-zap-passive.ps1`) then started an isolated `http://127.0.0.1:3101` Next.js target and a ZAP daemon with a separate `home-passive`, a per-run API key and the daemon's shared API/proxy port. All 5 GET requests were proxied; ZAP captured 13 messages, drained the passive queue to 0 records and recorded 18 alerts (8 Medium, 8 Low, 2 Informational). Three driver defects found during verification were fixed: `cmd.exe` quote stripping, ZAP 2.17's shared daemon API/proxy port, and PowerShell's loopback proxy bypass (replaced with explicit `curl.exe --proxy`). No active scan, spider, fuzz, quickurl or ATTACK-mode action was performed; those remain blocked without an explicitly authorized isolated target. Evidence: `quality/reports/zap-passive-summary.json` and `zap-passive-alerts.json`.

### 4.5 Renovate / Zizmor
- Installed in isolated `quality\` locations; only the strict config validator and offline workflow scan were run. No GitHub App activated, no PR/branch created, no registry automation credential used.

---

## 5. Configuration and gate files created

| File | Purpose |
|---|---|
| `quality/semgrep/sofra-rules.yml` | Local rules: dynamic SQL construction, unsafe webhook raw-body handling, weak HMAC comparison, secret-bearing audit fields |
| `quality/betterleaks/betterleaks-prod.toml` | Production secret-scan config with reviewed path filters |
| `quality/osv/osv-prod.toml`, `quality/osv/osv-dev.toml` | Production/dev dependency grouping for OSV |
| `renovate.json` | No automerge, dashboard approval, separated security/prod/dev groups, major upgrades approval-gated |
| `.github/workflows/quality-gate.yml` | Prepared CI gate; requires eligible repo/admin settings to activate (blocked) |
| `quality/run-quality-gate.ps1` | Ordered local gate; records commands, exit codes, findings, fixes, fingerprints and blocked items |
| `quality/run-zap-passive.ps1` | Isolated passive-only ZAP driver with loopback target, separate ZAP home and per-run API key |
| `quality/scripts/license_inventory.py` | Reproducible production licence inventory generator |
| `quality/reports/` | Scan logs, JSON reports and generated licence inventory (gitignored) |

---

## 6. Cleanup performed

- Removed the extracted CodeQL bundle archive after checksum verification.
- Removed all downloaded installer archives from `quality\cache` (`ZAP_2_17_0_windows.exe`, `trivy_0.76.2_windows-64bit.zip`, `betterleaks_1.10.1_windows_x64.zip`) after the tools were extracted and verified; the cache directory is now empty.
- Removed the empty `quality\tools\zap-install` staging directory.
- Removed the stray ZAP config/session directories that the first un-isolated version check created under `C:\Users\ahmad\`.
- **Not removable without elevation:** `C:\Program Files\ZAP` now contains only a 59-byte `ZAP.desktop` leftover from the silent install. Removal attempts returned `Access to the path is denied` (Program Files ACL). It is outside the repository, does not affect any gate result, and is recorded here rather than hidden. The working ZAP copy inside `quality\tools\zap` is independent of it.

---

## 7. Installation conclusion

Every selected tool is installed from an official stable source, pinned to the researched version, verified by a version command, and invoked from an isolated workspace path. Checksums were verified for the two large downloadable artifacts. The gate script reproduces all invocations with exact commands and exit codes in `KORSERA_UNIFIED_QUALITY_GATE_REPORT.md`. Installation is complete for all in-scope local tools; entitlement/admin-authorized activation items remain explicitly blocked and are not misrepresented as installed capability.
