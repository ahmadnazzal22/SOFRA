# SOFRA — Free iOS Cloud Build & Test Report

*Worktree:* `C:\dev\SOFRA\.worktrees\integration` — branch `integration/phase-closure`
*Head inspected:* `4e50e74`
*Date:* 2026-11-16
*Constraint honoured:* nobody owns or has access to a Mac; nothing paid may be
enabled; no signing material may be created or exposed.

---

## 1. Verdict

| Question | Answer |
| --- | --- |
| Can SOFRA build & test the Flutter iOS app for free, without a Mac? | **Yes in principle** — a GitHub-hosted macOS runner builds the simulator app, runs `flutter analyze`/`flutter test`, boots a simulator, installs and launches the app, and uploads the `.app` artifact. **No Apple account, certificate or provisioning profile is needed for this.** |
| Is it implemented? | **Yes** — `.github/workflows/ios-simulator.yml` exists in the branch and lints clean (`actionlint` exit 0). |
| Has it run? | **No.** *Blocked*: the repository has **no git remote**, no GitHub repository, and `mobile/` is **not tracked by git**. A workflow cannot execute on a repository that does not exist. |
| Does it give a signed IPA / TestFlight / physical install? | **No.** That requires Apple Developer Program enrolment (99 USD/year) or a free 7-day personal-team signing with a Mac + Apple ID. Both are outside the free, Mac-less scope. |

This is the honest state: the free path is *implemented and locally validated*,
not *executed*. Nothing below claims a cloud run happened.

---

## 2. Options evaluated

### A. GitHub Actions macOS hosted runners — **selected**

| Fact | Value |
| --- | --- |
| Standard macOS runner labels | `macos-latest` (currently macOS 15, rolling to 26), `macos-15`, `macos-26` (arm64), plus larger runners |
| Public repository pricing | **Free and unlimited** for standard runners (including macOS) |
| Private repository (GitHub Free) | 2,000 included minutes/month, 500 MB artifact storage; **macOS bills at 10x** ⇒ ≈200 macOS minutes |
| macOS per-minute rate when over quota | 0.062 USD/min (`actions_macos`) |
| Larger runners (`-large`, `-xlarge`, `-xl`) | **always billed**, even on public repositories — deliberately not used |
| Available Xcode / runtimes | multiple Xcode versions per image, with iOS simulator runtimes preinstalled |
| Artifact retention | configurable; this workflow uses 7 days |
| Licence / cost of the tooling | GitHub Actions is a hosted service; no extra licence for standard usage |
| Verdict | **Best fit.** Zero cost on a public repo, no account beyond GitHub, simulator builds need no signing, and the workflow is plain YAML that can be reviewed before it ever runs. |

### B. Codemagic individual free plan — **documented alternative, not selected**

| Fact | Value |
| --- | --- |
| Free tier | 500 macOS **M2** build minutes/month on the individual (personal) plan |
| Exclusions | not available to Teams accounts; the individual plan does not support collaborators |
| Reset | monthly, on the 1st |
| Signing | Codemagic can manage iOS certificates, but that needs an Apple account — irrelevant for simulator-only builds |
| Verdict | Viable second option and a useful fallback if GitHub minutes run out on a private repo. Rejected as the primary because it adds a second vendor account, a proprietary `codemagic.yaml` dialect, and its free plan cannot be shared with a team. |

### C. Other alternatives considered

| Option | Verdict |
| --- | --- |
| Bitrise free plan | Free plan exists but is credit-based and small; macOS stacks are the paid tier in practice. Not selected. |
| CircleCI free plan | macOS executors are **not** on the free plan. Rejected. |
| GitLab.com shared runners | No macOS runners on the free tier (macOS runners are self-hosted or paid). Rejected. |
| MacStadium / AWS EC2 `mac2` | Genuine macOS in the cloud but billed hourly (≈0.65–1.10 USD/h). Rejected: not free. |
| Local hackintosh / VM | Not legal or reliable; rejected. |
| `flutter build ios --no-codesign` on Linux/Windows | Impossible — the iOS toolchain requires Xcode on macOS. Rejected. |

