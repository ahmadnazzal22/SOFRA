# SOFRA — Real-device testing runbook (BrowserStack App Automate)

The only device available in this workspace is the local Android emulator
(`emulator-5554`). This runbook is the preparatory work for the real-device
workstream; **no account exists and nothing below has been executed.**

## 1. Cost and account requirements (checked 2026-11-16)

| Item | Requirement |
| --- | --- |
| Account | BrowserStack username + access key (email signup). |
| Free tier | App Automate trial: **100 minutes** of automated mobile testing. Enough for roughly one or two runs of the two existing journey tests, not for a release gate. |
| Paid tier | App Automate "Device Cloud": **US$199/month billed annually** (US$249 month-to-month) for **1 parallel test**, unlimited users/minutes; "Device Cloud Pro" is US$249/US$299. Enterprise tiers are quote-only. Prices from BrowserStack's pricing page and a 2026-11-15 pricing review; confirm at purchase time. |
| iOS coverage | Real iOS devices are included, but the iOS build requires a macOS runner (this repo's `ios-simulator.yml`/`ios-release.yml`) and, for a device install, a signed build. |

A purchase is a paid-service activation and therefore needs explicit owner
approval; this runbook does not activate anything.

## 2. Local preparation that already works

The suite that would run remotely is the same one verified locally:

```bash
cd mobile
export PATH="/c/dev/flutter-sdk/bin:$PATH"
flutter test integration_test -d emulator-5554        # 2 passed, 2026-11-16
```

Both tests use production wiring (`SofraApp()`) and need the backend on
`http://10.0.2.2:8000` (Android emulator) — for BrowserStack the app must be
pointed at a publicly reachable HTTPS API (`--dart-define=SOFRA_API_BASE_URL`),
because a hosted device cannot reach the developer laptop's loopback.

## 3. Build the artifacts

Android application under test:

```bash
cd mobile
flutter build apk --debug --dart-define=SOFRA_API_BASE_URL=https://<staging-api>
# build/app/outputs/flutter-apk/app-debug.apk
```

Android test suite (one suite per test file, per BrowserStack's Flutter guide):

```bash
flutter build apk --debug \
  --target=integration_test/app_journey_test.dart \
  --dart-define=SOFRA_API_BASE_URL=https://<staging-api>
# build/app/outputs/flutter-apk/app-debug-androidTest.apk
```

iOS: produce the simulator/test build on a macOS runner, not on this Windows
host. Follow <https://www.browserstack.com/docs/app-automate/flutter/getting-started>
for the exact iOS artifact type and build flags; this repository has not
validated an iOS BrowserStack payload.

## 4. Upload and execute (after the account exists)

```bash
BS_USER="$BROWSERSTACK_USERNAME"; BS_KEY="$BROWSERSTACK_ACCESS_KEY"

APP_URL=$(curl -s -u "$BS_USER:$BS_KEY" \
  -X POST https://api-cloud.browserstack.com/app-automate/upload \
  -F "file=@build/app/outputs/flutter-apk/app-debug.apk" | jq -r .app_url)

TEST_URL=$(curl -s -u "$BS_USER:$BS_KEY" \
  -X POST https://api-cloud.browserstack.com/app-automate/flutter/upload \
  -F "file=@build/app/outputs/flutter-apk/app-debug-androidTest.apk" | jq -r .test_url)

curl -s -u "$BS_USER:$BS_KEY" \
  -X POST https://api-cloud.browserstack.com/app-automate/flutter/build \
  -H "Content-Type: application/json" \
  -d "{\"app\":\"$APP_URL\",\"testSuite\":\"$TEST_URL\",
       \"devices\":[\"Samsung Galaxy S23-13.0\",\"Google Pixel 7-13.0\"]}"
```

Run the build id through the App Automate dashboard or REST API for the video,
device logs and session status. Record the build URL and test counts in
`docs/evidence/SOFRA_REMAINING_WORKSTREAMS_IMPLEMENTATION_REPORT.md` §6.

These commands follow the documented API shape but are **unverified** in this
repository: no account exists, so no upload or build was made. Treat the first
run as exploratory and correct the payload against the live documentation.

## 5. Secrets and CI

Add `BROWSERSTACK_USERNAME` and `BROWSERSTACK_ACCESS_KEY` as repository secrets
and a workflow step that runs the three calls above after building the APKs. Do
not commit the access key, and rotate it after any leak. No such workflow is
committed yet, because an unvalidated workflow that silently fails is worse than
an explicit owner step.

## 6. What still counts as "done"

The workstream is complete only when a real Android device **and** a real iOS
device have run the journey and the draft-restart test, with build URLs and test
counts attached to the implementation report. An emulator pass is explicitly not
sufficient.
