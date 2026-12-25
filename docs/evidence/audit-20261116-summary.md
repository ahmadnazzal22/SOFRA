# Integration-branch audit — command ledger (2026-11-16)

Worktree: `C:\dev\SOFRA\.worktrees\integration` — branch `integration/phase-closure`
HEAD: `4e50e74` (unchanged by this audit; nothing staged, committed or pushed)
Host: Windows, 16 GB RAM, 37 GB free disk at the end of the run

## Toolchain actually used

```
Flutter 3.47.9 (stable, revision c197ca5199) / Dart 3.13.7
JDK 25.0.4 (Android Studio JBR)
Android SDK: platforms android-37.0, build-tools 36.0.0, emulator 37.2.13.0
AVD: Medium_Phone_API_37.0 (1080x2400, google_apis_playstore, x86_64)
Python 3.14.7 (/c/dev/SOFRA/.venv), pytest 9.2.0, SQLAlchemy 2.1.8
PostgreSQL: docker `backend-db-1`, postgis/postgis:16-3.4, port 55432
actionlint 1.7.7, k6 0.55.2, ZAP 2.17.0, Maestro 2.12.1
```

## Flutter (in `mobile/`)

| Command | Exit | Result | Log |
|---|---|---|---|
| `flutter pub get` | 0 | dependencies resolved | — |
| `flutter analyze` | 0 | `No issues found! (ran in 8.2s)` at 21:15:42 | `flutter-integration-analyze.log` |
| `flutter test` | 0 | `+28: All tests passed!` at 21:15:53 | `flutter-integration-test.log` |
| `flutter build apk --debug` | 0 | `app-debug.apk`, 169 109 181 bytes, built 20:57:22 (cold Gradle cache: 20:13→20:57) | `flutter-integration-apk-debug.log` |
| `adb install -r app-debug.apk` | 0 | `Success`; `lastUpdateTime=2026-11-16 21:00:25`, `versionName=1.0.0` | — |
| `adb shell am start -n com.sofra.sofra_client/.MainActivity` | — | welcome screen rendered | `android-integration-01-welcome.png` |

Device journey (adb taps at 1080x2400, recorded in
`android-integration-journey-20261116.md`) covers: welcome → chat → quick prompt →
live results (2.370 د.أ) → 2 draft lines (badge 2) → sheet (4.740 د.أ) →
increment 7.110 → decrement 4.740 → `am force-stop` + relaunch (**draft lost**, verified).

The sheet close/reopen cycle was re-run at 21:20 because the first pass's
`-08-draft-reopened.png` was byte-identical to the previous frame:
`-11-draft-before-sheet.png` (badge 2, no sheet) → `-12-sheet-open.png`
(2 lines, 4.740 د.أ) → `-13-sheet-closed.png` (sheet gone, badge 2) →
`-14-sheet-reopened.png` (same 2 lines, 4.740 د.أ). Draft state survives the sheet
lifecycle and is lost only on process restart.

Emulator note: the accessibility/semantics tree is empty for this Flutter build on
this image (`uiautomator dump` ≈6 KB, no text nodes), so the journey was driven by
coordinates rather than selectors.

## Backend (in `backend/`)

Environment for every run below:

```
PY=/c/dev/SOFRA/.venv/Scripts/python.exe
TEST_DATABASE_URL=postgresql+psycopg://sofra:<dev-password>@127.0.0.1:55432/sofra_test
SOFRA_TESTING=1
```

| Command | Exit | Result | Log |
|---|---|---|---|
| `pytest tests/test_security_headers.py -q` | 0 | **4 passed** in 0.31 s (21:13:05) | `backend-security-tests-20261116.log` |
| `pytest -q -rs` | 0 | **803 passed, 4 skipped** in 89.86 s (21:13–21:14) | `backend-suite-20261116.log` |

The 4 skips are the pre-existing Ollama integration tests, gated on
`SOFRA_OLLAMA_MODEL`; none was added, removed or weakened in this run.

## Backend / database health (read-only)

`backend-db-health-20261116.log` records: `/health` → 200, `/catalog/search` → 200,
`backend-db-1` healthy, 13 `sofra*` databases present, `sofra_dev` **schema-only
(0 rows) and untouched**, catalogue data in `sofra_test` (1152 items, all with raw
markdown) and `sofra_e2e` (1026 items, none).

The API on :8000 was **pre-existing** (started 18:03:36) and was not restarted or
stopped. No Docker `prune`, volume removal, image pull or container recreate was
performed.

## iOS

`actionlint 1.7.7 .github/workflows/ios-simulator.yml` → exit 0, no findings.
`git remote -v` → empty ⇒ **the workflow has never executed**; nothing in the
reports claims a CI run. Bundle id `com.sofra.sofraClient` still matches the
`simctl launch` step.

## Git

* `git status --porcelain`: 9 tracked files modified, new untracked directories
  (`mobile/`, `.github/`, `e2e/`, `docs/evidence/`, new reports).
* `git diff --check`: exit 0 — no whitespace errors.
* `git diff --cached`: empty — **nothing staged**.
* No commit, push, remote, reset, rebase, stash or history rewrite occurred.