---

## 3. What was implemented

File: `.github/workflows/ios-simulator.yml`

* **Triggers:** `workflow_dispatch`, pushes to `master` / `integration/phase-closure`
  that touch `mobile/**` or the workflow itself, and pull requests touching the
  same paths.
* **Runner:** `macos-latest` (the label `macos-26` is documented and available but
  is not yet in `actionlint`'s known-label list; `macos-latest` is the label that
  cannot be wrong, and the job prints the actual Xcode version it got).
* **Flutter:** pinned to **3.47.9** (identical to the version the app was built and
  tested with locally) via `subosito/flutter-action@v2` with `cache: true`.
* **Steps:** checkout → print toolchain (`xcode-select -p`, `xcodebuild -version`,
  `sw_vers`) → install Flutter → `flutter pub get` → `flutter analyze` →
  `flutter test --reporter expanded` → `flutter build ios --simulator --debug
  --dart-define=SOFRA_API_BASE_URL=...` → pick an available iPhone runtime with
  `xcrun simctl list … -j` (a small `python3` snippet, no hard-coded device name),
  boot it, `simctl install` and `simctl launch com.sofra.sofraClient` → `ditto`
  the `.app` into a zip → `actions/upload-artifact@v4`.
* **Security:** `permissions: contents: read` only; no secrets, no certificates,
  no Apple credentials, no `pull_request_target`, no write tokens. The workflow
  cannot publish anything.
* **Safety nets:** `concurrency` cancels superseded runs (saves minutes),
  `timeout-minutes: 45`, `set -euo pipefail` in every multi-line step.
* **CocoaPods:** the project has **no `Podfile`** — the iOS target uses Flutter's
  Swift Package Manager integration (`FlutterGeneratedPluginSwiftPackage` is
  referenced by `Runner.xcodeproj`). If a plugin still needs CocoaPods, Flutter
  generates a Podfile on the runner; `macos-latest` images ship CocoaPods, so no
  extra setup step is required.

Validation performed locally:

```bash
./.tools/actionlint/actionlint.exe .github/workflows/ios-simulator.yml
# exit 0, no findings   (log: docs/evidence/actionlint.log)
```

`actionlint` 1.7.7 checks workflow syntax, expression types, action inputs and
shell scripts. It caught the original `runs-on: macos-26` label as unknown for its
label database, which is why the workflow now uses `macos-latest`.

**Revalidated 2026-11-16, after the app integration:** `.tools/actionlint/
actionlint.exe -version` → `1.7.7 ... built with go1.23.4 compiler for
windows/amd64`; `actionlint .github/workflows/ios-simulator.yml` → **exit 0, no
output**. `git remote -v` → **empty**, so **no CI run has occurred**; the workflow
has never been executed anywhere. The bundle identifier check still matches
(`PRODUCT_BUNDLE_IDENTIFIER = com.sofra.sofraClient`, six occurrences in
`Runner.xcodeproj/project.pbxproj`, the same id the `simctl launch` step uses).

---

## 4. iOS project facts (from the source, not from a build)

| Item | Value |
| --- | --- |
| Bundle identifier | `com.sofra.sofraClient` (used by `simctl launch`) |
| Deployment target | iOS 15.0 |
| Dependencies | `http`, `provider`, `speech_to_text`, `flutter_tts`, `cupertino_icons` |
| Info.plist usage strings | `NSMicrophoneUsageDescription`, `NSSpeechRecognitionUsageDescription` present |
| Signing | none configured for simulator; `CODE_SIGNING_ALLOWED=NO` is implicit for `--simulator` |
| Simulator artifact | `build/ios/iphonesimulator/Runner.app` |

---

## 5. Costs and the "no billing" guarantee

* `macos-latest` is a **standard** hosted runner: on a **public** repository it is
  free and unlimited; on a **private** repository it consumes the included 2,000
  monthly minutes at the 10× macOS multiplier (≈200 macOS minutes).
* The workflow never requests `-large`/`-xlarge`/`-xl` runners, which are billed
  even on public repositories.
* It uploads one small artifact with 7-day retention (public repos: free storage).
* **Recommended owner action to make accidental spend impossible on a private
  repo:** GitHub → Settings → Billing → *Spending limit* = **$0**. With that,
  jobs stop when included minutes are exhausted instead of charging a card.
  Nothing in this workflow can spend money beyond included minutes.
* No Apple Developer Program membership, no certificate, no provisioning profile
  and no App Store Connect access is used or required.

---

## 6. Exact owner action required to actually run it

Nothing else is needed — every local step is done. On the machine that holds the
app:

```bash
cd C:/dev/SOFRA/.worktrees/integration

# 1. Create an empty repository on GitHub (no README), e.g. sofra
git remote add origin https://github.com/<owner>/sofra.git

# 2. Commit the app and the workflow (the app is currently untracked everywhere)
git add mobile .github/workflows/ios-simulator.yml
git commit -m "Add Flutter client and iOS simulator CI"
git push -u origin integration/phase-closure

# 3. GitHub -> Actions -> "iOS simulator build and test" -> Run workflow
```

* **Keep the repository public** if free unlimited macOS minutes matter. If the
  code must stay private, the free plan still covers ≈200 macOS minutes/month —
  enough for a handful of full runs (each run is roughly 8–15 minutes); set the
  spending limit to $0 first.
* `mobile/build/`, `mobile/.dart_tool/` must not be committed: add them to
  `.gitignore` before the first commit if the app's own `.gitignore` does not
  already cover them.
* After the first successful run, download the `Runner-simulator-app` artifact —
  it is an unsigned simulator bundle, installable only on a Mac's simulator
  (`xcrun simctl install booted Runner.app`), not on a physical iPhone.

---

## 7. What each Apple capability actually requires

| Capability | Free cloud macOS runner | Needs Apple account | Needs paid enrolment |
| --- | --- | --- | --- |
| `flutter analyze` / `flutter test` on iOS | ✅ | no | no |
| iOS **simulator** build | ✅ | no | no |
| Install/launch on the **simulator** | ✅ | no | no |
| Raid/screenshot the simulator UI in CI | ✅ (`simctl io … screenshot`) | no | no |
| Signed **IPA** (ad-hoc, development) | ❌ | yes (Apple ID + free personal team, requires a Mac with Xcode for the 7-day profile) | no |
| **TestFlight** / App Store | ❌ | yes | **yes** (99 USD/year) |
| Install on a **physical iPhone** | ❌ | yes | yes (or 7-day free profile via a Mac) |

So: the free cloud path closes *build + test + simulator verification*. It cannot
close *distribution*, and no amount of CI configuration changes that.

---

## 8. Defects and limitations

| ID | Severity | Description | Status |
| --- | --- | --- | --- |
| D-IOS-01 | **P0 (blocker for this deliverable)** | The workflow cannot run: no git remote, no GitHub repository, `mobile/` untracked | **BLOCKED** — owner action in §6 |
| D-IOS-02 | P1 | No signed IPA / TestFlight path | **BLOCKED** — paid Apple enrolment required |
| D-IOS-03 | P2 | The simulator launch step asserts nothing about the rendered UI; it only proves the app installs and starts | limitation — add `simctl io booted screenshot` + a golden image later |
| D-IOS-04 | P3 | `macos-latest` may roll to a newer Xcode without notice, which can change simulator runtimes | limitation — pin `macos-26` (or an explicit Xcode via `maxim-lobanov/setup-xcode`) once a run has succeeded |
| D-IOS-05 | P2 | The iOS app has the same functional scope gap as Android: welcome, auth (UI only), chat + draft, location and profile exist; **checkout, order submission and tracking do not** | see release readiness report |

---

## 9. Artifacts

| Path | Content |
| --- | --- |
| `.github/workflows/ios-simulator.yml` | the implemented free path |
| `docs/evidence/actionlint.log` | linter output (exit 0) |
| `.tools/actionlint/` | actionlint 1.7.7 (MIT) used for validation; local only, not committed |
